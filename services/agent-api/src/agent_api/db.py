from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str) -> None:
        parsed = make_url(url)
        if parsed.drivername.startswith("sqlite") and parsed.database not in (None, ":memory:"):
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def create_all(self) -> None:
        from agent_api.migrations import upgrade

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # SQLite 的默认事务模式不会为 DDL 自动开事务，确保归档和列变更一同回滚。
            async with conn.begin_nested():
                await conn.run_sync(upgrade)

    async def dispose(self) -> None:
        await self.engine.dispose()
