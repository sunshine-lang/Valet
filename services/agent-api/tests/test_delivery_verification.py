import json
from contextlib import asynccontextmanager
from pathlib import Path
from shutil import copyfile

import httpx
import pytest
from conftest import call, finished_run, new_session, parse_sse, run_steps, send, text

from agent_api.agent.term_card import LOOKUP
from agent_api.config import REPO_ROOT, MCPStdioServer, Settings
from agent_api.main import create_app

PATH = "/outputs/harness.md"
PROMPT = f"从本地术语表查出 Harness 的最新释义，按项目约定的格式生成一张术语卡，保存到 {PATH}。"
FIXTURE = Path(__file__).parent / "fixtures" / "term_card_delivery.json"
GOOD = "# Harness\n\n释义：正确释义。\n"


@asynccontextmanager
async def open_chat(root, fake_llm):
    glossary = root / "glossary.json"
    glossary.write_text(json.dumps({"Harness": "正确释义。", "Skill": "另一词条。"}))
    skill = root / "skills/term-card"
    skill.mkdir(parents=True)
    copyfile(REPO_ROOT / "examples/skills/term-card/SKILL.md", skill / "SKILL.md")
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{root}/chat.db",
        dashscope_api_key="test",
        workspace_root=str(root / "work"),
        user_skills_dir=str(skill.parent),
        mcp_stdio_server=MCPStdioServer(
            name="glossary", args=["examples/mcp/glossary.py", str(glossary)], tools=["lookup_term"]
        ),
    )
    app = create_app(settings=settings, llm=fake_llm)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        cfg = (await client.get("/api/agent-config")).json()["config"]
        res = await client.put(
            "/api/agent-config",
            json={
                **cfg,
                "enabled_tools": [LOOKUP, "read_skill", "read_file", "write_file", "str_replace"],
            },
        )
        res.raise_for_status()
        yield client, await new_session(client), glossary


def lookup(term="Harness"):
    return call(LOOKUP, {"term": term})


def write(body, path=PATH):
    return call("write_file", {"path": path, "content": body})


async def version(client, run):
    url = f"/api/runs/{run['id']}/steps/{run['delivery']['file_step_id']}/file"
    response = await client.get(url)
    response.raise_for_status()
    return response.content


async def test_first_pass_and_immutable_revisions(tmp_path, fake_llm):
    async with open_chat(tmp_path, fake_llm) as (client, sid, glossary):
        fake_llm.script(lookup(), write(GOOD), text("模型声称完成"))
        events = await send(client, sid, PROMPT)
        first = finished_run(events)
        assert first["stop_reason"] == "delivery_verified" and len(fake_llm.requests) == 3
        assert not any(e == "message.delta" for e, _ in events)
        assert not any(
            e == "message.completed" and d["content"] == "模型声称完成" for e, d in events
        )
        glossary.write_text(json.dumps({"Harness": "新版。"}))
        fake_llm.script(
            lookup(),
            call("read_file", {"path": PATH}),
            call(
                "str_replace",
                {
                    "path": PATH,
                    "old_string": "正确释义。",
                    "new_string": "新版。",
                },
            ),
            text("完成"),
        )
        second = finished_run(await send(client, sid, "请更新刚才的术语卡"))
        assert second["stop_reason"] == "delivery_verified"
        assert await version(client, second) == GOOD.replace("正确释义。", "新版。").encode()
        assert await version(client, first) == GOOD.encode()


@pytest.mark.parametrize("label", ["A", "B"])
async def test_old_file_after_reading_skill_fails_verification(tmp_path, fake_llm, label):
    async with open_chat(tmp_path, fake_llm) as (client, sid, glossary):
        original = json.loads(FIXTURE.read_text(encoding="utf-8"))[label]
        glossary.write_text(json.dumps({"Harness": original["definition"]}))
        fake_llm.script(
            lookup(),
            write(original["written"]),
            text("已完成"),
            call("read_skill", {"name": "term-card"}),
            text("已修正"),
        )
        events = await send(client, sid, PROMPT)
        run = finished_run(events)
        assert (run["status"], run["stop_reason"]) == ("failed", "delivery_unverified")
        assert "修正后没有写入目标文件" in run["error"] and len(fake_llm.requests) == 5
        updates = [d["delivery"]["status"] for e, d in events if e == "run.updated"]
        assert updates == ["needs_repair", "failed"]
        assert "验收待修正" in fake_llm.requests[-1].messages[0]["content"]
        assert [
            s["output"]["status"]
            for s in await run_steps(client, run["id"])
            if s["name"] == "term_card_check"
        ] == updates
        saved = (await client.get(f"/api/sessions/{sid}")).json()
        assert saved["runs"][-1]["delivery"] == run["delivery"]
        assert saved["messages"][-1]["content"] == run["error"]


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (GOOD.replace("正确", "错误"), "释义与本次查词回执不一致"),
        (GOOD[:-1], "末尾缺少换行"),
    ],
)
async def test_one_correction_can_pass(tmp_path, fake_llm, bad, reason):
    async with open_chat(tmp_path, fake_llm) as (client, sid, _):
        fake_llm.script(
            lookup(),
            write(bad),
            text("完成"),
            call("read_file", {"path": PATH}),
            write(GOOD),
            text("完成"),
        )
        events = await send(client, sid, f"/术语卡 Harness {PATH}")
        updates = [d["delivery"] for e, d in events if e == "run.updated"]
        assert [r["status"] for r in updates] == ["needs_repair", "passed"]
        assert reason in "".join(updates[0]["issues"])
        assert await version(client, finished_run(events)) == GOOD.encode()


async def test_prior_run_other_term_or_wrong_path_are_not_evidence(tmp_path, fake_llm):
    async with open_chat(tmp_path, fake_llm) as (client, sid, _):
        fake_llm.script(lookup(), write(GOOD), text("完成"))
        assert finished_run(await send(client, sid, PROMPT))["delivery"]["status"] == "passed"
        fake_llm.script(
            lookup("Skill"), write(GOOD, "/outputs/other.md"), text("完成"), text("完成")
        )
        run = finished_run(await send(client, sid, "修订刚才的术语卡"))
        assert "缺少本次查询" in run["error"] and "修正后没有写入" in run["error"]
        assert not run["delivery"]["file_step_id"]
        fake_llm.script(text("普通答复"))
        assert (
            finished_run(await send(client, sid, "术语卡是什么？"))["stop_reason"] == "final_answer"
        )


async def test_explicit_delivery_and_informational_requests(tmp_path, fake_llm):
    async with open_chat(tmp_path, fake_llm) as (client, sid, _):
        for prompt in ("/术语卡 Harness", "生成一张术语卡，保存到 /outputs/card.md。"):
            assert (
                finished_run(await send(client, sid, prompt))["stop_reason"]
                == "delivery_needs_input"
            )
        assert not fake_llm.requests
        fake_llm.script(lookup("Skill"), write("# Skill\n\n释义：另一词条。\n"), text("好"))
        made = finished_run(await send(client, sid, f"请给 Skill 做一张术语卡，保存到 {PATH}。"))
        assert made["delivery"]["term"] == "Skill" and made["delivery"]["status"] == "passed"
        fake_llm.script(text("普通答复"))
        asked = finished_run(await send(client, sid, f"如何生成 Harness 的术语卡并写入 {PATH}？"))
        assert asked["delivery"] is None and asked["stop_reason"] == "final_answer"


async def test_budget_and_missing_glossary_cannot_report_success(tmp_path, fake_llm):
    async with open_chat(tmp_path, fake_llm) as (client, sid, _):
        cfg = (await client.get("/api/agent-config")).json()["config"]
        await client.put("/api/agent-config", json={**cfg, "max_steps": 1})
        fake_llm.script(lookup())
        run = finished_run(await send(client, sid, PROMPT))
        assert run["delivery"]["status"] == "failed" and len(fake_llm.requests) == 1
        await client.put("/api/agent-config", json={**cfg, "enabled_tools": ["write_file"]})
        fake_llm.script(text("完成"))
        run = finished_run(await send(client, sid, PROMPT))
        assert "配置并启用" in run["error"] and len(fake_llm.requests) == 2


async def test_approval_during_repair_preserves_the_single_retry(tmp_path, fake_llm):
    async with open_chat(tmp_path, fake_llm) as (client, sid, _):
        outside = tmp_path / "unapproved.md"
        outside.write_text("原有内容", encoding="utf-8")
        fake_llm.script(
            lookup(),
            write("旧格式"),
            text("已完成"),
            write("修订稿", str(outside)),
            text("声称已经修好"),
        )
        pending = finished_run(await send(client, sid, PROMPT))
        assert pending["status"] == "awaiting_confirmation"
        assert pending["delivery"]["status"] == "needs_repair"
        response = await client.post(
            f"/api/runs/{pending['id']}/confirm",
            json={"tool_call_id": "call_1", "choice": "reject"},
        )
        run = finished_run(parse_sse(response.text))
        assert run["stop_reason"] == "delivery_unverified"
        assert "修正后没有写入" in run["error"]
        assert outside.read_text(encoding="utf-8") == "原有内容"
        assert (
            len([s for s in await run_steps(client, run["id"]) if s["name"] == "term_card_check"])
            == 2
        )
