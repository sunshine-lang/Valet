"""6 个接口：会话增删改查 + 发消息。"""

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from agent_api.config import Settings
from agent_api.db import Database
from agent_api.models import ChatSession, Message

router = APIRouter(prefix="/api")


def _db(request: Request) -> Database:
    return request.app.state.db


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _dump(m: Message) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "role": m.role,
        "content": m.content,
        "tool_calls": m.tool_calls,
        "tool_call_id": m.tool_call_id,
        "created_at": m.created_at.isoformat(),
    }


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/sessions")
async def list_sessions(request: Request) -> list[dict[str, Any]]:
    async with _db(request).sessionmaker() as session:
        query = select(ChatSession).order_by(ChatSession.created_at.desc())
        rows = (await session.scalars(query)).all()
        return [
            {"id": str(s.id), "title": s.title, "created_at": s.created_at.isoformat()}
            for s in rows
        ]


@router.post("/sessions", status_code=201)
async def create_session(request: Request) -> dict[str, Any]:
    item = ChatSession()
    async with _db(request).sessionmaker() as session:
        session.add(item)
        await session.commit()
    return {"id": str(item.id), "title": item.title, "created_at": item.created_at.isoformat()}


@router.get("/sessions/{session_id}")
async def get_session(session_id: uuid.UUID, request: Request) -> dict[str, Any]:
    async with _db(request).sessionmaker() as session:
        obj = await session.get(ChatSession, session_id)
        if obj is None:
            raise HTTPException(404, "会话不存在")
        rows = (
            await session.scalars(
                select(Message).where(Message.session_id == session_id).order_by(Message.created_at)
            )
        ).all()
        return {"id": str(obj.id), "title": obj.title, "messages": [_dump(m) for m in rows]}


@router.delete("/sessions/{session_id}", status_code=204)
async def remove_session(session_id: uuid.UUID, request: Request) -> None:
    async with _db(request).sessionmaker() as session:
        await session.execute(delete(Message).where(Message.session_id == session_id))
        await session.execute(delete(ChatSession).where(ChatSession.id == session_id))
        await session.commit()


class SendBody(BaseModel):
    content: str = Field(..., min_length=1)


@router.post("/sessions/{session_id}/messages")
async def send_message(session_id: uuid.UUID, body: SendBody, request: Request) -> dict[str, Any]:
    db = _db(request)
    async with db.sessionmaker() as session:
        if await session.get(ChatSession, session_id) is None:
            raise HTTPException(404, "会话不存在")
        rows = (
            await session.scalars(
                select(Message).where(Message.session_id == session_id).order_by(Message.created_at)
            )
        ).all()
        history = [_dump(m) for m in rows]
        session.add(Message(session_id=session_id, role="user", content=body.content))
        if not rows:
            obj = await session.get(ChatSession, session_id)
            obj.title = body.content[:40]
        await session.commit()

    added = await request.app.state.agent.run([*history, {"role": "user", "content": body.content}])

    async with db.sessionmaker() as session:
        for item in added:
            session.add(
                Message(
                    session_id=session_id,
                    role=item["role"],
                    content=item["content"],
                    tool_calls=item.get("tool_calls"),
                    tool_call_id=item.get("tool_call_id"),
                )
            )
        await session.commit()
    return {"messages": added}
