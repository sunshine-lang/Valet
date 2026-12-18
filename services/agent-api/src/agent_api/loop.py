"""最小 agent 循环：想一下 → 调工具 → 看结果 → 再想。"""

import json
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI

from agent_api.config import Settings
from agent_api.tools import TOOLS, ToolError

SYSTEM = (
    "你是一个简洁的中文助手。需要读文件、写文件或算数时调用工具，"
    "其余情况直接回答。回答简短准确。"
)


def _to_openai(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM}]
    for m in history:
        item: dict[str, Any] = {"role": m["role"], "content": m["content"]}
        if m["role"] == "assistant" and m.get("tool_calls"):
            item["tool_calls"] = json.loads(m["tool_calls"])
        if m["role"] == "tool":
            item["tool_call_id"] = m["tool_call_id"]
        messages.append(item)
    return messages


class Agent:
    def __init__(self, settings: Settings, root: Path) -> None:
        self.client = AsyncOpenAI(
            api_key=settings.api_key or "not-configured", base_url=settings.base_url
        )
        self.model = settings.model
        self.max_steps = settings.max_steps
        self.root = root

    async def run(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """返回本次新增的消息（assistant / tool），由调用方持久化。"""
        messages = _to_openai(history)
        added: list[dict[str, Any]] = []

        for _ in range(self.max_steps):
            response = await self.client.chat.completions.create(
                model=self.model, messages=messages, tools=TOOLS.schemas(), tool_choice="auto"
            )
            choice = response.choices[0].message
            calls = choice.tool_calls or []

            if not calls:
                item = {"role": "assistant", "content": choice.content or ""}
                added.append(item)
                return added

            serialized = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.function.name, "arguments": c.function.arguments},
                }
                for c in calls
            ]
            assistant = {
                "role": "assistant",
                "content": choice.content or "",
                "tool_calls": serialized,
            }
            added.append({**assistant, "tool_calls": json.dumps(serialized)})
            messages.append(assistant)

            for c in calls:
                try:
                    result = await TOOLS.call(c.function.name, c.function.arguments, self.root)
                except ToolError as e:
                    result = f"工具错误：{e}"
                item = {"role": "tool", "content": result, "tool_call_id": c.id}
                added.append(item)
                messages.append(item)

        response = await self.client.chat.completions.create(model=self.model, messages=messages)
        final = response.choices[0].message.content or "已达到最大步数"
        added.append({"role": "assistant", "content": final})
        return added
