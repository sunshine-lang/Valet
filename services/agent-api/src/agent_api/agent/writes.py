"""用工具步骤保存写入凭证。只有同一要求、同一操作、文件版本未变才可复用。"""

import asyncio
import hashlib
import json
import os
from pathlib import Path
from stat import S_ISREG
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_api.models import Run, Step
from agent_api.permissions import FILE_WRITE
from agent_api.tools import ToolContext
from agent_api.workspace import MAX_WRITE_CHARS, Workspace, WorkspaceError, _decode


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot(
    ws: Workspace | None, path: str, *, digest: bool = False, text: bool = False,
) -> tuple[dict | None, str | None]:
    """核对文件版本不调用 read_text，不会把未读文件加入允许覆盖的清单。"""
    if ws is None:
        return None, None
    try:
        loc = ws.locate(path)
        if loc.denied or loc.outside or loc.alias == "uploads":
            return None, None
        if loc.alias == "outputs" and not loc.path.is_relative_to(ws.outputs):
            return None, None
        try:
            stat = loc.path.stat()
        except FileNotFoundError:
            return {"missing": True, "target": _sha(os.fsencode(loc.path))}, None
        if not S_ISREG(stat.st_mode):
            return None, None
        version = {
            "mtime_ns": stat.st_mtime_ns, "ctime_ns": stat.st_ctime_ns,
            "inode": stat.st_ino, "size": stat.st_size,
        }
        # 旧文件可能很大。成功写出的 UTF-8 文本不会超过这个上限。
        if not digest or stat.st_size > MAX_WRITE_CHARS * 4:
            return version, None
        with loc.path.open("rb") as stream:
            data = stream.read(MAX_WRITE_CHARS * 4 + 1)
        return {**version, "sha256": _sha(data)}, _decode(data) if text else None
    except (OSError, WorkspaceError, ValueError):
        return None, None


def file_version(ctx: ToolContext, path: str) -> dict | None:
    return _snapshot(ctx.workspace, path)[0]


def outside_version(path: Path) -> dict | None:
    """只在已授权的外部读写中核对文件身份和版本，不为审批额外读取正文。"""
    try:
        stat = path.stat()
        if not S_ISREG(stat.st_mode):
            return None
        identity = (
            str(path.resolve()), stat.st_dev, stat.st_ino, stat.st_size,
            stat.st_mtime_ns, stat.st_ctime_ns,
        )
        return {"version": _sha(os.fsencode(repr(identity)))}
    except FileNotFoundError:
        return {"missing": True}
    except (OSError, ValueError, RuntimeError):
        return None


def verify_before_write(plan: dict, ctx: ToolContext) -> bool:
    """登记步骤的提交过程可能让出执行权，在实际写入前再次核对。"""
    if plan.get("outside"):
        # 授权只对原路径有效。项目外的文件不额外读取。
        try:
            loc = ctx.workspace.locate(plan["path"])
        except (WorkspaceError, OSError, ValueError):
            return False
        return (
            loc.outside and not loc.denied and _sha(os.fsencode(loc.path)) == plan["target"]
            and outside_version(loc.path) == plan["before"]
        )
    return plan.get("before") is not None and file_version(ctx, plan["path"]) == plan["before"]


def _writes(session_id: UUID):
    return (
        select(Step.id, Step.run_id, Step.status, Step.attributes, Step.output)
        .join(Run, Step.run_id == Run.id)
        .where(Run.session_id == session_id, Step.type == "tool_call", Step.name.in_(FILE_WRITE))
        .order_by(Step.started_at.desc(), Step.seq.desc())
    )


async def plan_write(
    db: AsyncSession, ctx: ToolContext, user_id: UUID, name: str, args: BaseModel,
) -> dict:
    """在授权后、执行前记录。原操作的编号是 Step.id，模型调用编号不参与重试判断。"""
    ws = ctx.workspace
    params = args.model_dump()
    path = params.pop("path")
    plan = {"path": path, "user_id": str(user_id), "action": "execute", "state": "uncertain"}

    def block(error: str) -> dict:
        return {**plan, "action": "block", "state": "not_written", "error": error}

    if not isinstance(ws, Workspace):
        return block("没有项目目录，未写入")
    try:
        loc = ws.locate(path)
    except (WorkspaceError, OSError, ValueError) as exc:
        return block(f"无法核对路径，未写入：{exc}")
    if loc.denied:
        return block(loc.denied)
    if loc.alias == "uploads" or loc.path.is_relative_to(ws.uploads):
        return block("上传目录只读，未写入")
    plan["target"] = _sha(os.fsencode(loc.path))
    plan["outside"] = loc.outside
    plan["fingerprint"] = _sha(json.dumps([name, plan["target"], params], sort_keys=True).encode())
    meta = Step.attributes["valet.write"]
    query = _writes(ctx.session_id).where(
        meta["action"].as_string() == "execute", meta["target"].as_string() == plan["target"],
    ).limit(1)
    step = (await db.execute(query)).first()
    prior = step.attributes["valet.write"] if step else None
    same_request = prior is not None and prior["user_id"] == str(user_id)
    known = prior is not None and step.status == "ok" and prior["state"] == "written"
    has_read = loc.virtual in ws.read_paths
    if prior and not known and (same_request or not has_read):
        return block("上次写入结果无法核对，本次未写入。请先 read_file 核实并等待用户确认")
    before = plan["before"] = outside_version(loc.path) if loc.outside else file_version(ctx, path)
    if loc.outside and (not before or (has_read and ctx.read_versions.get(loc.virtual) != before)):
        return block("项目外文件未读或已变化，本次未写入。请先 read_file 核实。")
    if not same_request and not has_read:
        if name == "str_replace":
            return block("修改已有文件前必须先 read_file")
        if before and not before.get("missing"):
            return block("修改已有文件前请先 read_file")

    source = None
    if not loc.outside:
        if not before:
            return block("无法核对文件版本，未写入")
        if not before.get("missing") and (known or name == "str_replace"):
            current, source = await asyncio.to_thread(
                _snapshot, ws, path, digest=True, text=name == "str_replace"
            )
        else:
            current = before
        unchanged = known and current == prior["actual"]
        if same_request and unchanged and plan["fingerprint"] == prior["fingerprint"]:
            return {
                **plan, "action": "reuse", "state": "reused", "original_step_id": str(step.id),
                "actual": current, "expected": prior["expected"],
                "output": {**step.output, "reused": True},
            }
        stale_read = has_read and before != ctx.read_versions.get(loc.virtual)
        if not unchanged and (same_request or stale_read):
            return block("文件已变化或无法核对，本次未写入。请先 read_file 核实并等待用户确认")

    content = params.get("content")
    if name == "str_replace" and source is not None:
        old_text = params["old_string"]
        if not old_text:
            return block("要替换的原文不能为空")
        if old_text not in source:
            return block("没有找到要替换的原文")
        if source.count(old_text) != 1:
            return block("原文出现了多次，请带上更多上下文，只匹配一处")
        content = source.replace(old_text, params["new_string"], 1)
        if len(content) > MAX_WRITE_CHARS:
            return block(f"替换后的内容超过 {MAX_WRITE_CHARS} 个字符")
    if content is not None:
        plan["expected"] = _sha(content.replace("\n", os.linesep).encode())
    return plan


def finish_write(plan: dict, ctx: ToolContext, success: bool) -> dict:
    if plan["action"] != "execute" or plan.get("outside"):
        return plan
    actual, _ = _snapshot(ctx.workspace, plan["path"], digest=True)
    state = "uncertain"
    if success and actual and plan.get("expected"):
        state = "written" if actual.get("sha256") == plan["expected"] else "changed"
    return {**plan, "actual": actual, "state": state}


async def list_write_receipts(
    db: AsyncSession, session_id: UUID, root: Path | None,
) -> list[dict]:
    steps = (await db.execute(_writes(session_id))).all()
    if not steps:
        return []

    def collect():
        # 查询不能创建会话目录，也不能读取项目外文件。
        ws = Workspace(Path(root)) if root is not None else None
        if ws:
            ws.session_id = session_id
        versions = {}
        receipts = []
        for step in steps:
            data = step.attributes.get("valet.write")
            if not data:
                continue
            state = data["state"]
            if state in ("written", "reused"):
                target = data["target"]
                if target not in versions:
                    versions[target], _ = _snapshot(ws, data["path"], digest=True)
                if versions[target] is None:
                    state = "uncertain"
                elif versions[target] != data["actual"]:
                    state = "changed"
            receipts.append({
                "run_id": str(step.run_id), "step_id": str(step.id),
                "path": data["path"], "state": state,
            })
        return receipts[::-1]

    return await asyncio.to_thread(collect)
