import json

import httpx
import pytest
from conftest import new_session
from openai import AsyncOpenAI
from pydantic import ValidationError

from agent_api.agent.settings import AgentSettings, normalize_api_base
from agent_api.llm.base import LLMRequest
from agent_api.llm.openai_compat import OpenAICompatClient
from agent_api.llm.providers import reasoning_params, resolve_credentials


def test_api_base_accepts_full_chat_completions_url():
    settings = AgentSettings(api_base="https://api.example.com/v1/chat/completions/")
    assert settings.api_base == "https://api.example.com/v1"
    assert normalize_api_base("https://dashscope.aliyuncs.com/compatible-mode/v1") == (
        "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )


def test_openai_reasoning_is_only_sent_for_reasoning_models():
    assert reasoning_params("gpt-4o", "high", "openai") == {}
    assert reasoning_params("o4-mini", "high", "openai") == {"reasoning_effort": "high"}
    assert reasoning_params("deepseek-chat", "off", "deepseek") == {
        "thinking": {"type": "disabled"}
    }


def test_resolve_credentials_uses_provider_default_base():
    key, base = resolve_credentials(provider="openai", api_base="", api_key="sk-test")
    assert key == "sk-test"
    assert base == "https://api.openai.com/v1"


def test_catalog_model_declares_tools_and_images():
    vision = AgentSettings(provider="openai", model="gpt-4o", image_input=False, tool_calling=False)
    assert vision.image_input is True
    assert vision.tool_calling is True
    assert vision.custom_protocol is False

    text_only = AgentSettings(model="deepseek-v4-flash-0731", image_input=True)
    assert text_only.image_input is False
    assert text_only.tool_calling is True


def test_custom_provider_keeps_manual_capabilities():
    settings = AgentSettings(
        provider="custom",
        model="my-model",
        api_base="https://example.com/v1",
        tool_calling=False,
        image_input=True,
        custom_protocol=True,
    )
    assert settings.tool_calling is False
    assert settings.image_input is True
    assert settings.custom_protocol is True


def test_unknown_provider_is_rejected():
    with pytest.raises(ValidationError):
        AgentSettings(provider="not-a-provider")


def test_api_key_is_omitted_from_public_and_snapshot():
    settings = AgentSettings(api_key="sk-secret", api_base="https://api.example.com/v1")
    assert "sk-secret" not in settings.public_dict().values()
    assert settings.public_dict()["api_key_set"] is True
    assert "api_key" not in settings.snapshot_dict()


async def test_blank_api_key_keeps_the_stored_one(client):
    current = (await client.get("/api/agent-config")).json()["config"]
    saved = await client.put("/api/agent-config", json={**current, "api_key": "sk-secret"})
    assert saved.json()["config"]["api_key_set"] is True
    assert "sk-secret" not in saved.text

    again = await client.put(
        "/api/agent-config",
        json={**saved.json()["config"], "model": "qwen3.8-max-0902"},
    )
    body = again.json()["config"]
    assert body["api_key_set"] is True
    assert body["model"] == "qwen3.8-max-0902"
    assert "api_key" not in body


async def test_model_client_supports_socks_proxy(monkeypatch):
    for name in (
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1080")

    async with AsyncOpenAI(
        api_key="test-key",
        base_url="https://example.invalid/v1",
    ) as client:
        assert not client.is_closed()


@pytest.fixture
def provider_requests(monkeypatch):
    """保留 SDK 的请求构造和错误处理，所有网络调用在 HTTP 传输层截获。"""
    requests = []

    def respond(request):
        requests.append(request)
        model = json.loads(request.content)["model"]
        if model == "redirect":
            return httpx.Response(307, headers={"Location": "https://other.invalid/v1"})
        if model == "unavailable":
            return httpx.Response(503, json={"error": {"message": "retry later"}})
        if model == "not-a-model":
            return httpx.Response(200, json={"ok": True})
        if request.headers["Authorization"] == "Bearer rejected-key":
            return httpx.Response(401, json={"error": {"message": "Bad key rejected-key"}})
        if json.loads(request.content).get("stream"):
            chunk = {
                "id": "qa", "object": "chat.completion.chunk", "model": model, "created": 1,
                "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}],
            }
            return httpx.Response(
                200, headers={"Content-Type": "text/event-stream"},
                text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
            )
        return httpx.Response(200, json={
            "id": "qa", "object": "chat.completion", "model": model, "created": 1,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
        })

    monkeypatch.setattr(
        "agent_api.llm.openai_compat.DefaultAsyncHttpxClient",
        lambda **options: httpx.AsyncClient(transport=httpx.MockTransport(respond), **options),
    )
    return requests


async def test_test_connection_uses_current_draft_and_never_saves(client, provider_requests):
    previous = (await client.get("/api/agent-config")).json()
    draft = {
        "provider": "deepseek", "model": "  team-model  ", "api_key": "draft-key",
        "api_base": "https://team.invalid/v1/chat/completions/", "thinking_effort": "max",
    }
    for changes in [{}, {"custom_protocol": True}]:
        result = await client.post("/api/model-config/test", json={**draft, **changes})
        assert result.json() == {"ok": True}
    assert (await client.get("/api/agent-config")).json() == previous
    first, custom = provider_requests
    assert str(first.url) == "https://team.invalid/v1/chat/completions"
    assert first.headers["Authorization"] == "Bearer draft-key"
    assert json.loads(first.content)["model"] == "team-model"
    assert json.loads(first.content)["reasoning_effort"] == "max"
    assert "thinking" not in json.loads(custom.content)
    assert "reasoning_effort" not in json.loads(custom.content)


async def test_credential_scope_for_testing_saving_and_chat(client, fake_llm, provider_requests):
    config = (await client.get("/api/agent-config")).json()["config"]
    draft = {"model": "team-model", "api_base": "https://team.invalid/v1"}
    # 旧版 thinking 参数仍然有效，默认地址可使用百炼环境凭证。
    result = await client.post("/api/model-config/test", json={"model": "qwen", "thinking": True})
    assert result.status_code == 200
    assert provider_requests[0].headers["Authorization"] == "Bearer test"
    assert json.loads(provider_requests[0].content)["enable_thinking"] is True
    # 新地址既不继承环境凭证，也不继承其他供应商的同地址凭证。
    missing = await client.post("/api/model-config/test", json=draft)
    assert missing.status_code == 400
    assert len(provider_requests) == 1
    saved = await client.put(
        "/api/agent-config", json={**config, **draft, "api_key": "private-key"}
    )
    assert "private-key" not in saved.text
    same = {**draft, "api_base": draft["api_base"] + "/chat/completions/"}
    assert (await client.post("/api/model-config/test", json=same)).status_code == 200
    assert provider_requests[-1].headers["Authorization"] == "Bearer private-key"
    changed = {**draft, "api_base": "https://team.invalid/v2"}
    for other in [changed, {**draft, "provider": "custom"}]:
        assert (await client.post("/api/model-config/test", json=other)).status_code == 400
    assert len(provider_requests) == 2
    result = await client.put("/api/agent-config", json={**config, **changed})
    assert result.json()["config"]["api_key_set"] is False
    assert not (await client.get("/api/health")).json()["llm_configured"]
    response = await client.post(
        f"/api/sessions/{await new_session(client)}/messages", json={"content": "你好"}
    )
    assert response.status_code == 503
    assert not fake_llm.requests


@pytest.mark.parametrize("fields", [
    {"api_key": "sensitive" * 60},
    {"api_base": "https://sensitive@example.invalid/v1"},
    {"api_base": "https://example.invalid/v1?key=sensitive"},
    {"api_base": "not-a-url"},
    {"api_base": "https://example.invalid:70000/v1"},
    {"api_base": "/"},
    {"model": "  "},
])
async def test_invalid_configuration_never_echoes_input(client, fields, provider_requests):
    previous = (await client.get("/api/agent-config")).json()
    invalid = {**previous["config"], "api_key": "sensitive", **fields}
    for method, path in [("PUT", "/api/agent-config"), ("POST", "/api/model-config/test")]:
        response = await client.request(method, path, json=invalid)
        assert response.status_code == 422
        assert "sensitive" not in response.text
    assert not provider_requests
    assert (await client.get("/api/agent-config")).json() == previous


@pytest.mark.parametrize(("model", "key", "hint"), [
    ("team-model", "rejected-key", "鉴权失败"),
    ("redirect", "test-key", "重定向"),
    ("unavailable", "test-key", "503"),
    ("not-a-model", "test-key", "有效的对话结果"),
])
async def test_provider_failure_never_leaks_or_follows_redirects(
    client, provider_requests, model, key, hint
):
    result = await client.post("/api/model-config/test", json={
        "provider": "custom", "api_base": "https://example.invalid/v1",
        "api_key": key, "model": model,
    })
    assert result.status_code == 400
    assert hint in result.json()["detail"]
    assert key not in result.text
    assert len(provider_requests) == 1


async def test_stream_uses_only_target_credential(provider_requests, monkeypatch):
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "Authorization: Bearer environment-key")
    client = OpenAICompatClient(api_key="app-key", base_url="https://app.invalid")
    request = LLMRequest(
        model="sample", messages=[], tools=[], temperature=0.2,
        api_key="gateway-key", base_url="https://gateway.invalid/v1",
    )
    try:
        events = [event async for event in client.stream(request)]
        assert events[-1].content == "ok"
        assert len(provider_requests) == 1
        assert provider_requests[0].url.host == "gateway.invalid"
        assert provider_requests[0].headers["Authorization"] == "Bearer gateway-key"
    finally:
        await client._client.close()


async def test_chat_client_never_reports_upstream_key(provider_requests):
    client = OpenAICompatClient(api_key="rejected-key", base_url="https://example.invalid")
    request = LLMRequest(model="example", messages=[], tools=[], temperature=0.3)
    try:
        with pytest.raises(RuntimeError, match="鉴权失败") as failed:
            await anext(client.stream(request))
        assert "rejected-key" not in str(failed.value)
        assert len(provider_requests) == 1
    finally:
        await client._client.close()
