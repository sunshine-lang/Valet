import asyncio
import shlex
import sys

from conftest import call, finished_run, new_session, parse_sse, run_steps, send, text

from agent_api.models import AgentConfig


def command(source):
    return shlex.join([sys.executable, "-c", source])


async def test_registered_tools_and_real_command_to_file_pipeline(client, fake_llm):
    listed = (await client.get("/api/tools")).json()
    expected = {"glob", "grep", "web_fetch", "exec_command", "process"}
    assert expected <= {item["name"] for item in listed}
    assert len(listed) == 18  # 15 个正式工具，加 3 个测试探针。
    fake_llm.script(
        call(
            "exec_command",
            {
                "command": command(
                    "from pathlib import Path; "
                    "Path('result.txt').write_text('first\\n任务完成\\nlast')"
                ),
                "cwd": "/outputs",
            },
        ),
        call("grep", {"path": "/outputs", "pattern": "任务完成"}, "search"),
        call("read_file", {"path": "/outputs/result.txt", "offset": 2, "limit": 1}, "read"),
        text("已经核验输出文件"),
    )
    sid = await new_session(client)
    response = await client.post(
        f"/api/sessions/{sid}/messages",
        json={
            "content": "生成并检查文本",
            "permission_mode": "full",
        },
    )
    events = parse_sse(response.text)
    run = finished_run(events)
    assert run["status"] == "completed"
    steps = [item for item in await run_steps(client, run["id"]) if item["type"] == "tool_call"]
    assert steps[0]["output"]["exit_code"] == 0
    assert steps[1]["output"]["matches"][0]["line_number"] == 2
    assert steps[2]["output"]["content"] == "任务完成\n"
    names = {item["function"]["name"] for item in fake_llm.requests[0].tools}
    assert expected <= names


async def test_command_confirmation_precedes_execution_and_rejection(client, fake_llm):
    fake_llm.script(call("exec_command", {"command": "printf must-not-run"}), text("已取消"))
    sid = await new_session(client)
    events = await send(client, sid, "执行命令")
    run = finished_run(events)
    assert run["status"] == "awaiting_confirmation"
    pending = next(data for name, data in events if name == "confirmation.required")
    assert pending["action"] == "command"
    manager = client._transport.app.state.runs.runner.processes
    assert not manager._records
    response = await client.post(
        f"/api/runs/{run['id']}/confirm",
        json={"tool_call_id": pending["tool_call_id"], "choice": "reject"},
    )
    assert finished_run(parse_sse(response.text))["status"] == "completed"
    assert not manager._records


async def test_command_once_confirmation_allows_outside_cwd(client, fake_llm, tmp_path):
    fake_llm.script(
        call(
            "exec_command",
            {
                "command": command("import os; print(os.getcwd())"),
                "cwd": str(tmp_path),
            },
        ),
        text("完成"),
    )
    sid = await new_session(client)
    events = await send(client, sid, "在指定目录运行命令")
    run = finished_run(events)
    response = await client.post(
        f"/api/runs/{run['id']}/confirm",
        json={
            "tool_call_id": "call_1",
            "choice": "once",
        },
    )
    run = finished_run(parse_sse(response.text))
    assert run["status"] == "completed"
    steps = await run_steps(client, run["id"])
    result = next(item["output"] for item in steps if item["type"] == "tool_call")
    assert result["exit_code"] == 0 and str(tmp_path.resolve()) in result["stdout"]


async def test_cancel_run_closes_real_process_and_tool_step(client, fake_llm, monkeypatch):
    manager = client._transport.app.state.runs.runner.processes
    started = asyncio.Event()
    original = manager.start

    async def start(*args, **kwargs):
        item = await original(*args, **kwargs)
        started.set()
        return item

    monkeypatch.setattr(manager, "start", start)
    fake_llm.script(
        call(
            "exec_command",
            {
                "command": command("import time; time.sleep(30)"),
                "yield_time_ms": 10000,
            },
        )
    )
    sid = await new_session(client)
    request = asyncio.create_task(
        client.post(
            f"/api/sessions/{sid}/messages",
            json={
                "content": "运行然后取消",
                "permission_mode": "full",
            },
        )
    )
    await asyncio.wait_for(started.wait(), 2)
    record = next(iter(manager._records.values()))
    response = await client.post(f"/api/runs/{record.run_id}/cancel")
    assert response.json()["cancelled"]
    run = finished_run(parse_sse((await request).text))
    assert run["status"] == "cancelled"
    assert record.done.is_set() and record.process.returncode is not None
    steps = await run_steps(client, run["id"])
    tool = next(item for item in steps if item["type"] == "tool_call")
    assert tool["status"] == "cancelled" and tool["ended_at"] is not None
    assert not any(item["status"] == "running" for item in steps)


async def test_delete_session_stops_background_command_and_cleans_files(client, fake_llm):
    fake_llm.script(
        call(
            "exec_command",
            {
                "command": command("import time; time.sleep(30)"),
                "yield_time_ms": 0,
            },
        ),
        text("进程已启动"),
    )
    sid = await new_session(client)
    response = await client.post(
        f"/api/sessions/{sid}/messages",
        json={
            "content": "启动后台任务",
            "permission_mode": "full",
        },
    )
    assert finished_run(parse_sse(response.text))["status"] == "completed"
    app = client._transport.app
    manager = app.state.runs.runner.processes
    record = next(iter(manager._records.values()))
    directory = app.state.workspace_root / ".valet" / "sessions" / sid
    assert directory.is_dir()
    response = await client.delete(f"/api/sessions/{sid}")
    assert response.status_code == 204
    assert record.done.is_set() and not directory.exists() and not manager._records


async def test_upgrade_seeding_and_switch_preservation(client):
    app = client._transport.app
    async with app.state.db.sessionmaker() as db:
        row = await db.get(AgentConfig, 1)
        row.data = {"enabled_tools": ["calculator"], "file_tools_seeded": True}
        await db.commit()
    await app.state.db.create_all()
    config = (await client.get("/api/agent-config")).json()["config"]
    assert {"glob", "grep", "web_fetch", "exec_command", "process"} <= set(config["enabled_tools"])
    config["enabled_tools"].remove("exec_command")
    await client.put("/api/agent-config", json=config)
    await app.state.db.create_all()
    saved = (await client.get("/api/agent-config")).json()["config"]
    assert "exec_command" not in saved["enabled_tools"]
    assert "api_key" not in saved


async def test_reused_call_id_in_next_turn_does_not_skip_tool(client, fake_llm):
    fake_llm.script(
        call("calculator", {"expression": "3+4"}),
        text("7"),
        call("calculator", {"expression": "10+20"}),
        text("30"),
    )
    sid = await new_session(client)
    first = finished_run(await send(client, sid, "算第一题"))
    second = finished_run(await send(client, sid, "算第二题"))
    first_steps = await run_steps(client, first["id"])
    second_steps = await run_steps(client, second["id"])
    assert (
        next(item["output"]["result"] for item in first_steps if item["type"] == "tool_call") == 7
    )
    assert (
        next(item["output"]["result"] for item in second_steps if item["type"] == "tool_call") == 30
    )


async def test_session_grant_does_not_cover_outside_paths(client, fake_llm, tmp_path):
    """点过「本会话允许」后，新的项目外路径仍要逐次确认。"""
    sid = await new_session(client)
    first = tmp_path / "outside-first.txt"
    second = tmp_path / "outside-second.txt"
    first.write_text("甲")
    second.write_text("乙")
    fake_llm.script(
        call("read_file", {"path": str(first)}, "read-first"),
        call("read_file", {"path": str(second)}, "read-second"),
        call("write_file", {"path": "inside.md", "content": "项目内"}, "inside"),
        text("完成"),
    )

    events = await send(client, sid, "读取两个项目外文件并写项目内文件")
    run = finished_run(events)
    assert run["status"] == "awaiting_confirmation"
    first_card = next(data for name, data in events if name == "confirmation.required")
    assert first_card["tool_call_id"] == "read-first"

    response = await client.post(
        f"/api/runs/{run['id']}/confirm",
        json={"tool_call_id": "read-first", "choice": "session"},
    )
    events = parse_sse(response.raise_for_status().text)
    run = finished_run(events)
    # 会话授权没有覆盖项目外路径：第二个文件仍需确认。
    assert run["status"] == "awaiting_confirmation"
    second_card = next(data for name, data in events if name == "confirmation.required")
    assert second_card["tool_call_id"] == "read-second"

    response = await client.post(
        f"/api/runs/{run['id']}/confirm",
        json={"tool_call_id": "read-second", "choice": "once"},
    )
    events = parse_sse(response.raise_for_status().text)
    assert finished_run(events)["status"] == "completed"
    assert any(name == "confirmation.required" for name, _ in events) is False
