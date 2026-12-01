"""Exercise the real HTTP adapter and Deep Agents interrupt with scripted model choices."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from agent_api.config import Settings
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from server import build_app


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class LabTests(unittest.TestCase):
    def events(self, client, thread, messages, **extra):
        response = client.post(
            "/api/agent",
            json={
                "threadId": thread,
                "runId": str(uuid4()),
                "messages": messages,
                "state": {},
                "context": [],
                "tools": [],
                "forwardedProps": {},
                **extra,
            },
            headers={"Accept": "text/event-stream"},
        )
        response.raise_for_status()
        events = [
            json.loads(line[5:])
            for line in response.text.splitlines()
            if line.startswith("data:")
        ]
        self.assertEqual(events[-1]["type"], "RUN_FINISHED", events[-1])
        return events

    def test_date_reaches_model_at_each_users_local_year_boundary(self):
        model = ScriptedModel(responses=[AIMessage(content="ok")])
        with (
            TestClient(build_app(model)) as client,
            patch("server.now", return_value="2026-01-01T00:30:00+00:00"),
        ):
            for index, (zone, day, skills) in enumerate(
                [
                    ("America/Los_Angeles", "2025-12-31", []),
                    ("Asia/Shanghai", "2026-01-01", ["write-output"]),
                ]
            ):
                client.headers["X-Valet-Time-Zone"] = zone
                self.events(
                    client,
                    "date-test",
                    [{"id": str(index), "role": "user", "content": "今年"}],
                    forwardedProps={"skills": skills},
                )
                snapshot = client.get("/api/agent/threads/date-test").json()
                self.assertTrue(
                    all(
                        m["content"] == "今年"
                        for m in snapshot["messages"]
                        if m["role"] == "user"
                    )
                )
                turn = snapshot["turns"][-1]
                self.assertTrue(turn["model_calls"])
                self.assertEqual(turn["config_snapshot"]["local_date"], day)
                for call in turn["model_calls"]:
                    self.assertIn(f"{day}（{zone}）", call["user_date_context"])

    def test_approval(self):
        for decision in ("approve", "reject"):
            with (
                self.subTest(decision=decision),
                tempfile.TemporaryDirectory() as folder,
            ):
                db = Path(folder) / "agent.db"
                thread = "ag-" + str(uuid4())
                model = ScriptedModel(
                    responses=[
                        AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "id": "save1",
                                    "name": "save_note",
                                    "args": {"text": "example"},
                                }
                            ],
                        )
                    ]
                )
                with TestClient(build_app(model, db)) as client:
                    client.headers["X-Valet-Time-Zone"] = "Pacific/Honolulu"
                    paused = self.events(
                        client,
                        thread,
                        [{"id": "user1", "role": "user", "content": "请保存便签"}],
                    )
                    (interrupt,) = paused[-1]["outcome"]["interrupts"]
                    # An already-paused run must keep the tool and model selected at admission.
                    cfg = client.get("/api/agent/config").json()["config"]
                    cfg.update(model="new-default", enabled_tools=[])
                    self.assertEqual(
                        client.put("/api/agent/config", json=cfg).status_code, 200
                    )
                with sqlite3.connect(db) as verifier:
                    self.assertEqual(
                        verifier.execute("SELECT count(*) FROM notes").fetchone()[0], 0
                    )
                # A fresh graph, checkpointer, DB connection and app recover the same interrupt.
                with TestClient(
                    build_app(ScriptedModel(responses=[AIMessage(content="done")]), db)
                ) as client:
                    restored = client.get("/api/agent/threads/" + thread).json()
                    self.assertEqual(restored["pending"][0]["id"], interrupt["id"])
                    self.assertEqual(
                        client.get("/api/agent/config").json()["config"][
                            "enabled_tools"
                        ],
                        [],
                    )
                    self.assertIn(
                        "save_note",
                        restored["turns"][0]["config_snapshot"]["enabled_tools"],
                    )
                    self.assertNotEqual(
                        restored["turns"][0]["config_snapshot"]["model"], "new-default"
                    )
                    self.assertEqual(
                        restored["turns"][0]["status"], "awaiting_confirmation"
                    )
                    resume = [
                        {
                            "interruptId": interrupt["id"],
                            "status": "resolved",
                            "payload": {"decisions": [{"type": decision}]},
                        }
                    ]
                    client.headers["X-Valet-Time-Zone"] = "Europe/Paris"
                    self.events(client, thread, [], resume=resume)
                    recovered = client.get("/api/agent/threads/" + thread).json()[
                        "turns"
                    ][0]
                    dates = [c["user_date_context"] for c in recovered["model_calls"]]
                    self.assertGreaterEqual(len(dates), 2)
                    self.assertEqual(len(set(dates)), 1)
                    self.assertIn("Pacific/Honolulu", dates[0])
                    duplicate = client.post(
                        "/api/agent",
                        json={
                            "threadId": thread,
                            "runId": str(uuid4()),
                            "messages": [],
                            "tools": [],
                            "state": {},
                            "context": [],
                            "forwardedProps": {},
                            "resume": resume,
                        },
                    )
                    self.assertEqual(duplicate.status_code, 409)
                    self.assertEqual(
                        client.get("/api/agent/threads/" + thread).json()["pending"], []
                    )
                with sqlite3.connect(db) as verifier:
                    receipts = verifier.execute(
                        "SELECT text,invocations FROM notes WHERE thread=?", (thread,)
                    ).fetchall()
                    self.assertEqual(
                        receipts, [("example", 1)] if decision == "approve" else []
                    )

    def test_saved_key_is_bound_to_provider_and_endpoint(self):
        with TestClient(build_app(ScriptedModel(responses=[]))) as client:
            cfg = client.get("/api/agent/config").json()["config"]
            cfg.update(
                provider="custom",
                api_base="https://example.invalid/v1",
                api_key="unit-test-placeholder",
            )
            response = client.put("/api/agent/config", json=cfg)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("unit-test-placeholder", response.text)
            self.assertTrue(response.json()["config"]["api_key_set"])
            cfg.update(api_key="", api_base="https://another.invalid/v1")
            other = client.put("/api/agent/config", json=cfg)
            self.assertEqual(other.status_code, 200)
            self.assertFalse(other.json()["config"]["api_key_set"])

    def test_network_tools_are_independent_and_missing_key_returns_tool_error(self):
        model = ScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "search1",
                            "name": "web_search",
                            "args": {"query": "test"},
                        }
                    ],
                ),
                AIMessage(content="unavailable"),
            ]
        )
        with (
            TestClient(build_app(model)) as client,
            patch(
                "agent_api.tools.live.get_settings",
                return_value=Settings(_env_file=None, tavily_api_key=""),
            ),
        ):
            catalog = {t["name"]: t for t in client.get("/api/agent/tools").json()}
            self.assertEqual(catalog["web_search"]["parameters"]["required"], ["query"])
            self.assertEqual(catalog["web_fetch"]["parameters"]["required"], ["url"])
            cfg = client.get("/api/agent/config").json()["config"]
            cfg["enabled_tools"].remove("web_fetch")
            config = client.put("/api/agent/config", json=cfg).json()["config"]
            self.assertIn("web_search", config["enabled_tools"])
            self.assertNotIn("web_fetch", config["enabled_tools"])
            self.events(
                client,
                "search-test",
                [{"id": "u", "role": "user", "content": "search"}],
            )
            snapshot = client.get("/api/agent/threads/search-test").json()
            receipt = next(m for m in snapshot["messages"] if m["role"] == "tool")
            error = json.loads(receipt["content"])
            self.assertEqual(error["error"], "network_tool_error")
            self.assertIn("TAVILY_API_KEY", error["message"])

    def test_disabled_builtin_cannot_execute(self):
        model = ScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "forced",
                            "name": "write_file",
                            "args": {"file_path": "/probe", "content": "bad"},
                        }
                    ],
                ),
                AIMessage(content="done"),
            ]
        )
        with TestClient(build_app(model)) as c:
            cfg = c.get("/api/agent/config").json()["config"]
            cfg["enabled_tools"].remove("write_file")
            self.assertEqual(c.put("/api/agent/config", json=cfg).status_code, 200)
            self.events(
                c, "disabled", [{"id": "u", "role": "user", "content": "do it"}]
            )
            snap = c.get("/api/agent/threads/disabled").json()
            receipt = next(m for m in snap["messages"] if m["role"] == "tool")
            self.assertIn("已关闭", receipt["content"])
            self.assertNotIn(
                "write_file", snap["turns"][0]["config_snapshot"]["enabled_tools"]
            )

    def test_selected_skill_is_scoped_to_the_turn(self):
        model = ScriptedModel(
            responses=[AIMessage(content="one"), AIMessage(content="two")]
        )
        with TestClient(build_app(model)) as c:
            for i, names in enumerate([["write-output"], []]):
                self.events(
                    c,
                    "skill-test",
                    [{"id": str(i), "role": "user", "content": "整理文字"}],
                    forwardedProps={"skills": names},
                )
            turns = c.get("/api/agent/threads/skill-test").json()["turns"]
            self.assertEqual([t["skill_names"] for t in turns], [["write-output"], []])
            loaded = [
                [s["name"] for s in t["model_calls"][0]["loaded_skills"]] for t in turns
            ]
            self.assertEqual(loaded, [["write-output"], []])
            invalid = c.post(
                "/api/agent",
                json={
                    "threadId": "skill-test",
                    "runId": "bad",
                    "messages": [{"id": "bad", "role": "user", "content": "go"}],
                    "tools": [],
                    "context": [],
                    "state": {},
                    "forwardedProps": {"skills": ["not-a-real-installed-skill"]},
                },
            )
            self.assertEqual(invalid.status_code, 422)

    def test_threads_do_not_share_checkpoints(self):
        model = ScriptedModel(
            responses=[AIMessage(content="A"), AIMessage(content="B")]
        )
        with TestClient(build_app(model)) as client:
            threads = [client.post("/api/agent/threads").json()["id"] for _ in range(2)]
            for thread, value in zip(threads, ["first", "second"], strict=True):
                self.events(
                    client,
                    thread,
                    [{"id": "same-local-id", "role": "user", "content": value}],
                )
            for thread, value in zip(threads, ["first", "second"], strict=True):
                snap = client.get("/api/agent/threads/" + thread).json()
                self.assertEqual(
                    [m["content"] for m in snap["messages"] if m["role"] == "user"],
                    [value],
                )
                self.assertEqual(len(snap["turns"]), 1)

    def test_chat_and_readonly_tool(self):
        model = ScriptedModel(
            responses=[
                AIMessage(content="你好"),
                AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "read1", "name": "double_number", "args": {"number": 21}}
                    ],
                ),
                AIMessage(content="42"),
            ]
        )
        thread = str(uuid4())
        with TestClient(build_app(model)) as client:
            first = self.events(
                client, thread, [{"id": "a", "role": "user", "content": "你好"}]
            )
            history = [e for e in first if e["type"] == "MESSAGES_SNAPSHOT"][-1][
                "messages"
            ]
            self.assertEqual(
                (history[-1]["role"], history[-1]["content"]), ("assistant", "你好")
            )
            second = self.events(
                client, thread, [{"id": "b", "role": "user", "content": "翻倍"}]
            )
            outputs = [e for e in second if e["type"] == "TOOL_CALL_RESULT"]
            self.assertTrue(any(e["content"] == "42" for e in outputs), outputs)
