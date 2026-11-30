"""Exercise the real HTTP adapter and Deep Agents interrupt with scripted model choices."""

import json
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from server import build_app


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class LabTests(unittest.TestCase):
    def events(self, client, thread, messages, **extra):
        response = client.post("/api/agent", json={
            "threadId": thread, "runId": str(uuid4()), "messages": messages,
            "state": {}, "context": [], "tools": [], "forwardedProps": {}, **extra,
        }, headers={"Accept": "text/event-stream"})
        response.raise_for_status()
        events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
        self.assertEqual(events[-1]["type"], "RUN_FINISHED", events[-1])
        return events

    def test_approval(self):
        for decision in ("approve", "reject"):
            with self.subTest(decision=decision):
                thread = str(uuid4())
                model = ScriptedModel(responses=[
                    AIMessage(content="", tool_calls=[{"id": "save1", "name": "save_note", "args": {"text": "example"}}]),
                    AIMessage(content="done"),
                ])
                with TestClient(build_app(model)) as client:
                    notes = client.app.state.notes
                    user = {"id": "user1", "role": "user", "content": "请保存便签"}
                    paused = self.events(client, thread, [user])
                    outcome = paused[-1]["outcome"]
                    self.assertEqual(outcome["type"], "interrupt")
                    interrupt, = outcome["interrupts"]
                    self.assertNotIn((thread, "save1"), notes)
                    self.events(client, thread, [], resume=[{
                        "interruptId": interrupt["id"], "status": "resolved",
                        "payload": {"decisions": [{"type": decision}]},
                    }])
                    self.assertEqual(notes.get((thread, "save1")), "example" if decision == "approve" else None)

    def test_chat_and_readonly_tool(self):
        model = ScriptedModel(responses=[
            AIMessage(content="你好"),
            AIMessage(content="", tool_calls=[{"id": "read1", "name": "double_number", "args": {"number": 21}}]),
            AIMessage(content="42"),
        ])
        thread = str(uuid4())
        with TestClient(build_app(model)) as client:
            first = self.events(client, thread, [{"id":"a","role":"user","content":"你好"}])
            history = [e for e in first if e["type"] == "MESSAGES_SNAPSHOT"][-1]["messages"]
            self.assertEqual((history[-1]["role"], history[-1]["content"]), ("assistant", "你好"))
            second = self.events(client, thread, [{"id":"b","role":"user","content":"翻倍"}])
            outputs = [e for e in second if e["type"] == "TOOL_CALL_RESULT"]
            self.assertTrue(any(e["content"] == "42" for e in outputs), outputs)
