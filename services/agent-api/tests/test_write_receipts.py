"""写入凭证需同时经得起文件、步骤和下一轮请求的检查。"""

import asyncio
import hashlib
import json
from pathlib import Path

import pytest
from conftest import call, finished_run, new_session, parse_sse, run_steps, send, text

from agent_api.tools.files import ReplaceInFile, WriteFile
from agent_api.tracing.recorder import TraceRecorder


def write(path, value, key):
    return call("write_file", {"path": path, "content": value}, key)


async def receipts(client, sid):
    return (await client.get(f"/api/sessions/{sid}")).raise_for_status().json()["write_receipts"]


def count_executions(monkeypatch, tool):
    original, calls = tool.run, []

    async def observed(self, args, ctx):
        calls.append(args.path)
        return await original(self, args, ctx)

    monkeypatch.setattr(tool, "run", observed)
    return calls


async def test_reuse_across_rounds_only_for_the_current_request(client, fake_llm, monkeypatch):
    sid = await new_session(client)
    path = "/outputs/说明.txt"
    calls = count_executions(monkeypatch, WriteFile)
    fake_llm.script(
        write(path, "甲\n", "first"),
        write("/outputs/./说明.txt", "甲\n", "renamed"),
        write(path, "乙\n", "correct"),
        text("已处理"),
    )
    run = finished_run(await send(client, sid, "写入说明"))
    assert calls == [path, path]
    steps = [s for s in await run_steps(client, run["id"]) if s["name"] == "write_file"]
    plans = [s["attributes"]["valet.write"] for s in steps]
    assert [p["action"] for p in plans] == ["execute", "reuse", "execute"]
    assert plans[1]["original_step_id"] == steps[0]["id"]
    assert json.loads(fake_llm.requests[2].messages[-1]["content"])["reused"] is True
    assert plans[2]["before"].items() <= plans[0]["actual"].items()
    assert plans[2]["expected"] == hashlib.sha256("乙\n".encode()).hexdigest()
    assert plans[2]["expected"] == plans[2]["actual"]["sha256"]

    fake_llm.script(call("read_file", {"path": path}), write(path, "乙\n", "correct"), text("好"))
    await send(client, sid, "请主动再写一次")
    assert len(calls) == 3
    assert (await receipts(client, sid))[-1]["state"] == "written"


async def test_replace_reuses_receipt_even_when_old_text_gone(
    client, fake_llm, monkeypatch, tmp_path
):
    sid = await new_session(client)
    path = tmp_path / "workspaces" / "names.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes("甲\r\n".encode("gbk"))
    calls = count_executions(monkeypatch, ReplaceInFile)
    args = {"path": "names.txt", "old_string": "甲", "new_string": "乙"}
    fake_llm.script(
        call("read_file", {"path": "names.txt"}),
        call("str_replace", args, "one"), call("str_replace", args, "two"), text("好"),
    )
    await send(client, sid, "只改一次")
    assert calls == ["names.txt"]
    assert path.read_bytes() == "乙\r\n".encode()
    rows = await receipts(client, sid)
    assert [r["state"] for r in rows] == ["written", "reused"]
    path.unlink()
    assert all(r["state"] == "changed" for r in await receipts(client, sid))


@pytest.mark.parametrize("value", ["初稿", "修改稿"])
async def test_external_edits_prevent_blind_overwrites(
    client, fake_llm, monkeypatch, tmp_path, value
):
    sid = await new_session(client)
    calls = count_executions(monkeypatch, WriteFile)
    path = tmp_path / "workspaces" / "note.txt"

    def edit_then_retry(_):
        path.write_text("用户手改")
        return write("note.txt", value, "b")

    fake_llm.script(write("note.txt", "初稿", "a"), edit_then_retry, text("停止"))
    await send(client, sid, "写说明")
    assert path.read_text() == "用户手改"
    assert calls == ["note.txt"]
    assert [r["state"] for r in await receipts(client, sid)] == ["changed", "not_written"]


async def test_cancel_after_write_requires_rechecking_before_new_write(
    client, fake_llm, monkeypatch, tmp_path
):
    sid = await new_session(client)
    path = tmp_path / "workspaces" / "test.txt"
    wrote = asyncio.Event()
    original = WriteFile.run

    async def hold_first_receipt(self, args, ctx):
        result = await original(self, args, ctx)
        if not wrote.is_set():
            wrote.set()
            await asyncio.Event().wait()
        return result

    monkeypatch.setattr(WriteFile, "run", hold_first_receipt)
    fake_llm.script(write("test.txt", "一", "one"))
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        task = group.create_task(send(client, sid, "写说明"))
        await wrote.wait()
        first, = await receipts(client, sid)
        stop = await client.post(f"/api/runs/{first['run_id']}/cancel")
        assert stop.raise_for_status().json()["cancelled"]
    assert finished_run(task.result())["status"] == "cancelled"
    assert path.read_text() == "一"
    assert (await receipts(client, sid))[0]["state"] == "uncertain"

    calls = count_executions(monkeypatch, WriteFile)
    fake_llm.script(
        write("test.txt", "二", "retry"), call("read_file", {"path": "test.txt"}),
        write("test.txt", "二", "correct"), text("好"),
    )
    await send(client, sid, "核对后再改为二")
    assert calls == ["test.txt"]
    assert path.read_text() == "二"
    assert [r["state"] for r in await receipts(client, sid)] == [
        "uncertain", "not_written", "written",
    ]


async def test_review_does_not_follow_link_or_read_secrets(
    client, fake_llm, monkeypatch, tmp_path
):
    sid = await new_session(client)
    workspace = tmp_path / "workspaces"
    workspace.mkdir(exist_ok=True)
    secret = workspace / ".env.local"
    secret.write_text("测试保护内容")
    linked = workspace / "out.txt"
    fake_llm.script(write("out.txt", "初稿", "a"), text("结束"))
    await send(client, sid, "写说明")
    linked.unlink()
    linked.symlink_to(secret)
    original = Path.open
    reads = []

    def track(self, *args, **kwargs):
        if self.resolve() == secret.resolve():
            reads.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track)
    rows = await receipts(client, sid)
    assert rows[0]["state"] == "uncertain"
    assert not reads


async def test_read_version_stale_after_external_edit_in_new_request(
    client, fake_llm, monkeypatch, tmp_path
):
    sid = await new_session(client)
    path = tmp_path / "workspaces" / "note.txt"
    fake_llm.script(write("note.txt", "初稿", "a"), text("好"))
    await send(client, sid, "创建")

    def change_after_read(_):
        path.write_text("手改")
        return write("note.txt", "计划", "b")

    calls = count_executions(monkeypatch, WriteFile)
    fake_llm.script(
        call("read_file", {"path": "note.txt", "limit": 1}), change_after_read, text("停止")
    )
    await send(client, sid, "读取后写入")
    assert not calls and path.read_text() == "手改"
    assert (await receipts(client, sid))[-1]["state"] == "not_written"


async def test_external_edit_during_step_registration_is_not_overwritten(
    client, fake_llm, monkeypatch, tmp_path
):
    sid = await new_session(client)
    path = tmp_path / "workspaces" / "note.txt"
    start = TraceRecorder.start

    async def edit(self, *args, **kwargs):
        step = await start(self, *args, **kwargs)
        if step.name == "write_file":
            path.write_text("外部修改")
        return step

    monkeypatch.setattr(TraceRecorder, "start", edit)
    calls = count_executions(monkeypatch, WriteFile)
    fake_llm.script(write("note.txt", "初稿", "first"), text("结束"))
    await send(client, sid, "创建")
    assert not calls and path.read_text() == "外部修改"
    assert (await receipts(client, sid))[-1]["state"] == "not_written"


async def test_explicit_follow_up_in_same_run_can_repeat_write(client, fake_llm, monkeypatch):
    sid = await new_session(client)
    calls = count_executions(monkeypatch, WriteFile)
    start, release = asyncio.Event(), asyncio.Event()
    run = WriteFile.run

    async def hold(self, args, ctx):
        result = await run(self, args, ctx)
        start.set()
        await release.wait()
        return result

    monkeypatch.setattr(WriteFile, "run", hold)
    fake_llm.script(write("note.txt", "初稿", "a"), write("note.txt", "初稿", "b"), text("完成"))
    async with asyncio.TaskGroup() as group, asyncio.timeout(5):
        group.create_task(send(client, sid, "写一份初稿"))
        await start.wait()
        r = await client.post(f"/api/sessions/{sid}/messages", json={"content": "原样再写一次"})
        assert r.raise_for_status().json()["queued"]
        release.set()

    assert calls == ["note.txt", "note.txt"]
    rows = await receipts(client, sid)
    assert rows[0]["run_id"] == rows[1]["run_id"]


@pytest.mark.parametrize("failure", [TimeoutError, RuntimeError])
async def test_failed_receipt_cannot_be_retried_by_changing_call_id(
    client, fake_llm, monkeypatch, failure
):
    sid = await new_session(client)
    calls = count_executions(monkeypatch, WriteFile)
    original = WriteFile.run

    async def fail_after_writing(self, args, ctx):
        await original(self, args, ctx)
        raise failure("回执丢失")

    monkeypatch.setattr(WriteFile, "run", fail_after_writing)
    fake_llm.script(write("out.txt", "甲", "a"), write("out.txt", "甲", "b"), text("停止"))
    await send(client, sid, "只写一次")
    assert calls == ["out.txt"]
    assert [r["state"] for r in await receipts(client, sid)] == ["uncertain", "not_written"]


async def test_authorized_outside_write_never_causes_extra_reads(
    client, fake_llm, monkeypatch, tmp_path
):
    sid = await new_session(client)
    outside = tmp_path / "outside.txt"
    outside.write_text("旧稿")
    original, reads = Path.open, []

    def observe(self, mode="r", *args, **kwargs):
        if self == outside and "r" in mode:
            reads.append(mode)
        return original(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", observe)
    fake_llm.script(
        call("read_file", {"path": str(outside)}), write(str(outside), "新稿", "b"), text("结束")
    )
    response = await client.post(
        f"/api/sessions/{sid}/messages", json={"content": "改稿", "permission_mode": "full"}
    )
    response.raise_for_status()
    assert (await receipts(client, sid))[0]["state"] == "uncertain"
    assert reads == ["r"]
    assert outside.read_text() == "新稿"


@pytest.mark.parametrize("choice", ["once", "session", "reject", "changed", "unread"])
async def test_approval_resumes_only_the_read_version(
    client, fake_llm, tmp_path, monkeypatch, choice
):
    path = tmp_path / "review.md"
    path.write_text("旧稿")
    writes = count_executions(monkeypatch, WriteFile)
    sid = await new_session(client)
    if choice != "unread":
        fake_llm.script(call("read_file", {"path": str(path)}, "read"))
    fake_llm.script(write(str(path), "新稿", "write"), text("结束"))

    async def decide(events, expected, action):
        card = next(data for event, data in events if event == "confirmation.required")
        assert card["action"] == expected
        response = await client.post(
            f"/api/runs/{card['run_id']}/confirm",
            json={"tool_call_id": card["tool_call_id"], "step_id": card["step_id"],
                  "choice": action},
        )
        return parse_sse(response.raise_for_status().text)

    initial = await send(client, sid, "先读再改")
    pending = initial if choice == "unread" else await decide(initial, "read", "once")
    assert not writes
    if choice == "changed":
        path.write_text("其他人更新后的文件")
    action = choice if choice in {"reject", "session"} else "once"
    result = await decide(pending, "write", action)
    assert finished_run(result)["status"] == "completed"
    if choice in {"once", "session"}:
        assert writes == [str(path)]
        assert path.read_text() == "新稿"
        assert (await receipts(client, sid))[0]["state"] == "uncertain"
    else:
        assert not writes
        assert path.read_text() == ("其他人更新后的文件" if choice == "changed" else "旧稿")
