from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

server = FastMCP("fixture")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def echo(value: str) -> dict[str, str]:
    if not value:
        raise ValueError("value is empty")
    return {"value": value}


if __name__ == "__main__":
    server.run(transport="stdio")
