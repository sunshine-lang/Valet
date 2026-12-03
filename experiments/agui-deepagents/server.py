"""Local AG-UI server. A Valet chat ID is the LangGraph checkpoint thread ID."""

import asyncio
import json
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from ag_ui.core import RunAgentInput
from ag_ui.encoder import EventEncoder
from ag_ui_langgraph import LangGraphAgent
from ag_ui_langgraph.utils import langchain_messages_to_agui
from lab_config import LabSettings
from local_skills import list_skills, select_skills
from deepagents import create_deep_agent
from deepagents.backends.utils import file_data_to_string
from deepagents.middleware.subagents import GENERAL_PURPOSE_SUBAGENT
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from langchain.tools import ToolRuntime, tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field

from workspace_backend import WorkspaceFiles, disk_preview, restore_disk
from mentions import (
    list_mentionable,
    resolve_mentions,
    resolve_workspace,
    workspace_listing,
    workspace_root,
)
from runtime_policy import CallEvidence, RuntimeSettings, TurnDate, TurnPolicy

load_dotenv()


class OpenActivity:
    """Events the client still considers open, so a cancel can close them."""

    def __init__(self):
        self.steps = []
        self.text = []
        self.tools = []
        self.reasoning_messages = []
        self.reasoning = []
        self.subagents = []

    def see(self, event):
        kind = event.type
        sub = getattr(event, "subagent_run_id", None)
        if kind == "STEP_STARTED":
            self.steps.append((sub, event.step_name))
        elif kind == "STEP_FINISHED":
            self._drop(self.steps, (sub, event.step_name))
        elif kind == "TEXT_MESSAGE_START":
            self.text.append((sub, event.message_id))
        elif kind == "TEXT_MESSAGE_END":
            self._drop(self.text, (sub, event.message_id))
        elif kind == "TOOL_CALL_START":
            self.tools.append((sub, event.tool_call_id))
        elif kind == "TOOL_CALL_END":
            self._drop(self.tools, (sub, event.tool_call_id))
        elif kind == "REASONING_MESSAGE_START":
            self.reasoning_messages.append((sub, event.message_id))
        elif kind == "REASONING_MESSAGE_END":
            self._drop(self.reasoning_messages, (sub, event.message_id))
        elif kind == "REASONING_START":
            self.reasoning.append((sub, event.message_id))
        elif kind == "REASONING_END":
            self._drop(self.reasoning, (sub, event.message_id))
        elif kind == "SUBAGENT_STARTED":
            self.subagents.append(event.subagent_run_id)
        elif kind in ("SUBAGENT_FINISHED", "SUBAGENT_ERROR"):
            self._drop(self.subagents, event.subagent_run_id)

    @staticmethod
    def _drop(bucket, key):
        try:
            bucket.remove(key)
        except ValueError:
            pass

    def close(self):
        from ag_ui.core import (
            ReasoningEndEvent,
            ReasoningMessageEndEvent,
            StepFinishedEvent,
            SubagentFinishedEvent,
            TextMessageEndEvent,
            ToolCallEndEvent,
        )

        events = []
        for sub, tool_call_id in reversed(self.tools):
            events.append(ToolCallEndEvent(tool_call_id=tool_call_id, subagent_run_id=sub))
        for sub, message_id in reversed(self.text):
            events.append(TextMessageEndEvent(message_id=message_id, subagent_run_id=sub))
        for sub, message_id in reversed(self.reasoning_messages):
            events.append(
                ReasoningMessageEndEvent(message_id=message_id, subagent_run_id=sub)
            )
        for sub, message_id in reversed(self.reasoning):
            events.append(ReasoningEndEvent(message_id=message_id, subagent_run_id=sub))
        for sub, name in reversed(self.steps):
            events.append(StepFinishedEvent(step_name=name, subagent_run_id=sub))
        for sub_id in reversed(self.subagents):
            events.append(SubagentFinishedEvent(subagent_run_id=sub_id))
        return events


class WorkspaceChoice(BaseModel):
    path: str = ""


def now():
    return datetime.now(UTC).isoformat()


def config(thread):
    return {"configurable": {"thread_id": thread}}


PREVIEW_LIMIT = 20_000
WRITE_TOOLS = frozenset({"write_file", "edit_file"})


def _message_text(message):
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(str(part.get("text", "")))
        return "".join(parts)
    return ""


def _failed_tool(message):
    if getattr(message, "status", None) == "error":
        return True
    return _message_text(message).startswith("Error")


def _file_preview(path, data):
    encoding = data.get("encoding") or "utf-8"
    binary = encoding == "base64"
    truncated = False
    content = ""
    if not binary:
        content = file_data_to_string(data)
        if len(content) > PREVIEW_LIMIT:
            content = content[:PREVIEW_LIMIT]
            truncated = True
    name = path.rstrip("/").rsplit("/", 1)[-1] or path
    return {
        "path": path,
        "name": name,
        "content": content,
        "encoding": encoding,
        "truncated": truncated,
        "binary": binary,
    }


def files_written_in_turn(state, user_id, root=None):
    """Files a turn successfully wrote or edited. None when that turn is absent."""
    messages = list(state.values.get("messages") or [])
    start = None
    for index, message in enumerate(messages):
        if getattr(message, "type", None) not in ("human", "user"):
            continue
        if user_id is None or getattr(message, "id", None) == user_id:
            start = index
            if user_id is not None:
                break
    if start is None:
        return None
    calls = {}
    paths = []
    for message in messages[start + 1 :]:
        if getattr(message, "type", None) in ("human", "user"):
            break
        for call in getattr(message, "tool_calls", None) or []:
            if call.get("name") not in WRITE_TOOLS:
                continue
            args = call.get("args") or {}
            path = args.get("file_path") or args.get("path")
            call_id = call.get("id")
            if isinstance(path, str) and path and call_id:
                calls[call_id] = path
        call_id = getattr(message, "tool_call_id", None)
        if (
            getattr(message, "type", None) == "tool"
            and call_id in calls
            and not _failed_tool(message)
        ):
            path = calls[call_id]
            if path not in paths:
                paths.append(path)
    stored = state.values.get("files") or {}
    previews = []
    for path in paths:
        data = stored.get(path)
        if isinstance(data, dict):
            previews.append(_file_preview(path, data))
            continue
        if root is not None:
            shown = disk_preview(root, path, PREVIEW_LIMIT)
            if shown is not None:
                previews.append(shown)
    return previews


WRITE_APPROVAL = ("write_file", "edit_file", "delete", "save_note")


def approval_for(permission: str, enabled) -> dict:
    if permission == "full":
        chosen = ()
    elif permission == "ask":
        chosen = WRITE_APPROVAL
    else:
        chosen = ("save_note",)
    allowed = set(enabled)
    return {
        name: {"allowed_decisions": ["approve", "reject"]}
        for name in chosen
        if name in allowed
    }


@tool
def double_number(number: int) -> int:
    """Double an integer. Use this tool for requests to double a number."""
    return number * 2


def pending_reviews(state):
    messages = state.values.get("messages", [])
    assistant = next(
        (m for m in reversed(messages) if getattr(m, "tool_calls", None)), None
    )
    calls = list(assistant.tool_calls) if assistant else []
    reviews = []
    for interrupt in state.interrupts:
        actions = []
        for action in interrupt.value["action_requests"]:
            call = next(
                c
                for c in calls
                if c["name"] == action["name"] and c["args"] == action["args"]
            )
            calls.remove(call)
            actions.append(
                {"id": call["id"], "name": call["name"], "args": call["args"]}
            )
        reviews.append({"id": interrupt.id, "actions": actions})
    return reviews


@asynccontextmanager
async def transaction(db):
    """Yield the event loop while LangGraph's async checkpointer owns the SQLite writer."""
    deadline = time.monotonic() + 10
    while True:
        try:
            db.execute("BEGIN IMMEDIATE")
            break
        except sqlite3.OperationalError as exc:
            if (
                exc.sqlite_errorcode & 255 != sqlite3.SQLITE_BUSY
                or time.monotonic() >= deadline
            ):
                raise
            await asyncio.sleep(0.02)
    # The short caller transaction contains no awaits after acquiring the writer.
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def build_app(model, database=":memory:"):
    @asynccontextmanager
    async def lifespan(app):
        db = sqlite3.connect(database, timeout=0.02)
        db.row_factory = sqlite3.Row
        db.executescript("""
          PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS runtime_settings(id INTEGER PRIMARY KEY, data TEXT, updated_at TEXT);
          CREATE TABLE IF NOT EXISTS runtime_keys(provider TEXT, base TEXT, secret TEXT, PRIMARY KEY(provider,base));
          CREATE TABLE IF NOT EXISTS turn_policy(turn TEXT PRIMARY KEY, config TEXT NOT NULL, skills TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS model_calls(attempt TEXT, call TEXT, data TEXT, PRIMARY KEY(attempt,call));
          CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY, title TEXT, created_at TEXT, updated_at TEXT, workspace TEXT NOT NULL DEFAULT '');
          CREATE TABLE IF NOT EXISTS turns(id TEXT PRIMARY KEY, thread TEXT, user_id TEXT, text TEXT,
            started_at TEXT, ended_at TEXT, status TEXT, error TEXT, UNIQUE(thread,user_id));
          CREATE INDEX IF NOT EXISTS turns_thread ON turns(thread,started_at);
          CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY, turn TEXT, rejected TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS notes(thread TEXT, call_id TEXT, text TEXT, invocations INTEGER,
            PRIMARY KEY(thread, call_id));
          CREATE TABLE IF NOT EXISTS feedback(thread TEXT, message TEXT, value TEXT, PRIMARY KEY(thread,message));
          CREATE TABLE IF NOT EXISTS turn_checkpoint(turn TEXT PRIMARY KEY, before TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
        """)
        columns = {row[1] for row in db.execute("PRAGMA table_info(threads)")}
        if "workspace" not in columns:
            db.execute(
                "ALTER TABLE threads ADD COLUMN workspace TEXT NOT NULL DEFAULT ''"
            )

        @tool
        async def save_note(
            text: Annotated[str, Field(min_length=1, max_length=1000)],
            runtime: ToolRuntime,
        ) -> str:
            """Save one short note after human approval."""
            thread = runtime.config["configurable"]["thread_id"]
            async with transaction(db):
                saved = db.execute(
                    """
                    INSERT INTO notes VALUES(?,?,?,1) ON CONFLICT(thread,call_id)
                    DO UPDATE SET invocations=invocations+1 RETURNING text
                """,
                    (thread, runtime.tool_call_id, text),
                ).fetchone()[0]
            return f"已保存便签：{saved}"

        try:
            async with AsyncSqliteSaver.from_conn_string(str(database)) as saver:
                custom_tools = [double_number, save_note]
                graph = create_deep_agent(
                    model=model,
                    tools=custom_tools,
                    checkpointer=saver,
                    interrupt_on={
                        "save_note": {"allowed_decisions": ["approve", "reject"]}
                    },
                    system_prompt="你是 Valet 中文助手。普通聊天直接回答。翻倍必须调用 double_number；保存便签调用 save_note，由系统审批。只根据工具结果报告成功或拒绝。简短回答。",
                )
                catalog = dict(graph.nodes["tools"].bound.tools_by_name)
                # StateBackend implements file operations, but has no shell executor.
                catalog.pop("execute", None)
                settings = RuntimeSettings(db, model, catalog)
                app.state.settings, app.state.catalog = settings, catalog
                app.state.graph, app.state.db = graph, db

                def turn_bridge(cfg, skills, evidence, calendar, files=(), workspace="", permission="assist", root=None):
                    selected_model = settings.make_model(cfg)
                    enabled = cfg.enabled_tools if cfg.tool_calling else []
                    policy = TurnPolicy(enabled, skills, calendar, files, workspace)
                    custom = [t for t in custom_tools if t.name in enabled]
                    approval = approval_for(permission, enabled)
                    journal = {}
                    backend = WorkspaceFiles(root, journal) if root is not None else None
                    turn_graph = create_deep_agent(
                        model=selected_model,
                        tools=custom,
                        middleware=[policy],
                        system_prompt=cfg.system_prompt,
                        checkpointer=saver,
                        interrupt_on=approval,
                        backend=backend,
                        subagents=[
                            {
                                **GENERAL_PURPOSE_SUBAGENT,
                                "model": selected_model,
                                "tools": custom,
                                "middleware": [policy],
                                "interrupt_on": approval,
                            }
                        ],
                    )
                    agent = LangGraphAgent(
                        name="lab",
                        graph=turn_graph,
                        config={
                            "callbacks": [evidence],
                            "recursion_limit": 2 * cfg.max_steps + 8,
                        },
                        emit_interrupt_outcome=True,
                        enable_legacy_on_interrupt_event=False,
                        emit_raw_events=False,
                    )
                    agent.disk_journal = journal
                    return agent

                app.state.turn_bridge = turn_bridge
                # A crash between the graph checkpoint and the UI index must not lose an approval.
                for turn in db.execute(
                    "SELECT * FROM turns WHERE status='running'"
                ).fetchall():
                    state = await graph.aget_state(config(turn["thread"]))
                    history = state.values.get("messages", [])
                    finished = (
                        any(m.id == turn["user_id"] for m in history)
                        and history[-1].type == "ai"
                        and not state.next
                    )
                    status = (
                        "awaiting_confirmation"
                        if state.interrupts
                        else "completed"
                        if finished
                        else "failed"
                    )
                    await update_status(
                        turn["id"],
                        status,
                        "运行因服务重启中断" if status == "failed" else None,
                    )
                yield
                await asyncio.gather(*list(active.values()), return_exceptions=True)
        finally:
            db.close()

    app = FastAPI(title="Valet AG-UI lab", lifespan=lifespan)
    active = {}
    admission = asyncio.Lock()

    async def update_status(turn, status, error=None):
        db = app.state.db
        stamp = now()
        async with transaction(db):
            db.execute(
                "UPDATE turns SET status=?, ended_at=?, error=? WHERE id=?",
                (
                    status,
                    None if status == "awaiting_confirmation" else stamp,
                    error,
                    turn,
                ),
            )
            db.execute(
                "UPDATE threads SET updated_at=? WHERE id=(SELECT thread FROM turns WHERE id=?)",
                (stamp, turn),
            )

    @app.get("/api/agent/config")
    async def read_config():
        settings = app.state.settings
        updated = app.state.db.execute(
            "SELECT updated_at FROM runtime_settings WHERE id=1"
        ).fetchone()
        return {
            "config": settings.public(settings.current()),
            "defaults": settings.public(settings.defaults),
            "updated_at": updated[0] if updated else None,
        }

    @app.put("/api/agent/config")
    async def write_config(body: LabSettings):
        async with transaction(app.state.db):
            app.state.settings.save(body, now())
        return await read_config()

    @app.get("/api/agent/tools")
    async def tools():
        return [
            {
                "name": t.name,
                "description": t.description,
                "parameters": t.tool_call_schema.model_json_schema(),
                "requires_confirmation": t.name == "save_note",
                "timeout_s": (t.metadata or {}).get(
                    "timeout_s", app.state.settings.current().run_timeout_s
                ),
                "example": False,
                "probes": "Deep Agents",
            }
            for t in app.state.catalog.values()
        ]

    @app.get("/api/agent/providers")
    async def providers():
        return app.state.settings.providers()

    @app.get("/api/agent/skills")
    async def skills():
        return {"skills": [{key: item[key] for key in ("name", "title", "description", "source", "installed")} for item in list_skills()]}

    @app.get("/api/agent/skills/{name}")
    async def skill(name: str):
        found = next((item for item in list_skills() if item["name"] == name), None)
        if found is None:
            raise HTTPException(404, "技能不存在")
        return found

    @app.post("/api/agent/model-test")
    async def test_connection(body: LabSettings):
        try:
            await app.state.settings.make_model(body).ainvoke("Reply OK.")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, f"模型连接失败：{type(exc).__name__}") from exc
        return {"ok": True}

    def turn_rows(where, args=()):
        result = []
        db = app.state.db
        for r in db.execute(
            f"SELECT t.*,p.config,p.skills FROM turns t LEFT JOIN turn_policy p ON p.turn=t.id {where}",
            args,
        ):
            row = dict(r)
            row["config_snapshot"] = json.loads(row.pop("config") or "null")
            row["skill_names"] = [
                item["name"] for item in json.loads(row.pop("skills") or "[]")
            ]
            row["file_mentions"] = list((row["config_snapshot"] or {}).get("file_mentions") or [])
            checkpoint = db.execute(
                "SELECT undone FROM turn_checkpoint WHERE turn=?", (row["id"],)
            ).fetchone()
            row["undone"] = bool(checkpoint["undone"]) if checkpoint else False
            row["model_calls"] = [
                json.loads(c[0])
                for c in db.execute(
                    "SELECT data FROM model_calls JOIN attempts ON attempt=attempts.id WHERE turn=? ORDER BY model_calls.rowid",
                    (row["id"],),
                )
            ]
            result.append(row)
        return result

    @app.get("/api/agent/health")
    async def health():
        settings = app.state.settings
        cfg = settings.current()
        return {
            "ok": True,
            "name": "Valet",
            "llm_provider": "ag-ui",
            "llm_configured": bool(settings.credentials(cfg)[0])
            or not isinstance(model, ChatOpenAI),
            "model": cfg.model,
            "setup_message": None,
        }

    @app.post("/api/agent/threads")
    async def create_thread():
        stamp = now()
        thread = "ag-" + str(uuid4())
        db = app.state.db
        async with transaction(db):
            db.execute(
                "INSERT INTO threads(id, title, created_at, updated_at) VALUES(?,?,?,?)",
                (thread, "新对话", stamp, stamp),
            )
        return dict(
            db.execute("SELECT * FROM threads WHERE id=?", (thread,)).fetchone()
        )

    @app.get("/api/agent/threads")
    async def threads():
        return [
            dict(r)
            for r in app.state.db.execute(
                """
                SELECT threads.*, (
                  SELECT status FROM turns
                  WHERE thread = threads.id
                  ORDER BY started_at DESC LIMIT 1
                ) AS status
                FROM threads
                WHERE id LIKE 'ag-%'
                ORDER BY updated_at DESC
                """
            )
        ]

    @app.get("/api/agent/threads/{thread}")
    async def snapshot(thread: str):
        db = app.state.db
        session = db.execute("SELECT * FROM threads WHERE id=?", (thread,)).fetchone()
        if not session:
            raise HTTPException(404, "会话不存在")
        state = await app.state.graph.aget_state(config(thread))
        messages = langchain_messages_to_agui(state.values.get("messages", []))
        turns = turn_rows("WHERE t.thread=? ORDER BY t.started_at", (thread,))
        rejected = [
            cid
            for r in db.execute(
                "SELECT rejected FROM attempts JOIN turns ON turn=turns.id WHERE thread=?",
                (thread,),
            )
            for cid in json.loads(r[0])
        ]
        return {
            "session": dict(session),
            "messages": [
                m.model_dump(mode="json", by_alias=True, exclude_none=True)
                for m in messages
                if m.role in ("user", "assistant", "tool")
            ],
            "turns": turns,
            "pending": pending_reviews(state),
            "rejected": rejected,
            "feedback": {
                r[0]: json.loads(r[1])
                for r in db.execute(
                    "SELECT message,value FROM feedback WHERE thread=?", (thread,)
                )
            },
        }

    @app.get("/api/agent/directories")
    async def directories(path: str = ""):
        ceiling = workspace_root()
        return workspace_listing(resolve_workspace(path, ceiling), ceiling)

    @app.put("/api/agent/threads/{thread}/workspace")
    async def choose_workspace(thread: str, body: WorkspaceChoice):
        relative = body.path
        resolve_workspace(relative, workspace_root())
        db = app.state.db
        if not db.execute("SELECT id FROM threads WHERE id=?", (thread,)).fetchone():
            raise HTTPException(404, "会话不存在")
        async with transaction(db):
            db.execute(
                "UPDATE threads SET workspace=?, updated_at=? WHERE id=?",
                (relative, now(), thread),
            )
        return {"path": relative}

    @app.get("/api/agent/workspace")
    async def workspace(request: Request, q: str = "", thread: str = "", root: str = ""):
        ceiling = workspace_root()
        explicit = "root" in request.query_params
        relative = root if explicit else ""
        virtual = {}
        if thread:
            session = app.state.db.execute(
                "SELECT workspace FROM threads WHERE id=?", (thread,)
            ).fetchone()
            if session:
                if not explicit:
                    relative = session["workspace"] or ""
                state = await app.state.graph.aget_state(config(thread))
                virtual = state.values.get("files") or {}
        return {
            "files": list_mentionable(
                resolve_workspace(relative, ceiling), q, virtual
            )
        }

    @app.get("/api/agent/threads/{thread}/files")
    async def thread_files(thread: str, user: str | None = None):
        session = app.state.db.execute(
            "SELECT id FROM threads WHERE id=?", (thread,)
        ).fetchone()
        if not session:
            raise HTTPException(404, "会话不存在")
        row = app.state.db.execute(
            "SELECT workspace FROM threads WHERE id=?", (thread,)
        ).fetchone()
        root = resolve_workspace((row["workspace"] if row else "") or "", workspace_root())
        state = await app.state.graph.aget_state(config(thread))
        files = files_written_in_turn(state, user, root)
        if files is None:
            raise HTTPException(404, "这一轮不存在")
        return {"files": files}

    @app.get("/api/agent/runs")
    async def list_runs():
        return turn_rows("WHERE t.thread LIKE 'ag-%' ORDER BY t.started_at DESC")

    @app.get("/api/agent/runs/{turn}")
    async def trace(turn: str):
        record = app.state.db.execute(
            "SELECT thread FROM turns WHERE id=?", (turn,)
        ).fetchone()
        if not record:
            raise HTTPException(404, "运行不存在")
        return await snapshot(record["thread"])

    @app.post("/api/agent/runs/{turn}/cancel")
    async def cancel(turn: str):
        record = app.state.db.execute(
            "SELECT thread FROM turns WHERE id=? AND status='running'", (turn,)
        ).fetchone()
        task = active.get(record["thread"]) if record else None
        if task:
            task.cancel()
        return {"cancelled": bool(task)}

    async def finished_step(graph, thread):
        """Name a node the latest checkpoint already ran, so AG-UI resumes `next`.

        Continue mode only accepts a node that finished. The pending node is
        still listed in `next`, and naming it makes AG-UI start over. The node
        that led here is in the previous checkpoint's `next`.
        """
        history = []
        async for snap in graph.aget_state_history(config(thread), limit=2):
            history.append(snap)
        if len(history) < 2 or not history[0].next:
            return None
        latest = history[0]
        if (latest.metadata or {}).get("source") != "loop":
            return None
        for name in history[1].next or ():
            if name and name not in latest.next and name != "__end__":
                return name
        return None

    def file_snapshot(state):
        files = {}
        for path, data in (state.values.get("files") or {}).items():
            if isinstance(path, str) and isinstance(data, dict):
                files[path] = {
                    key: data[key]
                    for key in ("content", "encoding", "created_at", "modified_at")
                    if key in data
                }
        return files

    @app.post("/api/agent/runs/{turn}/undo")
    async def undo_turn(turn: str):
        db = app.state.db
        record = db.execute("SELECT * FROM turns WHERE id=?", (turn,)).fetchone()
        if not record:
            raise HTTPException(404, "这一轮不存在")
        if record["status"] == "running":
            raise HTTPException(409, "这一轮还在执行")
        latest = db.execute(
            "SELECT id FROM turns WHERE thread=? ORDER BY started_at DESC LIMIT 1",
            (record["thread"],),
        ).fetchone()
        if not latest or latest["id"] != turn:
            raise HTTPException(409, "只能撤销最近一轮")
        saved = db.execute(
            "SELECT before, undone FROM turn_checkpoint WHERE turn=?", (turn,)
        ).fetchone()
        if not saved:
            raise HTTPException(404, "这一轮没有检查点")
        if saved["undone"]:
            raise HTTPException(409, "这一轮已经撤销")
        before = json.loads(saved["before"])
        before_files = before.get("files") or {}
        before_notes = set(before.get("notes") or [])
        state = await app.state.graph.aget_state(config(record["thread"]))
        current = file_snapshot(state)
        update = {}
        for path, data in before_files.items():
            if current.get(path) != data:
                update[path] = data
        for path in current:
            if path not in before_files:
                update[path] = None
        if update:
            await app.state.graph.aupdate_state(config(record["thread"]), {"files": update})
        saved_workspace = db.execute(
            "SELECT workspace FROM threads WHERE id=?", (record["thread"],)
        ).fetchone()
        restore_disk(
            resolve_workspace((saved_workspace["workspace"] if saved_workspace else "") or "", workspace_root()),
            before.get("disk") or {},
        )
        async with transaction(db):
            for (call_id,) in db.execute(
                "SELECT call_id FROM notes WHERE thread=?", (record["thread"],)
            ):
                if call_id not in before_notes:
                    db.execute(
                        "DELETE FROM notes WHERE thread=? AND call_id=?",
                        (record["thread"], call_id),
                    )
            db.execute("UPDATE turn_checkpoint SET undone=1 WHERE turn=?", (turn,))
        return {"undone": True}

    @app.delete("/api/agent/threads/{thread}")
    async def delete_thread(thread: str):
        async with admission:
            if thread in active:
                raise HTTPException(409, "会话仍在执行")
            await app.state.graph.checkpointer.adelete_thread(thread)
            db = app.state.db
            async with transaction(db):
                db.execute(
                    "DELETE FROM model_calls WHERE attempt IN (SELECT attempts.id FROM attempts JOIN turns ON turns.id=attempts.turn WHERE thread=?)",
                    (thread,),
                )
                db.execute(
                    "DELETE FROM turn_policy WHERE turn IN (SELECT id FROM turns WHERE thread=?)",
                    (thread,),
                )
                db.execute(
                    "DELETE FROM attempts WHERE turn IN (SELECT id FROM turns WHERE thread=?)",
                    (thread,),
                )
                db.execute(
                    "DELETE FROM turn_checkpoint WHERE turn IN (SELECT id FROM turns WHERE thread=?)",
                    (thread,),
                )
                for table in ("feedback", "notes", "turns"):
                    db.execute(f"DELETE FROM {table} WHERE thread=?", (thread,))
                db.execute("DELETE FROM threads WHERE id=?", (thread,))

    @app.put("/api/agent/threads/{thread}/feedback/{message}")
    async def feedback(thread: str, message: str, request: Request):
        value = await request.json()
        db = app.state.db
        async with transaction(db):
            db.execute(
                "INSERT OR REPLACE INTO feedback VALUES(?,?,?)",
                (thread, message, json.dumps(value)),
            )
        return {"message_id": message, "feedback": value}

    @app.post("/api/agent")
    async def run(body: RunAgentInput, request: Request):
        db, thread = app.state.db, body.thread_id
        async with admission:
            if (
                thread in active
                or db.execute(
                    "SELECT 1 FROM attempts WHERE id=?", (body.run_id,)
                ).fetchone()
            ):
                raise HTTPException(409, "该请求正在执行或已经处理")
            state = await app.state.graph.aget_state(config(thread))
            pending = pending_reviews(state)
            rejected = []
            props = body.forwarded_props if isinstance(body.forwarded_props, dict) else {}
            continue_from = props.get("continue_from") if not body.resume else None
            continuing = False
            node_name = None
            if continue_from:
                if not isinstance(continue_from, str):
                    raise HTTPException(422, "检查点无效")
                record = db.execute(
                    "SELECT * FROM turns WHERE id=? AND thread=?",
                    (continue_from, thread),
                ).fetchone()
                if not record:
                    raise HTTPException(404, "这一轮不存在")
                if record["status"] not in ("cancelled", "failed"):
                    raise HTTPException(409, "这一轮不需要继续")
                if pending:
                    raise HTTPException(409, "请先处理待审批动作")
                node_name = await finished_step(app.state.graph, thread)
                if not node_name:
                    raise HTTPException(409, "这一轮已经结束，没有可继续的位置")
                if not body.messages or body.messages[-1].role != "user":
                    raise HTTPException(422, "需要原来的用户消息")
                user = body.messages[-1]
                if user.id != record["user_id"]:
                    raise HTTPException(422, "继续必须使用原来的消息")
                turn = record["id"]
                incoming = [user]
                continuing = True
            elif body.resume:
                answers = {entry.interrupt_id: entry for entry in body.resume}
                if (
                    len(answers) != len(body.resume)
                    or not pending
                    or set(answers) != {p["id"] for p in pending}
                ):
                    raise HTTPException(409, "审批已经处理或已失效")
                for group in pending:
                    entry = answers[group["id"]]
                    decisions = (
                        entry.payload.get("decisions")
                        if isinstance(entry.payload, dict)
                        else None
                    )
                    if (
                        entry.status != "resolved"
                        or not isinstance(decisions, list)
                        or len(decisions) != len(group["actions"])
                    ):
                        raise HTTPException(422, "审批决定数量不匹配")
                    for action, decision in zip(
                        group["actions"], decisions, strict=True
                    ):
                        if not isinstance(decision, dict) or decision.get(
                            "type"
                        ) not in ("approve", "reject"):
                            raise HTTPException(422, "不支持的审批决定")
                        if decision["type"] == "reject":
                            rejected.append(action["id"])
                turn = db.execute(
                    "SELECT id FROM turns WHERE thread=? ORDER BY started_at DESC LIMIT 1",
                    (thread,),
                ).fetchone()[0]
                incoming = []
            else:
                if pending:
                    raise HTTPException(409, "请先处理待审批动作")
                if not body.messages or body.messages[-1].role != "user":
                    raise HTTPException(422, "需要一条新的用户消息")
                user = body.messages[-1]
                if db.execute(
                    "SELECT 1 FROM turns WHERE thread=? AND user_id=?",
                    (thread, user.id),
                ).fetchone():
                    raise HTTPException(409, "这条消息已经处理")
                if not isinstance(user.content, str):
                    raise HTTPException(422, "当前实验支持文本消息")
                turn, incoming = body.run_id, [user]
            settings = app.state.settings
            cfg = settings.current()
            skills = []
            mentions = []
            ceiling = workspace_root()
            relative, directory, label = "", ceiling, ceiling.name
            stamp = now()
            zone = (
                request.headers.get("X-Valet-Time-Zone")
                or "Asia/Shanghai"
            )
            checkpoint_before = None
            turn_stamp = stamp
            permission = "assist"
            if body.resume or continuing:
                turn_stamp = db.execute(
                    "SELECT started_at FROM turns WHERE id=?", (turn,)
                ).fetchone()[0]
                zone = (
                    "Asia/Shanghai"
                )  # Older checkpoints have no browser timezone.
                saved = db.execute(
                    "SELECT config,skills FROM turn_policy WHERE turn=?", (turn,)
                ).fetchone()
                cfg = (
                    settings.defaults
                )  # P0 checkpoints predate per-turn configuration.
                if saved:
                    stored_config = json.loads(saved["config"])
                    zone = stored_config.get("time_zone", zone)
                    cfg = LabSettings.model_validate(stored_config)
                    skills = json.loads(saved["skills"])
                    relative = stored_config.get("workspace") or ""
                    permission = stored_config.get("permission") or "assist"
                    directory = resolve_workspace(relative, ceiling)
                    label = relative or directory.name
                    state = await app.state.graph.aget_state(config(thread))
                    mentions = resolve_mentions(
                        directory,
                        stored_config.get("file_mentions") or [],
                        state.values.get("files") or {},
                        strict=False,
                    )
            else:
                props = body.forwarded_props or {}
                if not isinstance(props, dict):
                    raise HTTPException(422, "本轮选项必须是对象")
                skills = select_skills(props.get("skills", []))
                raw_permission = props.get("permission") or "assist"
                if raw_permission not in ("ask", "assist", "full"):
                    raise HTTPException(422, "权限无效")
                permission = raw_permission
                chosen = props.get("workspace", None)
                if chosen is None:
                    saved_workspace = db.execute(
                        "SELECT workspace FROM threads WHERE id=?", (thread,)
                    ).fetchone()
                    chosen = saved_workspace["workspace"] if saved_workspace else ""
                relative = chosen or ""
                directory = resolve_workspace(relative, ceiling)
                label = relative or directory.name
                state = await app.state.graph.aget_state(config(thread))
                mentions = resolve_mentions(
                    directory,
                    props.get("files", []),
                    state.values.get("files") or {},
                    strict=True,
                )
                checkpoint_before = json.dumps(
                    {
                        "files": file_snapshot(state),
                        "notes": [
                            row[0]
                            for row in db.execute(
                                "SELECT call_id FROM notes WHERE thread=?", (thread,)
                            )
                        ],
                    },
                    ensure_ascii=False,
                )
            calendar = TurnDate.at(turn_stamp, zone)
            evidence = CallEvidence(skills, calendar, mentions, label)
            bridge = app.state.turn_bridge(
                cfg, skills, evidence, calendar, mentions, label, permission, directory
            )
            async with transaction(db):
                if not body.resume and not continuing:
                    db.execute(
                        "INSERT INTO turn_policy VALUES(?,?,?)",
                        (
                            turn,
                            json.dumps(
                                {
                                    **cfg.snapshot_dict(),
                                    "time_zone": calendar.zone,
                                    "local_date": calendar.date,
                                    "file_mentions": [item["path"] for item in mentions],
                                    "workspace": relative,
                                    "permission": permission,
                                }
                            ),
                            json.dumps(skills, ensure_ascii=False),
                        ),
                    )
                    db.execute(
                        "INSERT OR IGNORE INTO threads(id, title, created_at, updated_at) VALUES(?,?,?,?)",
                        (thread, "新对话", stamp, stamp),
                    )
                    db.execute(
                        "UPDATE threads SET title=? WHERE id=? AND NOT EXISTS (SELECT 1 FROM turns WHERE thread=?)",
                        (user.content[:40], thread, thread),
                    )
                    db.execute(
                        "UPDATE threads SET workspace=? WHERE id=?", (relative, thread)
                    )
                    db.execute(
                        "INSERT INTO turns VALUES(?,?,?,?,?,NULL,'running',NULL)",
                        (turn, thread, user.id, user.content, stamp),
                    )
                    db.execute(
                        "INSERT INTO turn_checkpoint(turn, before, undone) VALUES(?,?,0)",
                        (turn, checkpoint_before or '{"files":{},"notes":[]}'),
                    )
                else:
                    db.execute(
                        "UPDATE turns SET status='running',ended_at=NULL WHERE id=?",
                        (turn,),
                    )
                db.execute(
                    "INSERT INTO attempts VALUES(?,?,?)",
                    (body.run_id, turn, json.dumps(rejected)),
                )
            clean = body.model_copy(
                update={
                    "messages": incoming,
                    "state": {},
                    "tools": [],
                    "context": [],
                    "forwarded_props": {"node_name": node_name} if node_name else {},
                }
            )
            queue = asyncio.Queue()
            subscribed = True
            encoder = EventEncoder(accept=request.headers.get("accept"))

            async def execute():
                activity = OpenActivity()
                try:
                    terminal = False
                    async for event in bridge.run(clean):
                        activity.see(event)
                        if event.type == "RUN_FINISHED":
                            final = await app.state.graph.aget_state(config(thread))
                            await update_status(
                                turn,
                                "awaiting_confirmation"
                                if final.interrupts
                                else "completed",
                            )
                            terminal = True
                        elif event.type == "RUN_ERROR":
                            await update_status(turn, "failed", event.message)
                            terminal = True
                        if subscribed:
                            queue.put_nowait(encoder.encode(event))
                    if not terminal:
                        raise RuntimeError("AG-UI 流缺少结束事件")
                except asyncio.CancelledError:
                    await update_status(turn, "cancelled")
                    if subscribed:
                        from ag_ui.core import RunFinishedEvent

                        for event in activity.close():
                            queue.put_nowait(encoder.encode(event))
                        queue.put_nowait(
                            encoder.encode(
                                RunFinishedEvent(
                                    thread_id=thread,
                                    run_id=body.run_id,
                                    outcome={"type": "cancelled"},
                                )
                            )
                        )
                except Exception as exc:  # noqa: BLE001 -- turn unexpected execution failures into terminal AG-UI events
                    await update_status(turn, "failed", str(exc))
                    if subscribed:
                        from ag_ui.core import RunErrorEvent

                        queue.put_nowait(
                            encoder.encode(RunErrorEvent(message=str(exc)))
                        )
                finally:
                    try:
                        async with transaction(db):
                            journal = getattr(bridge, "disk_journal", None) or {}
                            row = db.execute(
                                "SELECT before FROM turn_checkpoint WHERE turn=?", (turn,)
                            ).fetchone()
                            if row and journal:
                                before = json.loads(row["before"])
                                disk = before.setdefault("disk", {})
                                for path, prior in journal.items():
                                    disk.setdefault(path, prior)
                                db.execute(
                                    "UPDATE turn_checkpoint SET before=? WHERE turn=?",
                                    (json.dumps(before, ensure_ascii=False), turn),
                                )
                            db.executemany(
                                "INSERT OR REPLACE INTO model_calls VALUES(?,?,?)",
                                [
                                    (
                                        body.run_id,
                                        cid,
                                        json.dumps(call, ensure_ascii=False),
                                    )
                                    for cid, call in evidence.calls.items()
                                ],
                            )
                    finally:
                        active.pop(thread, None)
                        queue.put_nowait(None)

            active[thread] = asyncio.create_task(execute())

        async def stream():
            nonlocal subscribed
            try:
                while (frame := await queue.get()) is not None:
                    yield frame
            finally:
                subscribed = False

        return StreamingResponse(stream(), media_type=encoder.get_content_type())

    return app


def create_app():
    base_url = os.getenv(
        "LAB_MODEL_BASE_URL",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    )
    key = os.getenv("LAB_MODEL_API_KEY") or ""
    if not key and "siliconflow." in base_url:
        key = os.getenv("SILICONFLOW_API_KEY") or ""
    if not key:
        key = os.getenv("DASHSCOPE_API_KEY") or ""
    # The settings page can supply credentials after startup.
    database = Path(
        os.getenv("LAB_STATE_DB", Path(__file__).parent / ".valet" / "agent.sqlite3")
    ).resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    return build_app(
        ChatOpenAI(
            model=os.getenv("LAB_MODEL", "qwen-plus"),
            api_key=key or "not-configured",
            base_url=base_url,
            streaming=True,
            max_retries=1,
            timeout=60,
        ),
        database,
    )
