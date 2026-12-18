"""三个工具：读文件、写文件、算数。没有权限、审批和版本核对。"""

import ast
import json
import operator
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field


class ToolError(Exception):
    """工具的可预期错误，原文回填给模型让它自己修正。"""


class Tool:
    name: ClassVar[str]
    description: ClassVar[str]
    Args: ClassVar[type[BaseModel]]

    async def run(self, args: BaseModel, root: Path) -> str:
        raise NotImplementedError

    @classmethod
    def schema(cls) -> dict[str, Any]:
        params = cls.Args.model_json_schema()
        params.pop("title", None)
        for prop in params.get("properties", {}).values():
            prop.pop("title", None)
        return {
            "type": "function",
            "function": {"name": cls.name, "description": cls.description, "parameters": params},
        }


def _safe_path(root: Path, raw: str) -> Path:
    """只允许访问项目目录内的相对路径。"""
    candidate = (root / raw.lstrip("/")).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise ToolError("路径超出项目目录")
    if ".git" in candidate.parts or candidate.name in (".env", ".env.local"):
        raise ToolError("该路径不允许访问")
    return candidate


class ReadFile(Tool):
    name = "read_file"
    description = "读取项目内一个文本文件的内容。path 用相对路径，例如 README.md。"

    class Args(BaseModel):
        path: str = Field(..., description="项目内的相对路径")

    async def run(self, args: Args, root: Path) -> str:
        path = _safe_path(root, args.path)
        if not path.is_file():
            raise ToolError(f"文件不存在：{args.path}")
        try:
            return path.read_text(errors="replace")[:100_000]
        except OSError as e:
            raise ToolError(f"读取失败：{e}") from e


class WriteFile(Tool):
    name = "write_file"
    description = "把文本写入项目内的文件。path 用相对路径。"

    class Args(BaseModel):
        path: str = Field(..., description="项目内的相对路径")
        content: str = Field(..., max_length=100_000)

    async def run(self, args: Args, root: Path) -> str:
        path = _safe_path(root, args.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args.content)
        return f"已写入 {args.path}（{len(args.content)} 字符）"


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _eval(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        return _BIN_OPS[type(node.op)](_eval(node.left), _eval(node.right))
    raise ValueError("只支持数字与四则运算")


class Calculate(Tool):
    name = "calculate"
    description = "计算一个四则运算表达式，例如 (12 + 8) * 3。"

    class Args(BaseModel):
        expression: str = Field(..., description="只含数字与 + - * / % ** 的表达式")

    async def run(self, args: Args, root: Path) -> str:
        try:
            return str(_eval(ast.parse(args.expression, mode="eval").body))
        except (SyntaxError, ValueError, ZeroDivisionError, TypeError) as e:
            raise ToolError(f"无法计算：{e}") from e


class ToolRegistry:
    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {t.name: t for t in tools}

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self._tools.values()]

    async def call(self, name: str, arguments: str, root: Path) -> str:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError(f"未知工具：{name}")
        try:
            payload = json.loads(arguments or "{}")
        except json.JSONDecodeError as e:
            raise ToolError(f"参数不是合法 JSON：{e}") from e
        try:
            args = tool.Args.model_validate(payload)
        except Exception as e:
            raise ToolError(f"参数不合法：{e}") from e
        try:
            return await tool.run(args, root)
        except ToolError:
            raise
        except OSError as e:
            raise ToolError(f"执行失败：{e}") from e


TOOLS = ToolRegistry([ReadFile(), WriteFile(), Calculate()])
