from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from agent_api.agent.loop import AgentRunner
from agent_api.agent.runs import RunManager, recover_interrupted_runs
from agent_api.api import router
from agent_api.config import Settings, get_settings
from agent_api.db import Database
from agent_api.llm import LLMClient
from agent_api.llm.openai_compat import OpenAICompatClient
from agent_api.llm.providers import ModelConfigurationError
from agent_api.schedules import ScheduleClock
from agent_api.skills import resolve_skills_dir, resolve_user_skills_dir
from agent_api.tools import ToolRegistry, default_registry
from agent_api.tools.mcp_stdio import connected_registry
from agent_api.tools.processes import ProcessManager
from agent_api.tracing import NoopExporter, TraceExporter
from agent_api.uploads import resolve_upload_dir


def build_llm(settings: Settings) -> LLMClient:
    return OpenAICompatClient(
        api_key=settings.dashscope_api_key or "not-configured",
        base_url=settings.dashscope_base_url,
    )


def create_app(
    *,
    settings: Settings | None = None,
    llm: LLMClient | None = None,
    registry: ToolRegistry | None = None,
    exporter: TraceExporter | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def runtime(app: FastAPI, tools: ToolRegistry):
        db = Database(settings.database_url)
        await db.create_all()
        await recover_interrupted_runs(db)
        workspace_root = resolve_upload_dir(settings)
        skills_dir = resolve_skills_dir(settings)
        user_skills_dir = resolve_user_skills_dir(settings)
        processes = ProcessManager()
        runner = AgentRunner(
            db,
            llm or build_llm(settings),
            tools,
            exporter or NoopExporter(),
            workspace_root,
            skills_dir,
            user_skills_dir,
            environment=settings,
            processes=processes,
        )
        app.state.settings = settings
        app.state.db = db
        app.state.registry = tools
        app.state.workspace_root = workspace_root
        app.state.skills_dir = skills_dir
        app.state.user_skills_dir = user_skills_dir
        app.state.runs = RunManager(db, runner, settings)
        clock = ScheduleClock(db, app.state.runs)
        app.state.schedules = clock
        clock.start()
        try:
            yield
        finally:
            await clock.stop()
            await app.state.runs.shutdown()
            await processes.close()
            await db.dispose()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        native = registry or default_registry()
        async with connected_registry(native, settings.mcp_stdio_server) as tools:
            async with runtime(app, tools):
                yield

    app = FastAPI(title=settings.agent_name, version="0.1.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(request: Request, error: RequestValidationError):
        # 默认 422 的 input 可能包含 API Key，甚至是整个提交的表单。
        if request.scope["route"].path in ("/api/agent-config", "/api/model-config/test"):
            field = error.errors()[0]["loc"][-1]
            detail = {
                "api_key": "请检查 API Key 的格式和长度（最多 500 个字符）",
                "api_base": "请检查接口地址的格式和长度（最多 500 个字符）",
                "provider": "请选择有效的供应商",
                "model": "请填写模型 ID（最多 128 个字符）",
                "thinking_effort": "请选择有效的思考强度",
            }.get(field, "配置参数无效，请检查输入内容")
            return JSONResponse(status_code=422, content={"detail": detail})
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(ModelConfigurationError)
    async def model_not_configured(request: Request, error: ModelConfigurationError):
        return JSONResponse(
            status_code=503,
            content={"detail": {"code": "model_not_configured", "message": str(error)}},
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_origin],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    return app


app = create_app()
