"""MVP 内核的最小回归网：接口、工具、路径边界。"""

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_api.config import Settings
from agent_api.main import create_app
from agent_api.tools import TOOLS, ToolError


class FakeAgent:
    async def run(self, history):
        assert history[-1]["role"] == "user"
        return [{"role": "assistant", "content": "收到"}]


def client_for(tmp_path: Path) -> TestClient:
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        api_key="test",
        web_origin="http://test",
    )
    return create_app(settings=settings, agent=FakeAgent())


def test_health_and_session_crud(tmp_path):
    with TestClient(client_for(tmp_path)) as client:
        assert client.get("/api/health").json() == {"status": "ok"}

        created = client.post("/api/sessions")
        assert created.status_code == 201
        sid = created.json()["id"]
        assert uuid.UUID(sid)

        assert any(s["id"] == sid for s in client.get("/api/sessions").json())
        detail = client.get(f"/api/sessions/{sid}").json()
        assert detail["messages"] == []

        assert client.delete(f"/api/sessions/{sid}").status_code == 204
        assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_send_message_persists_both_turns(tmp_path):
    with TestClient(client_for(tmp_path)) as client:
        sid = client.post("/api/sessions").json()["id"]
        response = client.post(f"/api/sessions/{sid}/messages", json={"content": "你好"})
        assert response.status_code == 200
        assert response.json()["messages"][0]["content"] == "收到"

        detail = client.get(f"/api/sessions/{sid}").json()
        assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
        assert detail["title"] == "你好"


@pytest.mark.asyncio
async def test_calculate_and_files(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    assert await TOOLS.call("calculate", '{"expression": "(12 + 8) * 3"}', root) == "60"
    assert "已写入" in await TOOLS.call(
        "write_file", '{"path": "notes.txt", "content": "hello"}', root
    )
    assert await TOOLS.call("read_file", '{"path": "notes.txt"}', root) == "hello"


@pytest.mark.asyncio
async def test_path_guard_and_bad_arguments(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    with pytest.raises(ToolError):
        await TOOLS.call("read_file", '{"path": "../outside.txt"}', root)
    with pytest.raises(ToolError):
        await TOOLS.call("read_file", '{"path": ".env"}', root)
    with pytest.raises(ToolError):
        await TOOLS.call("calculate", '{"expression": "__import__(\'os\')"}', root)
