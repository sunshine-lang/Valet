"""Expose Valet's network tools to Deep Agents using their existing input schemas."""

import asyncio
import json

from agent_api.tools.base import ToolError
from agent_api.tools.live import WebSearch, search_tavily
from agent_api.tools.web_fetch import WebFetch
from langchain_core.tools import StructuredTool, ToolException


def _network_tool(native, execute):
    async def invoke(**values):
        args = native.Args.model_validate(values)
        try:
            async with asyncio.timeout(native.timeout_s):
                return await execute(args)
        except TimeoutError as error:
            raise ToolException("网络工具超时") from error
        except ToolError as error:
            raise ToolException(str(error)) from error

    return StructuredTool.from_function(
        name=native.name,
        description=native.description,
        args_schema=native.Args,
        coroutine=invoke,
        metadata={"timeout_s": native.timeout_s},
        handle_tool_error=lambda error: json.dumps(
            {"error": "network_tool_error", "message": str(error)}, ensure_ascii=False
        ),
    )


NETWORK_TOOLS = [
    _network_tool(WebSearch, search_tavily),
    _network_tool(WebFetch, WebFetch.fetch),
]
