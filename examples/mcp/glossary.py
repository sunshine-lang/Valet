"""本地只读 MCP 服务。可在启动时指定另一份术语表 JSON。"""

import json
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel

server = FastMCP("glossary")
glossary_path = Path(__file__).with_suffix(".json")


class Entry(BaseModel):
    term: str
    definition: str


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def lookup_term(term: str) -> Entry:
    """从这份本地术语表中查找词条，返回词条名和原文释义。"""
    entries = json.loads(glossary_path.read_text(encoding="utf-8"))
    if term not in entries:
        raise ValueError(f"术语表中没有词条：{term}")
    return Entry(term=term, definition=entries[term])


if __name__ == "__main__":
    if len(sys.argv) > 1:
        glossary_path = Path(sys.argv[1])
    server.run(transport="stdio")
