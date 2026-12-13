import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from agent_api.agent.context import serialize_message
from agent_api.agent.inbox import (
    as_user_message,
    find_input,
    fingerprint,
    receipt_detail,
    serialize_receipt,
    stricter_mode,
    submit_inputs,
)
from agent_api.agent.loop import AgentRunner, Confirmation, RunCancellation
from agent_api.agent.settings import AgentSettings, default_system_prompt
from agent_api.config import Settings, get_settings
from agent_api.db import Database
from agent_api.llm.providers import require_credentials
from agent_api.models import AgentConfig, ChatSession, InputReceipt, Message, Run, Step, utcnow
from agent_api.skills import find_in_catalog
from agent_api.tracing import serialize_run
from agent_api.uploads import staged_attachments
from agent_api.workspace import Workspace

_END = object()
HEARTBEAT_S = 15.0


class InputError(Exception):
    pass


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
    def __init__(self, session_id: uuid.UUID, inbox: list[int]) -> None:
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
        # 快照固定本轮实际地址，避免恢复时跟随新的环境默认地址。
        _, settings.api_base = require_credentials(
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
        client_message_id: uuid.UUID | None = None,
        target_run_id: uuid.UUID | None = None,
    ) -> EventStream | dict[str, Any]:
        client_id = client_message_id or uuid.uuid4()
        files, names = attachments or [], skills or []
        digest = fingerprint(text, files, names, permission_mode, target_run_id, effort)
        async with self._lock, self.db.sessionmaker() as db:
            session = await db.get(ChatSession, session_id)
            if session is None:
                raise RunNotFound("会话不存在")
            # 重发可能晚于原运行结束，必须先找原回执，再判断是否开始新运行。
            existing = await find_input(db, session_id, client_id)
            if existing:
                return await self._replay(db, existing, digest)

            settings = await self.configured_settings()
            names = self._validate_skills(names, settings)
            if effort in {"off", "low", "medium", "high", "max"}:
                settings = settings.model_copy(update={"thinking_effort": effort})
            if target_run_id is not None:
                target = await db.get(Run, target_run_id)
                if target is None or target.session_id != session_id:
                    raise RunNotFound("插话对应的运行不存在")
            else:
                target = await self._active(db, session_id)
                # 只有新要求能替换待审批操作。指定了运行的插话可能在编码附件时
                # 错过执行窗口，此时仍归原运行收件，等待用户选择继续或放弃。
                if target is not None and target.status == "awaiting_confirmation":
                    await self._supersede(db, target)
                    target = None

            workspace = None
            if files and self.runner.upload_dir is not None:
                workspace = Workspace.open(self.runner.upload_dir, session_id)
            # 运行中的模型与可用技能取自启动快照，不能把新设置才支持的输入标成已处理。
            if target is not None and target.status == "running":
                settings = AgentSettings.model_validate(target.config_snapshot)
                self._validate_skills(names, settings)
            allow_images = settings.image_input
            try:
                with staged_attachments(workspace, files, allow_images=allow_images) as stored:
                    item = InputReceipt(
                        client_message_id=client_id,
                        session_id=session_id,
                        request_hash=digest,
                        content=text if text.strip() else (
                            "请按指定技能处理。" if names and not stored else ""
                        ),
                        attachments=stored,
                        skill_names=names,
                        permission_mode=permission_mode or session.permission_mode,
                        created_at=utcnow(),
                    )
                    session.updated_at = item.created_at
                    if target is not None:
                        # 即使运行已在收尾，仍然保存输入。用户明确继续前，不移交给别的运行。
                        item.run_id = target.id
                        if target.status == "running":
                            self._set_permission(session, item.permission_mode, restrict=True)
                        db.add(item)
                        await db.commit()
                    else:
                        run, message = await self._begin(db, session, item, settings)
            except IntegrityError:
                await db.rollback()
                existing = await find_input(db, session_id, client_id)
                if existing is None:
                    raise
                return await self._replay(db, existing, digest)

            if target is not None:
                live = self._live.get(target.id)
                if target.status == "running" and live is not None and not live.cancellation.closed:
                    live.inbox.append(item.id)
                return serialize_receipt(item)
            return await self._start_stream(run, message, client_id)

    @staticmethod
    async def _active(db: AsyncSession, sid: uuid.UUID) -> Run | None:
        return await db.scalar(select(Run).where(
            Run.session_id == sid, Run.status.in_(["running", "awaiting_confirmation"])
        ))

    @staticmethod
    async def _replay(db: AsyncSession, item: InputReceipt, digest: str) -> dict[str, Any]:
        if item.request_hash != digest:
            raise RunConflict("同一消息编号不能用于不同的内容、附件、技能或权限")
        return await receipt_detail(db, item)

    def _validate_skills(self, names: list[str], settings: AgentSettings) -> list[str]:
        chosen = list(dict.fromkeys(names))
        for name in chosen:
            skill = find_in_catalog(self.runner.skills_dir, self.runner.user_skills_dir, name)
            if skill is None:
                raise InputError(f"没有名为 {name} 的技能")
            if not skill.is_available(settings.installed_skills):
                raise InputError(f"技能 {name} 还没有安装")
        return chosen

    @staticmethod
    def _set_permission(session: ChatSession, requested: str, *, restrict: bool) -> None:
        mode = stricter_mode(session.permission_mode, requested)
        if mode != session.permission_mode:
            session.permission_grants = []
        session.permission_mode = mode if restrict else requested

    async def _begin(
        self, db: AsyncSession, session: ChatSession, item: InputReceipt, settings: AgentSettings
    ) -> tuple[Run, Message]:
        # 恢复旧输入时保留当前更严格的权限。新发起的任务使用用户本次选择。
        self._set_permission(session, item.permission_mode, restrict=item.id is not None)
        run = Run(
            session_id=session.id,
            input_text=item.content or (item.attachments[0]["name"] if item.attachments else ""),
            config_snapshot=settings.snapshot_dict(),
        )
        db.add(run)
        await db.flush()
        if item.id is None:
            item.run_id = run.id
        db.add(item)
        last = await db.scalar(
            select(func.max(Message.seq)).where(Message.session_id == session.id)
        )
        message = as_user_message(item, (last or 0) + 1)
        message.run_id = run.id
        if message.seq == 1:
            session.title = run.input_text.replace("\n", " ")[:40] or "新对话"
        session.updated_at = utcnow()
        await submit_inputs(db, [(item, message)])
        return run, message

    async def _start_stream(
        self, run: Run, message: Message, client_id: uuid.UUID
    ) -> EventStream:
        stream = EventStream()
        await stream.emit("run.started", {
            "run": serialize_run(run), "user_message": serialize_message(message, client_id),
        })
        self._spawn(run.id, run.session_id, stream, None)
        return stream

    async def resolve_input(
        self, session_id: uuid.UUID, client_id: uuid.UUID, *, discard: bool
    ) -> EventStream | dict[str, Any]:
        async with self._lock, self.db.sessionmaker() as db:
            session = await db.get(ChatSession, session_id)
            item = await find_input(db, session_id, client_id)
            if session is None or item is None:
                raise RunNotFound("未找到这条输入")
            if item.state not in InputReceipt.PENDING_STATES:
                if (item.state == "discarded") == discard:
                    return await receipt_detail(db, item)
                raise RunConflict("这条输入已处理，不能重复操作")
            if await self._active(db, session_id):
                raise RunConflict("请等当前任务结束后再处理这条输入")
            if discard:
                item.state = "discarded"
                await db.commit()
                return serialize_receipt(item)
            settings = await self.configured_settings()
            self._validate_skills(item.skill_names, settings)
            if not settings.image_input and any(a["kind"] == "image" for a in item.attachments):
                raise InputError("这条消息有图片，请先选择支持图片的模型")
            run, message = await self._begin(db, session, item, settings)
            return await self._start_stream(run, message, client_id)

    async def answer_only(self, run_id: uuid.UUID) -> EventStream:
        """只给最近一次未形成答复的任务补答一次，不创建用户消息或重放操作。"""
        async with self._lock, self.db.sessionmaker() as db:
            run = await db.get(Run, run_id)
            if run is None:
                raise RunNotFound("运行不存在")
            if run.status != "failed" or run.stop_reason not in {
                "empty_response", "incomplete_response", "stream_idle", "run_timeout",
            }:
                raise RunConflict("这次运行不需要补答，或已尝试过补答")
            latest = await db.scalar(
                select(Run.id).where(Run.session_id == run.session_id)
                .order_by(Run.started_at.desc()).limit(1)
            )
            if latest != run_id or await self._active(db, run.session_id):
                raise RunConflict("对话已有新任务，请先核对当前会话")
            previous = self._tasks.get(run_id)
            if previous is not None:
                await previous
            reason = run.stop_reason
            run.status = "running"
            run.stop_reason = run.error = run.ended_at = run.duration_ms = None
            await db.commit()
            stream = EventStream()
            await stream.emit("run.resumed", {"run": serialize_run(run)})
            self._spawn(run.id, run.session_id, stream, None, reason)
            return stream

    async def confirm(
        self,
        run_id: uuid.UUID,
        tool_call_id: str,
        choice: Literal["once", "session", "reject"],
        step_id: uuid.UUID | None = None,
    ) -> EventStream:
        async with self._lock:
            async with self.db.sessionmaker() as s:
                run = await s.get(Run, run_id)
                if run is None:
                    raise RunNotFound("运行不存在")
                if run.status != "awaiting_confirmation":
                    raise RunConflict(f"运行当前状态为 {run.status}，无法确认")
                cards = list(
                    await s.scalars(
                        select(Step).where(
                            Step.run_id == run_id, Step.type == "guardrail",
                            Step.name == "confirmation_required",
                        )
                    )
                )
                pending = [card for card in cards if card.status == "pending"]
                if (
                    len(pending) != 1
                    or (pending[0].input or {}).get("tool_call_id") != tool_call_id
                    or (step_id is not None and pending[0].id != step_id)
                ):
                    raise RunConflict("确认卡片已经失效，请刷新后查看当前待确认的操作")
                # 模型可能在下一批复用调用号。旧客户端只有在该编号从未重用时才可确认。
                if step_id is None and any(
                    c.id != pending[0].id and (c.input or {}).get("tool_call_id") == tool_call_id
                    for c in cards
                ):
                    raise RunConflict("这个调用编号对应多张确认卡，请刷新后使用当前卡片")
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
                Confirmation(tool_call_id=tool_call_id, choice=choice, step_id=pending[0].id),
            )
            return stream

    def cancel(self, run_id: uuid.UUID) -> bool:
        live = self._live.get(run_id)
        return live.cancellation.request() if live is not None else False

    async def shutdown(self) -> None:
        for live in self._live.values():
            live.cancellation.request()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    @asynccontextmanager
    async def deleting_session(self, session_id: uuid.UUID) -> AsyncIterator[None]:
        # 终止任务与删除会话之间不能再启动一次发送或继续操作。
        async with self._lock:
            tasks = []
            for run_id, live in self._live.items():
                if live.session_id == session_id:
                    live.cancellation.request()
                    tasks.append(self._tasks[run_id])
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.runner.processes.stop_session(session_id)
            yield

    def _spawn(
        self,
        run_id: uuid.UUID,
        session_id: uuid.UUID,
        stream: EventStream,
        confirmation: Confirmation | None,
        supplement: str | None = None,
    ) -> None:
        # 这里只保存当前执行期间新收到的记录编号，审批恢复或重启不自动重放旧输入。
        inbox: list[int] = []
        live = _LiveRun(session_id, inbox)
        self._live[run_id] = live

        async def _run() -> None:
            try:
                await self.runner.execute(
                    run_id, stream.emit, confirmation, inbox, live.cancellation, supplement
                )
            finally:
                self._tasks.pop(run_id, None)
                self._live.pop(run_id, None)
                stream.close()

        self._tasks[run_id] = asyncio.create_task(_run(), name=f"run-{run_id}")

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
