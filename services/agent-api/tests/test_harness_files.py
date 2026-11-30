import uuid

import pytest

from agent_api.agent.guardrails import Guardrails
from agent_api.tools import ToolContext, ToolError
from agent_api.tools.file_search import Glob, Grep
from agent_api.tools.files import ListFiles, ReadFile
from agent_api.workspace import Workspace, WorkspaceError


@pytest.fixture
def file_context(tmp_path):
    workspace = Workspace.open(tmp_path / "project", uuid.uuid4())
    return ToolContext(uuid.uuid4(), uuid.uuid4(), workspace=workspace)


def populate(workspace):
    files = {
        "root.py": "needle root\n",
        "src/app.py": "before\nNeedle 中文\nafter\nneedle again\n",
        "src/info.md": "needle markdown\n",
        ".env.local": "needle secret\n",
        "node_modules/nope.py": "needle dependency\n",
        ".valet/sessions/other/private.py": "needle other session\n",
        "private.key": "needle secret\n",
        "binary.py": "needle\x00binary",
    }
    for name, content in files.items():
        path = workspace.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    (workspace.root / "linked.py").symlink_to(workspace.root / "root.py")


async def test_glob_recurses_filters_and_paginates(file_context):
    populate(file_context.workspace)
    tool = Glob()
    first = await tool.run(Glob.Args(pattern="**/*.py", limit=2), file_context)
    second = await tool.run(
        Glob.Args(pattern="**/*.py", limit=2, offset=first["next_offset"]), file_context
    )
    assert first["paths"] + second["paths"] == ["binary.py", "root.py", "src/app.py"]
    assert first["truncated"] and not second["truncated"]
    scoped = await tool.run(Glob.Args(pattern="*.py", path="src"), file_context)
    assert scoped["paths"] == ["src/app.py"]


async def test_grep_literal_context_and_continuation(file_context):
    populate(file_context.workspace)
    tool = Grep()
    first = await tool.run(Grep.Args(pattern="needle", include="**/*.py", limit=2), file_context)
    assert [(item["path"], item["line_number"]) for item in first["matches"]] == [
        ("root.py", 1),
        ("src/app.py", 2),
    ]
    assert [item["text"] for item in first["matches"][1]["context"]] == [
        "before",
        "Needle 中文",
        "after",
    ]
    second = await tool.run(
        Grep.Args(pattern="needle", include="**/*.py", offset=first["next_offset"]), file_context
    )
    assert [item["line_number"] for item in second["matches"]] == [4]
    assert not second["truncated"]
    (file_context.workspace.root / "literal.txt").write_text("[abc]\na\n")
    literal = await tool.run(Grep.Args(pattern="[abc]", path="literal.txt"), file_context)
    assert len(literal["matches"]) == 1


async def test_grep_skips_large_files(file_context):
    root = file_context.workspace.root
    (root / "big.txt").write_bytes(b"needle" + b"x" * 2_000_000)
    result = await Grep().run(Grep.Args(pattern="needle"), file_context)
    assert result["matches"] == []
    assert result["skipped_large_files"] == 1


@pytest.mark.parametrize(
    "tool,args",
    [
        (Glob(), Glob.Args(pattern="**/*", path="/etc")),
        (Grep(), Grep.Args(pattern="x", path="/etc")),
        (ListFiles(), ListFiles.Args(path="/etc")),
    ],
)
async def test_search_and_listing_use_requested_path_permissions(file_context, tool, args):
    guard = Guardrails([tool.name])
    decision = guard.before_tool_call(tool, args, file_context)
    assert decision.action == "confirm" and decision.outside
    with pytest.raises(ToolError, match="授权"):
        await tool.run(args, file_context)


async def test_search_rejects_secret_root(file_context):
    decision = Guardrails(["grep"]).before_tool_call(
        Grep(), Grep.Args(pattern="x", path=".env"), file_context
    )
    assert decision.action == "block"


async def test_search_paths_do_not_resolve_to_same_named_host_directory(file_context):
    root = file_context.workspace.root
    (root / "etc").mkdir()
    (root / "etc/hosts").write_text("project-only-content")
    result = await Glob().run(Glob.Args(path="etc", pattern="*"), file_context)
    assert result["paths"] == ["etc/hosts"]
    page = file_context.workspace.read_text(result["paths"][0])
    assert page["content"] == "project-only-content"


async def test_read_file_line_pages_and_unicode_continuation(file_context):
    source = "".join(f"第{index}行 中文内容\n" for index in range(9000))
    (file_context.workspace.root / "large.txt").write_text(source)
    pieces, offset, column = [], 1, 0
    while True:
        page = await ReadFile().run(
            ReadFile.Args(path="large.txt", offset=offset, column=column, limit=2000), file_context
        )
        assert page["total_lines"] == 9000
        assert len(page["content"].encode()) <= 100000
        pieces.append(page["content"])
        if not page["truncated"]:
            break
        offset, column = page["next_offset"], page["next_column"]
    assert "".join(pieces) == source
    beyond = file_context.workspace.read_text("large.txt", offset=10000)
    assert beyond["content"] == "" and beyond["next_offset"] is None


def test_read_file_long_line_preserves_all_characters(file_context):
    source = "中文🙂" * 30000 + "\nlast line\n"
    workspace = file_context.workspace
    (workspace.root / "long.txt").write_text(source)
    pages, offset, column = [], 1, 0
    while True:
        page = workspace.read_text("long.txt", offset=offset, limit=1, column=column)
        pages.append(page["content"])
        if not page["truncated"]:
            break
        assert (page["next_offset"], page["next_column"]) != (offset, column)
        offset, column = page["next_offset"], page["next_column"]
    assert "".join(pages) == source


def test_read_file_gbk_and_binary(file_context):
    workspace = file_context.workspace
    (workspace.root / "gbk.txt").write_bytes("你好\n第二行".encode("gbk"))
    assert workspace.read_text("gbk.txt", offset=2)["content"] == "第二行"
    (workspace.root / "binary.dat").write_bytes(b"hello\x00world")
    with pytest.raises(WorkspaceError, match="不是文本"):
        workspace.read_text("binary.dat")


def test_read_file_crlf_across_chunk_boundary(file_context):
    workspace = file_context.workspace
    source = "a" * 99999 + "\r\nnext\r\n"
    (workspace.root / "windows.txt").write_bytes(source.encode())
    first = workspace.read_text("windows.txt")
    second = workspace.read_text("windows.txt", first["next_offset"], column=first["next_column"])
    assert first["total_lines"] == second["total_lines"] == 2
    assert first["content"] + second["content"] == source
