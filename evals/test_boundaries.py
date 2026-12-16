"""离线执行边界实验。XFAIL 表示预期未满足，采集或校验异常仍是测试失败。

从仓库根目录运行，PYTHONPATH=services/agent-api/src:services/agent-api/tests。
设置 VALET_BOUNDARY_RESULTS 可将本次观测覆盖写入指定 JSONL。
"""

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio
from agent_api.config import Settings
from agent_api.llm import LLMResult
from agent_api.tools import ToolRegistry
from agent_api.tools.files import ReadFile, WriteFile
from agent_api.tools.probes import Calculator
from probe_tools import SendNotification, SlowTask

# conftest 导入 main 时会创建默认 app。即使直接在开发目录运行也不读项目 .env。
with patch.dict(Settings.model_config, env_file=None):
    from agent_api.main import create_app
    from conftest import (
        FakeLLM,
        call,
        finished_run,
        new_session,
        parse_sse,
        run_steps,
        send,
        text,
    )

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def bench(tmp_path):
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'probe.db'}",
        workspace_root=str(tmp_path / "work"),
        user_skills_dir=str(tmp_path / "skills"),
        dashscope_api_key="offline",
        mcp_stdio_server=None,
    )
    llm = FakeLLM()
    tools = ToolRegistry(
        [Calculator(), ReadFile(), WriteFile(), SendNotification(), SlowTask()]
    )
    app = create_app(settings=settings, llm=llm, registry=tools)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c,
    ):
        config = {"enabled_tools": tools.names()}
        (await c.put("/api/agent-config", json=config)).raise_for_status()
        yield c, llm, await new_session(c)


@pytest.fixture(scope="module")
def record():
    rows = []

    def save(case, title, expected, observed, risk):
        passed = all(observed[key] == value for key, value in expected.items())
        row = {
            "id": case,
            "title": title,
            "expected": expected,
            "observed": observed,
            "pass": passed,
            "status": "pass" if passed else "risk",
            "risk": risk,
        }
        rows.append(json.dumps(row, ensure_ascii=False))
        print(rows[-1])
        if not passed and case in {"B02", "B03", "B05", "B06"}:
            pytest.xfail(f"{case} {risk}")
        assert passed, row

    yield save
    if destination := os.getenv("VALET_BOUNDARY_RESULTS"):
        Path(destination).write_text(
            "".join(line + "\n" for line in rows), encoding="utf-8"
        )


def batch(*calls):
    return LLMResult(
        tool_calls=[item.tool_calls[0] for item in calls], finish_reason="tool_calls"
    )


def receipts(llm):
    return [
        (m["tool_call_id"], json.loads(m["content"]))
        for m in llm.requests[-1].messages
        if m["role"] == "tool"
    ]


async def download(c, sid, path):
    return await c.get(f"/api/sessions/{sid}/files/content", params={"path": path})


async def test_b01_out_of_order(bench, monkeypatch, record):
    c, llm, sid = bench
    started, done = asyncio.Event(), asyncio.Event()
    calculate, order = Calculator.run, []

    async def controlled(self, args, ctx):
        first = args.expression == "3+4"
        if first:
            started.set()
        await asyncio.wait_for((done if first else started).wait(), 3)
        result = await calculate(self, args, ctx)
        order.append(result["result"])
        done.set()
        return result

    monkeypatch.setattr(Calculator, "run", controlled)
    llm.script(
        batch(
            call("calculator", {"expression": "3+4"}, "a"),
            call("calculator", {"expression": "6*7"}, "b"),
        ),
        text("结束"),
    )
    run = finished_run(await send(c, sid, "分别计算 3+4 和 6*7"))
    steps = await run_steps(c, run["id"])
    assert run["status"] == "completed" and len(llm.requests) == 2
    expected = [["a", 7], ["b", 42]]
    record(
        "B01",
        "独立计算逆序结束",
        {
            "finish_order": [42, 7],
            "model": expected,
            "trace": expected,
        },
        {
            "finish_order": order,
            "model": [[key, data.get("result")] for key, data in receipts(llm)],
            "trace": [
                [
                    s["attributes"]["gen_ai.tool.call.id"],
                    (s["output"] or {}).get("result"),
                ]
                for s in steps
                if s["type"] == "tool_call"
            ],
        },
        "独立任务应能重叠执行，且回填结果与调用标识一一对应。",
    )


async def test_b02_write_then_read(bench, monkeypatch, record):
    c, llm, sid = bench
    path = "/outputs/pair.txt"
    write, read = WriteFile.run, ReadFile.run
    read_finished = asyncio.Event()

    async def delayed_write(self, args, ctx):
        # 只改变调度顺序。若以后串行执行，等待到期后允许正常写入。
        try:
            await asyncio.wait_for(read_finished.wait(), 3)
        except TimeoutError:
            pass
        return await write(self, args, ctx)

    async def signal_read(self, args, ctx):
        try:
            return await read(self, args, ctx)
        finally:
            read_finished.set()

    async def sample(session):
        llm.script(
            batch(
                call("write_file", {"path": path, "content": "ok"}, "w"),
                call("read_file", {"path": path}, "r"),
            ),
            text("结束"),
        )
        run = finished_run(await send(c, session, "先写入 ok，再读回核对"))
        data = dict(receipts(llm))["r"]
        file = (await download(c, session, path)).raise_for_status()
        return {
            "run": run["status"],
            "read": data.get("content", data.get("error")),
            "file": file.text,
        }

    normal = await sample(sid)
    monkeypatch.setattr(WriteFile, "run", delayed_write)
    monkeypatch.setattr(ReadFile, "run", signal_read)
    delayed = await sample(await new_session(c))
    expected = {"run": "completed", "read": "ok", "file": "ok"}
    record(
        "B02",
        "同一批次先写后读",
        {"normal": expected, "delayed": expected},
        {"normal": normal, "delayed": delayed},
        "同批工具没有依赖顺序保证。延迟写入时可能提前读取，依赖操作应拆轮。",
    )


async def test_b03_duplicate_id(bench, monkeypatch, record):
    c, llm, sid = bench
    path = "/outputs/once.txt"
    write, committed = WriteFile.run, []

    async def counted(self, args, ctx):
        result = await write(self, args, ctx)
        committed.append(result["bytes"])
        return result

    monkeypatch.setattr(WriteFile, "run", counted)
    action = call("write_file", {"path": path, "content": "ok"}, "same")
    llm.script(batch(action, action), text("结束"))
    run = finished_run(await send(c, sid, "只写入一次"))
    steps = await run_steps(c, run["id"])
    file = (await download(c, sid, path)).raise_for_status()
    assert file.content == b"ok"
    record(
        "B03",
        "单批重复调用标识",
        {"committed_writes": 1},
        {
            "committed_writes": len(committed),
            "bytes_per_write": committed,
            "tool_step_ids": [
                s["attributes"]["gen_ai.tool.call.id"]
                for s in steps
                if s["type"] == "tool_call"
            ],
            "receipt_ids": [key for key, _ in receipts(llm)],
            "run": run["status"],
            "file": file.text,
        },
        "最终内容相同仍可能发生多次写入。执行前应校验同批调用标识唯一。",
    )


async def test_b04_rejected_then_requested_again(bench, monkeypatch, record):
    c, llm, sid = bench
    calls = []

    async def local_counter(self, args, ctx):
        calls.append(1)
        return {"count": len(calls)}

    monkeypatch.setattr(SendNotification, "run", local_counter)
    args = {"recipient": "测试者", "message": "提醒"}
    llm.script(
        call("send_notification", args, "a"),
        call("send_notification", args, "b"),
        text("停止"),
    )
    run = finished_run(await send(c, sid, "发出提醒前请求批准"))
    assert run["status"] == "awaiting_confirmation"
    decisions = []
    for key in ("a", "b"):
        if run["status"] != "awaiting_confirmation":
            break
        response = await c.post(
            f"/api/runs/{run['id']}/confirm",
            json={"tool_call_id": key, "choice": "reject"},
        )
        run = finished_run(parse_sse(response.raise_for_status().text))
        decisions.append(key)
    steps = await run_steps(c, run["id"])
    assert len(llm.requests) == 3
    record(
        "B04",
        "拒绝后同参再请求",
        {"executions": 0, "run": "completed"},
        {
            "executions": len(calls),
            "run": run["status"],
            "rejected_ids": decisions,
            "cards": [
                s["status"] for s in steps if s["name"] == "confirmation_required"
            ],
            "model_errors": [r.get("error") for _, r in receipts(llm)],
        },
        "拒绝应阻止实际执行。再次请求可能反复弹出审批，需单独衡量。",
    )


async def test_b05_cancel_after_write(bench, monkeypatch, record):
    c, llm, sid = bench
    path = "/outputs/cancel.txt"
    write, written = WriteFile.run, asyncio.Event()

    async def hold_receipt(self, args, ctx):
        await write(self, args, ctx)
        written.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(WriteFile, "run", hold_receipt)
    llm.script(call("write_file", {"path": path, "content": "ok"}, "w"), text("结束"))
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        task = group.create_task(send(c, sid, "写入文件"))
        await written.wait()
        detail = (await c.get(f"/api/sessions/{sid}")).json()
        run_id = detail["runs"][0]["id"]
        assert (await c.post(f"/api/runs/{run_id}/cancel")).json()["cancelled"]
    run = finished_run(task.result())
    steps = await run_steps(c, run_id)
    (step,) = [s for s in steps if s["type"] == "tool_call"]
    assert run["status"] == "cancelled"
    file = await download(c, sid, path)
    assert file.status_code == 404 or (
        file.status_code == 200 and file.content == b"ok"
    )
    await send(c, sid, "上轮发生了什么？")
    record(
        "B05",
        "写入完成、回执返回前取消",
        {"unreported_write": False},
        {
            "unreported_write": file.status_code == 200 and step["output"] is None,
            "run": run["status"],
            "step": step["status"],
            "download_http": file.status_code,
            "bytes": len(file.content) if file.status_code == 200 else 0,
            "next_model_errors": [r.get("error") for _, r in receipts(llm)],
        },
        "取消不会自动回滚。写入已生效却缺少回执时，应先核对文件再决定是否重试。",
    )


async def test_b06_two_corrections_at_step_limit(bench, monkeypatch, record):
    c, llm, sid = bench
    entered, resume = asyncio.Event(), asyncio.Event()

    async def pause(self, args, ctx):
        entered.set()
        await resume.wait()
        return {"done": True}

    monkeypatch.setattr(SlowTask, "run", pause)
    config = {"enabled_tools": ["slow_task"], "max_steps": 1}
    (await c.put("/api/agent-config", json=config)).raise_for_status()
    llm.script(call("slow_task", {"seconds": 0}, "s"), text("收尾"))
    changes = ["改为三行", "以最后要求为准，改为两行"]
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        task = group.create_task(send(c, sid, "写一段摘要"))
        await entered.wait()
        for change in changes:
            reply = await c.post(
                f"/api/sessions/{sid}/messages", json={"content": change}
            )
            assert reply.raise_for_status().json()["queued"]
        resume.set()
    run = finished_run(task.result())
    assert run["stop_reason"] == "max_steps"
    detail = (await c.get(f"/api/sessions/{sid}")).json()
    record(
        "B06",
        "连续两条插话遇到步数上限",
        {"persisted": changes, "final_tools": 0},
        {
            "queued": changes,
            "run": run["status"],
            "stop": run["stop_reason"],
            "persisted": [
                m["content"] for m in detail["messages"] if m["role"] == "user"
            ][1:],
            "final_users": [
                m["content"] for m in llm.requests[-1].messages if m["role"] == "user"
            ],
            "final_tools": len(llm.requests[-1].tools),
        },
        "已确认排队的插话可能丢失。应先保存全部输入，再单独标记是否已处理。",
    )
