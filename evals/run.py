"""Run Valet via its in-process HTTP API against fresh, synthetic workspaces."""

import argparse
import asyncio
import base64
import copy
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "services/agent-api/src"))

from agent_api.config import Settings
from agent_api.llm import LLMResult, ToolCall
from agent_api.llm.openai_compat import OpenAICompatClient
from agent_api.tools import ToolError, ToolRegistry, default_registry
from grade import digest, first_choice, snapshot, verify

MODEL = "deepseek-v4.1-flash"
BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
SMALL = {"calculator", "read_file", "write_file"}
LOCAL = SMALL | {"ls", "grep", "glob", "str_replace", "read_skill"}
DESCRIPTIONS = {
    "write_hint": "复制时必须逐字符保留末尾换行，用 JSON 的 \\n 表示。写入后比对读、写回执的字节数，不同则修正再交付。",
    "desc_use": "用户需要查看、理解或摘录已有文本文件时使用。",
    "desc_boundary": "用于读取已知路径。按文件名找文件用 glob，按正文找文件用 grep。",
}
FEEDBACK = {
    "feedback_plain": "参数错误。",
    "feedback_detail": "参数错误，offset 必须大于等于 1。",
    "feedback_hint": "参数错误，offset 必须大于等于 1。改为 1 后重新调用 read_file。",
}


with patch.dict(Settings.model_config, env_file=None):
    from agent_api.main import create_app


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


async def unavailable(args, ctx):
    raise ToolError("评测环境禁用外部操作。")


def isolated_registry():
    # Keep original definitions/order. No shell, process, network or skill installation.
    tools = [copy.copy(t) for t in default_registry().all()]
    for tool in tools:
        if tool.name not in LOCAL:
            tool.run = unavailable
    return ToolRegistry(tools)


def scheduled(cases, repeat, only):
    jobs = []
    for case in cases:
        ident = case["id"]
        if "script" in case:
            groups = ["script"]
        elif "inject" in case:
            groups = list(FEEDBACK)
        else:
            groups = ["baseline"]
            if "named" in case:
                groups.append("named")
            if ident in ("T02", "T05", "T10"):
                groups.extend(["pool3", "pool8"])
            if ident in ("T05", "T07"):
                groups.extend(["desc_use", "desc_boundary"])
            if ident == "T11":
                groups.append("write_hint")
        for group in groups:
            if group in only or ("real" in only and group != "script"):
                for trial in range(1, 1 + (1 if group == "script" else repeat)):
                    jobs.append((case, group, trial))
    random.Random(314159).shuffle(jobs)
    return jobs


class Recorder:
    def __init__(self, provider, case, group):
        self.provider = provider
        self.queue = list(case.get("script", case.get("inject", [])))
        self.group = group
        self.requests = []
        self.priced = provider is not None

    async def stream(self, req):
        # Tool.schema() is a class method. Vary a private copy of the actual model request.
        if self.group in DESCRIPTIONS and req.tools:
            target = "write_file" if self.group == "write_hint" else "read_file"
            tools = copy.deepcopy(req.tools)
            spec = next(t["function"] for t in tools if t["function"]["name"] == target)
            spec["description"] += DESCRIPTIONS[self.group]
            req = replace(req, tools=tools)
        # H01 always starts with the same invalid offset. Change only the observed error.
        if self.group in FEEDBACK and len(self.requests) == 1:
            messages = copy.deepcopy(req.messages)
            assert messages[-1]["role"] == "tool"
            assert json.loads(messages[-1]["content"])["error"] == "invalid_arguments"
            messages[-1]["content"] = dumps(
                {"error": "invalid_arguments", "message": FEEDBACK[self.group]}
            )
            req = replace(req, messages=messages)
        record = {
            "messages": [
                {k: v for k, v in m.items() if k != "reasoning_content"}
                for m in req.messages
            ],
            "tools": req.tools,
            "scripted": bool(self.queue),
        }
        self.requests.append(record)
        if self.queue:
            action = self.queue.pop(0)
            if isinstance(action, str):
                result = LLMResult(content=action, finish_reason="stop")
            else:
                name, args = action
                call = ToolCall(f"fixture_{len(self.requests)}", name, dumps(args))
                result = LLMResult(tool_calls=[call], finish_reason="tool_calls")
        else:
            if self.provider is None:
                raise RuntimeError("Script exhausted")
            async for event in self.provider.stream(req):
                if not isinstance(event, LLMResult):
                    yield event
                else:
                    result = event
        record["reply"] = {
            "text": result.content,
            "finish": result.finish_reason,
            "model": result.response_model,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "tool_calls": [t.to_dict() for t in result.tool_calls],
        }
        yield result


def put_files(root, files):
    for name, content in files.items():
        if name in ("", ".", "..") or Path(name).name != name:
            raise ValueError("Fixtures must use plain filenames")
        root.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(content.encode())


async def attempt(job, tmp, provider, key):
    case, group, trial = job
    source = "script" if group == "script" else "hybrid" if "inject" in case else "live"
    registry = isolated_registry()
    enabled = [
        n
        for n in registry.names()
        if (
            n in SMALL if group == "pool3" else n in LOCAL if group == "pool8" else True
        )
    ]
    work = tmp / "work"
    work.mkdir()
    put_files(work, case.get("files", {}))
    settings = Settings(
        _env_file=None,
        agent_name="Valet",
        database_url=f"sqlite+aiosqlite:///{tmp}/test.db",
        dashscope_api_key=key or "offline",
        dashscope_model=MODEL,
        dashscope_base_url=BASE,
        workspace_root=str(work),
        skills_dir=str(ROOT / "skills"),
        user_skills_dir=str(tmp / "empty"),
        mcp_stdio_server=None,
    )
    recorder = Recorder(provider, case, group)
    app = create_app(settings=settings, llm=recorder, registry=registry)
    prompt = case["prompt"] + (f"请使用 {case['named']}。" if group == "named" else "")
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        config = (await client.get("/api/agent-config")).json()["config"]
        config.update(
            model=MODEL,
            provider="dashscope",
            thinking=False,
            thinking_effort="off",
            enabled_tools=enabled,
            temperature=0.3,
            max_steps=case.get("steps", 8),
            max_output_tokens=512,
        )
        (await client.put("/api/agent-config", json=config)).raise_for_status()
        sid = (await client.post("/api/sessions")).raise_for_status().json()["id"]
        session = f"/api/sessions/{sid}"
        put_files(work / ".valet/sessions" / sid / "outputs", case.get("seed", {}))
        before = snapshot(work)
        uploads = []
        for name, content in case.get("upload", {}).items():
            uploads.append(
                {
                    "name": name,
                    "media_type": "text/csv",
                    "data_base64": base64.b64encode(content.encode()).decode(),
                }
            )
            before[f".valet/sessions/{sid}/uploads/{name}"] = digest(content.encode())
        started = time.monotonic()
        resp = await client.post(
            session + "/messages",
            json={"content": prompt, "attachments": uploads, "permission_mode": "ask"},
        )
        resp.raise_for_status()
        ms = round(1000 * (time.monotonic() - started))
        detail = (await client.get(session)).raise_for_status().json()
        run = detail["runs"][-1]
        data = (await client.get("/api/runs/" + run["id"])).raise_for_status().json()
        tools = [
            {
                "name": s["name"],
                "args": s["input"],
                "status": s["status"],
                "output": s["output"] if s["output"] is not None else s["error"],
                "call_id": s["attributes"].get("gen_ai.tool.call.id"),
                "ms": s["duration_ms"],
            }
            for s in data["steps"]
            if s["type"] == "tool_call"
        ]
        last = detail["messages"][-1]
        answer = last["content"] if last["role"] == "assistant" else ""
        checks, evidence = await verify(case, client, sid, work, before, tools, answer)
        choice, args = first_choice(case, recorder.requests, registry)
        if source == "hybrid":
            choice, args = None, None  # First action is deliberately scripted.
        checks["运行正常结束"] = run["status"] == "completed"
        error = run.get("error") or ""
        result = {
            "case": case["id"],
            "group": group,
            "source": source,
            "trial": trial,
            "model": MODEL,
            "run_id": run["id"],
            "prompt": prompt,
            "status": run["status"],
            "stop": run["stop_reason"],
            "answer": answer,
            "tools": tools,
            "calls": run["llm_calls"],
            "tokens": run["input_tokens"] + run["output_tokens"],
            "cost": run["cost_cny"] if provider else None,
            "ms": ms,
            "checks": checks,
            "passed": all(checks.values()),
            "selection": choice,
            "first_args": args,
            "error": error[:200],
            "evidence": evidence,
            "tool_count": len(enabled),
            "guardrails": [
                {"name": s["name"], "status": s["status"]}
                for s in data["steps"]
                if s["type"] == "guardrail"
            ],
        }
        trace = dict(
            result,
            requests=recorder.requests,
            events=[x[7:] for x in resp.text.splitlines() if x.startswith("event: ")],
            config={
                k: config[k]
                for k in (
                    "temperature",
                    "max_steps",
                    "max_output_tokens",
                    "thinking_effort",
                    "enabled_tools",
                )
            },
        )
        return result, trace


async def main(args):
    cases = [
        json.loads(s)
        for s in (HERE / "cases.jsonl").read_text().splitlines()
        if s.strip()
    ]
    jobs = scheduled(cases, args.repeat, set(args.groups.split(",")))
    if args.cases:
        jobs = [j for j in jobs if j[0]["id"] in args.cases.split(",")]
    if not jobs:
        raise SystemExit("No matching jobs")
    key = os.getenv("DASHSCOPE_API_KEY") if args.live else None
    if args.live and not key:
        from dotenv import dotenv_values

        key = dotenv_values(ROOT / ".env").get("DASHSCOPE_API_KEY")
    live = any(group != "script" for _, group, _ in jobs)
    if live and not key:
        raise SystemExit("Real calls require --live and DASHSCOPE_API_KEY")
    provider = (
        OpenAICompatClient(api_key=key, base_url=BASE, timeout_s=40) if live else None
    )
    target = args.out.resolve()
    target.mkdir(parents=True, exist_ok=True)
    path = target / "runs.jsonl"
    done = (
        [json.loads(s) for s in path.read_text().splitlines()] if path.exists() else []
    )
    seen = {(row["case"], row["group"], row["trial"]) for row in done}
    revision = args.revision
    fingerprint = digest(
        b"".join((HERE / f).read_bytes() for f in ("cases.jsonl", "run.py", "grade.py"))
    )
    if any(r["revision"] != revision or r["suite"] != fingerprint for r in done):
        raise SystemExit("Different source revision or suite. Choose a fresh --out.")
    cost = sum(r["cost"] or 0 for r in done)
    failures = 0
    for i, job in enumerate(jobs, 1):
        case, group, trial = job
        if (case["id"], group, trial) in seen:
            continue
        if group != "script" and cost >= args.cost_limit:
            raise SystemExit("Estimated spend threshold reached")
        with tempfile.TemporaryDirectory(prefix="valet-spike-") as tmp:
            row, trace = await attempt(
                job, Path(tmp), None if group == "script" else provider, key
            )
        row.update(revision=revision, suite=fingerprint)
        trace.update(revision=revision, suite=fingerprint)
        raw = dumps(trace)
        if key and key in raw:
            raise RuntimeError("credential in trace")
        (target / (row["run_id"] + ".json")).write_text(raw + "\n")
        with path.open("a") as f:
            f.write(dumps(row) + "\n")
        cost += row["cost"] or 0
        print(
            f"{i}/{len(jobs)} {row['case']} {group} #{trial} {row['status']} "
            f"pass={row['passed']} {row['tokens']} tokens est. {cost:.4f} CNY",
            flush=True,
        )
        failures = failures + 1 if row["stop"] == "error" else 0
        if failures >= 2:
            raise SystemExit(
                "Two consecutive runtime failures. Check local run records."
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--groups", default="script")
    parser.add_argument("--cases")
    parser.add_argument("--repeat", type=int, choices=range(1, 11), default=3)
    parser.add_argument("--cost-limit", type=float, default=1.5)
    args = parser.parse_args()
    args.revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    asyncio.run(main(args))
