import json
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from conftest import call, finished_run, new_session, run_steps, send, text
from mcp import ClientSession
from mcp import types as mcp_types

from agent_api.config import MCPStdioServer, Settings
from agent_api.main import create_app
from agent_api.tools import ToolRegistry
from agent_api.tools.mcp_stdio import _discover

TOOL = "mcp__fixture__echo"


@asynccontextmanager
async def echo_client(tmp_path, fake_llm, remote_name="echo"):
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        dashscope_api_key="test",
        workspace_root=str(tmp_path / "workspace"),
        user_skills_dir=str(tmp_path / "skills"),
        mcp_stdio_server=MCPStdioServer(
            name="fixture",
            args=[str(Path(__file__).with_name("fixtures") / "mcp_echo.py")],
            tools=[remote_name],
        ),
    )
    app = create_app(settings=settings, llm=fake_llm)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client


async def enable_echo(client):
    config = (await client.get("/api/agent-config")).json()["config"]
    assert TOOL not in config["enabled_tools"]
    config["enabled_tools"].append(TOOL)
    saved = await client.put("/api/agent-config", json=config)
    assert saved.status_code == 200, saved.text
    assert TOOL in saved.json()["config"]["enabled_tools"]


async def test_tool_result_reaches_next_model_request(tmp_path, fake_llm):
    async with echo_client(tmp_path, fake_llm) as client:
        tools = (await client.get("/api/tools")).json()
        listed = next(t for t in tools if t["name"] == TOOL)
        assert listed["parameters"]["required"] == ["value"]
        await enable_echo(client)
        fake_llm.script(call(TOOL, {"value": "sample"}, "echo-1"), text("done"))
        run = finished_run(await send(client, await new_session(client), "echo"))
        first, tool, second = await run_steps(client, run["id"])
        assert TOOL in first["input"]["tools"]
        tools = fake_llm.requests[0].tools
        schema = next(t["function"] for t in tools if t["function"]["name"] == TOOL)
        assert schema["parameters"] == listed["parameters"]
        assert tool["status"] == "ok"
        assert tool["output"]["structuredContent"] == {"value": "sample"}
        message = fake_llm.requests[-1].messages[-1]
        assert message["tool_call_id"] == "echo-1" and message["role"] == "tool"
        assert json.loads(message["content"]) == tool["output"]
        assert second["input"]["messages"][-1] == message


async def test_disabled_tool_is_hidden_and_blocked(tmp_path, fake_llm):
    async with echo_client(tmp_path, fake_llm) as client:
        fake_llm.script(call(TOOL, {"value": "sample"}), text("工具关闭"))
        run = finished_run(await send(client, await new_session(client), "echo"))
        steps = await run_steps(client, run["id"])
        assert TOOL not in [t["function"]["name"] for t in fake_llm.requests[0].tools]
        assert [s["name"] for s in steps if s["type"] == "guardrail"] == ["tool_blocked"]
        assert all(s["type"] != "tool_call" for s in steps)
        assert json.loads(fake_llm.requests[-1].messages[-1]["content"])["error"] == "blocked"


async def test_schema_and_service_errors_reach_model(tmp_path, fake_llm):
    async with echo_client(tmp_path, fake_llm) as client:
        await enable_echo(client)
        fake_llm.script(
            call(TOOL, {"value": 5}, "bad"),
            call(TOOL, {"value": ""}, "absent"),
            text("调用失败"),
        )
        run = finished_run(await send(client, await new_session(client), "echo"))
        _, invalid, _, absent, _ = await run_steps(client, run["id"])
        assert invalid["status"] == absent["status"] == "error"
        assert invalid["output"]["error"] == "invalid_arguments"
        assert "value is empty" in absent["error"]
        failures = [json.loads(r.messages[-1]["content"]) for r in fake_llm.requests[1:]]
        assert [f["error"] for f in failures] == ["invalid_arguments", "tool_error"]
        assert failures[1]["message"] == absent["error"]


async def test_missing_configured_tool_fails_startup(tmp_path, fake_llm):
    with pytest.raises(RuntimeError, match="没有提供配置中的工具：missing"):
        async with echo_client(tmp_path, fake_llm, remote_name="missing"):
            pytest.fail("缺少所选工具时不应完成启动")


@pytest.mark.parametrize("readonly", [None, False, True])
async def test_only_selected_readonly_definitions_are_registered(readonly):
    schema = {"type": "object", "properties": {}}
    ignored = mcp_types.Tool(name="other", inputSchema=schema)
    selected = mcp_types.Tool(
        name="fixture.echo", inputSchema=schema,
        annotations=None if readonly is None else mcp_types.ToolAnnotations(readOnlyHint=readonly),
    )
    session = AsyncMock(spec=ClientSession)
    session.list_tools.side_effect = [
        mcp_types.ListToolsResult(tools=[ignored], nextCursor="page2"),
        mcp_types.ListToolsResult(tools=[selected]),
    ]
    config = MCPStdioServer(name="demo", tools=["fixture.echo"])
    if readonly:
        registry = await _discover(session, config, ToolRegistry([]))
        assert registry.names() == ["mcp__demo__fixture_echo"]
        assert registry.all()[0].remote_name == "fixture.echo"
    else:
        with pytest.raises(ValueError, match="缺少只读声明"):
            await _discover(session, config, ToolRegistry([]))
    assert session.list_tools.await_args.kwargs["params"].cursor == "page2"
