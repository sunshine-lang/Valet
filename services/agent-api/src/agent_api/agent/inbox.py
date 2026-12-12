"""收件、加入对话和模型执行有不同的时序。数据库保存原输入，内存只负责唤醒。"""

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_api.agent.context import serialize_message
from agent_api.models import InputReceipt, Message
from agent_api.tracing.recorder import iso_utc
from agent_api.uploads import public_attachment


def stricter_mode(current: str, requested: str) -> str:
    """插话和恢复待处理消息都不能提高当前权限。"""
    return min(current, requested, key=("ask", "assist", "full").index)


def fingerprint(
    text: str,
    attachments: list[dict[str, str]],
    skills: list[str],
    permission_mode: str | None,
    target_run_id: uuid.UUID | None,
    effort: str | None,
) -> str:
    # 附件按请求里的名称、媒体类型和编码内容判重。避免复制整份大附件到 JSON 或数据库。
    files = [
        (a["name"], a.get("media_type"), hashlib.sha256(a["data_base64"].encode()).hexdigest())
        for a in attachments
    ]
    payload = [text, files, skills, permission_mode, str(target_run_id), effort]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


async def find_input(
    db: AsyncSession, session_id: uuid.UUID, client_id: uuid.UUID
) -> InputReceipt | None:
    return await db.scalar(select(InputReceipt).where(
        InputReceipt.session_id == session_id, InputReceipt.client_message_id == client_id,
    ))


def serialize_receipt(item: InputReceipt, message: Message | None = None) -> dict[str, Any]:
    pending = item.state in InputReceipt.PENDING_STATES
    return {
        "accepted": True,
        "queued": pending,
        "awaiting_response": item.state == "awaiting_reply",
        "client_message_id": str(item.client_message_id),
        "session_id": str(item.session_id),
        "run_id": str(message.run_id if message else item.run_id),
        "original_run_id": str(item.run_id),
        "message_id": str(item.message_id) if item.message_id else None,
        "user_message": serialize_message(message, item.client_message_id) if message else None,
        "state": "pending" if pending else item.state,
        "content": item.content,
        "attachments": [public_attachment(a, str(item.session_id)) for a in item.attachments],
        "skill_names": item.skill_names,
        "created_at": iso_utc(item.created_at),
    }


async def receipt_detail(db: AsyncSession, item: InputReceipt) -> dict[str, Any]:
    message = await db.get(Message, item.message_id) if item.message_id else None
    return serialize_receipt(item, message)


def as_user_message(item: InputReceipt, seq: int) -> Message:
    return Message(
        id=uuid.uuid4(),
        session_id=item.session_id,
        run_id=item.run_id,
        seq=seq,
        role="user",
        content=item.content,
        attachments=item.attachments or None,
        skill_names=item.skill_names or None,
        created_at=item.created_at,
    )


async def submit_inputs(db: AsyncSession, batch: list[tuple[InputReceipt, Message]]) -> None:
    """对话消息和收件状态一起提交，不让未处理的输入进入后续无关对话。"""
    db.add_all([message for _, message in batch])
    await db.flush()
    for item, message in batch:
        item.message_id = message.id
        item.state = "submitted"
    await db.commit()
