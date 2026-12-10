import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import httpx
import pytest
from conftest import text
from sqlalchemy import func, select
from sqlalchemy import text as sql_text

from agent_api.config import Settings
from agent_api.main import create_app
from agent_api.models import ChatSession, Message, Run, ScheduledTask, as_utc, utcnow
from agent_api.schedules import fire_due, local_zone


@asynccontextmanager
async def service(root, llm):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{root / 'schedule.db'}",
        workspace_root=str(root / "work"),
        dashscope_api_key="test",
        mcp_stdio_server=None,
    )
    app = create_app(settings=settings, llm=llm)
    async with app.router.lifespan_context(app):
        await app.state.schedules.stop()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield app.state.db, app.state.runs, client


async def add_due(db, repeat="once"):
    due = (utcnow() - timedelta(minutes=3)).replace(microsecond=0)
    local = due.astimezone(local_zone())
    async with db.sessionmaker.begin() as session:
        task = ScheduledTask(
            name="术语复核",
            prompt="查词",
            repeat=repeat,
            next_run_at=due,
            once_on=local.date().isoformat(),
            hour=local.hour,
            minute=local.minute,
            second=local.second,
        )
        session.add(task)
        await session.flush()
        return task.id, due


def startup_error(*args):
    raise RuntimeError("模拟故障")


@pytest.mark.parametrize("repeat", ["once", "interval"])
async def test_failed_dispatch_survives_restart_and_overlapping_retries(
    tmp_path, fake_llm, monkeypatch, repeat
):
    async with service(tmp_path, fake_llm) as (db, manager, client):
        task_id, due = await add_due(db, repeat)
        monkeypatch.setattr(manager, "_schedule_worker", startup_error)
        assert await fire_due(db, manager) == 0
        (failed,) = (await client.get("/api/schedules")).json()
        assert failed["enabled"] and failed["start_error"]
        assert datetime.fromisoformat(failed["next_run_at"]) == due
        assert failed["last_run_at"] is None and failed["last_session_id"] is None
        async with db.sessionmaker() as session:
            for model in (ChatSession, Run, Message):
                assert await session.scalar(select(func.count()).select_from(model)) == 0

    async with service(tmp_path, fake_llm) as (db, manager, client):
        fake_llm.script(text("成功"))
        url = f"/api/schedules/{task_id}/retry"
        _, _, response = await asyncio.gather(
            fire_due(db, manager), fire_due(db, manager), client.post(url)
        )
        assert response.status_code == 200
        await asyncio.gather(*manager._tasks.values())
        async with db.sessionmaker() as session:
            runs = list(await session.scalars(select(Run)))
            assert len(runs) == 1 and runs[0].status == "completed"
            task = await session.get(ScheduledTask, task_id)
            assert task.last_session_id == runs[0].session_id
            assert task.last_run_at is not None and task.start_error is None
            assert task.enabled is (repeat == "interval")
            if task.enabled:
                assert as_utc(task.next_run_at) > utcnow()
            else:
                assert task.next_run_at is None
            assert await session.scalar(select(func.count(ChatSession.id))) == 1
            assert (
                await session.scalar(select(func.count(Message.id)).where(Message.role == "user"))
                == 1
            )
        assert await fire_due(db, manager) == 0
        assert (await client.post(url)).json()["start_error"] is None
        assert len(fake_llm.requests) == 1


async def test_committed_but_unclaimed_run_is_resumed_with_same_id(tmp_path, fake_llm, monkeypatch):
    async with service(tmp_path, fake_llm) as (db, manager, _):
        await add_due(db)
        monkeypatch.setattr(
            manager, "_schedule_worker", lambda *_: asyncio.get_running_loop().create_future()
        )
        assert await fire_due(db, manager) == 1
        async with db.sessionmaker() as session:
            queued = (await session.scalars(select(Run))).one()
            assert queued.status == "queued"
            run_id = queued.id
        assert not fake_llm.requests

    async with service(tmp_path, fake_llm) as (db, manager, _):
        fake_llm.script(text("恢复成功"))
        assert await asyncio.gather(fire_due(db, manager), fire_due(db, manager)) == [0, 0]
        await asyncio.gather(*manager._tasks.values())
        async with db.sessionmaker() as session:
            recovered = (await session.scalars(select(Run))).one()
            assert (recovered.id, recovered.status) == (run_id, "completed")
        assert len(fake_llm.requests) == 1


async def test_model_failure_after_start_is_not_dispatched_twice(tmp_path, fake_llm):
    async with service(tmp_path, fake_llm) as (db, manager, client):
        task_id, _ = await add_due(db)
        fake_llm.script(startup_error)
        assert await fire_due(db, manager) == 1
        await asyncio.gather(*manager._tasks.values())
        assert await fire_due(db, manager) == 0
        task = (await client.post(f"/api/schedules/{task_id}/retry")).json()
        assert task["start_error"] is None and task["last_session_id"]
        async with db.sessionmaker() as session:
            assert (await session.scalars(select(Run.status))).one() == "failed"
        assert len(fake_llm.requests) == 1


async def test_edit_prompt_keeps_overdue_slot_and_disabling_cancels_retry(
    tmp_path, fake_llm, monkeypatch
):
    async with service(tmp_path, fake_llm) as (db, manager, client):
        task_id, due = await add_due(db)
        monkeypatch.setattr(manager, "_schedule_worker", startup_error)
        assert await fire_due(db, manager) == 0
        (task,) = (await client.get("/api/schedules")).json()
        url = f"/api/schedules/{task_id}"
        edited = (await client.patch(url, json={**task, "prompt": "重新查词"})).json()
        assert edited["prompt"] == "重新查词" and edited["start_error"]
        assert datetime.fromisoformat(edited["next_run_at"]) == due
        disabled = (await client.patch(url, json={**edited, "enabled": False})).json()
        assert disabled["start_error"] is None and disabled["next_run_at"] is None
        assert (await client.post(f"{url}/retry")).json()["last_session_id"] is None
        assert not fake_llm.requests


async def test_previous_database_keeps_existing_rows_when_new_columns_are_added(tmp_path, fake_llm):
    async with service(tmp_path, fake_llm) as (db, manager, _):
        task_id, _ = await add_due(db)
        fake_llm.script(text("历史对话"))
        assert await fire_due(db, manager) == 1
        await asyncio.gather(*manager._tasks.values())
        async with db.engine.begin() as conn:
            await conn.execute(sql_text("ALTER TABLE runs DROP COLUMN delivery"))
            await conn.execute(sql_text("ALTER TABLE scheduled_tasks DROP COLUMN start_error"))
    async with service(tmp_path, fake_llm) as (db, _, _):
        await db.create_all()
        async with db.sessionmaker() as session:
            run = (await session.scalars(select(Run))).one()
            task = await session.get(ScheduledTask, task_id)
            assert run.delivery is None and run.status == "completed"
            assert task.start_error is None and task.last_session_id == run.session_id
