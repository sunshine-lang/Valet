"""遵守 Workspace 路径边界的文件名与文本检索。"""

import asyncio
import os
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agent_api.tools.base import Tool, ToolContext
from agent_api.tools.files import _run, _workspace
from agent_api.workspace import SKIP_LISTING, Workspace, WorkspaceError, _decode, _secret

MAX_ENTRIES = 20000
MAX_FILE_BYTES = 2_000_000
MAX_SCAN_BYTES = 20_000_000
MAX_RESULT_CHARS = 50000


def _matches(relative: str, pattern: str) -> bool:
    parts, patterns = tuple(relative.split("/")), tuple(pattern.split("/"))

    @cache
    def match(i: int, j: int) -> bool:
        if j == len(patterns):
            return i == len(parts)
        if patterns[j] == "**":
            return match(i, j + 1) or (i < len(parts) and match(i + 1, j))
        return i < len(parts) and fnmatchcase(parts[i], patterns[j]) and match(i + 1, j + 1)

    return match(0, 0)


def _files(workspace: Workspace, path: str):
    base = workspace._checked(path, write=False)

    def display(target: Path) -> str:
        if base.alias:
            return (
                base.virtual
                if target == base.path
                else workspace._child_virtual(base, target.relative_to(base.path).as_posix())
            )
        return target.as_posix() if base.outside else target.relative_to(workspace.root).as_posix()

    if base.path.is_file():
        yield display(base.path), base.path.name, base.path
        return
    if not base.path.is_dir():
        raise WorkspaceError(f"目录不存在：{base.virtual}")

    def failed(error):
        raise WorkspaceError(f"无法遍历目录：{error.strerror}") from error

    for root, directories, files in os.walk(base.path, followlinks=False, onerror=failed):
        folder = Path(root)
        directories[:] = sorted(
            name
            for name in directories
            if name not in SKIP_LISTING
            and name != ".valet"
            and not _secret(name)
            and not (folder / name).is_symlink()
        )
        for name in sorted(files):
            target = folder / name
            if _secret(name) or target.is_symlink() or not target.is_file():
                continue
            relative = target.relative_to(base.path).as_posix()
            shown = display(target)
            workspace._checked(shown, write=False)
            yield shown, relative, target


class Glob(Tool):
    name = "glob"
    description = (
        "按相对于 path 的文件名模式查找文件，支持 *、?、**（递归）。"
        "例如 **/*.py。跳过密钥、符号链接、依赖和其他会话目录，结果支持 offset/limit 分页。"
    )
    probes = "文件检索"

    class Args(BaseModel):
        pattern: str = Field(..., min_length=1, max_length=200)
        path: str = Field("/", description="搜索根目录")
        offset: int = Field(0, ge=0, le=MAX_ENTRIES)
        limit: int = Field(100, ge=1, le=500)

    async def run(self, args: Args, ctx: ToolContext) -> dict[str, Any]:
        return await asyncio.to_thread(_run, _workspace(ctx), lambda ws: _glob(ws, args))


def _glob(workspace: Workspace, args: Glob.Args) -> dict[str, Any]:
    results, seen, scanned, more, scan_truncated = [], 0, 0, False, False
    used = 0
    for shown, relative, _ in _files(workspace, args.path):
        if scanned >= MAX_ENTRIES:
            scan_truncated = True
            break
        scanned += 1
        if not _matches(relative, args.pattern):
            continue
        seen += 1
        if seen <= args.offset:
            continue
        if len(results) >= args.limit or used + len(shown) > MAX_RESULT_CHARS:
            more = True
            break
        results.append(shown)
        used += len(shown)
    return {
        "paths": results,
        "offset": args.offset,
        "truncated": more,
        "next_offset": args.offset + len(results) if more else None,
        "files_scanned": scanned,
        "scan_truncated": scan_truncated,
    }


class Grep(Tool):
    name = "grep"
    description = (
        "在文本文件中查找字面文本（不执行正则表达式），返回路径、行号和上下文。"
        "include 是相对路径 glob，例如 **/*.md；跳过密钥、二进制和超过 2 MB 的文件。"
        "结果支持 offset/limit 分页，scan_truncated 表示扫描预算已用完。"
    )
    probes = "文件检索"

    class Args(BaseModel):
        pattern: str = Field(..., min_length=1, max_length=200)
        path: str = Field("/", description="搜索文件或根目录")
        include: str = Field("**/*", min_length=1, max_length=200)
        case_sensitive: bool = False
        context_lines: int = Field(1, ge=0, le=3)
        offset: int = Field(0, ge=0, le=MAX_ENTRIES)
        limit: int = Field(50, ge=1, le=200)

    async def run(self, args: Args, ctx: ToolContext) -> dict[str, Any]:
        return await asyncio.to_thread(_run, _workspace(ctx), lambda ws: _grep(ws, args))


def _grep(workspace: Workspace, args: Grep.Args) -> dict[str, Any]:
    results = []
    scanned = scanned_bytes = seen = used = skipped = 0
    more = scan_truncated = False
    needle = args.pattern if args.case_sensitive else args.pattern.casefold()
    for shown, relative, target in _files(workspace, args.path):
        if scanned >= MAX_ENTRIES or scanned_bytes >= MAX_SCAN_BYTES:
            scan_truncated = True
            break
        scanned += 1
        if not _matches(relative, args.include):
            continue
        if target.stat().st_size > MAX_FILE_BYTES:
            skipped += 1
            continue
        with target.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
        scanned_bytes += len(data)
        if len(data) > MAX_FILE_BYTES:
            skipped += 1
            continue
        text = _decode(data)
        if text is None:
            continue
        lines = text.splitlines()
        for index, line in enumerate(lines):
            if needle not in (line if args.case_sensitive else line.casefold()):
                continue
            seen += 1
            if seen <= args.offset:
                continue
            snippet = [
                {
                    "line_number": number + 1,
                    "text": lines[number][:1000],
                    "truncated": len(lines[number]) > 1000,
                }
                for number in range(
                    max(0, index - args.context_lines),
                    min(len(lines), index + args.context_lines + 1),
                )
            ]
            chars = sum(len(item["text"]) for item in snippet)
            if len(results) >= args.limit or used + chars > MAX_RESULT_CHARS:
                more = True
                break
            results.append({"path": shown, "line_number": index + 1, "context": snippet})
            used += chars
        if more:
            break
    return {
        "matches": results,
        "offset": args.offset,
        "truncated": more,
        "next_offset": args.offset + len(results) if more else None,
        "files_scanned": scanned,
        "scan_truncated": scan_truncated,
        "skipped_large_files": skipped,
    }


SEARCH_TOOLS: list[Tool] = [Glob(), Grep()]
