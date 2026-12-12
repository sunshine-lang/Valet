import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any, Literal

from sqlalchemy import func, select, update

from agent_api.agent.context import serialize_message
from agent_api.agent.loop import AgentRunner, Confirmation, RunCancellation, SteeringInbox
from agent_api.agent.settings import AgentSettings, default_system_prompt
from agent_api.config import Settings, get_settings
from agent_api.db import Database
from agent_api.llm.providers import require_credentials
from agent_api.models import AgentConfig, ChatSession, Message, Run, Step, utcnow
from agent_api.tracing import serialize_run
from agent_api.uploads import AttachmentError, save_attachment
from agent_api.workspace import Workspace

_END = object()
HEARTBEAT_S = 15.0


class RunConflict(Exception):
    pass


class RunNotFound(Exception):
    pass


class EventStream:
    """单次运行的事件队列。运行在独立任务里执行，客户端断开不会中断运行。"""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[Any] = asyncio.Queue()

    async def emit(self, event: str, data: dict[str, Any]) -> None:
        await self._queue.put((event, data))

    def close(self) -> None:
        self._queue.put_nowait(_END)

    async def sse(self) -> AsyncIterator[str]:
        while True:
            try:
                item = await asyncio.wait_for(self._queue.get(), timeout=HEARTBEAT_S)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if item is _END:
                return
            event, data = item
            yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


async def load_agent_settings(db: Database, environment: Settings | None = None) -> AgentSettings:
    env = environment or get_settings()
    async with db.sessionmaker() as s:
        row = await s.get(AgentConfig, 1)
        return AgentSettings.model_validate(
            {
                "model": env.dashscope_model,
                "system_prompt": default_system_prompt(env.agent_name),
                **(row.data if row else {}),
            }
        )


class _LiveRun:
    def __init__(self, session_id: uuid.UUID, inbox: SteeringInbox) -> None:
        self.session_id = session_id
        self.inbox = inbox
        self.cancellation = RunCancellation()


class RunManager:
    def __init__(
        self, db: Database, runner: AgentRunner, environment: Settings | None = None
    ) -> None:
        self.db = db
        self.runner = runner
        self.environment = environment or get_settings()
        self._tasks: dict[uuid.UUID, asyncio.Task[None]] = {}
        self._live: dict[uuid.UUID, _LiveRun] = {}
        self._lock = asyncio.Lock()

    async def configured_settings(self) -> AgentSettings:
        settings = await load_agent_settings(self.db, self.environment)
        require_credentials(
            provider=settings.provider,
            api_base=settings.api_base,
            api_key=settings.api_key,
            settings=self.environment,
        )
        return settings

    async def start(
        self,
        session_id: uuid.UUID,
        text: str,
        attachments: list[dict[str, str]] | None = None,
        skills: list[str] | None = None,
        effort: str | None = None,
        permission_mode: str | None = None,
    ) -> EventStream | dict[str, Any]:
        async with self._lock:
            return await self._start(
                session_id, text, attachments or [], skills or [], effort, permission_mode
            )

    async def _start(
        self,
        session_id: uuid.UUID,
        text: str,
        attachments: list[dict[str, str]],
        skills: list[str],
        effort: str | None = None,
        permission_mode: str | None = None,
    ) -> EventStream | dict[str, Any]:
        settings = await self.configured_settings()
        if effort in {"off", "low", "medium", "high", "max"}:
            settings = settings.model_copy(update={"thinking_effort": effort})
        async with self.db.sessionmaker() as s:
            session = await s.get(ChatSession, session_id)
            if session is None:
                raise RunNotFound("会话不存在")
            if permission_mode in {"ask", "assist", "full"}:
                session.permission_mode = permission_mode
            stored: list[dict] = []
            if attachments:
                if self.runner.upload_dir is None:
                    raise AttachmentError("服务没有配置文件目录")
                workspace = Workspace.open(self.runner.upload_dir, session_id)
                for item in attachments:
                    stored.append(
                        save_attachment(
                            workspace,
                            name=item["name"],
                            media_type=item.get("media_type") or "application/octet-stream",
                            data_base64=item["data_base64"],
                            allow_images=settings.image_input,
                        )
                    )
            active = await s.scalars(
                select(Run).where(
                    Run.session_id == session_id,
                    Run.status.in_(["running", "awaiting_confirmation"]),
                )
            )
            for prev in active:
                if prev.status == "running" and prev.id in self._tasks:
                    return await self._steer(s, prev, session, text, stored, skills)
                await self._supersede(s, prev)

            seq = (
                await s.scalar(
                    select(func.max(Message.seq)).where(Message.session_id == session_id)
                )
            ) or 0
            visible = text.strip()
            if not visible and not stored and skills:
                visible = "请按指定技能处理。"
            run = Run(
                session_id=session_id,
                input_text=visible or (stored[0]["name"] if stored else ""),
                config_snapshot=settings.snapshot_dict(),
            )
            s.add(run)
            await s.flush()
            user_msg = Message(
                session_id=session_id,
                run_id=run.id,
                seq=seq + 1,
                role="user",
                content=visible,
                attachments=stored or None,
                skill_names=skills or None,
            )
            s.add(user_msg)
            if seq == 0:
                title = visible or (stored[0]["name"] if stored else "")
                session.title = title.replace("\n", " ")[:40] or "新对话"
            session.updated_at = utcnow()
            await s.commit()

        stream = EventStream()
        await stream.emit(
            "run.started",
            {"run": serialize_run(run), "user_message": serialize_message(user_msg)},
        )
        self._spawn(run.id, session_id, stream, None)
        return stream

    async def confirm(
        self, run_id: uuid.UUID, tool_call_id: str, choice: Literal["once", "session", "reject"]
    ) -> EventStream:
        async with self._lock:
            async with self.db.sessionmaker() as s:
                run = await s.get(Run, run_id)
                if run is None:
                    raise RunNotFound("运行不存在")
                if run.status != "awaiting_confirmation":
                    raise RunConflict(f"运行当前状态为 {run.status}，无法确认")
                pending = await s.scalar(
                    select(Step).where(
                        Step.run_id == run_id, Step.name == "confirmation_required",
                        Step.status == "pending",
                    ).order_by(Step.seq.desc()).limit(1)
                )
                if pending is None or pending.input.get("tool_call_id") != tool_call_id:
                    raise RunConflict("确认卡片已经失效，请刷新后查看当前待确认的操作")
                # 上一段运行可能刚发布了卡片、还没关闭事件流。
                previous = self._tasks.get(run_id)
                if previous is not None:
                    await previous
                run.status = "running"
                run.stop_reason = None
                await s.commit()

            stream = EventStream()
            await stream.emit("run.resumed", {"run": serialize_run(run)})
            self._spawn(
                run_id, run.session_id, stream,
                Confirmation(tool_call_id=tool_call_id, choice=choice),
            )
            return stream

    def cancel(self, run_id: uuid.UUID) -> bool:
        live = self._live.get(run_id)
        return live.cancellation.request() if live is not None else False

    async def shutdown(self) -> None:
        for live in self._live.values():
            live.cancellation.request()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def stop_session(self, session_id: uuid.UUID) -> None:
        tasks = []
        for run_id, live in self._live.items():
            if live.session_id == session_id:
                live.cancellation.request()
                tasks.append(self._tasks[run_id])
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.runner.processes.stop_session(session_id)

    def _spawn(
        self,
        run_id: uuid.UUID,
        session_id: uuid.UUID,
        stream: EventStream,
        confirmation: Confirmation | None,
    ) -> None:
        inbox = SteeringInbox()
        live = _LiveRun(session_id, inbox)
        self._live[run_id] = live

        async def _run() -> None:
            try:
                await self.runner.execute(
                    run_id, stream.emit, confirmation, inbox, live.cancellation
                )
            finally:
                self._tasks.pop(run_id, None)
                self._live.pop(run_id, None)
                stream.close()

        self._tasks[run_id] = asyncio.create_task(_run(), name=f"run-{run_id}")

    async def _steer(
        self,
        db_session,
        run: Run,
        session: ChatSession,
        text: str,
        attachments: list[dict],
        skills: list[str],
    ) -> dict[str, Any]:
        """运行还在进行时，把新消息挂到这次运行上，等当前这一轮结束后再插进去。"""
        live = self._live.get(run.id)
        if live is None:
            raise RunConflict("该会话已有运行中的任务")
        visible = text.strip()
        if not visible and not attachments and skills:
            visible = "请按指定技能处理。"
        async with live.inbox.lock:
            live.inbox.push(
                {
                    "content": visible,
                    "attachments": attachments or None,
                    "skill_names": skills or None,
                }
            )
        return {"queued": True}

    async def _supersede(self, s, prev: Run) -> None:
        """用户在等待确认时发了新消息：旧运行作废，待确认的调用视为未执行。"""
        prev.status = "cancelled"
        prev.stop_reason = "superseded"
        prev.ended_at = utcnow()
        await s.execute(
            update(Step)
            .where(Step.run_id == prev.id, Step.status == "pending")
            .values(status="cancelled", ended_at=utcnow())
        )


async def recover_interrupted_runs(db: Database) -> None:
    """进程重启后，内存里的任务已经不在了，把残留的「运行中」标记为失败。"""
    async with db.sessionmaker() as s:
        await s.execute(
            update(Run)
            .where(Run.status == "running")
            .values(status="failed", stop_reason="server_restart", error="服务重启，运行被中断")
        )
        await s.execute(update(Step).where(Step.status == "running").values(status="cancelled"))
        await s.commit()
