"""应用入口：CORS + 建表 + 挂载路由。"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agent_api.api import router
from agent_api.config import Settings, get_settings
from agent_api.db import Database
from agent_api.loop import Agent


def create_app(*, settings: Settings | None = None, agent: Agent | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_url)
        await db.create_all()
        app.state.db = db
        app.state.settings = settings
        app.state.agent = agent or Agent(settings, Path.cwd())
        yield
        await db.dispose()

    app = FastAPI(title="Valet MVP", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_origin],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    return app


app = create_app()
