"""在工具、模型和运行收尾这三个交接点核对插话回执与实际投递。"""

import asyncio
import base64
from uuid import uuid4

import pytest
from conftest import call, finished_run, new_session, run_steps, send, text
from probe_tools import SlowTask

from agent_api.agent import loop
from agent_api.tracing.recorder import TraceRecorder


def pause_tool(monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()

    async def wait(self, args, ctx):
        entered.set()
        await release.wait()
        return {"done": True}

    monkeypatch.setattr(SlowTask, "run", wait)
    return entered, release


async def queue(client, sid, content, **extra):
    cid = str(uuid4())
    response = await client.post(
        f"/api/sessions/{sid}/messages",
        json={"content": content, "client_message_id": cid, **extra},
    )
    receipt = response.raise_for_status().json()
    assert receipt["client_message_id"] == cid and receipt["state"] == "pending"
    assert receipt["accepted"] and receipt["queued"] and receipt["message_id"] is None
    return receipt


def users(request):
    return [m["content"] for m in request.messages if m["role"] == "user"]


@pytest.mark.parametrize("trim", [False, True], ids=["default", "trimmed-history"])
async def test_two_corrections_at_eighth_step_reach_final_request(
    client, fake_llm, monkeypatch, trim
):
    config = (await client.get("/api/agent-config")).json()["config"]
    assert config["max_steps"] == 8
    # 即使旧历史只剩极小预算，也不能只给模型最后一条插话却把两条都标成已提交。
    if trim:
        monkeypatch.setattr(loop, "CONTEXT_CHAR_BUDGET", 4)
    sid = await new_session(client)
    url = f"/api/sessions/{sid}"
    entered, release = pause_tool(monkeypatch)
    fake_llm.script(
        *(call("calculator", {"expression": f"{i}+1"}, f"c{i}") for i in range(1, 8)),
        call("slow_task", {"seconds": 0}, "eighth"),
        text("收尾"),
    )
    attachment = {
        "name": "note.txt",
        "media_type": "text/plain",
        "data_base64": base64.b64encode(b"sample").decode(),
    }
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        task = group.create_task(send(client, sid, "写摘要"))
        await entered.wait()
        assert len(fake_llm.requests) == 8
        first = await queue(
            client, sid, "改为三行", skills=["read-uploads"], attachments=[attachment]
        )
        second = await queue(client, sid, "以最后要求为准，改为两行", skills=["write-output"])
        assert (await client.get(url)).json()["pending_inputs"] == [first, second]
        release.set()

    events = task.result()
    run = finished_run(events)
    assert run["stop_reason"] == "max_steps" and len(fake_llm.requests) == 9
    final = fake_llm.requests[-1]
    assert final.tools == []
    expected = [first["content"], second["content"]]
    assert [line.splitlines()[0] for line in users(final)] == (
        expected if trim else ["写摘要", *expected]
    )
    assert "/uploads/note.txt" in users(final)[-2]
    prompt = final.messages[0]["content"]
    assert "## read-uploads" in prompt and "## write-output" in prompt
    detail = (await client.get(url)).json()
    assert not detail["pending_inputs"]
    history = [m for m in detail["messages"] if m["role"] == "user"]
    saved = history[1:]
    assert [m["client_message_id"] for m in saved] == [
        first["client_message_id"],
        second["client_message_id"],
    ]
    assert saved == [
        d for event, d in events if event == "message.completed" and d["role"] == "user"
    ]
    steps = await run_steps(client, run["id"])
    assert steps[-1]["attributes"]["valet.input_message_ids"] == [
        m["id"] for m in (saved if trim else history)
    ]
    for message in saved:
        receipt = (await client.get(f"{url}/inputs/{message['client_message_id']}")).json()
        assert receipt["state"] == "submitted" and receipt["message_id"] == message["id"]


async def test_input_between_final_answer_and_finish_stays_pending(client, fake_llm, monkeypatch):
    sid = await new_session(client)
    entered, release = asyncio.Event(), asyncio.Event()
    finish = TraceRecorder.finish_run

    async def delayed_finish(self, *args, **kwargs):
        entered.set()
        await release.wait()
        return await finish(self, *args, **kwargs)

    monkeypatch.setattr(TraceRecorder, "finish_run", delayed_finish)
    fake_llm.script(text("已答"), text("另一轮回复"))
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        task = group.create_task(send(client, sid, "原任务"))
        await entered.wait()
        late = await queue(client, sid, "收尾时到达")
        release.set()
    assert finished_run(task.result())["id"] == late["run_id"]
    await send(client, sid, "另一件事")
    assert len(fake_llm.requests) == 2
    assert users(fake_llm.requests[-1]) == ["原任务", "另一件事"]
    detail = (await client.get(f"/api/sessions/{sid}")).json()
    assert detail["pending_inputs"] == [late]


async def test_cancel_before_first_model_chunk_keeps_collected_input(client, fake_llm, monkeypatch):
    sid = await new_session(client)
    url = f"/api/sessions/{sid}"
    entered, release = pause_tool(monkeypatch)
    request_sent = asyncio.Event()

    def hold_response(request):
        fake_llm.pause_s = 30
        request_sent.set()
        return text("不应显示")

    fake_llm.script(call("slow_task", {"seconds": 0}), hold_response, text("新答复"))
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        task = group.create_task(send(client, sid, "原任务"))
        await entered.wait()
        receipt = await queue(client, sid, "尚未确认的补充", skills=["write-output"])
        release.set()
        await request_sent.wait()
        assert users(fake_llm.requests[-1])[-1] == receipt["content"]
        assert "## write-output" in fake_llm.requests[-1].messages[0]["content"]
        cancel = await client.post(f"/api/runs/{receipt['run_id']}/cancel")
        assert cancel.raise_for_status().json()["cancelled"]

    assert finished_run(task.result())["status"] == "cancelled"
    assert receipt["awaiting_response"] is False
    receipt = {**receipt, "awaiting_response": True}
    fake_llm.pause_s = 0
    await send(client, sid, "另一件事")
    assert users(fake_llm.requests[-1]) == ["原任务", "另一件事"]
    assert "## write-output" not in fake_llm.requests[-1].messages[0]["content"]
    assert (await client.get(url)).json()["pending_inputs"] == [receipt]
    assert (await client.get(f"{url}/inputs/{receipt['client_message_id']}")).json() == receipt
