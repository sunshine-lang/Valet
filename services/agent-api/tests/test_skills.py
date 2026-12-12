import base64
import io
import uuid
import zipfile
from dataclasses import replace

import pytest
from conftest import finished_run, new_session, parse_sse, text

from agent_api.config import get_settings
from agent_api.skills import find_skill, load_catalog, resolve_catalog, resolve_skills_dir
from agent_api.skills.importer import SkillImportError, import_skill_zip
from agent_api.tools.base import ToolContext, ToolError
from agent_api.tools.skills import CreateSkill, ReadSkill


def test_repo_splits_market_and_builtin_skills():
    skills = {
        skill.name: skill
        for skill in load_catalog(resolve_skills_dir(get_settings()), None)
    }
    assert skills["read-uploads"].source == "builtin"
    assert skills["skill-creator"].source == "builtin"
    assert skills["pdf"].source == "builtin"
    assert skills["docx"].source == "builtin"
    assert skills["pptx"].source == "builtin"
    assert "/uploads" in skills["read-uploads"].body


def test_deprecated_find_skill_still_reads_a_single_directory():
    root = resolve_skills_dir(get_settings()) / "builtin"
    with pytest.warns(DeprecationWarning, match="find_skill"):
        skill = find_skill(root, "read-uploads")
    assert skill is not None and skill.name == "read-uploads"


async def test_read_skill_returns_instructions():
    ctx = ToolContext(
        session_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        skills_dir=resolve_skills_dir(get_settings()),
    )
    out = await ReadSkill().run(ReadSkill.Args(name="write-output"), ctx)
    assert "write_file" in out["instructions"]


async def test_selected_skill_is_in_the_prompt_not_the_user_text(client, fake_llm):
    fake_llm.script(text("看过说明了"))
    sid = await new_session(client)

    run = finished_run(
        await _send(client, sid, {"content": "整理一下", "skills": ["write-output"]})
    )

    assert run["status"] == "completed"
    system = fake_llm.requests[0].messages[0]["content"]
    user = fake_llm.requests[0].messages[-1]["content"]
    assert "read-uploads" in system
    assert "【本轮指定技能】" in system
    assert "write-output" in system
    assert "write_file" in system
    assert user == "整理一下"
    assert "【本轮指定技能】" not in user


async def test_unselected_skill_stays_out_of_the_body(client, fake_llm):
    fake_llm.script(text("好"))
    sid = await new_session(client)

    finished_run(await _send(client, sid, {"content": "你好"}))

    system = fake_llm.requests[0].messages[0]["content"]
    assert "read-uploads" in system
    assert "【本轮指定技能】" not in system
    assert "用 ls 查看" not in system


async def test_skill_page_lists_builtin_skills_and_their_body(client):
    listing = (await client.get("/api/skills")).json()["skills"]
    names = {item["name"]: item for item in listing}
    assert names["read-uploads"]["source"] == "builtin"
    assert names["read-uploads"]["installed"] is False
    assert names["pdf"]["source"] == "builtin"
    detail = (await client.get("/api/skills/read-uploads")).json()
    assert "read_file" in detail["body"]


async def test_builtin_skills_are_available_without_a_personal_install(client, fake_llm):
    fake_llm.script(text("好"))
    sid = await new_session(client)

    finished_run(await _send(client, sid, {"content": "你好"}))

    system = fake_llm.requests[0].messages[0]["content"]
    assert "write-output" in system
    assert "pdf" in system


def _zip_bytes(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _zip(files: dict[str, str]) -> str:
    return base64.b64encode(_zip_bytes(files)).decode()


def _root_skill(name: str) -> str:
    """SKILL.md 放在压缩包根目录，没有目录名可以和技能名互相校验。"""
    return f"---\nname: {name}\ndescription: 演示导入。用户提到演示技能时使用。\n---\n\n# 演示\n"


_DEMO_SKILL = """---
name: demo-skill
description: 演示导入。用户提到演示技能时使用。
metadata:
  title: 演示技能
---

# 演示

先做第一步。
"""


async def test_zip_import_installs_into_the_user_skill_dir(client):
    resp = await client.post(
        "/api/skills/import",
        json={"filename": "demo.zip", "data_base64": _zip({"demo-skill/SKILL.md": _DEMO_SKILL})},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "demo-skill"
    listed = {item["name"]: item for item in (await client.get("/api/skills")).json()["skills"]}
    assert listed["demo-skill"]["source"] == "user"
    assert listed["demo-skill"]["installed"] is True


async def test_zip_with_parent_path_is_rejected(client):
    payload = _zip(
        {"demo-skill/SKILL.md": _DEMO_SKILL, "demo-skill/../../outside.txt": "nope"}
    )
    resp = await client.post(
        "/api/skills/import", json={"filename": "bad.zip", "data_base64": payload}
    )
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "name",
    [
        "../victim",
        "../../victim",
        "..",
        ".",
        "a/b",
        "Demo_Skill",
        "-lead",
        "x" * 65,
    ],
)
def test_import_rejects_unsafe_skill_name_before_touching_disk(tmp_path, name):
    skills = tmp_path / "skills"
    (skills / "good-skill").mkdir(parents=True)
    (skills / "good-skill" / "SKILL.md").write_text(_DEMO_SKILL, encoding="utf-8")
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(SkillImportError):
        import_skill_zip(_zip_bytes({"SKILL.md": _root_skill(name)}), skills)

    # 技能名曾直接拼进目标路径并先删掉同名旧目录；现在邻居目录和已有技能都必须原样保留。
    assert (victim / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert (skills / "good-skill" / "SKILL.md").is_file()
    assert sorted(item.name for item in skills.iterdir()) == ["good-skill"]
    assert sorted(item.name for item in tmp_path.iterdir()) == ["skills", "victim"]


def test_import_accepts_root_level_skill_md(tmp_path):
    skill = import_skill_zip(_zip_bytes({"SKILL.md": _root_skill("demo-skill")}), tmp_path)
    assert skill.name == "demo-skill"
    assert (tmp_path / "demo-skill" / "SKILL.md").is_file()


async def test_zip_import_with_traversal_name_is_422_and_keeps_neighbours(client, tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")

    resp = await client.post(
        "/api/skills/import",
        json={"filename": "evil.zip", "data_base64": _zip({"SKILL.md": _root_skill("../victim")})},
    )

    assert resp.status_code == 422, resp.text
    assert "keep" in (victim / "keep.txt").read_text(encoding="utf-8")


async def test_create_skill_writes_a_user_skill(tmp_path):
    ctx = ToolContext(session_id=uuid.uuid4(), run_id=uuid.uuid4(), user_skills_dir=tmp_path)
    result = await CreateSkill().run(
        CreateSkill.Args(
            name="note-taker",
            title="记笔记",
            description="把对话整理成笔记。用户要记笔记或做成笔记时使用。",
            body="# 记笔记\n\n先写标题，再列要点。",
        ),
        ctx,
    )
    assert result["name"] == "note-taker"
    text = (tmp_path / "note-taker" / "SKILL.md").read_text(encoding="utf-8")
    assert "name: note-taker" in text
    assert "先写标题" in text


async def test_unknown_skill_is_rejected(client):
    sid = await new_session(client)
    resp = await client.post(
        f"/api/sessions/{sid}/messages",
        json={"content": "你好", "skills": ["not-installed"]},
    )
    assert resp.status_code == 422


async def _send(client, sid: str, payload: dict):
    resp = await client.post(f"/api/sessions/{sid}/messages", json=payload)
    assert resp.status_code == 200, resp.text
    return parse_sse(resp.text)


async def test_market_skill_requires_install_even_without_saved_config(tmp_path):
    directory = tmp_path / "market" / "demo-skill"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(_DEMO_SKILL)
    ctx = ToolContext(session_id=uuid.uuid4(), run_id=uuid.uuid4(), skills_dir=tmp_path)
    tool = ReadSkill()
    args = tool.Args(name="demo-skill")
    for original in (None, [], ["another-skill"]):
        with pytest.raises(ToolError, match="还没有安装"):
            await tool.run(args, replace(ctx, installed_skills=original))
    installed = replace(ctx, installed_skills=["demo-skill"])
    assert (await tool.run(args, installed))["instructions"] == "# 演示\n\n先做第一步。"


async def test_catalog_and_reader_resolve_same_name(tmp_path):
    platform = tmp_path / "platform"
    user = tmp_path / "user"
    roots = [("market", platform / "market"), ("user", user), ("builtin", platform / "builtin")]
    for source, root in roots:
        directory = root / "demo-skill"
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(_DEMO_SKILL.replace("先做第一步。", source))
        if source == "market":
            continue
        chosen = resolve_catalog(load_catalog(platform, user))["demo-skill"]
        ctx = ToolContext(
            uuid.uuid4(), uuid.uuid4(), skills_dir=platform, user_skills_dir=user,
            installed_skills=[],
        )
        payload = await ReadSkill().run(ReadSkill.Args(name="demo-skill"), ctx)
        assert chosen.source == source and chosen.is_available([])
        assert chosen.body == payload["instructions"] == f"# 演示\n\n{source}"
