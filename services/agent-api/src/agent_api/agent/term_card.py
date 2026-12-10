"""术语卡验收只使用本轮查词回执和写入时保存的文件原件。"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_api.models import Message, Step
from agent_api.tracing.hooks import FILE_WRITE_ATTRIBUTE

LOOKUP = "mcp__glossary__lookup_term"
OUTPUT_PATH = re.compile(
    r"(/outputs/[^。！？；，\n<>|]*?\.md)(?=$|[\s。！？，；.,!?)）】」\"'\x60])", re.I
)
LOOKUP_TERM = re.compile(r"(?:查出|查询|查找)\s*(.{1,120}?)\s*的(?:最新|当前)?(?:释义|定义)")
FOR_TERM = re.compile(
    r"(?:给|为)\s*([^，。；\n]{1,120}?)\s*(?:做|制作|生成|创建)(?:一张|一份)?术语卡"
)
CARD_TERM = re.compile(
    r"(?:生成|制作|创建|修订|更新|做)(?:一张|一份)?\s*(?:关于)?([^，。；\n]{1,120}?)\s*的术语卡"
)
NAMED_TERM = re.compile(r"词条\s*(?:为|是|[：:])\s*([^，。；,\n]{1,120})")
REVISION = re.compile(
    r"^(?:请|帮我)?(?:重新生成|修订|修正|修改|更新)(?:一下)?"
    r"(?:上次|刚才|这张|这份|上一版|这版)?的?术语卡"
)


@dataclass(frozen=True)
class TermCard:
    term: str
    path: str
    request_seq: int
    requested_at: datetime

    def instructions(self) -> str:
        return (
            f"本轮交付术语卡。用 {LOOKUP} 查询词条「{self.term}」，保留回执释义原文。"
            f"把 Markdown 写到 {self.path}。第一行是一级标题和词条，空一行，"
            "下一行是「释义：」和释义原文，文件以一个换行结尾。覆盖已有文件前先读取。"
        )


def requested_card(history: list[Message], run_id: uuid.UUID) -> TermCard | None:
    card = None
    owner = None
    for message in history:
        if message.role != "user":
            continue
        text = (message.content or "").strip()
        new_run = message.run_id != owner
        owner = message.run_id
        if "术语卡" not in text:
            if new_run or text.startswith(("取消", "不用做", "不要生成", "停止")):
                card = None
            continue
        target = OUTPUT_PATH.search(text)
        path = target[1] if target else ""
        if text == "/术语卡" or text.startswith("/术语卡 "):
            term = text[len("/术语卡") : target.start() if target else len(text)]
        elif text.startswith(("不要", "不用", "取消", "如何", "怎么", "请解释", "请问如何")):
            card = None
            continue
        elif card and REVISION.match(text):
            term = card.term
            path = path or card.path
        elif target and re.search(r"(?:生成|制作|创建|修订|更新|做).{0,150}术语卡", text):
            match = (
                LOOKUP_TERM.search(text)
                or FOR_TERM.search(text)
                or CARD_TERM.search(text)
                or NAMED_TERM.search(text)
            )
            term = match[1] if match else ""
        else:
            card = None
            continue
        term = term.strip(" \t\"'「」“”《》\x60")
        clean_path = PurePosixPath(path)
        card = TermCard(
            term if len(term) <= 120 else "",
            str(clean_path) if path and ".." not in clean_path.parts else "",
            message.seq,
            message.created_at,
        )
    return card if owner == run_id else None


def card_bytes(term: str, definition: str) -> bytes:
    return f"# {term}\n\n释义：{definition}\n".encode()


async def check_card(
    db: AsyncSession,
    run_id: uuid.UUID,
    card: TermCard,
    *,
    write_after: int,
) -> tuple[list[str], str | None]:
    steps = await db.scalars(
        select(Step)
        .where(
            Step.run_id == run_id,
            Step.type == "tool_call",
            Step.status == "ok",
            Step.started_at >= card.requested_at,
            Step.name.in_((LOOKUP, "write_file", "str_replace")),
        )
        .order_by(Step.seq.desc())
    )
    definition = None
    write = None
    for step in steps:
        if step.name == LOOKUP and (step.input or {}).get("term") == card.term:
            entry = (step.output or {}).get("structuredContent")
            if (
                definition is None
                and isinstance(entry, dict)
                and entry.get("term") == card.term
                and isinstance(entry.get("definition"), str)
                and entry["definition"]
            ):
                definition = entry["definition"]
        receipt = (step.attributes or {}).get(FILE_WRITE_ATTRIBUTE) or {}
        if (
            write is None
            and step.seq > write_after
            and receipt.get("downloadable")
            and receipt.get("path") == card.path
        ):
            write = step
    issues = []
    if definition is None:
        issues.append(f"缺少本次查询「{card.term}」的成功回执。")
    if write is None:
        when = "修正后" if write_after else "本轮"
        issues.append(f"{when}没有写入目标文件 {card.path}。")
        return issues, None
    data = await db.scalar(select(Step.file_content).where(Step.id == write.id))
    if data is None:
        issues.append("写入记录缺少可下载的文件版本。")
    elif definition is not None:
        expected = card_bytes(card.term, definition)
        if data != expected:
            prefix = f"# {card.term}\n\n释义：".encode()
            if data + b"\n" == expected:
                issues.append("文件末尾缺少换行。")
            elif data.startswith(prefix) and data.endswith(b"\n") and data.count(b"\n") == 3:
                issues.append("文件中的释义与本次查词回执不一致。")
            else:
                issues.append("文件格式不符合术语卡模板，请检查标题、空行、释义标签及末尾换行。")
    return issues, str(write.id)
