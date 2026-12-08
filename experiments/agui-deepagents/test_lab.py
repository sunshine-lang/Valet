"""Exercise the real HTTP adapter and Deep Agents interrupt with scripted model choices."""

import hashlib
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from local_skills import list_skills
from server import PREVIEW_LIMIT, build_app, files_written_in_turn


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class LabTests(unittest.TestCase):
    def setUp(self):
        self._workspace = tempfile.TemporaryDirectory()
        self._previous_workspace = os.environ.get("LAB_WORKSPACE")
        os.environ["LAB_WORKSPACE"] = self._workspace.name

    def tearDown(self):
        if self._previous_workspace is None:
            os.environ.pop("LAB_WORKSPACE", None)
        else:
            os.environ["LAB_WORKSPACE"] = self._previous_workspace
        self._workspace.cleanup()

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
                                    "name": "write_file",
                                    "args": {
                                        "file_path": f"/{decision}.txt",
                                        "content": "example",
                                    },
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
                        [{"id": "user1", "role": "user", "content": "请写入文件"}],
                    )
                    (interrupt,) = paused[-1]["outcome"]["interrupts"]
                    # An already-paused run must keep the tool and model selected at admission.
                    cfg = client.get("/api/agent/config").json()["config"]
                    cfg.update(model="new-default", enabled_tools=[])
                    self.assertEqual(
                        client.put("/api/agent/config", json=cfg).status_code, 200
                    )
                target = Path(os.environ["LAB_WORKSPACE"]) / f"{decision}.txt"
                self.assertFalse(target.exists())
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
                        "write_file",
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
                if decision == "approve":
                    self.assertEqual(target.read_text(encoding="utf-8"), "example")
                else:
                    self.assertFalse(target.exists())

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

    def test_secret_file_is_not_written(self):
        model = ScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "env",
                            "name": "write_file",
                            "args": {"file_path": "/.env", "content": "SECRET=1"},
                        }
                    ],
                ),
                AIMessage(content="没写成"),
            ]
        )
        with TestClient(build_app(model)) as client:
            self.events(
                client,
                "secret-file",
                [{"id": "u", "role": "user", "content": "写密钥"}],
                forwardedProps={"permission": "full"},
            )
            self.assertFalse((Path(os.environ["LAB_WORKSPACE"]) / ".env").exists())

    def test_ask_permission_pauses_before_a_write(self):
        model = ScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "w",
                            "name": "write_file",
                            "args": {"file_path": "/notes/a.txt", "content": "检查点"},
                        }
                    ],
                )
            ]
        )
        with TestClient(build_app(model)) as client:
            self.events(
                client,
                "ask-write",
                [{"id": "u", "role": "user", "content": "写下来"}],
                forwardedProps={"permission": "ask"},
            )
            snap = client.get("/api/agent/threads/ask-write").json()
            self.assertEqual(snap["turns"][0]["status"], "awaiting_confirmation")
            self.assertEqual(snap["pending"][0]["actions"][0]["name"], "write_file")

    def test_tools_come_from_deep_agents_and_skills_are_local(self):
        model = ScriptedModel(responses=[AIMessage(content="ok")])
        with TestClient(build_app(model)) as client:
            names = {item["name"] for item in client.get("/api/agent/tools").json()}
            self.assertIn("write_file", names)
            self.assertNotIn("save_note", names)
            self.assertNotIn("double_number", names)
            self.assertNotIn("web_search", names)
            self.assertNotIn("web_fetch", names)
            skills = client.get("/api/agent/skills").json()["skills"]
            self.assertIn("write-output", [item["name"] for item in skills])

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

    def test_market_skill_is_loaded_only_on_the_selected_turn(self):
        model = ScriptedModel(responses=[AIMessage(content="one"), AIMessage(content="two")])
        with tempfile.TemporaryDirectory() as folder:
            market = Path(folder) / "market" / "demo-market"
            market.mkdir(parents=True)
            market.joinpath("SKILL.md").write_text(
                "---\n"
                "name: demo-market\n"
                "title: Demo Market\n"
                "description: fixture market skill\n"
                "---\n\n"
                "fixture market body\n",
                encoding="utf-8",
            )
            with (
                patch.dict(os.environ, {"LAB_MARKET_SKILLS": str(Path(folder) / "market")}),
                TestClient(build_app(model)) as client,
            ):
                listed = client.get("/api/agent/skills").json()["skills"]
                chosen = next(item for item in listed if item["name"] == "demo-market")
                self.assertEqual(chosen["source"], "market")
                self.assertEqual(chosen["title"], "Demo Market")
                self.assertTrue(chosen["installed"])
                for index, names in enumerate([["demo-market"], []]):
                    self.events(
                        client,
                        "market-skill",
                        [{"id": str(index), "role": "user", "content": "做一页"}],
                        forwardedProps={"skills": names},
                    )
                turns = client.get("/api/agent/threads/market-skill").json()["turns"]
                loaded = [
                    [item["name"] for item in turn["model_calls"][0]["loaded_skills"]]
                    for turn in turns
                ]
                self.assertEqual(loaded, [["demo-market"], []])
                detail = client.get("/api/agent/skills/demo-market").json()
                self.assertEqual(detail["source"], "market")
                self.assertIn("fixture market body", detail["body"])

    def test_builtin_skill_hides_a_market_skill_with_the_same_name(self):
        with tempfile.TemporaryDirectory() as folder:
            market = Path(folder) / "market" / "write-output"
            market.mkdir(parents=True)
            market.joinpath("SKILL.md").write_text(
                "---\nname: write-output\ndescription: market copy\n---\n\nmarket body\n",
                encoding="utf-8",
            )
            user = Path(folder) / "user" / "extra-skill"
            user.mkdir(parents=True)
            user.joinpath("SKILL.md").write_text(
                "---\nname: extra-skill\ndescription: user copy\n---\n\nuser body\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "LAB_MARKET_SKILLS": str(Path(folder) / "market"),
                    "LAB_USER_SKILLS": str(Path(folder) / "user"),
                },
            ):
                found = {item["name"]: item for item in list_skills()}
        self.assertEqual(found["write-output"]["source"], "builtin")
        self.assertNotIn("market body", found["write-output"]["body"])
        self.assertEqual(found["extra-skill"]["source"], "user")
        self.assertIn("user body", found["extra-skill"]["body"])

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

    def test_task_list_shows_each_threads_status_and_two_can_run(self):
        arrived = threading.Semaphore(0)
        release = threading.Event()

        class Hold(ScriptedModel):
            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                arrived.release()
                if not release.wait(5):
                    raise TimeoutError("task was not released")
                return super()._generate(messages, stop, run_manager, **kwargs)

        model = Hold(responses=[AIMessage(content="one"), AIMessage(content="two")])
        with TestClient(build_app(model)) as client:
            ids = [client.post("/api/agent/threads").json()["id"] for _ in range(2)]
            before = {row["id"]: row["status"] for row in client.get("/api/agent/threads").json()}
            self.assertIsNone(before[ids[0]])
            errors = []

            def run(thread, text):
                try:
                    self.events(
                        client,
                        thread,
                        [{"id": "u", "role": "user", "content": text}],
                    )
                except Exception as exc:
                    errors.append(exc)

            workers = [
                threading.Thread(target=run, args=pair)
                for pair in zip(ids, ["first", "second"], strict=True)
            ]
            for worker in workers:
                worker.start()
            self.assertTrue(arrived.acquire(timeout=5))
            self.assertTrue(arrived.acquire(timeout=5))
            running = [
                row["id"]
                for row in client.get("/api/agent/threads").json()
                if row["status"] == "running"
            ]
            release.set()
            for worker in workers:
                worker.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertCountEqual(running, ids)

    def test_preview_keeps_saved_text_for_one_turn(self):
        class Message:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        class State:
            def __init__(self, values):
                self.values = values

        big = "字" * (PREVIEW_LIMIT + 5)
        state = State(
            {
                "messages": [
                    Message(id="old", type="human"),
                    Message(
                        type="ai",
                        tool_calls=[
                            {
                                "id": "old-write",
                                "name": "write_file",
                                "args": {"file_path": "/notes/old.txt"},
                            }
                        ],
                    ),
                    Message(
                        type="tool",
                        tool_call_id="old-write",
                        status="success",
                        content="Updated file /notes/old.txt",
                    ),
                    Message(id="now", type="human"),
                    Message(
                        type="ai",
                        tool_calls=[
                            {
                                "id": "big",
                                "name": "write_file",
                                "args": {"file_path": "/notes/big.txt"},
                            },
                            {
                                "id": "bin",
                                "name": "write_file",
                                "args": {"file_path": "/notes/pic.bin"},
                            },
                            {
                                "id": "bad",
                                "name": "write_file",
                                "args": {"file_path": "relative.txt"},
                            },
                            {
                                "id": "read",
                                "name": "read_file",
                                "args": {"file_path": "/notes/old.txt"},
                            },
                        ],
                    ),
                    Message(type="tool", tool_call_id="big", status="success", content="ok"),
                    Message(type="tool", tool_call_id="bin", status="success", content="ok"),
                    Message(
                        type="tool",
                        tool_call_id="bad",
                        status="error",
                        content="Error: relative",
                    ),
                    Message(type="tool", tool_call_id="read", status="success", content="旧的"),
                ],
                "files": {
                    "/notes/old.txt": {"content": "旧的", "encoding": "utf-8"},
                    "/notes/big.txt": {"content": big, "encoding": "utf-8"},
                    "/notes/pic.bin": {"content": "AAAA", "encoding": "base64"},
                    "relative.txt": {"content": "hidden", "encoding": "utf-8"},
                },
            }
        )
        current = {item["path"]: item for item in files_written_in_turn(state, "now")}
        self.assertEqual(set(current), {"/notes/big.txt", "/notes/pic.bin"})
        self.assertTrue(current["/notes/big.txt"]["truncated"])
        self.assertEqual(len(current["/notes/big.txt"]["content"]), PREVIEW_LIMIT)
        self.assertTrue(current["/notes/pic.bin"]["binary"])
        self.assertEqual(current["/notes/pic.bin"]["content"], "")
        previous = files_written_in_turn(state, "old")
        self.assertEqual([item["path"] for item in previous], ["/notes/old.txt"])
        self.assertIsNone(files_written_in_turn(state, "missing"))

    def test_written_file_preview_follows_the_saved_file(self):
        model = ScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "old",
                            "name": "write_file",
                            "args": {"file_path": "/notes/old.txt", "content": "旧的"},
                        }
                    ],
                ),
                AIMessage(content="第一轮结束"),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "draft",
                            "name": "write_file",
                            "args": {
                                "file_path": "/notes/preview.txt",
                                "content": "第一版\n",
                            },
                        }
                    ],
                ),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "edit",
                            "name": "edit_file",
                            "args": {
                                "file_path": "/notes/preview.txt",
                                "old_string": "第一版",
                                "new_string": "第二版",
                            },
                        }
                    ],
                ),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "bad",
                            "name": "write_file",
                            "args": {"file_path": "relative.txt", "content": "不要"},
                        },
                        {
                            "id": "other",
                            "name": "write_file",
                            "args": {"file_path": "/notes/other.md", "content": "另一份"},
                        },
                    ],
                ),
                AIMessage(content="第二轮结束"),
            ]
        )
        with TestClient(build_app(model)) as client:
            self.events(
                client,
                "files-a",
                [{"id": "u1", "role": "user", "content": "先写旧文件"}],
                forwardedProps={"permission": "full"},
            )
            self.events(
                client,
                "files-a",
                [{"id": "u2", "role": "user", "content": "再改预览"}],
                forwardedProps={"permission": "full"},
            )
            first = client.get("/api/agent/threads/files-a/files", params={"user": "u1"})
            second = client.get("/api/agent/threads/files-a/files", params={"user": "u2"})
            latest = client.get("/api/agent/threads/files-a/files")
            missing = client.get(
                "/api/agent/threads/files-a/files", params={"user": "nope"}
            )
            other = client.get("/api/agent/threads/files-b/files")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(
            [(item["path"], item["content"]) for item in first.json()["files"]],
            [("/notes/old.txt", "旧的")],
        )
        self.assertEqual(second.status_code, 200, second.text)
        saved = {item["path"]: item for item in second.json()["files"]}
        self.assertEqual(set(saved), {"/notes/preview.txt", "/notes/other.md", "/relative.txt"})
        self.assertEqual(saved["/relative.txt"]["content"], "不要")
        self.assertEqual(saved["/notes/preview.txt"]["content"], "第二版\n")
        self.assertEqual(saved["/notes/other.md"]["content"], "另一份")
        self.assertFalse(saved["/notes/preview.txt"]["truncated"])
        self.assertEqual(
            [item["path"] for item in latest.json()["files"]],
            [item["path"] for item in second.json()["files"]],
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(other.status_code, 404)

    def test_at_mention_sends_the_file_without_replacing_the_user_text(self):
        marker = "点名标记 ALPHA-MENTION\n"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "README.md").write_text(marker, encoding="utf-8")
            (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
            model = ScriptedModel(
                responses=[
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "id": "note",
                                "name": "write_file",
                                "args": {
                                    "file_path": "/notes/preview.txt",
                                    "content": "虚拟文件",
                                },
                            }
                        ],
                    ),
                    AIMessage(content="写好了"),
                    AIMessage(content="看到了"),
                ]
            )
            with (
                TestClient(build_app(model)) as client,
                patch.dict(os.environ, {"LAB_WORKSPACE": folder}),
            ):
                listed = client.get("/api/agent/workspace", params={"q": "readme"}).json()
                self.assertEqual([item["path"] for item in listed["files"]], ["README.md"])
                hidden = client.get("/api/agent/workspace", params={"q": ".env"}).json()
                self.assertEqual(hidden["files"], [])
                rejected = client.post(
                    "/api/agent",
                    json={
                        "threadId": "mention-bad",
                        "runId": "bad-run",
                        "messages": [{"id": "u", "role": "user", "content": "看密钥"}],
                        "tools": [],
                        "context": [],
                        "state": {},
                        "forwardedProps": {"files": ["../.env"]},
                    },
                )
                self.assertEqual(rejected.status_code, 422)
                self.events(
                    client,
                    "mention-thread",
                    [{"id": "u1", "role": "user", "content": "先写一份"}],
                    forwardedProps={"permission": "full"},
                )
                named = client.get(
                    "/api/agent/workspace",
                    params={"q": "preview", "thread": "mention-thread"},
                ).json()
                self.assertIn(
                    "notes/preview.txt", [item["path"] for item in named["files"]]
                )
                self.events(
                    client,
                    "mention-thread",
                    [{"id": "u2", "role": "user", "content": "看我点名的文件"}],
                    forwardedProps={
                        "files": ["README.md", "/notes/preview.txt"]
                    },
                )
                snap = client.get("/api/agent/threads/mention-thread").json()
        user = next(
            m for m in snap["messages"] if m["role"] == "user" and m["id"] == "u2"
        )
        self.assertEqual(user["content"], "看我点名的文件")
        self.assertNotIn(marker.strip(), user["content"])
        turn = snap["turns"][-1]
        self.assertEqual(turn["file_mentions"], ["README.md", "/notes/preview.txt"])
        loaded = {item["path"]: item["sha256"] for item in turn["model_calls"][0]["loaded_files"]}
        self.assertEqual(loaded["README.md"], hashlib.sha256(marker.encode()).hexdigest())
        self.assertEqual(
            loaded["/notes/preview.txt"],
            hashlib.sha256("虚拟文件".encode()).hexdigest(),
        )

    def test_selected_directory_limits_project_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "outside.txt").write_text("外面\n", encoding="utf-8")
            inside = root / "inside"
            inside.mkdir()
            (inside / "note.txt").write_text("里面\n", encoding="utf-8")
            (inside / "src").mkdir()
            model = ScriptedModel(responses=[AIMessage(content="好")])
            with (
                TestClient(build_app(model)) as client,
                patch.dict(os.environ, {"LAB_WORKSPACE": folder}),
            ):
                top = client.get("/api/agent/directories").json()
                self.assertEqual(top["path"], "")
                self.assertEqual(top["parent"], None)
                self.assertIn("inside", [item["name"] for item in top["directories"]])
                child = client.get(
                    "/api/agent/directories", params={"path": "inside"}
                ).json()
                self.assertEqual(child["name"], "inside")
                self.assertEqual(child["parent"], "")
                self.assertIn("src", [item["name"] for item in child["directories"]])
                self.assertEqual(
                    client.get(
                        "/api/agent/directories", params={"path": ".."}
                    ).status_code,
                    422,
                )
                named = client.get(
                    "/api/agent/workspace", params={"q": "note", "root": "inside"}
                ).json()
                self.assertEqual([item["path"] for item in named["files"]], ["note.txt"])
                hidden = client.get(
                    "/api/agent/workspace", params={"q": "outside", "root": "inside"}
                ).json()
                self.assertEqual(hidden["files"], [])
                thread = client.post("/api/agent/threads").json()
                saved = client.put(
                    f"/api/agent/threads/{thread['id']}/workspace",
                    json={"path": "inside"},
                )
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertEqual(
                    client.get(f"/api/agent/threads/{thread['id']}").json()["session"][
                        "workspace"
                    ],
                    "inside",
                )
                ceiling = client.get(
                    "/api/agent/workspace",
                    params={"q": "outside", "thread": thread["id"], "root": ""},
                ).json()
                self.assertEqual(
                    [item["path"] for item in ceiling["files"]], ["outside.txt"]
                )
                rejected = client.post(
                    "/api/agent",
                    json={
                        "threadId": thread["id"],
                        "runId": "outside",
                        "messages": [{"id": "u", "role": "user", "content": "看外面"}],
                        "tools": [],
                        "context": [],
                        "state": {},
                        "forwardedProps": {
                            "workspace": "inside",
                            "files": ["../outside.txt"],
                        },
                    },
                )
                self.assertEqual(rejected.status_code, 422)
                self.events(
                    client,
                    thread["id"],
                    [{"id": "u2", "role": "user", "content": "看里面"}],
                    forwardedProps={"workspace": "inside", "files": ["note.txt"]},
                )
                snap = client.get(f"/api/agent/threads/{thread['id']}").json()
        turn = snap["turns"][-1]
        self.assertEqual(turn["config_snapshot"]["workspace"], "inside")
        self.assertEqual(turn["model_calls"][0]["workspace"], "inside")
        self.assertEqual(
            turn["model_calls"][0]["loaded_files"][0]["sha256"],
            hashlib.sha256("里面\n".encode()).hexdigest(),
        )
        self.assertEqual(
            next(m["content"] for m in snap["messages"] if m["id"] == "u2"),
            "看里面",
        )

    def test_undo_restores_the_latest_turn_and_finished_turn_cannot_continue(self):
        model = ScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "w1",
                            "name": "write_file",
                            "args": {"file_path": "/notes/a.txt", "content": "第一版"},
                        }
                    ],
                ),
                AIMessage(content="写好了"),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "w2",
                            "name": "write_file",
                            "args": {"file_path": "/notes/b.txt", "content": "第二份"},
                        }
                    ],
                ),
                AIMessage(content="又写了"),
            ]
        )
        with TestClient(build_app(model)) as client:
            self.events(
                client,
                "undo-thread",
                [{"id": "u1", "role": "user", "content": "写第一份"}],
                forwardedProps={"permission": "full"},
            )
            self.events(
                client,
                "undo-thread",
                [{"id": "u2", "role": "user", "content": "写第二份"}],
                forwardedProps={"permission": "full"},
            )
            snap = client.get("/api/agent/threads/undo-thread").json()
            first, second = snap["turns"][0]["id"], snap["turns"][1]["id"]
            self.assertEqual(
                client.post(f"/api/agent/runs/{first}/undo").status_code, 409
            )
            kept = client.get(
                "/api/agent/threads/undo-thread/files", params={"user": "u1"}
            ).json()["files"]
            self.assertEqual(kept[0]["content"], "第一版")
            undone = client.post(f"/api/agent/runs/{second}/undo")
            self.assertEqual(undone.status_code, 200, undone.text)
            self.assertEqual(
                client.get(
                    "/api/agent/threads/undo-thread/files", params={"user": "u2"}
                ).json()["files"],
                [],
            )
            self.assertEqual(
                client.get(
                    "/api/agent/threads/undo-thread/files", params={"user": "u1"}
                ).json()["files"][0]["content"],
                "第一版",
            )
            desk = Path(os.environ["LAB_WORKSPACE"])
            self.assertTrue((desk / "notes" / "a.txt").is_file())
            self.assertEqual((desk / "notes" / "a.txt").read_text(encoding="utf-8"), "第一版")
            self.assertFalse((desk / "notes" / "b.txt").exists())
            self.assertTrue(
                client.get("/api/agent/threads/undo-thread").json()["turns"][1]["undone"]
            )
            self.assertEqual(
                client.post(f"/api/agent/runs/{second}/undo").status_code, 409
            )
            blocked = client.post(
                "/api/agent",
                json={
                    "threadId": "undo-thread",
                    "runId": "continue-finished",
                    "messages": [{"id": "u2", "role": "user", "content": "写第二份"}],
                    "tools": [],
                    "context": [],
                    "state": {},
                    "forwardedProps": {"continue_from": second},
                },
            )
            self.assertEqual(blocked.status_code, 409)

    def test_undo_removes_a_file_written_during_the_turn(self):
        model = ScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "save1",
                            "name": "write_file",
                            "args": {"file_path": "/scratch.txt", "content": "记一下"},
                        }
                    ],
                ),
                AIMessage(content="已保存"),
            ]
        )
        written = Path(os.environ["LAB_WORKSPACE"]) / "scratch.txt"
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "agent.db"
            with TestClient(build_app(model, db)) as client:
                paused = self.events(
                    client,
                    "note-undo",
                    [{"id": "u", "role": "user", "content": "保存"}],
                )
                interrupt = paused[-1]["outcome"]["interrupts"][0]
                self.events(
                    client,
                    "note-undo",
                    [],
                    resume=[
                        {
                            "interruptId": interrupt["id"],
                            "status": "resolved",
                            "payload": {"decisions": [{"type": "approve"}]},
                        }
                    ],
                )
                self.assertEqual(written.read_text(encoding="utf-8"), "记一下")
                turn = client.get("/api/agent/threads/note-undo").json()["turns"][0]["id"]
                undone = client.post(f"/api/agent/runs/{turn}/undo")
                self.assertEqual(undone.status_code, 200, undone.text)
                self.assertFalse(written.exists())

    def test_cancelled_turn_continues_from_the_pending_node(self):
        arrived = threading.Semaphore(0)
        release = threading.Event()

        class Hold(ScriptedModel):
            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                arrived.release()
                if not release.wait(5):
                    raise TimeoutError("task was not released")
                return super()._generate(messages, stop, run_manager, **kwargs)

        model = Hold(
            responses=[AIMessage(content="第一次"), AIMessage(content="续上了")]
        )
        with TestClient(build_app(model)) as client:
            thread = client.post("/api/agent/threads").json()["id"]
            errors = []
            captured = []

            def run():
                try:
                    response = client.post(
                        "/api/agent",
                        json={
                            "threadId": thread,
                            "runId": str(uuid4()),
                            "messages": [{"id": "u", "role": "user", "content": "慢一点"}],
                            "state": {},
                            "context": [],
                            "tools": [],
                            "forwardedProps": {},
                        },
                        headers={"Accept": "text/event-stream"},
                    )
                    response.raise_for_status()
                    captured.append(response.text)
                except Exception as exc:
                    errors.append(exc)

            worker = threading.Thread(target=run)
            worker.start()
            self.assertTrue(arrived.acquire(timeout=5))
            turn = client.get(f"/api/agent/threads/{thread}").json()["turns"][0]["id"]
            self.assertTrue(
                client.post(f"/api/agent/runs/{turn}/cancel").json()["cancelled"]
            )
            release.set()
            worker.join(timeout=10)
            self.assertEqual(errors, [])
            streamed = [
                json.loads(line[5:])
                for line in captured[0].splitlines()
                if line.startswith("data:")
            ]
            kinds = [(item["type"], item.get("stepName")) for item in streamed]
            self.assertLess(
                kinds.index(("STEP_STARTED", "model")),
                kinds.index(("STEP_FINISHED", "model")),
            )
            self.assertLess(
                kinds.index(("STEP_FINISHED", "model")),
                len(kinds) - 1,
            )
            self.assertEqual(streamed[-1]["type"], "RUN_FINISHED")
            self.assertEqual(streamed[-1]["outcome"]["type"], "cancelled")
            stopped = client.get(f"/api/agent/threads/{thread}").json()
            self.assertEqual(stopped["turns"][0]["status"], "cancelled")
            self.events(
                client,
                thread,
                [{"id": "u", "role": "user", "content": "慢一点"}],
                forwardedProps={"continue_from": turn},
            )
            recovered = client.get(f"/api/agent/threads/{thread}").json()
            self.assertEqual([item["id"] for item in recovered["turns"]], [turn])
            self.assertEqual(recovered["turns"][0]["status"], "completed")
            self.assertEqual(
                [item["content"] for item in recovered["messages"] if item["role"] == "user"],
                ["慢一点"],
            )
            self.assertEqual(
                [
                    item["content"]
                    for item in recovered["messages"]
                    if item["role"] == "assistant"
                ],
                ["续上了"],
            )

    def test_chat_and_readonly_tool(self):
        marker = Path(os.environ["LAB_WORKSPACE"]) / "marker.txt"
        marker.write_text("42\n", encoding="utf-8")
        model = ScriptedModel(
            responses=[
                AIMessage(content="你好"),
                AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "read1", "name": "read_file", "args": {"file_path": "/marker.txt"}}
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
            self.assertTrue(any("42" in e.get("content", "") for e in outputs), outputs)
