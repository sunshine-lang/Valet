import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_api.models import Message
from agent_api.permissions import FILE_WRITE
from agent_api.tracing.recorder import iso_utc
from agent_api.uploads import public_attachment, user_llm_content

UNCONFIRMED_WRITE = json.dumps(
    {"error": "write_unconfirmed",
     "message": "缺少写入回执，文件可能已改变。先核对文件，未经用户确认不要重做。"},
    ensure_ascii=False,
)
INTERRUPTED_RESULT = json.dumps(
    {"error": "interrupted", "message": "该工具调用未执行完成（运行被取消或中断）"},
    ensure_ascii=False,
)
# 粗略按字符预算保留最近的对话。中文大约 1 到 2 字一个 token。
CONTEXT_CHAR_BUDGET = 24_000
PRUNE_NOTE = "部分对话历史已省略。请根据保留的消息继续处理当前任务。"


def serialize_message(m: Message, client_message_id: uuid.UUID | None = None) -> dict[str, Any]:
    return {
        **({"client_message_id": str(client_message_id)} if client_message_id else {}),
        "id": str(m.id),
        "session_id": str(m.session_id),
        "run_id": str(m.run_id) if m.run_id else None,
        "seq": m.seq,
        "role": m.role,
        "content": m.content,
        "reasoning": m.reasoning,
        "tool_calls": m.tool_calls,
        "tool_call_id": m.tool_call_id,
        "tool_name": m.tool_name,
        "attachments": (
            [public_attachment(item, str(m.session_id)) for item in m.attachments]
            if m.attachments
            else None
        ),
        "skill_names": m.skill_names,
        "feedback": m.feedback,
        "created_at": iso_utc(m.created_at),
    }


def _message_size(message: Message) -> int:
    size = len(message.content or "")
    if message.tool_calls:
        size += len(json.dumps(message.tool_calls, ensure_ascii=False))
    return size


def _block_size(block: list[Message]) -> int:
    return sum(_message_size(message) for message in block)


def _blocks(history: list[Message]) -> list[list[Message]]:
    """带工具调用的助手消息和紧跟的工具结果算一块，避免裁掉一半。"""
    blocks: list[list[Message]] = []
    index = 0
    while index < len(history):
        message = history[index]
        if message.role == "assistant" and message.tool_calls:
            ids = {tc["id"] for tc in message.tool_calls}
            block = [message]
            index += 1
            while (
                index < len(history)
                and history[index].role == "tool"
                and history[index].tool_call_id in ids
            ):
                block.append(history[index])
                index += 1
            blocks.append(block)
            continue
        blocks.append([message])
        index += 1
    return blocks


@dataclass
class HistorySelection:
    messages: list[Message]
    omitted_seq_ranges: list[list[int]]
    over_budget_chars: int


def select_history(
    history: list[Message], budget_chars: int = CONTEXT_CHAR_BUDGET
) -> HistorySelection:
    """先留本轮任务、最近的工具组和末块，再按剩余的历史字符预算取最近的连续块。"""
    blocks = _blocks(history)
    if not blocks:
        return HistorySelection([], [], 0)

    last = len(blocks) - 1
    keep = {last}
    current_user = next((i for i in range(last, -1, -1) if blocks[i][0].role == "user"), None)
    if current_user is not None:
        keep.add(current_user)
        # 本批接收的连续用户要求必须一起送达，即使超过旧历史的字符预算。
        while current_user > 0:
            previous = blocks[current_user - 1][0]
            if previous.role != "user" or previous.run_id != blocks[current_user][0].run_id:
                break
            current_user -= 1
            keep.add(current_user)
        for i in range(last, current_user, -1):
            block = blocks[i]
            calls = block[0].tool_calls
            if calls and {tc["id"] for tc in calls} == {m.tool_call_id for m in block[1:]}:
                keep.add(i)
                break
    used = sum(_block_size(blocks[i]) for i in keep)
    for i in reversed(range(len(blocks))):
        if i in keep:
            continue
        size = _block_size(blocks[i])
        if used + size > budget_chars:
            break
        keep.add(i)
        used += size

    messages = []
    omitted: list[list[int]] = []
    for i, block in enumerate(blocks):
        if i in keep:
            messages.extend(block)
            continue
        for message in block:
            if omitted and omitted[-1][1] + 1 == message.seq:
                omitted[-1][1] = message.seq
            else:
                omitted.append([message.seq, message.seq])
    return HistorySelection(messages, omitted, max(0, used - budget_chars))


def to_llm_messages(
    system_prompt: str,
    history: list[Message],
    *,
    include_images: bool = True,
    workspace_root: Path | None = None,
) -> list[dict[str, Any]]:
    """把会话记录转成 Chat Completions 的消息列表。

    协议要求每个带 tool_calls 的 assistant 消息之后，紧跟每个调用对应的 tool 结果。
    被取消、中断或被新消息打断的调用没有结果，这里补上一条「未完成」结果，避免接口报错。
    """
    out: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    open_calls: dict[str, str] = {}

    def flush_open_calls() -> None:
        for call_id, tool in open_calls.items():
            result = UNCONFIRMED_WRITE if tool in FILE_WRITE else INTERRUPTED_RESULT
            out.append({"role": "tool", "tool_call_id": call_id, "content": result})
        open_calls.clear()

    for m in history:
        if m.role == "tool":
            if m.tool_call_id in open_calls:
                del open_calls[m.tool_call_id]
                out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
            continue
        flush_open_calls()
        if m.role == "user":
            text = m.content
            if not text.strip() and m.skill_names and not m.attachments:
                text = "请按指定技能处理。"
            out.append(
                {
                    "role": "user",
                    "content": user_llm_content(
                        text,
                        m.attachments,
                        include_images=include_images,
                        workspace_root=workspace_root,
                        session_id=str(m.session_id),
                    ),
                }
            )
        elif m.role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m.content or ""}
            if m.reasoning:
                msg["reasoning_content"] = m.reasoning
            if m.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for tc in m.tool_calls
                ]
                open_calls.update((tc["id"], tc["name"]) for tc in m.tool_calls)
            out.append(msg)
    flush_open_calls()
    return out
