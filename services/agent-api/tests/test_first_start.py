import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import pytest
from conftest import FakeLLM, call, finished_run, new_session, send, text
from sqlalchemy import func, select

from agent_api.agent.settings import AgentSettings
from agent_api.config import Settings
from agent_api.llm.openai_compat import OpenAICompatClient
from agent_api.main import build_llm, create_app
from agent_api.models import AgentConfig, Message, Run, ScheduledTask, utcnow
from agent_api.schedules import fire_due


@pytest.fixture
def first_start_settings(tmp_path):
    credentials = {name: "" for name in Settings.model_fields if name.endswith("_api_key")}
    return Settings(
        _env_file=None,
        mcp_stdio_server=None,
        **credentials,
        dashscope_model="qwen3.8-flash",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'new-install' / 'valet.db'}",
        workspace_root=str(tmp_path / "workspace"),
        user_skills_dir=str(tmp_path / "skills"),
    )


@asynccontextmanager
async def _start(env):
    llm = FakeLLM()
    app = create_app(settings=env, llm=llm)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, app, llm, env


@pytest.fixture
async def first_start(first_start_settings):
    async with _start(first_start_settings) as started:
        yield started


@pytest.mark.parametrize("chosen", [[], ["read_skill", "calculator"]], ids=["all-off", "selected"])
async def test_first_save_preserves_tool_choices_across_restarts(first_start_settings, chosen):
    async with _start(first_start_settings) as (client, app, _, _):
        config = (await client.get("/api/agent-config")).json()["config"]
        saved = await client.put("/api/agent-config", json={**config, "enabled_tools": chosen})
        assert saved.status_code == 200
        print("保存响应", saved.json()["config"]["enabled_tools"])
        assert saved.json()["config"]["enabled_tools"] == chosen
        async with app.state.db.sessionmaker() as session:
            stored = (await session.get(AgentConfig, 1)).data
            print("首次落盘的升级标记", [key for key in stored if key.endswith("_seeded")])

    for restart in (1, 2):
        async with _start(first_start_settings) as (client, _, _, _):
            config = (await client.get("/api/agent-config")).json()["config"]
            print(f"重启 {restart} 后读回", config["enabled_tools"])
            assert config["enabled_tools"] == chosen

    for flag in (
        "file_tools_seeded", "read_skill_seeded", "create_skill_seeded", "harness_tools_seeded",
    ):
        assert stored[flag] is True


@pytest.mark.parametrize(
    ("old_flags", "added"),
    [
        (
            {},
            [
                "ls", "read_file", "write_file", "str_replace", "glob", "grep",
                "read_skill", "create_skill", "web_fetch", "exec_command", "process",
            ],
        ),
        (
            {"file_tools_seeded": True, "read_skill_seeded": True},
            ["create_skill", "glob", "grep", "web_fetch", "exec_command", "process"],
        ),
        ({"harness_tools_seeded": True}, []),
    ],
    ids=["before-file-tools", "partly-upgraded", "saved-by-harness-release"],
)
async def test_existing_tool_choices_upgrade_once(first_start_settings, old_flags, added):
    async with _start(first_start_settings) as (_, app, _, _):
        async with app.state.db.sessionmaker() as session:
            session.add(AgentConfig(id=1, data={"enabled_tools": ["calculator"], **old_flags}))
            await session.commit()

    for restart in (1, 2):
        async with _start(first_start_settings) as (client, _, _, _):
            config = (await client.get("/api/agent-config")).json()["config"]
            print(f"重启 {restart} 后读回", config["enabled_tools"])
            assert config["enabled_tools"] == ["calculator", *added]


async def test_missing_configuration_starts_and_explains_setup(first_start):
    client, _, _, _ = first_start
    response = await client.get("/api/health")
    health = response.json()
    assert response.status_code == 200
    assert health["llm_configured"] is False
    assert health["model"] == "qwen3.8-flash"
    assert ".env" in health["setup_message"]
    assert "DASHSCOPE_API_KEY" in health["setup_message"]
    config = (await client.get("/api/agent-config")).json()["config"]
    assert config["model"] == "qwen3.8-flash"
    assert config["api_key_set"] is False
    assert "api_key" not in config
    providers = (await client.get("/api/providers")).json()
    assert next(row for row in providers if row["id"] == "dashscope")["env_key_set"] is False


async def test_legacy_blank_custom_connection_allows_non_model_changes(first_start):
    client, app, _, _ = first_start
    async with app.state.db.sessionmaker() as session:
        session.add(AgentConfig(id=1, data={"provider": "custom", "api_base": ""}))
        await session.commit()
    config = (await client.get("/api/agent-config")).json()["config"]
    saved = await client.put(
        "/api/agent-config", json={**config, "enabled_tools": ["calculator"], "max_steps": 4}
    )
    assert saved.status_code == 200
    assert saved.json()["config"]["enabled_tools"] == ["calculator"]
    assert saved.json()["config"]["max_steps"] == 4
    assert not (await client.get("/api/health")).json()["llm_configured"]
    invalid = await client.put("/api/agent-config", json={**config, "api_key": "no-address"})
    assert invalid.status_code == 422


async def test_missing_key_blocks_runs_and_schedules_without_model_calls(first_start):
    client, app, llm, _ = first_start
    session_id = await new_session(client)
    response = await client.post(
        f"/api/sessions/{session_id}/messages", json={"content": "你好"}
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "model_not_configured"
    assert "设置 → 模型" in response.json()["detail"]["message"]
    assert not llm.requests
    scheduled = await client.post("/api/schedules", json={"name": "测试", "prompt": "你好"})
    assert scheduled.status_code == 503
    async with app.state.db.sessionmaker() as session:
        assert await session.scalar(select(func.count(Run.id))) == 0
        assert await session.scalar(select(func.count(Message.id))) == 0
        assert await session.scalar(select(func.count(ScheduledTask.id))) == 0


async def test_saving_key_unblocks_same_process_and_keeps_key_private(first_start):
    client, _, llm, _ = first_start
    config = (await client.get("/api/agent-config")).json()["config"]
    response = await client.put(
        "/api/agent-config", json={**config, "api_key": "first-start-test-key"}
    )
    assert response.status_code == 200
    assert "first-start-test-key" not in response.text
    health = (await client.get("/api/health")).json()
    assert health["llm_configured"] is True
    assert health["setup_message"] is None
    llm.script(text("配置已生效"))
    run = finished_run(await send(client, await new_session(client), "你好"))
    assert run["status"] == "completed"
    assert "api_key" not in run["config_snapshot"]
    assert llm.requests[0].api_key == "first-start-test-key"
    assert llm.requests[0].model == "qwen3.8-flash"


async def test_environment_model_key_and_region_are_used(first_start):
    client, _, llm, env = first_start
    env.dashscope_api_key = "environment-test-key"
    env.dashscope_base_url = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    assert (await client.get("/api/health")).json()["llm_configured"] is True
    providers = (await client.get("/api/providers")).json()
    assert next(row for row in providers if row["id"] == "dashscope")["base_url"] == (
        env.dashscope_base_url
    )
    llm.script(text("环境配置已生效"))
    await send(client, await new_session(client), "你好")
    assert llm.requests[0].api_key == "environment-test-key"
    assert llm.requests[0].base_url == env.dashscope_base_url
    assert llm.requests[0].model == env.dashscope_model


async def test_saved_key_stays_with_original_region_when_environment_changes(first_start):
    client, _, llm, env = first_start
    env.dashscope_api_key = "regional-key"
    env.dashscope_base_url = "https://region-one.invalid/v1/chat/completions/"
    config = (await client.get("/api/agent-config")).json()["config"]
    assert not config["api_base"]
    result = await client.put("/api/agent-config", json={**config, "api_key": "saved-key"})
    assert result.json()["config"]["api_base"] == "https://region-one.invalid/v1"
    env.dashscope_base_url = "https://region-two.invalid/v1"
    sid = await new_session(client)
    first = finished_run(await send(client, sid, "检查已存凭证"))
    assert llm.requests[0].api_key == "saved-key"
    assert llm.requests[0].base_url == "https://region-one.invalid/v1"
    assert first["config_snapshot"]["api_base"] == llm.requests[0].base_url
    changed = await client.put("/api/agent-config", json=config)
    assert not changed.json()["config"]["api_key_set"]
    await send(client, sid, "切换至新区域")
    assert llm.requests[1].api_key == "regional-key"
    assert llm.requests[1].base_url == env.dashscope_base_url


async def test_inflight_run_keeps_connection_and_tools_until_next_run(first_start, monkeypatch):
    client, _, llm, env = first_start
    env.dashscope_api_key = "original-key"
    sid = await new_session(client)
    started, resume = asyncio.Event(), asyncio.Event()
    stream = llm.stream

    async def delayed(request):
        started.set()
        await resume.wait()
        async for chunk in stream(request):
            yield chunk

    monkeypatch.setattr(llm, "stream", delayed)
    llm.script(call("calculator", {"expression": "1+1"}), text("2"), text("新一轮"))
    task = asyncio.create_task(send(client, sid, "计算 1+1"))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        current = (await client.get("/api/agent-config")).json()["config"]
        result = await client.put("/api/agent-config", json={
            **current, "provider": "custom", "model": "team-model",
            "api_key": "new-key", "api_base": "https://team.invalid/v1",
            "thinking_effort": "off", "image_input": True, "enabled_tools": [],
        })
        assert result.status_code == 200
    finally:
        resume.set()
    first = finished_run(await task)
    second = finished_run(await send(client, sid, "再问一次"))
    assert first["status"] == second["status"] == "completed"
    original, continuation, latest = llm.requests
    for request in (original, continuation):
        assert request.model == env.dashscope_model
        assert request.base_url == env.dashscope_base_url
        assert request.api_key == "original-key"
        assert request.thinking_effort == "high"
        assert any(tool["function"]["name"] == "calculator" for tool in request.tools)
    assert latest.model == "team-model"
    assert latest.api_key == "new-key"
    assert latest.base_url == "https://team.invalid/v1"
    assert latest.thinking_effort == "off"
    assert latest.tools == []
    assert second["config_snapshot"]["image_input"] is True
    detail = await client.get(f"/api/runs/{first['id']}")
    assert detail.json()["run"]["config_snapshot"] == first["config_snapshot"]
    assert first["config_snapshot"]["image_input"] is False
    assert "original-key" not in detail.text and "new-key" not in detail.text


@pytest.mark.parametrize(
    "target",
    [
        {"provider": "openai", "model": "gpt-4o"},
        {"api_base": "https://different.example.test/v1"},
    ],
)
async def test_new_credential_target_cannot_inherit_old_key(first_start, target):
    client, _, llm, _ = first_start
    config = (await client.get("/api/agent-config")).json()["config"]
    saved = await client.put("/api/agent-config", json={**config, "api_key": "old-test-key"})
    changed = await client.put(
        "/api/agent-config", json={**saved.json()["config"], **target}
    )
    assert changed.json()["config"]["api_key_set"] is False
    assert (await client.get("/api/health")).json()["llm_configured"] is False
    response = await client.post(
        f"/api/sessions/{await new_session(client)}/messages", json={"content": "你好"}
    )
    assert response.status_code == 503
    assert not llm.requests


async def test_unconfigured_due_task_waits_until_credentials_are_saved(first_start):
    client, app, llm, _ = first_start
    due_at = utcnow() - timedelta(seconds=1)
    async with app.state.db.sessionmaker() as session:
        task = ScheduledTask(name="等待配置", prompt="你好", repeat="once", next_run_at=due_at)
        session.add(task)
        await session.commit()
        task_id = task.id
    assert await fire_due(app.state.db, app.state.runs) == 0
    async with app.state.db.sessionmaker() as session:
        task = await session.get(ScheduledTask, task_id)
        assert task.enabled is True
        assert task.next_run_at is not None
        assert task.last_run_at is None
    config = (await client.get("/api/agent-config")).json()["config"]
    await client.put("/api/agent-config", json={**config, "api_key": "schedule-test-key"})
    llm.script(text("配置完成后执行"))
    assert await fire_due(app.state.db, app.state.runs) == 1
    await asyncio.gather(*app.state.runs._tasks.values())
    async with app.state.db.sessionmaker() as session:
        assert await session.scalar(select(func.count(Run.id))) == 1


async def test_unavailable_mcp_setting_survives_other_edits(first_start):
    client, app, _, _ = first_start
    missing = "mcp__fixture__echo"
    config = AgentSettings(enabled_tools=["calculator", missing])
    async with app.state.db.sessionmaker() as session:
        session.add(AgentConfig(id=1, data=config.model_dump()))
        await session.commit()
    visible = (await client.get("/api/agent-config")).json()["config"]
    assert visible["enabled_tools"] == ["calculator"]
    response = await client.put("/api/agent-config", json={**visible, "temperature": 0.17})
    assert response.json()["config"]["enabled_tools"] == ["calculator"]
    async with app.state.db.sessionmaker() as session:
        stored = (await session.get(AgentConfig, 1)).data
        assert stored["enabled_tools"] == ["calculator", missing]
        assert stored["temperature"] == 0.17
    bad = await client.put("/api/agent-config", json={"enabled_tools": ["mcp__other__read"]})
    assert bad.status_code == 422


async def test_retired_simulated_tools_are_removed_from_legacy_config(first_start):
    client, app, _, _ = first_start
    data = AgentSettings(
        enabled_tools=["calculator", "slow_task", "send_notification"]
    ).model_dump()
    async with app.state.db.sessionmaker() as session:
        session.add(AgentConfig(id=1, data=data))
        await session.commit()
    assert (await client.get("/api/agent-config")).json()["config"]["enabled_tools"] == [
        "calculator"
    ]
    saved = await client.put("/api/agent-config", json=data)
    assert saved.status_code == 200
    assert saved.json()["config"]["enabled_tools"] == ["calculator"]


async def test_legacy_mock_environment_never_creates_a_mock_client(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    settings = Settings(_env_file=None, dashscope_api_key="")
    client = build_llm(settings)
    assert isinstance(client, OpenAICompatClient)
    await client._client.close()
