"""Files the composer can name with @, and the text sent with that mention."""

import hashlib
import os
from pathlib import Path

from deepagents.backends.utils import file_data_to_string
from fastapi import HTTPException

MENTION_LIMIT = 8_000
LIST_LIMIT = 30
SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        ".valet",
        ".cursor",
        ".pytest_cache",
        ".ruff_cache",
        "__pycache__",
        "node_modules",
        "dist",
        "coverage",
        "htmlcov",
    }
)
BINARY_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".gz",
    ".woff",
    ".woff2",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".pyc",
    ".lock",
)


def workspace_root() -> Path:
    raw = os.getenv("LAB_WORKSPACE", "").strip()
    if raw:
        return Path(raw).resolve()
    return Path(__file__).resolve().parents[2]


def resolve_workspace(path: str, ceiling: Path) -> Path:
    """A directory inside `ceiling`. An empty path is the ceiling itself."""
    ceiling = ceiling.resolve()
    if not isinstance(path, str) or len(path) > 240:
        raise HTTPException(422, "工作目录无效")
    if not path:
        if not ceiling.is_dir():
            raise HTTPException(422, "工作目录不存在")
        return ceiling
    if (
        path.startswith("/")
        or "\\" in path
        or any(part in ("", ".", "..") or part.startswith(".") for part in path.split("/"))
    ):
        raise HTTPException(422, "工作目录无效")
    chosen = (ceiling / path).resolve()
    if not chosen.is_relative_to(ceiling) or not chosen.is_dir():
        raise HTTPException(422, "工作目录不存在")
    return chosen


def workspace_listing(path: Path, ceiling: Path):
    ceiling = ceiling.resolve()
    path = path.resolve()
    relative = "" if path == ceiling else path.relative_to(ceiling).as_posix()
    parent = None
    if path != ceiling:
        above = path.parent
        parent = "" if above == ceiling else above.relative_to(ceiling).as_posix()
    directories = []
    for child in sorted(path.iterdir(), key=lambda item: item.name):
        if not child.is_dir() or child.name in SKIP_DIRS or child.name.startswith("."):
            continue
        try:
            resolved = child.resolve()
        except OSError:
            continue
        if not resolved.is_relative_to(ceiling):
            continue
        directories.append(
            {"path": resolved.relative_to(ceiling).as_posix(), "name": child.name}
        )
    return {
        "path": relative,
        "name": path.name,
        "parent": parent,
        "directories": directories,
    }


def forbidden_file(path: str) -> bool:
    """Dot paths, secrets, and skipped directories stay out of file tools."""
    if not isinstance(path, str) or not path or "\\" in path:
        return True
    parts = [part for part in path.split("/") if part]
    if not parts:
        return True
    if any(part in (".", "..") or part.startswith(".") or part in SKIP_DIRS for part in parts):
        return True
    return _secret_name(parts[-1]) or _binary_name(parts[-1])


def _secret_name(name: str) -> bool:
    lowered = name.lower()
    return (
        lowered == ".env"
        or lowered.startswith(".env.")
        or lowered.endswith((".pem", ".key", ".p12"))
    )


def _binary_name(name: str) -> bool:
    return name.lower().endswith(BINARY_SUFFIXES)


def list_mentionable(root: Path, query: str, virtual: dict | None = None, limit: int = LIST_LIMIT):
    needle = query.strip().lower()
    found = []
    for path in sorted(virtual or {}):
        if not isinstance(path, str) or _secret_name(Path(path).name):
            continue
        if needle and needle not in path.lower():
            continue
        found.append({"path": path, "name": Path(path).name or path, "kind": "thread"})
        if len(found) >= limit:
            return found
    root = root.resolve()
    scanned = 0
    if not root.is_dir():
        return found
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            name for name in dirnames if name not in SKIP_DIRS and not name.startswith(".")
        )
        for name in sorted(filenames):
            if name.startswith(".") or _secret_name(name) or _binary_name(name):
                continue
            scanned += 1
            try:
                relative = (Path(directory) / name).resolve().relative_to(root).as_posix()
            except ValueError:
                continue
            if needle and needle not in relative.lower():
                continue
            found.append({"path": relative, "name": name, "kind": "project"})
            if len(found) >= limit:
                return found
            if scanned >= 8000:
                return found
    return found


def _project_file(root: Path, raw: str) -> Path:
    if (
        not isinstance(raw, str)
        or not raw
        or raw.startswith("/")
        or "\\" in raw
        or any(part in ("", ".", "..") or part.startswith(".") for part in raw.split("/"))
    ):
        raise HTTPException(422, "文件不在工作区")
    name = Path(raw).name
    if _secret_name(name) or _binary_name(name) or any(part in SKIP_DIRS for part in raw.split("/")):
        raise HTTPException(422, "不能点名这个文件")
    root = root.resolve()
    path = (root / raw).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(422, f"文件不存在：{raw}")
    return path


def _text_from_bytes(path: str, data: bytes):
    if b"\0" in data[:8192]:
        raise HTTPException(422, f"不能点名二进制文件：{path}")
    text = data.decode("utf-8", errors="replace")
    truncated = len(text) > MENTION_LIMIT
    text = text[:MENTION_LIMIT]
    return {
        "path": path,
        "text": text,
        "truncated": truncated,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def resolve_mentions(root: Path, names, virtual: dict | None, *, strict: bool):
    if names is None:
        names = []
    if (
        not isinstance(names, list)
        or len(names) > 8
        or not all(isinstance(name, str) and len(name) <= 240 for name in names)
    ):
        raise HTTPException(422, "一次最多点名 8 个文件")
    chosen = []
    seen = set()
    stored = virtual or {}
    for raw in names:
        if raw in seen:
            continue
        seen.add(raw)
        if raw.startswith("/"):
            data = stored.get(raw)
            if not isinstance(data, dict) or _secret_name(Path(raw).name):
                try:
                    path = _project_file(root, raw.lstrip("/"))
                except HTTPException:
                    if strict:
                        raise HTTPException(422, f"文件不在本对话中：{raw}") from None
                    continue
                if path.stat().st_size > 1_000_000:
                    raise HTTPException(422, f"文件太大：{raw}")
                chosen.append(_text_from_bytes(raw, path.read_bytes()))
                continue
            try:
                text = file_data_to_string(data)
            except TypeError as exc:
                if strict:
                    raise HTTPException(422, f"不能点名这个文件：{raw}") from exc
                continue
            if data.get("encoding") == "base64":
                if strict:
                    raise HTTPException(422, f"不能点名二进制文件：{raw}")
                continue
            chosen.append(_text_from_bytes(raw, text.encode()))
            continue
        try:
            path = _project_file(root, raw)
        except HTTPException:
            if strict:
                raise
            continue
        if path.stat().st_size > 1_000_000:
            raise HTTPException(422, f"文件太大：{raw}")
        chosen.append(_text_from_bytes(raw, path.read_bytes()))
    return chosen
