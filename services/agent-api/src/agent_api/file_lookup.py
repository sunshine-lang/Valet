"""只读文件查找与目录枚举。

项目区统一返回 /workspace/...，会话上传与产物分别使用 /uploads/...、/outputs/...。
即使项目根本身存在 uploads 或 outputs 目录，三种来源也不会共用同一个路径。
"""

import re
from pathlib import Path
from typing import Any

from agent_api.workspace import SKIP_LISTING, Workspace, WorkspaceError, _secret

MAX_SCAN_ENTRIES = 20_000
DEFAULT_LIMIT = 40
MAX_LIMIT = 100
ZONE_ORDER = {"workspace": 0, "uploads": 1, "outputs": 2}
_URL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://\S+$")


class LookupError(Exception):
    """可转成 HTTP 响应的查找错误：4xx 表示请求不成立，不透露受限路径是否存在。"""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def looks_like_url(query: str) -> bool:
    return bool(_URL.match(query.strip()))


def search(
    workspace: Workspace,
    *,
    session_id: str | None,
    query: str,
    limit: int,
    accepted_uploads: set[str],
) -> dict[str, Any]:
    """按名称或路径查找可见文件与目录。项目区总是可见；上传和产物仅限当前会话已收件部分。"""
    zones = ["workspace", "uploads", "outputs"] if session_id else ["workspace"]
    text = query.strip()
    if looks_like_url(text):
        return {
            "query": text,
            "intent": "url",
            "session_id": session_id,
            "zones": zones,
            "items": [],
            "total": 0,
            "truncated": False,
            "scanned": 0,
        }
    needle = text.casefold()
    matches: list[tuple[tuple[int, int, str, str], dict[str, Any]]] = []
    scanned = 0
    scan_truncated = False
    exhausted = False

    def visit(items):
        nonlocal scanned, scan_truncated, exhausted
        for item in items:
            if scanned >= MAX_SCAN_ENTRIES:
                scan_truncated = exhausted = True
                return
            scanned += 1
            score = _score(item, needle)
            if score is None:
                continue
            key = (score, ZONE_ORDER[item["zone"]], item["path"].casefold(), item["path"])
            matches.append((key, item))

    visit(_walk(workspace.root, "/workspace", "workspace", None, None))
    if session_id and not exhausted:
        visit(_walk(workspace.uploads, "/uploads", "uploads", session_id, accepted_uploads))
    if session_id and not exhausted:
        visit(_walk(workspace.outputs, "/outputs", "outputs", session_id, None))
    matches.sort(key=lambda pair: pair[0])
    return {
        "query": text,
        "intent": "files",
        "session_id": session_id,
        "zones": zones,
        "items": [item for _, item in matches[:limit]],
        "total": len(matches),
        "truncated": scan_truncated or len(matches) > limit,
        "scanned": scanned,
    }


def browse(
    workspace: Workspace,
    *,
    session_id: str | None,
    path: str,
    accepted_uploads: set[str],
) -> dict[str, Any]:
    """列出某个目录的直接子项。路径越界、命中受限名称或属于其他会话时拒绝。"""
    raw = (path or "/").strip().replace("\\", "/") or "/"
    head = next((part for part in raw.split("/") if part), "")
    if head in ("uploads", "outputs") and session_id is None:
        raise LookupError(403, "会话建立后才能查看上传和产物")
    try:
        located = workspace.locate(raw)
    except WorkspaceError as error:
        raise LookupError(403, "该路径不可访问") from error
    if located.denied or located.outside:
        raise LookupError(403, "该路径不可访问")
    zone = located.alias or "workspace"
    canonical = _canonical(workspace, located.path, zone)
    if (
        zone == "uploads"
        and located.path != workspace.uploads
        and canonical not in accepted_uploads
    ):
        # 未收件的上传在查找接口里完全不可见。
        raise LookupError(403, "该路径不可访问")
    if not located.path.exists():
        raise LookupError(404, "目录不存在")
    if not located.path.is_dir():
        raise LookupError(400, "不是目录")
    owner = session_id if zone != "workspace" else None
    entries = _list_entries(
        located.path, canonical, zone, owner, accepted_uploads
    )
    return {
        "path": canonical,
        "zone": zone,
        "session_id": session_id,
        "entries": entries,
    }


def _canonical(workspace: Workspace, target: Path, zone: str) -> str:
    base = {
        "workspace": workspace.root,
        "uploads": workspace.uploads,
        "outputs": workspace.outputs,
    }[zone]
    if zone == "workspace":
        if target == base:
            return "/workspace"
        return f"/workspace/{target.relative_to(base).as_posix()}"
    if target == base:
        return f"/{zone}"
    return f"/{zone}/{target.relative_to(base).as_posix()}"


def _list_entries(
    base: Path,
    base_virtual: str,
    zone: str,
    session_id: str | None,
    accepted_uploads: set[str],
) -> list[dict[str, Any]]:
    try:
        children = list(base.iterdir())
    except OSError as error:
        raise LookupError(403, "该路径不可访问") from error
    rows: list[dict[str, Any]] = []
    for child in children:
        name = child.name
        if name in SKIP_LISTING or _secret(name) or child.is_symlink():
            continue
        virtual = f"/{name}" if base_virtual == "/" else f"{base_virtual}/{name}"
        if zone == "uploads" and virtual not in accepted_uploads:
            continue
        try:
            is_dir = child.is_dir()
            if not is_dir and not child.is_file():
                continue
            size = 0 if is_dir else child.stat().st_size
        except OSError:
            continue
        rows.append(
            {
                "name": name,
                "path": virtual,
                "zone": zone,
                "kind": "dir" if is_dir else "file",
                "size": size,
                "session_id": session_id,
            }
        )
    rows.sort(key=lambda row: (row["kind"] != "dir", row["name"].casefold(), row["name"]))
    return rows


def _walk(
    base: Path,
    prefix: str,
    zone: str,
    session_id: str | None,
    accepted_uploads: set[str] | None,
):
    """按固定顺序枚举 base 下的文件与目录，跳过受限名称、依赖目录和符号链接。"""
    if not base.is_dir():
        return
    pending = [base]
    while pending:
        folder = pending.pop()
        try:
            children = sorted(
                folder.iterdir(), key=lambda child: (child.name.casefold(), child.name)
            )
        except OSError:
            continue
        deeper: list[Path] = []
        for child in children:
            name = child.name
            if name in SKIP_LISTING or _secret(name) or child.is_symlink():
                continue
            relative = child.relative_to(base).as_posix()
            virtual = f"{prefix}/{relative}" if prefix != "/" else f"/{relative}"
            if zone == "uploads":
                # 上传区只展示已收件的具体文件；未收件文件及其目录都不出现。
                if virtual not in (accepted_uploads or set()):
                    continue
                try:
                    is_dir = child.is_dir()
                    if is_dir or not child.is_file():
                        continue
                    size = child.stat().st_size
                except OSError:
                    continue
                yield _item(name, virtual, zone, "file", size, session_id)
                continue
            try:
                is_dir = child.is_dir()
                if not is_dir and not child.is_file():
                    continue
                size = 0 if is_dir else child.stat().st_size
            except OSError:
                continue
            if is_dir:
                deeper.append(child)
                yield _item(name, virtual, zone, "dir", 0, session_id)
            else:
                yield _item(name, virtual, zone, "file", size, session_id)
        pending.extend(reversed(deeper))


def _item(
    name: str, path: str, zone: str, kind: str, size: int, session_id: str | None
) -> dict[str, Any]:
    return {
        "name": name,
        "path": path,
        "zone": zone,
        "kind": kind,
        "size": size,
        "session_id": session_id,
    }


def _score(item: dict[str, Any], needle: str) -> int | None:
    name = item["name"].casefold()
    if name == needle:
        return 0
    if name.startswith(needle):
        return 1
    if needle in name:
        return 2
    if needle in item["path"].casefold().lstrip("/"):
        return 3
    return None
