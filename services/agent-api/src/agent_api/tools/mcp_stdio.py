"""把一个本地 stdio 服务发现的工具接入 Valet 的注册表。"""

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
from typing import Any, Self

from anyio import BrokenResourceError, ClosedResourceError
from jsonschema.validators import validator_for
from mcp import ClientSession, McpError, StdioServerParameters, stdio_client
from mcp import types as mcp_types
from pydantic import BaseModel, RootModel, model_validator
from referencing import Registry
from referencing.exceptions import Unresolvable

from agent_api.config import REPO_ROOT, MCPStdioServer
from agent_api.tools.base import Tool, ToolContext, ToolError, ToolRegistry


def _arguments_for(schema: dict[str, Any]) -> type[BaseModel]:
    validator_type = validator_for(schema)
    validator_type.check_schema(schema)
    validator = validator_type(schema, registry=Registry())

    class Arguments(RootModel[dict[str, Any]]):
        @model_validator(mode="after")
        def validate_arguments(self) -> Self:
            try:
                problem = next(validator.iter_errors(self.root), None)
            except Unresolvable as error:
                raise ValueError("MCP 参数 schema 含有无法在本地解析的引用") from error
            if problem is not None:
                raise ValueError(f"{problem.json_path}: {problem.message}")
            return self

    return Arguments


class MCPTool(Tool):
    def __init__(self, server: str, definition: mcp_types.Tool, session: ClientSession):
        self.session = session
        self.remote_name = definition.name
        self.name = f"mcp__{server}__" + re.sub(r"[^A-Za-z0-9_-]", "_", definition.name)
        if len(self.name) > 64:
            raise ValueError(f"MCP 工具名超过 64 个字符：{self.name}")
        self.probes = f"MCP · {server}"
        self.description = definition.description or definition.name
        self.parameters = definition.inputSchema
        self.Args = _arguments_for(self.parameters)

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    async def run(self, args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
        try:
            result = await self.session.call_tool(self.remote_name, args.model_dump())
        except (McpError, BrokenResourceError, ClosedResourceError, RuntimeError) as error:
            raise ToolError(f"MCP 服务调用失败：{error}") from error
        texts = [block.text for block in result.content if block.type == "text"]
        if result.isError:
            raise ToolError("\n".join(texts) or "MCP 服务报告工具失败")
        if len(texts) != len(result.content):
            raise ToolError("当前 MCP 工具仅支持文本和结构化 JSON 结果")
        output: dict[str, Any] = {
            "content": [
                block.model_dump(mode="json", exclude_none=True) for block in result.content
            ]
        }
        if result.structuredContent is not None:
            output["structuredContent"] = result.structuredContent
        return output


async def _discover(
    session: ClientSession, config: MCPStdioServer, native: ToolRegistry,
) -> ToolRegistry:
    available = native.all()
    names = set(native.names())
    wanted = set(config.tools)
    found: set[str] = set()
    cursors: set[str] = set()
    cursor = None
    while True:
        page = await session.list_tools(params=mcp_types.PaginatedRequestParams(cursor=cursor))
        for definition in page.tools:
            if definition.name not in wanted:
                continue
            if definition.annotations is None or definition.annotations.readOnlyHint is not True:
                raise ValueError(f"MCP 工具缺少只读声明：{definition.name}")
            tool = MCPTool(config.name, definition, session)
            if tool.name in names:
                raise ValueError(f"MCP 工具名冲突：{tool.name}")
            available.append(tool)
            names.add(tool.name)
            found.add(definition.name)
        cursor = page.nextCursor
        if not cursor:
            break
        if cursor in cursors:
            raise ValueError("MCP 服务返回了重复的工具列表分页游标")
        cursors.add(cursor)
    if wanted - found:
        raise ValueError(f"MCP 服务没有提供配置中的工具：{', '.join(sorted(wanted - found))}")
    return ToolRegistry(available)


@asynccontextmanager
async def connected_registry(
    native: ToolRegistry, config: MCPStdioServer | None,
) -> AsyncIterator[ToolRegistry]:
    if config is None:
        yield native
        return
    params = StdioServerParameters(command=config.command, args=config.args, cwd=REPO_ROOT)
    async with AsyncExitStack() as stack:
        try:
            streams = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(
                ClientSession(*streams, read_timeout_seconds=timedelta(seconds=15))
            )
            async with asyncio.timeout(15):
                await session.initialize()
                registry = await _discover(session, config, native)
        except Exception as error:
            await stack.aclose()
            raise RuntimeError(f"MCP 服务 {config.name} 初始化失败：{error}") from error
        yield registry
