"""Use the experiment's AG-UI endpoint as the executor behind Valet's chat API."""

import asyncio
import json
import uuid

import httpx
from httpx_sse import aconnect_sse
from pydantic_core import from_json
from sqlalchemy import select

from agent_api.agent.loop import AgentRunner, Confirmation, _Outcome, _Paused, _RunState
from agent_api.models import Step
from agent_api.tracing import serialize_step


def _history(messages):
    """A fresh upstream thread per Valet run keeps superseded approvals isolated."""
    records = []
    results = {(m.run_id, m.tool_call_id) for m in messages if m.role == "tool"}
    for m in messages:
        raw = {"role": m.role, "id": str(m.id), "content": m.content}
        if m.tool_calls:
            calls = [
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {"name": c["name"], "arguments": c["arguments"]},
                }
                for c in m.tool_calls
                if (m.run_id, c["id"]) in results
            ]
            if calls:
                raw["toolCalls"] = calls
            elif not m.content:
                continue
        if m.role == "tool":
            raw["toolCallId"] = m.tool_call_id
        records.append(raw)
    return records


class ToolActivity:
    """Track one trace step per upstream call across streaming, snapshots and approval."""

    def __init__(self, state, reviewed):
        self.state = state
        self.reviewed = reviewed
        self.steps = {}
        self.fragments = {}

    async def restore(self):
        rows = await self.state.db.scalars(
            select(Step).where(
                Step.run_id == self.state.run.id,
                Step.type == "tool_call",
            )
        )
        for step in rows:
            self.steps[step.attributes["gen_ai.tool.call.id"]] = step
            if step.status == "running":
                self.state.recorder.open_steps[str(step.id)] = step

    async def start(self, cid, name):
        if cid not in self.steps:
            self.steps[cid] = await self.state.recorder.start(
                "tool_call",
                name,
                input={},
                attributes={"gen_ai.tool.call.id": cid, "agui": True},
            )
        return self.steps[cid]

    async def update_input(self, step, args):
        if step.input != args:
            step.input = args
            await self.state.db.commit()
            await self.state.emit("step.updated", serialize_step(step))

    async def awaiting_review(self, calls):
        for call in calls:
            step = await self.start(call["id"], call["name"])
            step.status = "pending"
            self.state.recorder.open_steps.pop(str(step.id), None)
            step.input = call["args"]
            await self.state.db.commit()
            await self.state.emit("step.updated", serialize_step(step))

    async def finish(self, cid, content):
        step = self.steps[cid]
        if step.status not in {"running", "pending"}:
            return
        denied = self.reviewed.get(cid) == "reject"
        await self.state.recorder.end(step, "rejected" if denied else "ok", output=content)

    async def event(self, data):
        cid = data["toolCallId"]
        kind = data["type"]
        if kind == "TOOL_CALL_START":
            await self.start(cid, data["toolCallName"])
            self.fragments[cid] = []
        elif kind == "TOOL_CALL_ARGS" and cid in self.fragments:
            chunks = self.fragments[cid]
            chunks.append(data["delta"])
            # Publish a complete target early, without decoding a growing file body on every token.
            step = self.steps[cid]
            if not step.input and len(chunks) <= 128 and '"' in data["delta"]:
                try:
                    partial = from_json("".join(chunks), allow_partial=True)
                except ValueError:
                    return
                if isinstance(partial, dict):
                    target = {
                        k: partial[k]
                        for k in ("file_path", "path", "url")
                        if isinstance(partial.get(k), str)
                    }
                    if target:
                        await self.update_input(step, target)
        elif kind == "TOOL_CALL_END" and cid in self.fragments:
            raw = "".join(self.fragments.pop(cid))
            try:
                args = json.loads(raw or "{}")
            except ValueError:
                args = raw
            await self.update_input(self.steps[cid], args)
        elif kind == "TOOL_CALL_RESULT" and cid in self.steps:
            await self.finish(cid, data["content"])


class AGUIRunner(AgentRunner):
    async def _execute_turn(self, s: _RunState, confirmation: Confirmation | None) -> _Outcome:
        user = next(m for m in reversed(s.history) if m.role == "user")
        body = {
            "threadId": str(s.run.id),
            "runId": str(uuid.uuid4()),
            "messages": [] if confirmation else _history(s.history),
            "context": [],
            "tools": [],
            "state": {},
            "forwardedProps": {},
        }
        reviewed = {}
        if confirmation:
            card = await s.db.scalar(
                select(Step).where(
                    Step.run_id == s.run.id,
                    Step.name == "confirmation_required",
                    Step.status == "pending",
                )
            )
            if not card or card.input["tool_call_id"] != confirmation.tool_call_id:
                raise ValueError("审批已失效")
            batch = card.attributes["agui_review"]
            decisions = [*batch["decisions"], "approve" if confirmation.approved else "reject"]
            await self._resolve_confirmation(
                s, confirmation.tool_call_id, confirmation.approved, confirmation.choice
            )
            if len(decisions) < len(batch["calls"]):
                self._ask(s, {**batch, "decisions": decisions})
            reviewed = dict(zip((c["id"] for c in batch["calls"]), decisions, strict=True))
            body["resume"] = [
                {
                    "interruptId": batch["interrupt_id"],
                    "status": "resolved",
                    "payload": {"decisions": [{"type": d} for d in decisions]},
                }
            ]

        activity = ToolActivity(s, reviewed)
        if confirmation:
            await activity.restore()

        async with asyncio.timeout(s.settings.run_timeout_s):
            async with httpx.AsyncClient(
                trust_env=False, timeout=s.settings.stream_idle_s
            ) as client:
                async with aconnect_sse(
                    client, "POST", self.environment.ag_ui_agent_url, json=body
                ) as source:
                    source.response.raise_for_status()
                    events = source.aiter_sse()
                    model_step = None
                    snapshot_seen = False
                    while True:
                        with s.cancellation.interruptible():
                            event = await anext(events, None)
                        if event is None:
                            raise RuntimeError("AG-UI 连接在运行结束前关闭")
                        data = event.json()
                        kind = data["type"]
                        if kind in {
                            "TOOL_CALL_START",
                            "TOOL_CALL_ARGS",
                            "TOOL_CALL_END",
                            "TOOL_CALL_RESULT",
                        }:
                            await activity.event(data)
                        elif kind == "TEXT_MESSAGE_CONTENT":
                            s.partial_text.append(data["delta"])
                            await s.emit(
                                "message.delta",
                                {
                                    "run_id": str(s.run.id),
                                    "text": data["delta"],
                                },
                            )
                        elif kind == "STEP_STARTED" and data["stepName"] == "model":
                            model_step = await s.recorder.start("llm_call", s.settings.model)
                        elif kind == "STEP_FINISHED" and data["stepName"] == "model" and model_step:
                            await s.recorder.end(model_step, "ok")
                            model_step = None
                        elif kind == "MESSAGES_SNAPSHOT":
                            await self._sync_messages(s, user, data["messages"], activity)
                            snapshot_seen = True
                        elif kind == "RUN_ERROR":
                            raise RuntimeError(data.get("message") or "AG-UI 运行失败")
                        elif kind == "RUN_FINISHED":
                            if not snapshot_seen:
                                raise RuntimeError("AG-UI 未返回本轮消息记录，请重新发起任务")
                            outcome = data.get("outcome") or {}
                            if outcome.get("type") == "interrupt":
                                batch = self._review(s, outcome)
                                await activity.awaiting_review(batch["calls"])
                                self._ask(s, batch)
                            if outcome.get("type") not in {None, "success"}:
                                raise RuntimeError(f"AG-UI 未正常结束：{outcome['type']}")
                            return _Outcome("completed", "final_answer")

    async def _sync_messages(self, s, user, snapshot, activity):
        # The terminal snapshot also includes earlier turns and the pre-approval prefix.
        start = next(i for i, m in enumerate(snapshot) if m["id"] == str(user.id))
        written = len(s.history) - s.history.index(user) - 1
        for msg in snapshot[start + 1 + written :]:
            if msg["role"] == "assistant":
                calls = [{"id": c["id"], **c["function"]} for c in msg.get("toolCalls", [])]
                await self._append_message(
                    s, role="assistant", content=msg.get("content") or "", tool_calls=calls or None
                )
                s.partial_text.clear()
            elif msg["role"] == "tool":
                cid = msg["toolCallId"]
                call = next(
                    c for m in reversed(s.history) for c in m.tool_calls or [] if c["id"] == cid
                )
                content = msg["content"]
                denied = activity.reviewed.get(cid) == "reject"
                if denied:
                    content = json.dumps(
                        {"error": "rejected_by_user", "message": content}, ensure_ascii=False
                    )
                step = await activity.start(cid, call["name"])
                await activity.update_input(step, json.loads(call["arguments"]))
                await activity.finish(cid, content)
                await self._append_message(
                    s, role="tool", content=content, tool_call_id=cid, tool_name=call["name"]
                )
            else:
                raise ValueError(f"未知的 AG-UI 回复角色：{msg['role']}")

    @staticmethod
    def _review(s, outcome):
        (interrupt,) = outcome["interrupts"]
        actions = interrupt["metadata"]["langgraph"]["raw"]["action_requests"]
        last = next(m for m in reversed(s.history) if m.tool_calls)
        remaining = list(last.tool_calls)
        calls = []
        for action in actions:
            call = next(
                c
                for c in remaining
                if c["name"] == action["name"] and json.loads(c["arguments"]) == action["args"]
            )
            remaining.remove(call)
            calls.append({"id": call["id"], **action})
        return {"interrupt_id": interrupt["id"], "calls": calls, "decisions": []}

    @staticmethod
    def _ask(s, batch):
        call = batch["calls"][len(batch["decisions"])]
        raise _Paused(
            {
                "run_id": str(s.run.id),
                "tool_call_id": call["id"],
                "tool_name": call["name"],
                "arguments": call["args"],
                "reason": f"Deep Agents 请求执行 {call['name']}",
            },
            {"agui_review": batch},
        )
