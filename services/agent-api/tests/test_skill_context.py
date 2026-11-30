"""用脚本控制模型的选择，用真实请求、工具记录和会话历史核对结果。"""

import json

import pytest
from conftest import call, finished_run, new_session, parse_sse, run_steps, text

from agent_api.agent import loop
from agent_api.config import REPO_ROOT

SKILL = "write-output"
PROMPT = "请整理这份记录。"


def skill_body():
    document = (REPO_ROOT / "skills" / "builtin" / SKILL / "SKILL.md").read_text("utf-8")
    return document.split("\n---\n", 1)[1].strip()


async def send_turn(client, sid, prompt, selected=False):
    response = await client.post(
        f"/api/sessions/{sid}/messages",
        json={"content": prompt, "skills": [SKILL] if selected else []},
    )
    response.raise_for_status()
    run = finished_run(parse_sse(response.text))
    assert run["status"] == "completed"
    return await run_steps(client, run["id"])


async def test_skill_name_used_as_tool_returns_an_actionable_error(client, fake_llm):
    def follow_hint(request):
        receipt = request.messages[-1]
        assert receipt["role"] == "tool" and receipt["tool_call_id"] == "wrong-tool"
        error = json.loads(receipt["content"])
        assert error["error"] == "unknown_tool"
        hint = error["details"]["suggested_call"]
        assert hint == {"name": "read_skill", "arguments": {"name": SKILL}}
        return call(hint["name"], hint["arguments"], "read-instructions")

    fake_llm.script(call(SKILL, {"record": PROMPT}, "wrong-tool"), follow_hint, text("收到"))
    steps = await send_turn(client, await new_session(client), PROMPT)
    wrong, read = [s for s in steps if s["type"] == "tool_call"]
    assert (wrong["name"], wrong["status"]) == (SKILL, "error")
    assert wrong["output"] == json.loads(fake_llm.requests[1].messages[-1]["content"])
    assert (read["name"], read["status"]) == ("read_skill", "ok")
    assert read["output"]["instructions"] == skill_body()
    assert json.loads(fake_llm.requests[2].messages[-1]["content"]) == read["output"]


@pytest.mark.parametrize(("name", "read_enabled"), [(SKILL, False), ("missing-skill", True)])
async def test_unknown_tool_only_suggests_an_available_read(client, fake_llm, name, read_enabled):
    if not read_enabled:
        config = (await client.get("/api/agent-config")).raise_for_status().json()["config"]
        config["enabled_tools"].remove("read_skill")
        (await client.put("/api/agent-config", json=config)).raise_for_status()
    fake_llm.script(call(name, {}), text("结束"))
    steps = await send_turn(client, await new_session(client), PROMPT)
    (failure,) = [s for s in steps if s["type"] == "tool_call"]
    assert failure["output"] == {"error": "unknown_tool", "message": f"不存在名为 {name} 的工具"}


@pytest.mark.parametrize("route", ["catalog", "read_skill", "selected"])
async def test_skill_loading(client, fake_llm, route):
    # 模拟已有个人安装记录且当前列表为空。内置技能应始终可用。
    config = await client.post(f"/api/skills/{SKILL}/uninstall")
    config.raise_for_status()
    assert config.json()["installed"] == []
    if route == "read_skill":
        fake_llm.script(call("read_skill", {"name": SKILL}, "lesson-read"))
    fake_llm.script(text("完成"))
    sid = await new_session(client)
    steps = await send_turn(client, sid, PROMPT, selected=route == "selected")

    requests = [r.messages for r in fake_llm.requests]
    traces = [s["input"]["messages"] for s in steps if s["type"] == "llm_call"]
    assert traces == requests
    assert requests[0][-1] == {"role": "user", "content": PROMPT}
    body = skill_body()
    first_system = requests[0][0]["content"]
    listed = f"- {SKILL}：" in first_system
    direct = body in first_system
    reads = [s for s in steps if s["type"] == "tool_call" and s["name"] == "read_skill"]
    assert listed and direct == (route == "selected")
    assert len(reads) == int(route == "read_skill")
    assert len(requests) == len(reads) + 1
    in_tool = False
    if reads:
        (entry,) = reads
        assert entry["status"] == "ok", entry["error"]
        assert entry["input"] == {"name": SKILL}
        result = requests[1][-1]
        assert result["role"] == "tool" and result["tool_call_id"] == "lesson-read"
        assert entry["attributes"]["gen_ai.tool.call.id"] == result["tool_call_id"]
        assert json.loads(result["content"]) == entry["output"]
        in_tool = entry["output"]["instructions"] == body
        assert in_tool and body not in requests[1][0]["content"]
    print(
        f"{route} | run={steps[0]['run_id']} | 目录可见={listed} | 首次系统消息含正文={direct} | "
        f"读取次数={len(reads)} | 工具回填含完整正文={in_tool}"
    )


@pytest.mark.parametrize(
    ("budget", "expect_omissions", "expect_overrun"),
    [(24_000, False, False), (300, True, False), (80, True, True)],
    ids=["wide", "fits-task-and-result", "narrow"],
)
async def test_selected_skill_survives_history_pruning(
    client, fake_llm, monkeypatch, budget, expect_omissions, expect_overrun
):
    monkeypatch.setattr(loop, "CONTEXT_CHAR_BUDGET", budget)
    fake_llm.script(
        call("calculator", {"expression": "2+2"}, "earlier-calc"),
        call("calculator", {"expression": "(3+4)*2"}, "lesson-calc"),
        text("完成"),
    )
    sid = await new_session(client)
    prompt = PROMPT + "记录内容。" * 30
    steps = await send_turn(client, sid, prompt, selected=True)
    requests = [r.messages for r in fake_llm.requests]
    llm_steps = [s for s in steps if s["type"] == "llm_call"]
    assert [s["input"]["messages"] for s in llm_steps] == requests
    assert len(requests) == 3
    saved = (await client.get(f"/api/sessions/{sid}")).json()["messages"]
    user, earlier_call, earlier_result, last_call, last_result, answer = saved
    assert user["content"] == prompt and user["skill_names"] == [SKILL]
    assert last_call["tool_calls"][0]["id"] == last_result["tool_call_id"] == "lesson-calc"
    assert earlier_result["tool_call_id"] == "earlier-calc" and answer["content"] == "完成"

    after = requests[-1]
    assert [m["content"] for m in after if m["role"] == "user"] == [prompt]
    assert all(skill_body() in messages[0]["content"] for messages in requests)
    call_message, result = after[-2:]
    assert call_message["tool_calls"][0]["id"] == result["tool_call_id"] == "lesson-calc"
    assert result["role"] == "tool" and json.loads(result["content"])["result"] == 14
    attrs = llm_steps[-1]["attributes"]
    omitted = attrs["valet.history.omitted_seq_ranges"]
    overrun = attrs["valet.history.over_budget_chars"]
    earlier_visible = any(m.get("tool_call_id") == "earlier-calc" for m in after)
    assert earlier_visible == any(
        tc["id"] == "earlier-calc" for m in after for tc in m.get("tool_calls", [])
    )
    assert omitted == ([] if earlier_visible else [[earlier_call["seq"], earlier_result["seq"]]])
    assert attrs["valet.history.omitted_messages"] == (0 if earlier_visible else 2)
    assert attrs["valet.history.budget_chars"] == budget
    history_chars = sum(
        len(m["content"] or "")
        + (len(json.dumps(m["tool_calls"], ensure_ascii=False)) if m["tool_calls"] else 0)
        for m in saved[:-1]
        if not any(start <= m["seq"] <= end for start, end in omitted)
    )
    assert overrun == max(0, history_chars - budget)
    print(
        f"预算={budget} | run={llm_steps[-1]['run_id']} | 已核对原任务和结果 14 | "
        f"省略序号区间={omitted} | 超出历史预算={overrun} 字符"
    )
    assert bool(omitted) == expect_omissions and bool(overrun) == expect_overrun

    fake_llm.script(text("好"))
    await send_turn(client, sid, "另一个问题")
    assert skill_body() not in fake_llm.requests[-1].messages[0]["content"]


@pytest.mark.parametrize("write", [False, True], ids=["read-only", "read-and-write"])
async def test_skill_output_delivery(client, fake_llm, tmp_path, monkeypatch, write):
    monkeypatch.setattr(loop, "CONTEXT_CHAR_BUDGET", 80)
    path = "/outputs/result.txt"
    content = "第一行输入文本。\n"
    prompt = f"请读取 write-output，把原文存到 {path}，保留换行。\n<原文>\n{content}</原文>"
    sid = await new_session(client)
    files_url = f"/api/sessions/{sid}/files"
    initial = await client.get(files_url)
    initial.raise_for_status()
    output_dir = tmp_path / "workspaces" / ".valet" / "sessions" / sid / "outputs"
    assert list(output_dir.iterdir()) == []

    fake_llm.script(call("read_skill", {"name": SKILL}, "delivery-read"))
    if write:
        fake_llm.script(call("write_file", {"path": path, "content": content}, "delivery-write"))
    fake_llm.script(text("完成"))
    steps = await send_turn(client, sid, prompt)
    tools = [s for s in steps if s["type"] == "tool_call"]
    assert [s["name"] for s in tools] == (["read_skill", "write_file"] if write else ["read_skill"])
    assert all(s["status"] == "ok" for s in tools)
    actual = await client.get(f"/api/sessions/{sid}")
    actual.raise_for_status()
    final = actual.json()["messages"][-1]
    assert (final["role"], final["content"]) == ("assistant", "完成")
    assert tools[0]["input"] == {"name": SKILL}
    assert tools[0]["attributes"]["gen_ai.tool.call.id"] == "delivery-read"
    assert len(fake_llm.requests) == len(tools) + 1
    for request in fake_llm.requests:
        assert [m["content"] for m in request.messages if m["role"] == "user"] == [prompt]
    read = fake_llm.requests[1].messages[-1]
    assert read["role"] == "tool" and read["tool_call_id"] == "delivery-read"
    assert json.loads(read["content"]) == tools[0]["output"]
    assert tools[0]["output"]["instructions"] == skill_body()

    listing = await client.get(files_url)
    listing.raise_for_status()
    paths = [item["path"] for item in listing.json()["files"] if item["zone"] == "outputs"]
    disk_files = list(output_dir.iterdir())
    download = await client.get(f"{files_url}/content", params={"path": path})
    if write:
        raw = content.encode("utf-8")
        assert paths == [path] and disk_files == [output_dir / "result.txt"]
        assert disk_files[0].read_bytes() == raw
        assert download.status_code == 200 and download.content == raw
        assert tools[1]["attributes"]["gen_ai.tool.call.id"] == "delivery-write"
        assert tools[1]["input"] == {"path": path, "content": content}
        assert tools[1]["output"] == {"path": path, "bytes": len(raw)}
        reply = fake_llm.requests[-1].messages[-1]
        assert reply["role"] == "tool" and reply["tool_call_id"] == "delivery-write"
        assert json.loads(reply["content"]) == tools[1]["output"]
    else:
        assert paths == [] and disk_files == [] and download.status_code == 404
    print(
        f"run={tools[0]['run_id']} | 工具={[s['name'] for s in tools]} | "
        f"磁盘文件数={len(disk_files)} | 下载 HTTP {download.status_code} | 路径={paths}\n"
        f"本次输出目录 {output_dir}"
    )
