"""Exercise the original chat endpoints against the lab's AG-UI wire format."""

import json
from contextlib import asynccontextmanager

import httpx
import pytest
from conftest import finished_run, new_session, parse_sse, send
from httpx_sse import aconnect_sse

from agent_api.agent import agui
from agent_api.config import Settings
from agent_api.main import create_app


@pytest.mark.parametrize("choice, decision", [("once", "approve"), ("reject", "reject")])
async def test_chat_card_resumes_same_interrupt_once(tmp_path, monkeypatch, choice, decision):
    requests = []
    history = []
    tool = {
        "id": "tc1",
        "type": "function",
        "function": {"name": "save_note", "arguments": '{"text":"test"}'},
    }
    interrupt = {
        "id": "approval1",
        "metadata": {
            "langgraph": {
                "raw": {
                    "action_requests": [{"name": "save_note", "args": {"text": "test"}}],
                }
            }
        },
    }

    def upstream(request):
        body = json.loads(request.content)
        requests.append(body)
        if "resume" not in body:
            history.extend(body["messages"])
            history.append({"id": "a1", "role": "assistant", "content": "", "toolCalls": [tool]})
            outcome = {"type": "interrupt", "interrupts": [interrupt]}
        else:
            history.extend(
                [
                    {"id": "r1", "role": "tool", "toolCallId": "tc1", "content": decision},
                    {"id": "a2", "role": "assistant", "content": "done"},
                ]
            )
            outcome = {"type": "success"}
        events = [
            {"type": "MESSAGES_SNAPSHOT", "messages": history},
            {"type": "RUN_FINISHED", "outcome": outcome},
        ]
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(f"data: {json.dumps(e)}\n\n" for e in events),
        )

    @asynccontextmanager
    async def connect(client, method, url, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as channel:
            async with aconnect_sse(channel, method, url, **kwargs) as source:
                yield source

    monkeypatch.setattr(agui, "aconnect_sse", connect)
    app = create_app(
        settings=Settings(
            _env_file=None,
            ag_ui_agent_url="http://experiment/agent",
            workspace_root=str(tmp_path),
            database_url=f"sqlite+aiosqlite:///{tmp_path}/chat.db",
        )
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://valet",
        ) as client,
    ):
        sid = await new_session(client)
        run = finished_run(await send(client, sid, "save test"))
        assert run["status"] == "awaiting_confirmation"
        detail = (await client.get(f"/api/sessions/{sid}")).json()
        assert detail["pending_confirmation"]["tool_call_id"] == "tc1"
        assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
        endpoint = f"/api/runs/{run['id']}/confirm"
        payload = {"tool_call_id": "tc1", "choice": choice}
        response = await client.post(endpoint, json=payload)
        assert finished_run(parse_sse(response.text))["status"] == "completed"
        assert (await client.post(endpoint, json=payload)).status_code == 409
        assert len(requests) == 2
        assert requests[0]["threadId"] == requests[1]["threadId"]
        assert requests[1]["resume"] == [
            {
                "interruptId": "approval1",
                "status": "resolved",
                "payload": {"decisions": [{"type": decision}]},
            }
        ]
        detail = (await client.get(f"/api/sessions/{sid}")).json()
        assert detail["pending_confirmation"] is None
        assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "tool", "assistant"]
        receipt = detail["messages"][2]
        assert receipt["tool_call_id"] == "tc1"
        if decision == "reject":
            assert json.loads(receipt["content"])["error"] == "rejected_by_user"
        else:
            assert receipt["content"] == decision
