import asyncio
import uuid

import pytest
from conftest import call, finished_run, new_session, parse_sse, send, text

from agent_api.agent.runs import RunManager
from agent_api.tools.processes import ProcessManager


async def test_stale_approval_keeps_original_card(client, fake_llm):
    fake_llm.script(call("send_notification", {"recipient": "小李", "message": "开会"}, "n1"))
    sid = await new_session(client)
    run = finished_run(await send(client, sid, "发个提醒"))
    url = f"/api/runs/{run['id']}/confirm"

    stale = await client.post(url, json={"tool_call_id": "old", "choice": "once"})
    assert stale.status_code == 409
    detail = (await client.get(f"/api/runs/{run['id']}")).json()
    assert detail["run"]["status"] == "awaiting_confirmation"
    assert len([s for s in detail["steps"] if s["status"] == "pending"]) == 1

    decisions = await asyncio.gather(*[
        client.post(url, json={"tool_call_id": "n1", "choice": "once"}) for _ in range(2)
    ])
    assert sorted(r.status_code for r in decisions) == [200, 409]
    detail = (await client.get(f"/api/runs/{run['id']}")).json()
    assert len([s for s in detail["steps"] if s["name"] == "send_notification"]) == 1
    assert detail["run"]["status"] == "completed"


@pytest.fixture
def cancel_on_spawn(monkeypatch):
    spawn = RunManager._spawn

    def spawn_then_cancel(manager, run_id, *args):
        spawn(manager, run_id, *args)
        assert manager.cancel(run_id)

    return lambda: monkeypatch.setattr(RunManager, "_spawn", spawn_then_cancel)


async def test_cancel_before_first_model_request(client, fake_llm, cancel_on_spawn):
    cancel_on_spawn()
    sid = await new_session(client)
    events = await asyncio.wait_for(send(client, sid, "开始后立即停止"), 2)
    final = finished_run(events)
    assert final["status"] == "cancelled"
    assert final["ended_at"] and final["stop_reason"] == "user_cancelled"
    detail = (await client.get(f"/api/runs/{final['id']}")).json()
    assert detail["run"] == final
    assert not fake_llm.requests


@pytest.mark.parametrize("stop", ["consecutive_tool_failures", "stream_idle", "final_answer"])
async def test_run_owns_its_background_work(client, fake_llm, monkeypatch, stop):
    # 起两个无副作用的等待进程，检查本次运行和其他运行的生命周期。
    original = ProcessManager.start
    records = []

    async def capture(manager, command, cwd, session_id, run_id, timeout_s):
        records.append(await original(manager, command, cwd, session_id, run_id, timeout_s))
        records.append(await original(manager, command, cwd, session_id, uuid.uuid4(), timeout_s))
        return records[0]

    monkeypatch.setattr(ProcessManager, "start", capture)
    settings = (await client.get("/api/agent-config")).json()["config"]
    await client.put("/api/agent-config", json={**settings, "stream_idle_s": 1})
    sid = await new_session(client)
    fake_llm.script(call("exec_command", {"command": "sleep 30", "yield_time_ms": 0}, "p"))
    waiting = finished_run(await send(client, sid, "启动一个等待任务"))
    assert waiting["status"] == "awaiting_confirmation"
    if stop == "consecutive_tool_failures":
        fake_llm.script(*(call("flaky_task", {"mode": "fail"}, f"f{i}") for i in range(3)))
    if stop == "stream_idle":
        fake_llm.pause_s = 30
    fake_llm.script(text("" if stop == "stream_idle" else "结束"))
    resp = await client.post(
        f"/api/runs/{waiting['id']}/confirm", json={"tool_call_id": "p", "choice": "once"}
    )
    assert finished_run(parse_sse(resp.text))["stop_reason"] == stop
    owned, other = records
    assert owned.done.is_set() == (stop != "final_answer")
    assert not other.done.is_set()


async def test_cancel_while_resuming_closes_card(client, fake_llm, cancel_on_spawn):
    sid = await new_session(client)
    fake_llm.script(call("send_notification", {"recipient": "小李", "message": "开会"}, "n1"))
    waiting = finished_run(await send(client, sid, "发个提醒"))
    cancel_on_spawn()
    url = f"/api/runs/{waiting['id']}"
    response = await client.post(f"{url}/confirm", json={"tool_call_id": "n1", "choice": "once"})
    final = finished_run(parse_sse(response.text))
    assert final["status"] == "cancelled"
    steps = (await client.get(url)).json()["steps"]
    assert [(s["name"], s["status"]) for s in steps if s["type"] == "guardrail"] == [
        ("confirmation_required", "cancelled")
    ]
    assert not any(s["type"] == "tool_call" for s in steps)
