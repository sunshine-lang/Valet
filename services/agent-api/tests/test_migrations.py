import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from agent_api.db import Database
from agent_api.models import AgentConfig, ScheduledTask


async def test_legacy_schedule_preserves_values_and_new_tasks_work(tmp_path):
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'tasks.db'}")
    await db.create_all()
    async with db.sessionmaker.begin() as session:
        task = ScheduledTask(name="保留任务", prompt="旧提示", enabled=False)
        session.add(task)
        await session.flush()
        task_id = task.id
    async with db.engine.begin() as conn:
        await conn.execute(text(
            "ALTER TABLE scheduled_tasks ADD COLUMN notify_wechat BOOLEAN NOT NULL DEFAULT 1"
        ))
    await db.create_all()
    await db.create_all()
    async with db.sessionmaker.begin() as session:
        restored = await session.get(ScheduledTask, task_id)
        assert restored.prompt == "旧提示" and not restored.enabled
        session.add(ScheduledTask(name="新任务"))
    async with db.engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM scheduled_tasks")) == 2
        archived = await conn.execute(text("SELECT id, notify_wechat FROM valet_legacy_wechat"))
        assert archived.all() == [(task_id.hex, 1)]
        columns = await conn.execute(text("PRAGMA table_info(scheduled_tasks)"))
        assert "notify_wechat" not in {row.name for row in columns}
    await db.dispose()


async def test_partial_upgrade_repairs_missing_columns_independently(tmp_path):
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'partial.db'}")
    await db.create_all()
    async with db.engine.begin() as conn:
        await conn.execute(text("ALTER TABLE scheduled_tasks DROP COLUMN weekdays"))
        await conn.execute(text("ALTER TABLE chat_sessions DROP COLUMN permission_mode"))
    await db.create_all()
    async with db.engine.connect() as conn:
        await conn.execute(text("SELECT permission_mode FROM chat_sessions LIMIT 1"))
        await conn.execute(text("SELECT weekdays FROM scheduled_tasks LIMIT 1"))
    await db.dispose()


async def test_failed_migration_preserves_existing_archive_and_rolls_back(tmp_path):
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'collision.db'}")
    await db.create_all()
    async with db.sessionmaker.begin() as session:
        session.add(ScheduledTask(name="任务"))
    async with db.engine.begin() as conn:
        await conn.execute(text("ALTER TABLE messages DROP COLUMN feedback"))
        await conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN notify_wechat BOOLEAN"))
        await conn.execute(text("CREATE TABLE valet_legacy_wechat AS SELECT 42 AS marker"))
    with pytest.raises(OperationalError, match="valet_legacy_wechat"):
        await db.create_all()
    async with db.engine.connect() as conn:
        assert await conn.scalar(text("SELECT marker FROM valet_legacy_wechat")) == 42
        assert await conn.scalar(text("SELECT name FROM scheduled_tasks")) == "任务"
        columns = await conn.execute(text("PRAGMA table_info(messages)"))
        assert "feedback" not in {row.name for row in columns}
    await db.dispose()


@pytest.mark.parametrize(("options", "expected"), [({}, 900), ({"stream_idle_s": 60}, 120)])
async def test_timeout_upgrade_only_changes_the_old_default(tmp_path, options, expected):
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'timeout.db'}")
    await db.create_all()
    before = {"run_timeout_s": 120, "enabled_tools": [], "harness_tools_seeded": True, **options}
    async with db.sessionmaker.begin() as session:
        session.add(AgentConfig(id=1, data=before))
    await db.create_all()
    await db.create_all()
    async with db.sessionmaker() as session:
        data = (await session.get(AgentConfig, 1)).data
        assert data["run_timeout_s"] == expected
        assert data["enabled_tools"] == []
    await db.dispose()
