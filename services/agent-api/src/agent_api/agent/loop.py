"""智能体主循环：模型决定 → 护栏判定 → 工具执行 → 结果回填，直到给出最终回复或暂停。"""

import asyncio
import contextlib
import json
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, NamedTuple, NoReturn

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_api.agent.batches import ToolCallConflict, normalize_calls
from agent_api.agent.context import (
    CONTEXT_CHAR_BUDGET,
    PRUNE_NOTE,
    select_history,
    serialize_message,
    to_llm_messages,
)
from agent_api.agent.guardrails import Guardrails
from agent_api.agent.inbox import as_user_message, stricter_mode, submit_inputs
from agent_api.agent.settings import AgentSettings
from agent_api.agent.writes import (
    file_version,
    finish_write,
    list_write_receipts,
    outside_version,
    plan_write,
    verify_before_write,
)
from agent_api.config import Settings, get_settings
from agent_api.db import Database
from agent_api.llm import (
    LLMClient,
    LLMRequest,
    LLMResult,
    TextDelta,
    ThinkingDelta,
    ToolCall,
    estimate_cost,
)
from agent_api.llm.providers import effective_api_base, require_credentials
from agent_api.models import AgentConfig, ChatSession, InputReceipt, Message, Run, Step
from agent_api.permissions import FILE_WRITE
from agent_api.skills import Skill, load_catalog, resolve_catalog
from agent_api.tools import ToolContext, ToolError, ToolRegistry
from agent_api.tools.files import FILE_GUIDE, FILE_TOOL_NAMES
from agent_api.tools.processes import ProcessManager
from agent_api.tracing import TraceExporter, TraceRecorder
from agent_api.tracing.recorder import Emit
from agent_api.uploads import redact_llm_messages
from agent_api.workspace import Workspace, WorkspaceError, allow_outside

ANSWER_ONLY_NOTE = (
    "仅补答。请直接根据用户的原要求和已有工具回执给出答复。禁止调用工具或重复执行。"
    "对没有回执的操作明确说明结果待核对，不要声称已完成。"
)
MAX_STEPS_NOTE = (
    "【系统提示】本次运行已达到最大步数，不能再调用工具。"
    "请根据已有信息直接回复用户，并说明还没完成的部分。"
)
FAILURES_NOTE = (
    "【系统提示】工具已连续多次失败，不能再调用工具。请向用户如实说明失败情况和可能的原因。"
)
TIME_BUDGET_NOTE = (
    "【系统提示】本次运行时间已经比较长，不能再调用工具。"
    "请根据已有信息直接回复用户，并说明还没完成的部分。"
)
THINKING_NOTE = "思考过程必须使用简体中文，不要用英文展开推理。"


def _skill_note(installed: list[Skill], history: list[Message]) -> str:
    if not installed:
        return ""
    lines = ["可用技能：需要时调用 read_skill 读取全文，再按其中的步骤做。"]
    for skill in installed:
        lines.append(f"- {skill.name}：{skill.description}")
    chosen = _selected_skills(installed, history)
    if not chosen:
        return "\n".join(lines)
    blocks = ["【本轮指定技能】用户指定使用下面的技能，优先按这些说明做。"]
    for skill in chosen:
        blocks.append(f"## {skill.title}\n\n{skill.body}")
    return "\n".join(lines) + "\n\n" + "\n\n".join(blocks)


def _selected_skills(installed: list[Skill], history: list[Message]) -> list[Skill]:
    # 同一批插话可能分别携带技能，只合并这批连续输入，不把技能带到下一轮。
    users = []
    for message in reversed(history):
        if message.role != "user":
            if users:
                break
            continue
        if users and users[0].run_id != message.run_id:
            break
        users.append(message)
    names = dict.fromkeys(name for m in reversed(users) for name in (m.skill_names or []))
    by_name = {skill.name: skill for skill in installed}
    return [by_name[name] for name in names if name in by_name]


@dataclass(frozen=True)
class Confirmation:
    step_id: uuid.UUID
    tool_call_id: str
    choice: Literal["once", "session", "reject"]

    @property
    def approved(self) -> bool:
        return self.choice != "reject"


class RunCancellation:
    """取消可以随时登记，只在等待模型或工具时打断协程，保留数据库写入的完整性。"""

    def __init__(self) -> None:
        self.requested = False
        self.closed = False
        self._waiting: asyncio.Task | None = None

    def request(self) -> bool:
        if self.closed:
            return False
        if not self.requested:
            self.requested = True
            if self._waiting is not None:
                self._waiting.cancel()
        return True

    def check(self) -> None:
        if self.requested:
            raise asyncio.CancelledError

    @contextlib.contextmanager
    def interruptible(self) -> Iterator[None]:
        self.check()
        self._waiting = asyncio.current_task()
        try:
            yield
        finally:
            self._waiting = None


class _Outcome(NamedTuple):
    status: str
    reason: str
    error: str | None = None


@dataclass
class _RunState:
    db: AsyncSession
    run: Run
    settings: AgentSettings
    recorder: TraceRecorder
    guard: Guardrails
    ctx: ToolContext
    history: list[Message]
    cancellation: RunCancellation
    emit: Emit
    inbox: list[int] | None = None
    started: float = field(default_factory=time.monotonic)
    consecutive_failures: int = 0
    partial_text: list[str] = field(default_factory=list)
    partial_reasoning: list[str] = field(default_factory=list)


@dataclass
class _ReadyTool:
    tc: dict[str, str]
    tool: Any
    args: Any
    attrs: dict[str, Any]
    permit_outside: bool = False


class _Paused(Exception):
    def __init__(self, payload: dict[str, Any], attributes: dict[str, Any]) -> None:
        self.payload = payload
        self.attributes = attributes


class _ReplyError(Exception):
    """模型返回了空白或不完整的最终答复，不能视为完成。"""

    def __init__(self, message: str, reason: str = "incomplete_response") -> None:
        super().__init__(message)
        self.reason = reason


class _StreamIdle(Exception):
    """模型流在空闲时限内没有任何新输出。"""

    def __init__(self, had_text: bool) -> None:
        self.had_text = had_text


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


class AgentRunner:
    def __init__(
        self,
        db: Database,
        llm: LLMClient,
        registry: ToolRegistry,
        exporter: TraceExporter,
        upload_dir: Path | None = None,
        skills_dir: Path | None = None,
        user_skills_dir: Path | None = None,
        environment: Settings | None = None,
        processes: ProcessManager | None = None,
    ) -> None:
        self.db = db
        self.llm = llm
        self.registry = registry
        self.exporter = exporter
        self.upload_dir = upload_dir
        self.skills_dir = skills_dir
        self.user_skills_dir = user_skills_dir
        self.environment = environment or get_settings()
        self.processes = processes or ProcessManager()
        # 文件工具共享工作区。把版本核对、写入、记录结果放在同一个写入区间。
        self._write_lock = asyncio.Lock()

    async def execute(
        self,
        run_id: uuid.UUID,
        emit: Emit,
        confirmation: Confirmation | None = None,
        inbox: list[int] | None = None,
        cancellation: RunCancellation | None = None,
        supplement: str | None = None,
    ) -> None:
        async with self.db.sessionmaker() as db:
            run = await db.get(Run, run_id)
            if run is None:
                return
            settings = AgentSettings.model_validate(run.config_snapshot)
            stored = await db.get(AgentConfig, 1)
            if stored is not None:
                current = AgentSettings.model_validate(stored.data)
                base = effective_api_base(settings.provider, settings.api_base, self.environment)
                settings.api_key = current.key_for(settings.provider, base, self.environment)
            recorder = TraceRecorder(db, run, emit, self.exporter)
            last_seq = await db.scalar(select(func.max(Step.seq)).where(Step.run_id == run_id))
            recorder.init_seq(last_seq or 0)
            history = list(
                await db.scalars(
                    select(Message)
                    .where(Message.session_id == run.session_id)
                    .order_by(Message.seq)
                )
            )
            workspace = None
            if self.upload_dir is not None:
                workspace = Workspace.open(self.upload_dir, run.session_id)
            chat = await db.get(ChatSession, run.session_id)
            grants = set((chat.permission_grants or []) if chat is not None else [])
            mode = chat.permission_mode if chat is not None else "assist"
            state = _RunState(
                db=db,
                run=run,
                settings=settings,
                recorder=recorder,
                guard=Guardrails(settings.enabled_tools, grants, mode),
                ctx=ToolContext(
                    session_id=run.session_id,
                    run_id=run.id,
                    workspace=workspace,
                    skills_dir=self.skills_dir,
                    user_skills_dir=self.user_skills_dir,
                    installed_skills=settings.installed_skills,
                    processes=self.processes,
                ),
                history=history,
                cancellation=cancellation or RunCancellation(),
                emit=emit,
                inbox=None if supplement else inbox,
            )
            pending = None
            try:
                state.cancellation.check()
                require_credentials(
                    provider=settings.provider, api_base=settings.api_base,
                    api_key=settings.api_key, settings=self.environment,
                )
                if supplement:
                    # 只有一次无工具请求。不要进入会消费插话、调度工具的普通主循环。
                    step = await recorder.start(
                        "guardrail", "answer_only", input={"previous_reason": supplement}
                    )
                    await recorder.end(step, "ok")
                    await self._call_llm(state, with_tools=False, answer_only=True)
                    outcome = _Outcome("completed", "answer_only")
                else:
                    if confirmation is not None:
                        await self._process_pending_tool_calls(state, confirmation)
                    outcome = await self._loop(state)
            except ToolCallConflict as exc:
                outcome = _Outcome("failed", "tool_call_conflict", str(exc))
            except _ReplyError as exc:
                outcome = _Outcome("failed", exc.reason, str(exc))
            except _Paused as pause:
                pending = pause
                outcome = _Outcome("awaiting_confirmation", "confirmation_required")
            except _StreamIdle as stalled:
                error = f"模型超过 {settings.stream_idle_s} 秒没有新输出"
                if stalled.had_text:
                    error += "，已保留部分答复"
                outcome = _Outcome("failed", "stream_idle", error)
            except asyncio.CancelledError:
                outcome = _Outcome("cancelled", "user_cancelled")
            except Exception as exc:  # noqa: BLE001
                if not db.is_active:
                    await db.rollback()
                    await db.refresh(run)
                    for step in recorder.open_steps.values():
                        await db.refresh(step)
                # 工具已经执行过，模型续答断线时只允许补答，不提示用户重跑整个任务。
                if run.tool_calls and any(
                    x.type == "llm_call" for x in recorder.open_steps.values()
                ):
                    outcome = _Outcome("failed", "incomplete_response", "模型续答中断，请核对记录")
                else:
                    outcome = _Outcome("failed", "error", str(exc))

            if supplement and outcome.status == "failed":
                outcome = _Outcome(
                    "failed", "answer_only_failed", "未取得有效补答，未重新执行任何工具。"
                )
            # 从这里开始写入最终状态，之后到达的取消不会覆盖已经决定的结果。
            state.cancellation.closed = True
            if state.cancellation.requested:
                outcome = _Outcome("cancelled", "user_cancelled")
            if outcome.status in {"failed", "cancelled"}:
                await self.processes.stop_run(run_id)
                if outcome.status == "cancelled":
                    await self._close_open_step(state, "cancelled", "用户取消")
                elif outcome.error:
                    await self._close_open_step(state, "error", outcome.error)
            if outcome.status == "awaiting_confirmation" and pending is not None:
                # 卡片可见时，运行和这次待确认调用已经一起落库。
                run.status, run.stop_reason = outcome.status, outcome.reason
                step = await recorder.start(
                    "guardrail", "confirmation_required", input=pending.payload,
                    attributes=pending.attributes, status="pending",
                )
                await emit("confirmation.required", {**pending.payload, "step_id": str(step.id)})
            await recorder.finish_run(
                outcome.status, stop_reason=outcome.reason, error=outcome.error
            )

    def _available_skills(self, s: _RunState) -> list[Skill]:
        """内置技能人人都有。市场上的技能要单独安装后才交给模型。外部安装的技能直接可用。"""
        catalog = resolve_catalog(load_catalog(self.skills_dir, self.user_skills_dir))
        return [
            skill for skill in catalog.values()
            if skill.is_available(s.settings.installed_skills)
        ]

    def _over_budget(self, s: _RunState) -> bool:
        return time.monotonic() - s.started >= s.settings.run_timeout_s

    async def _finish_on_budget(self, s: _RunState) -> _Outcome:
        await self.processes.stop_run(s.run.id)
        limit = s.settings.run_timeout_s
        await self._guardrail_stop(s, "run_timeout", f"运行已超过 {limit} 秒，停止继续调用工具")
        try:
            await self._call_llm(s, with_tools=False, note=TIME_BUDGET_NOTE)
        except _ReplyError as exc:
            return _Outcome("failed", "run_timeout", f"运行超过 {limit} 秒，{exc}")
        return _Outcome("completed", "run_timeout")

    async def _loop(self, s: _RunState) -> _Outcome:
        while True:
            s.cancellation.check()
            if s.run.llm_calls >= s.settings.max_steps:
                await self._guardrail_stop(s, "max_steps", f"已达到最大步数 {s.settings.max_steps}")
                await self._call_llm(s, with_tools=False, note=MAX_STEPS_NOTE)
                return _Outcome("completed", "max_steps")
            if self._over_budget(s):
                return await self._finish_on_budget(s)

            result = await self._call_llm(s, with_tools=True)
            if not result.tool_calls:
                if s.inbox:
                    continue
                return _Outcome("completed", "final_answer")

            await self._process_pending_tool_calls(s, None)
            if s.inbox:
                continue

            if s.consecutive_failures >= s.settings.max_consecutive_failures:
                await self._guardrail_stop(
                    s, "consecutive_failures", f"工具已连续失败 {s.consecutive_failures} 次"
                )
                await self._call_llm(s, with_tools=False, note=FAILURES_NOTE)
                return _Outcome("failed", "consecutive_tool_failures")

    async def _call_llm(
        self, s: _RunState, *, with_tools: bool, note: str = "", answer_only: bool = False,
    ) -> LLMResult:
        # 普通请求和到达上限后的收尾请求都走同一个入口。此时工具组已完整回填。
        s.cancellation.check()
        incoming = await self._collect_inputs(s)
        system_prompt = (
            f"{s.settings.system_prompt}\n\n{note}" if note else s.settings.system_prompt
        )
        if not answer_only and any(
            name in s.settings.enabled_tools for name in FILE_TOOL_NAMES
        ):
            system_prompt = f"{system_prompt}\n{FILE_GUIDE}"
        if s.settings.thinking_effort != "off":
            system_prompt = f"{system_prompt}\n\n{THINKING_NOTE}"
        selection = select_history(s.history, budget_chars=CONTEXT_CHAR_BUDGET)
        history = selection.messages
        skill_note = (
            "" if answer_only else _skill_note(self._available_skills(s), s.history)
        )
        if skill_note:
            system_prompt = f"{system_prompt}\n\n{skill_note}"
        if selection.omitted_seq_ranges:
            system_prompt = f"{system_prompt}\n\n{PRUNE_NOTE}"
        messages = to_llm_messages(
            system_prompt,
            history,
            include_images=s.settings.image_input,
            workspace_root=self.upload_dir,
        )
        if answer_only:
            # 部分模型要求最后一条是用户消息。这里只补充请求指令，不写入会话历史。
            receipts = await list_write_receipts(s.db, s.run.session_id, self.upload_dir)
            warnings = [
                {"path": r["path"], "state": r["state"]} for r in receipts
                if r["run_id"] == str(s.run.id) and r["state"] in {"changed", "uncertain"}
            ]
            extra = f"以下文件已变化或结果未确认：{_json(warnings)}。" if warnings else ""
            messages.append({"role": "user", "content": ANSWER_ONLY_NOTE + extra})
        traced = redact_llm_messages(messages)
        use_tools = with_tools and s.settings.tool_calling
        tools = self.registry.schemas(s.settings.enabled_tools) if use_tools else []
        # 随步骤记录一起提交。模型返回前若中断，客户端应提示结果尚未确认。
        for item, _ in incoming:
            item.state = "awaiting_reply"
        step = await s.recorder.start(
            "llm_call",
            s.settings.model,
            input={"messages": traced, "tools": [t["function"]["name"] for t in tools]},
            attributes={
                "valet.input_message_ids": [str(m.id) for m in history if m.role == "user"],
                "valet.incoming_client_ids": [str(i.client_message_id) for i, _ in incoming],
                "valet.history.budget_chars": CONTEXT_CHAR_BUDGET,
                "valet.history.omitted_messages": len(s.history) - len(history),
                "valet.history.omitted_seq_ranges": selection.omitted_seq_ranges,
                "valet.history.over_budget_chars": selection.over_budget_chars,
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": s.settings.provider,
                "gen_ai.request.model": s.settings.model,
                "gen_ai.request.temperature": s.settings.temperature,
            },
        )
        key, base = require_credentials(
            provider=s.settings.provider,
            api_base=s.settings.api_base,
            api_key=s.settings.api_key,
            settings=self.environment,
        )
        request = LLMRequest(
            model=s.settings.model,
            messages=messages,
            tools=tools,
            temperature=s.settings.temperature,
            api_key=key,
            base_url=base,
            provider=s.settings.provider,
            max_tokens=s.settings.max_output_tokens,
            thinking_effort=s.settings.thinking_effort,
            custom_protocol=s.settings.custom_protocol,
        )
        s.partial_text = []
        s.partial_reasoning = []
        result = await self._read_llm_stream(s, step, request, incoming)
        s.partial_text = []
        s.partial_reasoning = []

        await s.recorder.end(
            step,
            "ok",
            output={
                "content": result.content,
                "reasoning": result.reasoning,
                "tool_calls": [tc.to_dict() for tc in result.tool_calls],
                "finish_reason": result.finish_reason,
            },
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_cny=(
                estimate_cost(s.settings.model, result.input_tokens, result.output_tokens)
                if getattr(self.llm, "priced", True)
                else 0.0
            ),
            attributes={
                "gen_ai.response.model": result.response_model,
                "gen_ai.response.finish_reasons": [result.finish_reason],
                "gen_ai.usage.input_tokens": result.input_tokens,
                "gen_ai.usage.output_tokens": result.output_tokens,
            },
        )
        # 追踪保留供应商的原始调用。只让经过整批检查的指令进入正式对话。
        if result.tool_calls:
            if not with_tools or not s.settings.tool_calling:
                raise _ReplyError("本次仅允许回答，模型请求的工具未执行")
            if result.finish_reason not in {"tool_calls", "stop"}:
                raise _ReplyError("工具请求不完整，本批操作未执行")
            calls = normalize_calls(result.tool_calls, self.registry)
        else:
            calls = []
            if not result.content.strip():
                if with_tools and s.inbox and not incoming:
                    return result
                raise _ReplyError("未收到有效答复，请先核对已有操作", "empty_response")
        await self._append_message(
            s,
            role="assistant",
            content=result.content,
            reasoning=result.reasoning or None,
            tool_calls=[tc.to_dict() for tc in calls] or None,
        )
        if not calls and result.finish_reason != "stop":
            raise _ReplyError("答复可能不完整，已保留收到的内容")
        return result

    async def _read_llm_stream(
        self, s: _RunState, step: Step, request: LLMRequest,
        incoming: list[tuple[InputReceipt, Message]],
    ) -> LLMResult:
        result: LLMResult | None = None
        agen = self.llm.stream(request).__aiter__()
        try:
            while True:
                try:
                    with s.cancellation.interruptible():
                        async with asyncio.timeout(s.settings.stream_idle_s):
                            event = await anext(agen, None)
                except TimeoutError:
                    await self._stall_llm_stream(s, step)
                if event is None:
                    break
                if incoming and (
                    not isinstance(event, LLMResult) or event.content or event.tool_calls
                    or event.reasoning or event.finish_reason
                ):
                    # 零个上游分块时适配器也会合成一个空结果，不能视为真实的响应。
                    await submit_inputs(s.db, incoming)
                    for item, message in incoming:
                        await s.emit(
                            "message.completed", serialize_message(message, item.client_message_id)
                        )
                    incoming = []
                if isinstance(event, ThinkingDelta):
                    s.partial_reasoning.append(event.text)
                    await s.emit(
                        "message.thinking", {"run_id": str(s.run.id), "text": event.text}
                    )
                elif isinstance(event, TextDelta):
                    s.partial_text.append(event.text)
                    await s.emit("message.delta", {"run_id": str(s.run.id), "text": event.text})
                else:
                    result = event
        finally:
            with contextlib.suppress(RuntimeError):
                await agen.aclose()
        if result is None:
            raise _ReplyError("模型流结束但没有返回结果")
        return result

    async def _stall_llm_stream(self, s: _RunState, step: Step) -> NoReturn:
        await s.recorder.end(step, "timeout", error="模型流空闲超时")
        had_text = bool("".join(s.partial_text).strip())
        if s.partial_text or s.partial_reasoning:
            await self._append_message(
                s,
                role="assistant",
                content="".join(s.partial_text),
                reasoning="".join(s.partial_reasoning) or None,
            )
        s.partial_text = []
        s.partial_reasoning = []
        raise _StreamIdle(had_text)

    async def _collect_inputs(self, s: _RunState) -> list[tuple[InputReceipt, Message]]:
        """只消费当前运行的收件记录。停止后留下的输入必须由用户明确继续。"""
        if not s.inbox:
            return []
        # 先截取编号再查询，等待数据库期间的新消息留给下一轮。
        ids = s.inbox[:]
        s.inbox.clear()
        items = await s.db.scalars(
            select(InputReceipt).where(
                InputReceipt.run_id == s.run.id,
                InputReceipt.id.in_(ids),
                InputReceipt.state == "pending",
            ).order_by(InputReceipt.id)
        )
        s.cancellation.check()
        incoming = []
        for item in items:
            # 插话可收紧权限，不能通过插话提升正在执行的任务的权限。
            if stricter_mode(s.guard.mode, item.permission_mode) != s.guard.mode:
                s.guard.mode = item.permission_mode
                s.guard.grants.clear()
            message = as_user_message(item, s.history[-1].seq + 1)
            s.history.append(message)
            incoming.append((item, message))
        return incoming

    async def _process_pending_tool_calls(
        self, s: _RunState, confirmation: Confirmation | None
    ) -> None:
        assistant_index = next(
            (index for index in reversed(range(len(s.history)))
             if s.history[index].role == "assistant"), None
        )
        if assistant_index is None:
            return
        last_assistant = s.history[assistant_index]
        if not last_assistant.tool_calls:
            return
        resolved = {
            m.tool_call_id: m for m in s.history[assistant_index + 1:] if m.role == "tool"
        }
        calls = last_assistant.tool_calls
        if confirmation is not None:
            # 升级前暂停的旧批次可能含有重号，继续前再完整检查一次。
            checked = normalize_calls([ToolCall(**tc) for tc in calls], self.registry)
            if len(checked) != len(calls):
                raise ToolCallConflict("旧审批中存在重复编号，已停止本批操作")
            if confirmation.tool_call_id in resolved or not any(
                call.id == confirmation.tool_call_id for call in checked
            ):
                raise ToolCallConflict("此操作已结束或与当前确认卡不符")
        ready: list[_ReadyTool] = []
        failed_paths: set[Path] = set()
        for tc in calls:
            target = self._file_target(s.ctx, tc)
            is_write = tc["name"] in FILE_WRITE
            if tc["id"] in resolved:
                # 恢复审批时重建本批写入状态，避免把旧文件当作刚写好的结果。
                if is_write and target is not None:
                    data = json.loads(resolved[tc["id"]].content)
                    if data.get("error"):
                        failed_paths.add(target)
                    else:
                        failed_paths.discard(target)
                continue
            if confirmation is None and s.inbox:
                await self._skip_tool(s, tc)
                continue
            if tc["name"] == "read_file" and target in failed_paths:
                await self._append_tool_result(s, tc, {
                    "error": "dependency_failed",
                    "message": "本批写入未确认，已跳过读回，旧文件不能证明本次写入。",
                })
                continue
            if is_write:
                # 前面的读取也可能是本次写入的前提。只让非写入动作成组并发。
                await self._run_ready_tools(s, ready)
                ready = []
                if confirmation is None and s.inbox:
                    await self._skip_tool(s, tc)
                    continue
            try:
                prepared = await self._prepare_tool_call(s, tc, confirmation)
            except _Paused:
                await self._run_ready_tools(s, ready)
                raise
            if prepared is None:
                if is_write and target is not None:
                    failed_paths.add(target)
                continue
            prepared.attrs["valet.batch_id"] = str(last_assistant.id)
            if is_write:
                written = await self._run_write(s, prepared)
                if target is not None:
                    if written:
                        failed_paths.discard(target)
                    else:
                        failed_paths.add(target)
            else:
                ready.append(prepared)
        await self._run_ready_tools(s, ready)

    @staticmethod
    def _file_target(ctx: ToolContext, tc: dict[str, str]) -> Path | None:
        if not ctx.workspace or (tc["name"] not in FILE_WRITE and tc["name"] != "read_file"):
            return None
        try:
            args = json.loads(tc["arguments"])
            if isinstance(args, dict) and isinstance(args.get("path"), str):
                return ctx.workspace.locate(args["path"]).path
        except (WorkspaceError, ValueError, OSError, TypeError):
            pass  # 无效参数仍由工具校验流程处理。
        return None

    async def _prepare_tool_call(
        self, s: _RunState, tc: dict[str, str], confirmation: Confirmation | None
    ) -> _ReadyTool | None:
        call_id, name, raw_args = tc["id"], tc["name"], tc["arguments"]
        attrs = {
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": name,
            "gen_ai.tool.call.id": call_id,
            "valet.user_message_id": str(
                next(m.id for m in reversed(s.history) if m.role == "user")
            ),
        }

        tool = self.registry.get(name)
        if tool is None:
            message = f"不存在名为 {name} 的工具"
            details = None
            if (
                s.settings.tool_calling
                and "read_skill" in s.settings.enabled_tools
                and self.registry.get("read_skill") is not None
                and any(skill.name == name for skill in self._available_skills(s))
            ):
                message += (
                    "。这个名字对应一份可用技能。请先调用 read_skill 读取说明，再继续原任务。"
                )
                details = {"suggested_call": {"name": "read_skill", "arguments": {"name": name}}}
            await self._tool_failure(s, tc, attrs, raw_args, "unknown_tool", message, details)
            return

        try:
            parsed = json.loads(raw_args or "{}")
            args = tool.Args.model_validate(parsed)
        except json.JSONDecodeError as e:
            await self._tool_failure(
                s, tc, attrs, raw_args, "invalid_json", f"参数不是合法 JSON：{e}"
            )
            return
        except ValidationError as e:
            details = e.errors(include_url=False, include_context=False)
            await self._tool_failure(
                s, tc, attrs, parsed, "invalid_arguments", "参数校验失败", details=details
            )
            return

        decision = s.guard.before_tool_call(tool, args, s.ctx)
        matched = confirmation if confirmation and confirmation.tool_call_id == call_id else None
        if matched and decision.action != "confirm":
            raise ToolCallConflict("操作所需的权限已改变，未执行原审批")
        if decision.action == "block":
            step = await s.recorder.start(
                "guardrail",
                "tool_blocked",
                input={"tool_call_id": call_id, "tool_name": name},
                attributes=attrs,
            )
            await s.recorder.end(step, "blocked", output={"reason": decision.reason})
            await self._append_tool_result(s, tc, {"error": "blocked", "message": decision.reason})
            return

        permit_outside = decision.outside and decision.action == "allow"
        if decision.action == "confirm":
            if matched is None:
                rejected = await s.db.scalars(select(Step).where(
                    Step.run_id == s.run.id, Step.name == "confirmation_required",
                    Step.status == "rejected",
                ))
                if any(
                    card.attributes.get("valet.user_message_id") == attrs["valet.user_message_id"]
                    and card.input.get("tool_name") == name
                    and card.input.get("arguments") == args.model_dump()
                    for card in rejected
                ):
                    await self._append_tool_result(
                        s, tc, {"error": "rejected_by_user", "message": "用户已拒绝本次操作"}
                    )
                    return None
                if name in FILE_WRITE and decision.outside:
                    path = s.ctx.workspace.locate(args.path).virtual
                    if path in s.ctx.workspace.read_paths and path in s.ctx.read_versions:
                        attrs["valet.read_version"] = s.ctx.read_versions[path]
                raise _Paused({
                    "run_id": str(s.run.id),
                    "tool_call_id": call_id,
                    "tool_name": name,
                    "arguments": args.model_dump(),
                    "reason": decision.reason,
                    "action": decision.action_class,
                }, attrs)
            card = await s.db.get(Step, matched.step_id)
            if (
                card is None or card.status != "pending" or card.run_id != s.run.id
                or card.input.get("tool_call_id") != call_id
                or card.input.get("tool_name") != name
                or card.input.get("arguments") != args.model_dump(mode="json")
                or card.input.get("action") != decision.action_class
            ):
                raise ToolCallConflict("操作与确认卡不一致，已停止本批操作")
            await s.recorder.end(
                card, "approved" if matched.approved else "rejected",
                output={"approved": matched.approved, "choice": matched.choice},
            )
            if not matched.approved:
                await self._append_tool_result(
                    s, tc, {"error": "rejected_by_user", "message": "用户拒绝执行该操作"}
                )
                return None
            # 审批恢复时 Workspace 已重建。只恢复这张卡对应的已读证明，
            # 不授予额外的读取权限。写入计划及执行前都要再核对文件版本。
            proof = card.attributes.get("valet.read_version")
            if name in FILE_WRITE and decision.outside and proof:
                path = s.ctx.workspace.locate(args.path).virtual
                s.ctx.workspace.read_paths.add(path)
                s.ctx.read_versions[path] = proof
            # 只有项目内动作可以写入会话授权；项目外路径始终逐次确认。
            if (
                matched.choice == "session"
                and decision.action_class
                and not decision.outside
            ):
                await self._remember_grant(s, decision.action_class)
            permit_outside = decision.outside

        return _ReadyTool(
            tc=tc, tool=tool, args=args, attrs=attrs, permit_outside=permit_outside
        )

    async def _invoke(self, s: _RunState, item: _ReadyTool) -> tuple[str, Any]:
        token = allow_outside.set(item.permit_outside)
        try:
            version = None
            if item.tool.name == "read_file":
                version = (
                    outside_version(s.ctx.workspace.locate(item.args.path).path)
                    if item.permit_outside else file_version(s.ctx, item.args.path)
                )
            async with asyncio.timeout(item.tool.timeout_s):
                output = await item.tool.run(item.args, s.ctx)
            if version is not None and isinstance(output, dict) and output.get("path"):
                s.ctx.read_versions[output["path"]] = version
        except TimeoutError:
            message = f"工具执行超过 {item.tool.timeout_s:g} 秒未完成，已中止"
            return "timeout", message
        except ToolError as e:
            return "tool_error", str(e)
        except Exception as e:  # noqa: BLE001  # 工具内部的意外错误也回填给模型，不中断运行
            return "internal_error", f"{type(e).__name__}: {e}"
        finally:
            allow_outside.reset(token)
        return "ok", output

    async def _run_write(self, s: _RunState, item: _ReadyTool) -> bool:
        """写入前登记，写入后把步骤结果和对话回执在同一事务提交。"""
        with s.cancellation.interruptible():
            await self._write_lock.acquire()
        try:
            user_id = uuid.UUID(item.attrs["valet.user_message_id"])
            plan = await plan_write(s.db, s.ctx, user_id, item.tool.name, item.args)
            s.cancellation.check()
            step = await s.recorder.start(
                "tool_call", item.tool.name, input=item.args.model_dump(),
                attributes={**item.attrs, "valet.write": plan},
            )
            if plan["action"] != "block" and not verify_before_write(plan, s.ctx):
                plan = {
                    **plan, "action": "block", "state": "not_written",
                    "error": "登记后文件发生变化，本次未写入。请用 read_file 核实。",
                }
            if plan["action"] == "block":
                status, payload = "tool_error", plan["error"]
            elif plan["action"] == "reuse":
                status, payload = "ok", plan["output"]
            else:
                with s.cancellation.interruptible():
                    status, payload = await self._invoke(s, item)
            meta = await asyncio.to_thread(finish_write, plan, s.ctx, status == "ok")
            if status == "ok" and meta["state"] == "changed":
                status, payload = "tool_error", "写入后文件已发生变化，请先核对，不能直接重做"
            ok = status == "ok"
            receipt = payload if ok else {"error": status, "message": payload}
            if meta["state"] == "uncertain":
                receipt = {
                    **receipt, "error": "write_unconfirmed",
                    "message": "无法确认最终文件版本，请先核对，不要自动重做。",
                }
            message = Message(
                session_id=s.run.session_id, run_id=s.run.id, seq=s.history[-1].seq + 1,
                role="tool", content=_json(receipt), tool_call_id=item.tc["id"],
                tool_name=item.tool.name,
            )
            s.db.add(message)
            # recorder.end 提交当前事务。取消不打断提交，突然退出时不会只留下成功步骤。
            await s.recorder.end(
                step, "ok" if ok else ("timeout" if status == "timeout" else "error"),
                output=payload if ok else None, error=None if ok else payload,
                attributes={"valet.write": meta},
            )
            s.history.append(message)
            await s.emit("message.completed", serialize_message(message))
            s.consecutive_failures = 0 if ok else s.consecutive_failures + 1
            return ok and meta["state"] != "uncertain"
        finally:
            self._write_lock.release()

    async def _run_ready_tools(self, s: _RunState, ready: list[_ReadyTool]) -> None:
        if not ready:
            return

        steps = []
        for item in ready:
            steps.append(await s.recorder.start(
                "tool_call", item.tool.name, input=item.args.model_dump(), attributes=item.attrs
            ))

        async def indexed(index, item):
            return index, await self._invoke(s, item)

        s.cancellation.check()
        tasks = [asyncio.create_task(indexed(index, item)) for index, item in enumerate(ready)]
        outcomes = [None] * len(ready)
        try:
            completed = asyncio.as_completed(tasks)
            for _ in tasks:
                with s.cancellation.interruptible():
                    index, (status, payload) = await next(completed)
                outcomes[index] = (status, payload)
                await s.recorder.end(
                    steps[index], "ok" if status == "ok" else (
                        "timeout" if status == "timeout" else "error"
                    ), output=payload if status == "ok" else None,
                    error=payload if status != "ok" else None,
                )
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for item, (status, payload) in zip(ready, outcomes, strict=True):
            if status == "ok":
                await self._append_tool_result(s, item.tc, payload)
                s.consecutive_failures = 0
                continue
            if status == "timeout":
                await self._append_tool_result(
                    s, item.tc, {"error": "timeout", "message": payload}
                )
            elif status == "tool_error":
                await self._append_tool_result(
                    s, item.tc, {"error": "tool_error", "message": payload}
                )
            else:
                await self._append_tool_result(
                    s, item.tc, {"error": "internal_error", "message": "工具内部错误"}
                )
            s.consecutive_failures += 1

    async def _skip_tool(self, s: _RunState, tc: dict[str, str]) -> None:
        await self._append_tool_result(
            s, tc, {"error": "skipped", "message": "用户插话，这个工具还没执行"}
        )

    async def _tool_failure(
        self,
        s: _RunState,
        tc: dict[str, str],
        attrs: dict[str, Any],
        input: Any,
        code: str,
        message: str,
        details: Any = None,
    ) -> None:
        step = await s.recorder.start("tool_call", tc["name"], input=input, attributes=attrs)
        payload: dict[str, Any] = {"error": code, "message": message}
        if details is not None:
            payload["details"] = details
        await s.recorder.end(step, "error", output=payload, error=message)
        await self._append_tool_result(s, tc, payload)
        s.consecutive_failures += 1

    async def _remember_grant(self, s: _RunState, action_class: str) -> None:
        chat = await s.db.get(ChatSession, s.run.session_id)
        if chat is None:
            return
        grants = list(chat.permission_grants or [])
        if action_class not in grants:
            grants.append(action_class)
            chat.permission_grants = grants
            await s.db.commit()
        s.guard.grants.add(action_class)

    async def _guardrail_stop(self, s: _RunState, name: str, reason: str) -> None:
        step = await s.recorder.start("guardrail", name, input={"reason": reason})
        await s.recorder.end(step, "blocked", output={"reason": reason})

    async def _close_open_step(self, s: _RunState, status: str, error: str) -> None:
        steps = list(s.recorder.open_steps.values())
        # 恢复审批的第一步也可能被取消；上一段落库的卡片不在当前记录器中。
        pending = await s.db.scalars(
            select(Step).where(Step.run_id == s.run.id, Step.status == "pending")
        )
        for card in pending:
            await s.recorder.end(card, "cancelled", error=error)
        for step in steps:
            await s.recorder.end(step, status, error=error)
        if any(step.type == "llm_call" for step in steps) and (
            s.partial_text or s.partial_reasoning
        ):
            await self._append_message(
                s,
                role="assistant",
                content="".join(s.partial_text),
                reasoning="".join(s.partial_reasoning) or None,
            )
            s.partial_text = []
            s.partial_reasoning = []

    async def _append_tool_result(
        self, s: _RunState, tc: dict[str, str], result: dict[str, Any]
    ) -> None:
        await self._append_message(
            s, role="tool", content=_json(result), tool_call_id=tc["id"], tool_name=tc["name"]
        )

    async def _append_message(
        self,
        s: _RunState,
        *,
        role: str,
        content: str,
        tool_calls: list[dict[str, str]] | None = None,
        tool_call_id: str | None = None,
        tool_name: str | None = None,
        reasoning: str | None = None,
    ) -> Message:
        seq = (
            await s.db.scalar(
                select(func.max(Message.seq)).where(Message.session_id == s.run.session_id)
            )
            or 0
        ) + 1
        msg = Message(
            session_id=s.run.session_id,
            run_id=s.run.id,
            seq=seq,
            role=role,
            content=content,
            reasoning=reasoning,
            tool_calls=tool_calls,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
        )
        s.db.add(msg)
        await s.db.commit()
        s.history.append(msg)
        await s.emit("message.completed", serialize_message(msg))
        return msg
