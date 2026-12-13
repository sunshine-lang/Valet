"""消息收件回执。重试同一请求不会开始第二轮，也不会让审批或插话丢失。"""

import asyncio
import base64
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from conftest import FakeLLM, call, finished_run, new_session, parse_sse, text

from agent_api.config import Settings
from agent_api.main import create_app
from agent_api.tools.probes import Calculator


def attachment(raw=b"receipt-42"):
    return {
        "name": "note.txt",
        "media_type": "text/plain",
        "data_base64": base64.b64encode(raw).decode(),
    }


def payload():
    return {
        "client_message_id": str(uuid4()),
        "content": "按附件整理",
        "attachments": [attachment()],
        "skills": ["write-output"],
        "permission_mode": "ask",
    }


def started(response):
    events = parse_sse(response.raise_for_status().text)
    return next(data for event, data in events if event == "run.started")


async def test_same_submission_has_one_session_run_message_and_file(client, fake_llm):
    create = {"client_session_id": str(uuid4())}
    first = (await client.post("/api/sessions", json=create)).raise_for_status().json()
    again = (await client.post("/api/sessions", json=create)).raise_for_status().json()
    assert first["id"] == again["id"]
    assert len((await client.get("/api/sessions")).json()) == 1
    url = f"/api/sessions/{first['id']}"
    body = payload()
    fake_llm.script(text("完成"))
    replies = await asyncio.gather(*(client.post(url + "/messages", json=body) for _ in range(3)))
    streams = [r for r in replies if "text/event-stream" in r.headers["content-type"]]
    assert len(streams) == 1
    start = started(streams[0])
    assert start["user_message"]["client_message_id"] == body["client_message_id"]
    assert finished_run(parse_sse(streams[0].text))["status"] == "completed"
    # 同一请求还可能在原运行结束后重发。
    replies.append(await client.post(url + "/messages", json=body))
    for reply in replies:
        if reply is streams[0]:
            continue
        receipt = reply.raise_for_status().json()
        assert receipt["accepted"] and receipt["state"] == "submitted"
        assert receipt["message_id"] == start["user_message"]["id"]
        assert receipt["run_id"] == start["run"]["id"]
    assert len(fake_llm.requests) == 1
    detail = (await client.get(url)).json()
    assert len(detail["runs"]) == 1
    assert len([m for m in detail["messages"] if m["role"] == "user"]) == 1
    # 同一句话主动再发一次，仍是新的请求。
    other = await client.post(url + "/messages", json={**body, "client_message_id": str(uuid4())})
    assert started(other)["run"]["id"] != start["run"]["id"]
    assert len(fake_llm.requests) == 2


async def test_conflicting_reuse_does_not_change_a_pending_approval(client, fake_llm):
    url = f"/api/sessions/{await new_session(client)}"
    body = payload()
    fake_llm.script(call("send_notification", {"recipient": "甲", "message": "提醒"}, "notify"))
    original = await client.post(url + "/messages", json=body)
    waiting = finished_run(parse_sse(original.text))
    assert waiting["status"] == "awaiting_confirmation"
    before = (await client.get(url)).json()
    same = await client.post(url + "/messages", json=body)
    assert same.raise_for_status().json()["run_id"] == waiting["id"]
    for change in (
        {"content": "其他要求"},
        {"attachments": [attachment(b"receipt-43")]},
        {"skills": ["read-uploads"]},
        {"permission_mode": "full"},
    ):
        conflict = await client.post(url + "/messages", json={**body, **change})
        assert conflict.status_code == 409, change
    after = (await client.get(url)).json()
    assert after["pending_confirmation"] == before["pending_confirmation"]
    assert after["session"]["permission_mode"] == "ask"
    assert len(after["runs"]) == len(fake_llm.requests) == 1
    files = (await client.get(url + "/files")).json()["files"]
    assert [f["name"] for f in files if f["zone"] == "uploads"] == ["note.txt"]


@asynccontextmanager
async def service(root, llm):
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{root / 'chat.db'}",
        workspace_root=str(root / "work"),
        user_skills_dir=str(root / "skills"),
        dashscope_api_key="test",
        mcp_stdio_server=None,
    )
    app = create_app(settings=settings, llm=llm)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


@pytest.mark.parametrize("action", ["continue", "discard", "delete"])
async def test_cancel_and_restart_preserve_input_until_user_decides(tmp_path, monkeypatch, action):
    entered = asyncio.Event()

    async def wait_for_cancel(self, args, ctx):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(Calculator, "run", wait_for_cancel)
    llm = FakeLLM()
    llm.script(call("calculator", {"expression": "3+4"}))
    async with service(tmp_path, llm) as client:
        sid = await new_session(client)
        url = f"/api/sessions/{sid}"
        first = {"client_message_id": str(uuid4()), "content": "先计算"}
        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            task = group.create_task(client.post(url + "/messages", json=first))
            await entered.wait()
            (run,) = (await client.get(url)).json()["runs"]
            retry = await client.post(url + "/messages", json=first)
            assert retry.raise_for_status().json()["run_id"] == run["id"]
            body = {**payload(), "target_run_id": run["id"]}
            receipt_url = f"{url}/inputs/{body['client_message_id']}"
            replies = await asyncio.gather(
                *(client.post(url + "/messages", json=body) for _ in range(2))
            )
            for reply in replies:
                receipt = reply.raise_for_status().json()
                assert receipt["accepted"] and receipt["queued"] and receipt["state"] == "pending"
                assert receipt["message_id"] is None and receipt["run_id"] == run["id"]
            assert (await client.get(receipt_url)).json() == receipt
            for op in ["continue", "discard"]:
                assert (await client.post(f"{receipt_url}/{op}")).status_code == 409
            cancel = await client.post(f"/api/runs/{run['id']}/cancel")
            assert cancel.json()["cancelled"]
        assert finished_run(parse_sse(task.result().text))["status"] == "cancelled"

    llm = FakeLLM()
    async with service(tmp_path, llm) as client:
        replay = await client.post(url + "/messages", json=body)
        assert replay.raise_for_status().json()["state"] == "pending"
        detail = (await client.get(url)).json()
        assert len(detail["runs"]) == 1 and not llm.requests
        (pending,) = detail["pending_inputs"]
        assert pending["client_message_id"] == body["client_message_id"]
        assert pending["content"] == body["content"] and pending["skill_names"] == body["skills"]
        (file,) = pending["attachments"]
        assert (await client.get(file["url"])).content == b"receipt-42"
        session_dir = tmp_path / "work" / ".valet" / "sessions" / sid
        assert [f.name for f in (session_dir / "uploads").iterdir()] == ["note.txt"]
        if action == "continue":
            llm.script(call("read_file", {"path": file["path"]}), text("已整理"))
            start = started(await client.post(receipt_url + "/continue"))
            assert start["run"]["id"] != run["id"]
            message = start["user_message"]
            assert message["client_message_id"] == body["client_message_id"]
            assert message["attachments"] == [file] and message["skill_names"] == body["skills"]
            assert "【本轮指定技能】" in llm.requests[0].messages[0]["content"]
            assert "receipt-42" in llm.requests[-1].messages[-1]["content"]
            repeated = (await client.post(receipt_url + "/continue")).raise_for_status().json()
            assert repeated["state"] == "submitted" and repeated["message_id"] == message["id"]
            assert repeated["original_run_id"] == run["id"]
            assert repeated["run_id"] == start["run"]["id"]
            assert len(llm.requests) == 2
        elif action == "discard":
            discarded = (await client.post(receipt_url + "/discard")).raise_for_status().json()
            assert discarded["state"] == "discarded" and discarded["message_id"] is None
            assert (await client.get(file["url"])).status_code == 404
            files = (await client.get(url + "/files")).json()["files"]
            assert not any(f["zone"] == "uploads" for f in files)
            assert (await client.post(receipt_url + "/continue")).status_code == 409
            assert not llm.requests
        if action != "delete":
            assert (await client.get(url)).json()["pending_inputs"] == []
        assert (await client.delete(url)).status_code == 204
        assert (await client.get(receipt_url)).status_code == 404
        assert not session_dir.exists()


async def test_late_input_is_bound_to_its_session_and_cannot_raise_permissions(client, fake_llm):
    url = f"/api/sessions/{await new_session(client)}"
    other = f"/api/sessions/{await new_session(client)}"
    fake_llm.script(text("完成"), text("继续"))
    first = await client.post(
        url + "/messages", json={"content": "原任务", "permission_mode": "ask"}
    )
    run = started(first)["run"]
    body = {**payload(), "target_run_id": run["id"], "permission_mode": "full"}
    assert (await client.post(other + "/messages", json=body)).status_code == 404
    receipt = (await client.post(url + "/messages", json=body)).raise_for_status().json()
    assert receipt["queued"] and not receipt["awaiting_response"]
    assert (await client.get(other + "/inputs/" + body["client_message_id"])).status_code == 404
    assert len(fake_llm.requests) == 1
    response = await client.post(f"{url}/inputs/{body['client_message_id']}/continue")
    assert started(response)["run"]["id"] != run["id"]
    assert (await client.get(url)).json()["session"]["permission_mode"] == "ask"


async def test_tightening_permissions_during_a_run_survives_cancel(client, fake_llm, monkeypatch):
    entered = asyncio.Event()

    async def wait(self, args, ctx):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(Calculator, "run", wait)
    url = f"/api/sessions/{await new_session(client)}"
    fake_llm.script(call("calculator", {"expression": "1+1"}))
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        first = {"content": "先算一下", "permission_mode": "full"}
        group.create_task(client.post(url + "/messages", json=first))
        await entered.wait()
        assert (await client.get(url)).json()["session"]["permission_mode"] == "full"
        receipt = (await client.post(url + "/messages", json=payload())).json()
        assert receipt["queued"]
        await client.post(f"/api/runs/{receipt['run_id']}/cancel")
    assert (await client.get(url)).json()["session"]["permission_mode"] == "ask"


async def test_targeted_input_arriving_during_approval_stays_pending(client, fake_llm):
    url = f"/api/sessions/{await new_session(client)}"
    fake_llm.script(call("send_notification", {"recipient": "甲", "message": "提醒"}))
    original = await client.post(url + "/messages", json=payload())
    run = finished_run(parse_sse(original.text))
    before = (await client.get(url)).json()
    assert run["status"] == "awaiting_confirmation"

    # 发送时仍在执行，附件传完才发现原运行已进入审批。
    extra = {**payload(), "permission_mode": "full", "target_run_id": run["id"]}
    for _ in range(2):
        response = (await client.post(url + "/messages", json=extra)).raise_for_status()
        assert response.headers["content-type"].startswith("application/json")
        receipt = response.json()
        assert receipt["state"] == "pending" and receipt["run_id"] == run["id"]
    detail = (await client.get(url)).json()
    assert detail["pending_confirmation"] == before["pending_confirmation"]
    assert len(detail["runs"]) == len(fake_llm.requests) == 1
    assert detail["session"]["permission_mode"] == "ask"
    (pending,) = detail["pending_inputs"]
    assert pending["client_message_id"] == extra["client_message_id"]

    # 只有用户明确发出的新消息才替换旧审批。未处理的补充不会跟过去。
    fake_llm.script(text("按新要求处理"))
    new = await client.post(
        url + "/messages", json={"content": "改为只读", "permission_mode": "ask"}
    )
    assert started(new)["run"]["id"] != run["id"]
    after = (await client.get(url)).json()
    assert after["runs"][0]["stop_reason"] == "superseded"
    assert after["pending_confirmation"] is None
    assert after["pending_inputs"] == detail["pending_inputs"]
