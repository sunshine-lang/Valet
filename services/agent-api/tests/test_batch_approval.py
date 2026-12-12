"""同一批次的工具编号只对应一项动作。授权只对当前这张卡有效。"""

import asyncio
from uuid import UUID, uuid4

import pytest
from conftest import call, finished_run, new_session, parse_sse, run_steps, send, text
from probe_tools import SendNotification

from agent_api.agent.batches import ToolCallConflict, normalize_calls
from agent_api.db import Database
from agent_api.llm import LLMResult, ToolCall
from agent_api.models import Message
from agent_api.tools import default_registry
from agent_api.tools.files import WriteFile


def batch(*replies):
    return LLMResult(tool_calls=[r.tool_calls[0] for r in replies], finish_reason="tool_calls")


def notify(recipient):
    return call("send_notification", {"recipient": recipient, "message": "测试"}, "same")


def card(events):
    return next(d for n, d in events if n == "confirmation.required")


def test_normalize_only_repeated_ids_in_one_response():
    first = ToolCall("x", "read_file", '{"path":"a"}')
    second = ToolCall("y", "read_file", first.arguments)
    explicit = ToolCall("x", "read_file", '{"column":0,"path":"a","offset":1,"limit":2000}')
    malformed = ToolCall("z", "calculator", "{")
    registry = default_registry()
    assert normalize_calls([first, second, explicit, malformed], registry) == [
        first, second, malformed,
    ]
    changed = ToolCall("x", "read_file", '{"path":"b"}')
    assert normalize_calls([changed], registry) == [changed]


@pytest.mark.parametrize(("name", "raw"), [
    ("missing_tool", "{}"),
    ("read_file", '{"path":"a","path":"b"}'),
    ("read_file", '{"path":"x","unknown":true}'),
    ("read_file", '{"path":"a","offset":0}'),
    ("write_file", '{"path":"a"}'),
    ("calculator", "{"),
])
def test_cannot_merge_unverifiable_duplicates(name, raw):
    tool = ToolCall("same", name, raw)
    with pytest.raises(ToolCallConflict):
        normalize_calls([tool, tool], default_registry())


@pytest.mark.parametrize("other", [
    ToolCall("id", "read_file", '{"path":"a"}'),
    ToolCall("id", "write_file", '{"path":"b","content":"ok"}'),
    ToolCall("id", "write_file", '{"path":"a","content":"ok "}'),
    ToolCall("id", "write_file", '{"path":"a","content":"ok\\n"}'),
])
def test_different_tool_path_or_exact_text_is_a_conflict(other):
    first = ToolCall("id", "write_file", '{"path":"a","content":"ok"}')
    with pytest.raises(ToolCallConflict):
        normalize_calls([first, other], default_registry())


async def test_single_write_and_receipt_with_raw_trace(client, fake_llm, monkeypatch):
    writes = []
    write = WriteFile.run

    async def counted(self, args, ctx):
        result = await write(self, args, ctx)
        writes.append(args.content)
        return result

    monkeypatch.setattr(WriteFile, "run", counted)
    sid = await new_session(client)
    path = "/outputs/sample.txt"
    first = call("write_file", {"path": path, "content": "ok \n"}, "w")
    other = call("write_file", {"content": "ok \n", "path": path}, "w")
    fake_llm.script(batch(first, first, other), text("完成"))
    run = finished_run(await send(client, sid, "只写一次"))
    assert run["status"] == "completed" and writes == ["ok \n"]
    steps = await run_steps(client, run["id"])
    assert len(steps[0]["output"]["tool_calls"]) == 3
    assert len([s for s in steps if s["type"] == "tool_call"]) == 1
    history = (await client.get(f"/api/sessions/{sid}")).json()["messages"]
    for seq in (history, fake_llm.requests[-1].messages):
        assert [len(m["tool_calls"]) for m in seq if m.get("tool_calls")] == [1]
        assert [m["tool_call_id"] for m in seq if m["role"] == "tool"] == ["w"]


async def test_approval_conflict_blocks_even_earlier_write(client, fake_llm):
    sid = await new_session(client)
    path = "/outputs/surprise.txt"
    prefix = call("write_file", {"path": path, "content": "no"}, "first")
    fake_llm.script(batch(prefix, notify("甲"), notify("乙")))
    events = await send(client, sid, "测试")
    run = finished_run(events)
    assert (run["status"], run["stop_reason"]) == ("failed", "tool_call_conflict")
    assert all(n != "confirmation.required" for n, _ in events)
    detail = (await client.get(f"/api/sessions/{sid}")).json()
    assert not detail["pending_confirmation"]
    assert [m["role"] for m in detail["messages"]] == ["user"]
    assert not any(s["type"] == "tool_call" for s in await run_steps(client, run["id"]))
    file = await client.get(f"/api/sessions/{sid}/files/content", params={"path": path})
    assert file.status_code == 404


@pytest.fixture
def sent(monkeypatch):
    recipients = []

    async def count(self, args, ctx):
        recipients.append(args.recipient)
        return {"test": True}

    monkeypatch.setattr(SendNotification, "run", count)
    return recipients


@pytest.mark.parametrize("choice", ["once", "reject"])
async def test_identical_requests_share_one_decision(client, fake_llm, sent, choice):
    fake_llm.script(batch(notify("甲"), notify("甲")), text("结束"))
    events = await send(client, await new_session(client), "测试")
    url = f"/api/runs/{finished_run(events)['id']}/confirm"
    body = {"step_id": card(events)["step_id"], "tool_call_id": "same", "choice": choice}
    a, b = await asyncio.gather(client.post(url, json=body), client.post(url, json=body))
    assert sorted([a.status_code, b.status_code]) == [200, 409]
    assert sent == (["甲"] if choice == "once" else [])
    assert len(fake_llm.requests) == 2


async def test_rejection_covers_retries_but_not_changed_arguments(client, fake_llm, sent):
    # 先重复同一项，参数重排并显式传入默认渠道，再改为不同的接收者。
    again = call("send_notification", {"message": "测试", "channel": "im", "recipient": "甲"}, "b")
    fake_llm.script(notify("甲"), again, notify("乙"), text("结束"))
    sid = await new_session(client)
    events = await send(client, sid, "测试")
    rid = finished_run(events)["id"]
    url = f"/api/runs/{rid}/confirm"
    deny = {"tool_call_id": "same", "step_id": card(events)["step_id"], "choice": "reject"}
    rejected = await client.post(url, json=deny)
    current = card(parse_sse(rejected.raise_for_status().text))
    assert current["arguments"]["recipient"] == "乙"
    assert current["step_id"] != deny["step_id"] and not sent
    cards = [s for s in await run_steps(client, rid) if s["name"] == "confirmation_required"]
    assert [c["status"] for c in cards] == ["rejected", "pending"]
    receipts = [m for m in fake_llm.requests[-1].messages if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in receipts] == ["same", "b"]
    assert all("rejected_by_user" in m["content"] for m in receipts)
    allow = {**deny, "step_id": current["step_id"], "choice": "once"}
    response = await client.post(url, json=allow)
    assert finished_run(parse_sse(response.raise_for_status().text))["status"] == "completed"
    assert sent == ["乙"]
    # 用户新发的一轮仍可再次请求同一项，不受上一轮拒绝影响。
    fake_llm.script(notify("甲"))
    new = await send(client, sid, "这次请重新询问")
    assert card(new)["arguments"]["recipient"] == "甲"


async def test_reused_tool_id_requires_exact_current_card(client, fake_llm, sent):
    fake_llm.script(notify("甲"), notify("乙"), text("结束"))
    sid = await new_session(client)
    events = await send(client, sid, "测试")
    url = f"/api/runs/{finished_run(events)['id']}/confirm"
    legacy = {"tool_call_id": "same", "approved": True}
    old = {**legacy, "step_id": card(events)["step_id"]}
    # 首张卡可以兼容旧客户端。同一次运行的下一张卡复用了工具编号。
    response = await client.post(url, json=legacy)
    next_card = card(parse_sse(response.raise_for_status().text))
    assert next_card["step_id"] != old["step_id"]
    assert sent == ["甲"]
    current = {**legacy, "step_id": next_card["step_id"]}
    for invalid in (
        old, legacy, {**current, "step_id": str(uuid4())}, {**current, "tool_call_id": "other"}
    ):
        assert (await client.post(url, json=invalid)).status_code == 409
    detail = (await client.get(f"/api/sessions/{sid}")).json()
    assert detail["pending_confirmation"] == next_card
    assert sent == ["甲"]
    response = await client.post(url, json=current)
    assert finished_run(parse_sse(response.raise_for_status().text))["status"] == "completed"
    assert sent == ["甲", "乙"]


@pytest.mark.parametrize("change", ["duplicate", "replaced"])
async def test_legacy_pending_batch_rechecked_on_resume(client, fake_llm, tmp_path, sent, change):
    fake_llm.script(notify("甲"))
    sid = await new_session(client)
    events = await send(client, sid, "测试")
    url = f"/api/runs/{finished_run(events)['id']}/confirm"
    detail = (await client.get(f"/api/sessions/{sid}")).json()
    # 模拟升级前已经保存的冲突调用，不能在恢复时用同一张卡授权两次。
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    try:
        async with db.sessionmaker() as session:
            assistant = await session.get(Message, UUID(detail["messages"][-1]["id"]))
            prefix = assistant.tool_calls if change == "duplicate" else []
            assistant.tool_calls = [*prefix, notify("乙").tool_calls[0].to_dict()]
            await session.commit()
    finally:
        await db.dispose()
    body = {"step_id": card(events)["step_id"], "tool_call_id": "same", "choice": "once"}
    response = await client.post(url, json=body)
    run = finished_run(parse_sse(response.raise_for_status().text))
    assert (run["status"], run["stop_reason"]) == ("failed", "tool_call_conflict")
    assert sent == []
