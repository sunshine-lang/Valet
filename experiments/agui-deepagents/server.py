"""Local experiment. Launch with uv run uvicorn server:create_app --factory --port 8311."""

import os
from typing import Annotated

from ag_ui_langgraph import LangGraphAgent, add_langgraph_fastapi_endpoint
from deepagents import create_deep_agent
from dotenv import load_dotenv
from fastapi import FastAPI
from langchain.tools import ToolRuntime, tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

load_dotenv()


@tool
def double_number(number: int) -> int:
    """Double an integer. Use this tool for requests to double a number."""
    return number * 2


def build_app(model):
    notes: dict[tuple[str, str], str] = {}

    @tool
    def save_note(text: Annotated[str, Field(min_length=1, max_length=1000)], runtime: ToolRuntime) -> str:
        """Save a short note in this local session. Requires human approval."""
        key = (runtime.config["configurable"]["thread_id"], runtime.tool_call_id)
        return f"已保存便签：{notes.setdefault(key, text)}"

    graph = create_deep_agent(
        model=model,
        tools=[double_number, save_note],
        checkpointer=InMemorySaver(),
        interrupt_on={"save_note": {"allowed_decisions": ["approve", "reject"]}},
        system_prompt=(
            "你是 Valet 独立实验的中文助手。普通聊天直接回答。"
            "遇到翻倍问题必须调用 double_number；要求保存便签时调用 save_note，"
            "由系统发起人工确认。只根据工具结果报告成功或拒绝。请简短回答。"
        ),
    )
    bridge = LangGraphAgent(
        name="lab", graph=graph, emit_interrupt_outcome=True,
        enable_legacy_on_interrupt_event=False, emit_raw_events=False,
    )
    app = FastAPI(title="Valet AG-UI lab")
    app.state.notes = notes
    add_langgraph_fastapi_endpoint(app, bridge, "/api/agent")
    return app


def create_app():
    key = os.getenv("LAB_MODEL_API_KEY") or os.getenv("DASHSCOPE_API_KEY")
    if not key:
        raise RuntimeError("请在实验目录的 .env 设置 LAB_MODEL_API_KEY。")
    model = ChatOpenAI(
        model=os.getenv("LAB_MODEL", "qwen-plus"),
        api_key=key,
        base_url=os.getenv("LAB_MODEL_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        streaming=True, max_retries=1, timeout=60,
    )
    return build_app(model)
