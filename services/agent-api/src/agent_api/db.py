from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import LargeBinary, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def _add_missing_columns(connection) -> None:
    """create_all 不会给已有表加列。这些字段是后加上的。"""
    columns = {column["name"] for column in inspect(connection).get_columns("messages")}
    if "reasoning" not in columns:
        connection.execute(text("ALTER TABLE messages ADD COLUMN reasoning TEXT"))
    if "attachments" not in columns:
        connection.execute(text("ALTER TABLE messages ADD COLUMN attachments JSON"))
    if "skill_names" not in columns:
        connection.execute(text("ALTER TABLE messages ADD COLUMN skill_names JSON"))
    if "feedback" not in columns:
        connection.execute(text("ALTER TABLE messages ADD COLUMN feedback JSON"))
    tables = set(inspect(connection).get_table_names())
    if "runs" in tables and "delivery" not in {
        col["name"] for col in inspect(connection).get_columns("runs")
    }:
        connection.execute(text("ALTER TABLE runs ADD COLUMN delivery JSON"))
    if "steps" in tables and "file_content" not in {
        col["name"] for col in inspect(connection).get_columns("steps")
    }:
        binary_type = LargeBinary().compile(dialect=connection.dialect)
        connection.execute(text(f"ALTER TABLE steps ADD COLUMN file_content {binary_type}"))
    if "chat_sessions" in tables:
        session_columns = {
            column["name"] for column in inspect(connection).get_columns("chat_sessions")
        }
        if "permission_grants" not in session_columns:
            connection.execute(text("ALTER TABLE chat_sessions ADD COLUMN permission_grants JSON"))
        if "permission_mode" not in session_columns:
            connection.execute(
                text(
                    "ALTER TABLE chat_sessions ADD COLUMN permission_mode "
                    "VARCHAR(16) DEFAULT 'assist'"
                )
            )
    if "scheduled_tasks" not in tables:
        return
    schedule_columns = {
        column["name"] for column in inspect(connection).get_columns("scheduled_tasks")
    }
    if "second" not in schedule_columns:
        connection.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN second INTEGER DEFAULT 0"))
    if "weekdays" not in schedule_columns:
        connection.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN weekdays JSON"))
    if "once_on" not in schedule_columns:
        connection.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN once_on VARCHAR(10)"))
    if "start_error" not in schedule_columns:
        connection.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN start_error TEXT"))


class Database:
    def __init__(self, url: str) -> None:
        parsed = make_url(url)
        if parsed.drivername.startswith("sqlite") and parsed.database not in (None, ":memory:"):
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def create_all(self) -> None:
        from agent_api import models  # noqa: F401  # registers tables on Base.metadata

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.run_sync(_add_missing_columns)

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            yield session

    async def dispose(self) -> None:
        await self.engine.dispose()
