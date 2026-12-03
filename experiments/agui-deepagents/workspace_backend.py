"""File tools write inside the selected directory and remember the old bytes."""

from pathlib import Path

from deepagents.backends.filesystem import FilesystemBackend
from deepagents.backends.protocol import DeleteResult, EditResult, ReadResult, WriteResult

from mentions import forbidden_file


class WorkspaceFiles(FilesystemBackend):
    """Virtual paths stay under one directory. The first change to a path is kept for undo."""

    def __init__(self, root: Path, journal: dict):
        super().__init__(root_dir=root, virtual_mode=True)
        self.journal = journal

    def read(self, file_path: str, offset: int = 0, limit: int = 2000):
        if self._blocked(file_path):
            return ReadResult(error=f"Error: cannot read '{file_path}'")
        return super().read(file_path, offset=offset, limit=limit)

    def write(self, file_path: str, content: str) -> WriteResult:
        if self._blocked(file_path):
            return WriteResult(error=f"Error: cannot write '{file_path}'")
        self._remember(file_path)
        return super().write(file_path, content)

    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        if self._blocked(file_path):
            return EditResult(error=f"Error: cannot edit '{file_path}'")
        self._remember(file_path)
        return super().edit(file_path, old_string, new_string, replace_all)

    def delete(self, file_path: str) -> DeleteResult:
        if self._blocked(file_path):
            return DeleteResult(error=f"Error: cannot delete '{file_path}'")
        self._remember(file_path)
        return super().delete(file_path)

    @staticmethod
    def _blocked(file_path: str) -> bool:
        return not isinstance(file_path, str) or not file_path.startswith("/") or forbidden_file(file_path)

    def _remember(self, file_path: str):
        key = file_path if file_path.startswith("/") else f"/{file_path}"
        if key in self.journal:
            return
        try:
            resolved = self._resolve_path(key)
        except (OSError, RuntimeError, ValueError):
            return
        if resolved.is_file():
            try:
                self.journal[key] = {"existed": True, "content": resolved.read_text(encoding="utf-8")}
            except (OSError, UnicodeDecodeError):
                self.journal[key] = {"existed": True, "content": None}
        else:
            self.journal[key] = {"existed": False, "content": None}


def disk_preview(root: Path, virtual_path: str, limit: int):
    if forbidden_file(virtual_path):
        return None
    relative = virtual_path[1:] if virtual_path.startswith("/") else virtual_path
    try:
        path = (root / relative).resolve()
        path.relative_to(root.resolve())
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    truncated = len(text) > limit
    name = path.name or virtual_path
    shown = virtual_path if virtual_path.startswith("/") else f"/{virtual_path}"
    return {
        "path": shown,
        "name": name,
        "content": text[:limit],
        "encoding": "utf-8",
        "truncated": truncated,
        "binary": False,
    }


def restore_disk(root: Path, journal: dict):
    root = root.resolve()
    for virtual_path, prior in journal.items():
        if not isinstance(prior, dict) or forbidden_file(virtual_path):
            continue
        relative = virtual_path[1:] if str(virtual_path).startswith("/") else str(virtual_path)
        try:
            path = (root / relative).resolve()
            path.relative_to(root)
        except ValueError:
            continue
        if not prior.get("existed"):
            if path.is_file():
                path.unlink()
            continue
        content = prior.get("content")
        if not isinstance(content, str):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
