"""真实工具、临时文件，控制读写顺序以及第二个回执到来前的取消。"""

import asyncio
import json

import pytest
from conftest import call, finished_run, new_session, send, text

from agent_api.llm import LLMResult
from agent_api.tools.files import ReadFile, WriteFile


def write(key, value):
    return call("write_file", {"path": f"/outputs/{key}.txt", "content": value}, key)


def batch(*calls):
    return LLMResult(tool_calls=[c.tool_calls[0] for c in calls], finish_reason="tool_calls")


async def test_wait_for_actual_write_before_read(client, fake_llm, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    original = WriteFile.run

    async def delay(self, args, ctx):
        entered.set()
        await release.wait()
        return await original(self, args, ctx)

    monkeypatch.setattr(WriteFile, "run", delay)
    sid = await new_session(client)
    fake_llm.script(
        batch(write("a", "新稿"), call("read_file", {"path": "/outputs/a.txt"}, "r")),
        text("完成"),
    )
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        task = tasks.create_task(send(client, sid, "先写再核对"))
        await entered.wait()
        release.set()
    assert finished_run(task.result())["status"] == "completed"
    assert json.loads(fake_llm.requests[-1].messages[-1]["content"])["content"] == "新稿"


async def test_failed_write_does_not_verify_old_content(client, fake_llm, tmp_path, monkeypatch):
    sid = await new_session(client)
    folder = tmp_path / "workspaces" / ".valet" / "sessions" / sid / "outputs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.txt").write_text("旧稿")
    read = ReadFile.run
    reads = []

    async def observe(self, args, ctx):
        reads.append(args.path)
        return await read(self, args, ctx)

    monkeypatch.setattr(ReadFile, "run", observe)
    fake_llm.script(
        batch(write("a", "新稿"), call("read_file", {"path": "/outputs/./a.txt"}, "r")),
        text("写入未成功"),
    )
    await send(client, sid, "先写再核对")
    results = [json.loads(m["content"]) for m in fake_llm.requests[-1].messages
               if m["role"] == "tool"]
    assert results[1]["error"] == "dependency_failed" and not reads
    assert (folder / "a.txt").read_text() == "旧稿"


@pytest.mark.parametrize("after_write", [False, True])
async def test_cancel_preserves_first_receipt_and_marks_second_unknown(
    client, fake_llm, monkeypatch, after_write
):
    sid = await new_session(client)
    api = f"/api/sessions/{sid}"
    entered = asyncio.Event()
    original = WriteFile.run

    async def pause(self, args, ctx):
        if args.path == "/outputs/b.txt":
            if after_write:
                await original(self, args, ctx)
            entered.set()
            await asyncio.Event().wait()
        return await original(self, args, ctx)

    monkeypatch.setattr(WriteFile, "run", pause)
    fake_llm.script(batch(write("a", "甲"), write("b", "乙")), text("核对"))
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        task = tasks.create_task(send(client, sid, "保存两份文件"))
        await entered.wait()
        detail = (await client.get(api)).json()
        assert detail["messages"][-1]["tool_call_id"] == "a"
        rid = detail["runs"][0]["id"]
        assert (await client.post(f"/api/runs/{rid}/cancel")).json()["cancelled"]
    assert finished_run(task.result())["status"] == "cancelled"
    detail = (await client.get(api)).json()
    assert [r["state"] for r in detail["write_receipts"]] == ["written", "uncertain"]
    second = await client.get(api + "/files/content", params={"path": "/outputs/b.txt"})
    assert second.status_code == (200 if after_write else 404)
    await send(client, sid, "查回执，不要重做")
    results = {m["tool_call_id"]: json.loads(m["content"])
               for m in fake_llm.requests[-1].messages if m["role"] == "tool"}
    assert results["a"] == {"path": "/outputs/a.txt", "bytes": 3}
    assert results["b"]["error"] == "write_unconfirmed"


@pytest.mark.parametrize("pause", [False, True])
async def test_invalid_write_cannot_verify_old_file_across_approval(
    client, fake_llm, tmp_path, pause
):
    from conftest import parse_sse

    sid = await new_session(client)
    folder = tmp_path / "workspaces" / ".valet" / "sessions" / sid / "outputs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.txt").write_text("上一版")
    msgs = [call("write_file", {"path": "/outputs/a.txt"}, "w")]
    if pause:
        msgs.append(call("send_notification", {"recipient": "试验", "message": "确认"}, "q"))
    msgs.append(call("read_file", {"path": "/outputs/a.txt"}, "r"))
    fake_llm.script(batch(*msgs), text("停止"))
    events = await send(client, sid, "写入再检查")
    if pause:
        card = next(data for event, data in events if event == "confirmation.required")
        decision = {"step_id": card["step_id"], "tool_call_id": "q", "choice": "reject"}
        run = finished_run(events)
        response = await client.post(f"/api/runs/{run['id']}/confirm", json=decision)
        events = parse_sse(response.raise_for_status().text)
    assert finished_run(events)["status"] == "completed"
    results = {m["tool_call_id"]: json.loads(m["content"])
               for m in fake_llm.requests[-1].messages if m["role"] == "tool"}
    assert results["w"]["error"] == "invalid_arguments"
    assert results["r"]["error"] == "dependency_failed"
