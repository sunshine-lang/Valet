"""只补答和重新执行分开。不能让迟到的点击或模型的工具请求自动重做。"""
import asyncio
import json
from uuid import uuid4

import pytest
from conftest import call, finished_run, new_session, parse_sse, run_steps, send, text

from agent_api.llm import LLMResult, TextDelta

PATH = "/outputs/receipt.txt"


def write(content="原稿"):
    return call("write_file", {"path": PATH, "content": content}, "w")


@pytest.mark.parametrize("answer,reason", [
    (text(""), "empty_response"),
    (text(" \n\t　"), "empty_response"),
    (LLMResult(reasoning="只有思考", finish_reason="stop"), "empty_response"),
    (LLMResult(), "empty_response"),
    (LLMResult(content="部分答复"), "incomplete_response"),
    (LLMResult(content="未完", finish_reason="length"), "incomplete_response"),
])
async def test_missing_answer_is_not_success(client, fake_llm, answer, reason):
    fake_llm.script(answer)
    sid = await new_session(client)
    run = finished_run(await send(client, sid, "问好"))
    assert (run["status"], run["stop_reason"]) == ("failed", reason)
    detail = (await client.get(f"/api/sessions/{sid}")).json()
    assert [m["content"] for m in detail["messages"] if m["role"] == "assistant"] == (
        [answer.content] if answer.content.strip() else []
    )
    assert len(fake_llm.requests) == 1


async def test_empty_at_step_limit_and_tool_free_recovery(client, fake_llm):
    sid = await new_session(client)
    fake_llm.script(
        *(call("calculator", {"expression": f"1+{i}"}, str(i)) for i in range(8)),
        text("\n"), text("最后是 8"),
    )
    run = finished_run(await send(client, sid, "请计算"))
    assert (run["status"], run["stop_reason"], run["llm_calls"]) == ("failed", "empty_response", 9)
    assert not fake_llm.requests[-1].tools
    assert any(s["name"] == "max_steps" for s in await run_steps(client, run["id"]))
    response = await client.post(f"/api/runs/{run['id']}/answer-only")
    resumed = finished_run(parse_sse(response.raise_for_status().text))
    assert (resumed["status"], resumed["stop_reason"]) == ("completed", "answer_only")
    assert resumed["llm_calls"] == 10 and resumed["tool_calls"] == 8
    assert not fake_llm.requests[-1].tools


@pytest.mark.parametrize("reply,success", [
    (text("收到原稿"), True), (text("  "), False), (write("不能写"), False),
    (LLMResult(content="没有结束标记"), False),
])
async def test_supplement_cannot_dispatch_or_reenter(client, fake_llm, reply, success):
    sid = await new_session(client)
    fake_llm.script(write(), text("\n"), reply)
    run = finished_run(await send(client, sid, "仅写入一次"))
    assert run["stop_reason"] == "empty_response"
    url = f"/api/runs/{run['id']}/answer-only"
    first, second = await asyncio.gather(client.post(url), client.post(url))
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    events = parse_sse(next(r.text for r in (first, second) if r.status_code == 200))
    assert events[0][0] == "run.resumed" and events[0][1]["run"]["id"] == run["id"]
    end = finished_run(events)
    assert end["stop_reason"] == ("answer_only" if success else "answer_only_failed")
    assert end["status"] == ("completed" if success else "failed")
    assert end["tool_calls"] == 1 and len(fake_llm.requests) == 3
    assert (await client.post(url)).status_code == 409
    request = fake_llm.requests[-1]
    assert request.tools == []
    receipts = [json.loads(m["content"]) for m in request.messages if m["role"] == "tool"]
    assert [r["path"] for r in receipts] == [PATH]
    detail = (await client.get(f"/api/sessions/{sid}")).json()
    assert len(detail["runs"]) == len(detail["write_receipts"]) == 1
    assert detail["write_receipts"][0]["state"] == "written"
    assert len([m for m in detail["messages"] if m["role"] == "user"]) == 1
    assert sum(bool(m["tool_calls"]) for m in detail["messages"]) == 1
    file = await client.get(f"/api/sessions/{sid}/files/content", params={"path": PATH})
    assert file.text == "原稿"


async def test_do_not_answer_old_run_in_new_context(client, fake_llm):
    fake_llm.script(text(" "), text("新答复"))
    sid = await new_session(client)
    old = finished_run(await send(client, sid, "旧问题"))
    fresh = finished_run(await send(client, sid, "新问题"))
    for run in [old, fresh]:
        assert (await client.post(f"/api/runs/{run['id']}/answer-only")).status_code == 409
    assert (await client.post(f"/api/runs/{uuid4()}/answer-only")).status_code == 404
    assert len(fake_llm.requests) == 2


async def test_supplement_preserves_pending_followups(client, fake_llm):
    started = asyncio.Event()

    def delayed(request):
        started.set()
        fake_llm.pause_s = 0.1
        return text("补充答复")

    fake_llm.script(text("\n"), delayed)
    sid = await new_session(client)
    run = finished_run(await send(client, sid, "问好"))
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(client.post(f"/api/runs/{run['id']}/answer-only"))
        await started.wait()
        reply = await client.post(
            f"/api/sessions/{sid}/messages",
            json={"content": "请另外生成文件", "target_run_id": run["id"]},
        )
        assert reply.json()["queued"]
    detail = (await client.get(f"/api/sessions/{sid}")).json()
    assert [i["content"] for i in detail["pending_inputs"]] == ["请另外生成文件"]
    assert len(fake_llm.requests) == 2 and not fake_llm.requests[-1].tools


async def test_stream_without_final_event_is_incomplete(client, fake_llm, monkeypatch):
    async def stream(request):
        yield TextDelta("半句")

    monkeypatch.setattr(fake_llm, "stream", stream)
    sid = await new_session(client)
    run = finished_run(await send(client, sid, "问好"))
    assert run["status"] == "failed" and run["stop_reason"] == "incomplete_response"
    messages = (await client.get(f"/api/sessions/{sid}")).json()["messages"]
    assert [m["content"] for m in messages] == ["问好", "半句"]


async def test_zero_chunks_during_followup_does_not_leak_unconfirmed_input(
    client, fake_llm, monkeypatch
):
    # 第一批插话 A 等待模型时 B 到达。适配器合成空结果不能让 A 再次送达。
    first, second = asyncio.Event(), asyncio.Event()
    go, end = asyncio.Event(), asyncio.Event()
    requests = []

    async def stream(request):
        requests.append(request)
        if len(requests) == 1:
            first.set()
            await go.wait()
            yield text("第一步")
        elif len(requests) == 2:
            second.set()
            await end.wait()
            yield LLMResult()
        else:
            yield text("不应自动重试")

    monkeypatch.setattr(fake_llm, "stream", stream)
    sid = await new_session(client)
    api = f"/api/sessions/{sid}"
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        task = tasks.create_task(send(client, sid, "原任务"))
        await first.wait()
        assert (await client.post(api + "/messages", json={"content": "A"})).json()["queued"]
        go.set()
        await second.wait()
        assert (await client.post(api + "/messages", json={"content": "B"})).json()["queued"]
        end.set()
    assert finished_run(task.result())["stop_reason"] == "empty_response"
    assert len(requests) == 2
    detail = (await client.get(api)).json()
    assert [(i["content"], i["awaiting_response"]) for i in detail["pending_inputs"]] == [
        ("A", True), ("B", False),
    ]
    assert [m["content"] for m in detail["messages"]] == ["原任务", "第一步"]


async def test_transport_error_after_write_offers_no_tool_supplement(
    client, fake_llm, monkeypatch, tmp_path
):
    # 工具成功后上游连接中断。补答前文件又被修改，不能拿旧回执保证当前结果。
    original = fake_llm.stream
    fake_llm.script(write(), text("请核对当前版本"))
    requests = []

    async def stream(request):
        requests.append(request)
        if len(requests) == 2:
            raise ConnectionError("断线")
        async for event in original(request):
            yield event

    monkeypatch.setattr(fake_llm, "stream", stream)
    sid = await new_session(client)
    run = finished_run(await send(client, sid, "写入一次"))
    assert run["status"] == "failed" and run["stop_reason"] == "incomplete_response"
    file = tmp_path / "workspaces" / ".valet" / "sessions" / sid / PATH.lstrip("/")
    file.write_text("用户修改")
    resp = await client.post(f"/api/runs/{run['id']}/answer-only")
    assert finished_run(parse_sse(resp.raise_for_status().text))["status"] == "completed"
    assert len(requests) == 3 and not requests[-1].tools
    assert "changed" in requests[-1].messages[-1]["content"]
    assert file.read_text() == "用户修改"
