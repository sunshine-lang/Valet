"""The configuration shared by Valet's settings UI and each Deep Agents turn."""

import hashlib
import json
import os
import re

import httpx
from agent_api.agent.settings import AgentSettings, normalize_api_base
from agent_api.config import Settings
from agent_api.llm.providers import provider_payload, resolve_credentials
from agent_api.skills import (
    find_in_catalog,
    resolve_skills_dir,
    resolve_user_skills_dir,
)
from deepagents.middleware._utils import append_to_system_message
from fastapi import HTTPException
from langchain.agents.middleware import AgentMiddleware
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI

BASE_PROMPT = (
    "你是 Valet 中文助手。普通聊天直接回答。对于翻倍和便签请求，使用本轮提供的相应工具。"
    "若相应工具不可用，如实告诉用户。保存操作由系统审批，只根据工具回执报告成功。简短回答。"
)


def tool_name(tool):
    if isinstance(tool, dict):
        return (tool.get("function") or tool).get("name")
    return tool.name


class TurnPolicy(AgentMiddleware):
    def __init__(self, enabled, skills):
        self.enabled = frozenset(enabled)
        self.skills = skills

    async def awrap_model_call(self, request, handler):
        tools = [t for t in request.tools if tool_name(t) in self.enabled]
        if not self.skills:
            return await handler(request.override(tools=tools))
        names = "、".join(skill["name"] for skill in self.skills)
        steps = "\n\n".join(f"### {s['name']}\n{s['body']}" for s in self.skills)
        system = append_to_system_message(
            request.system_message, "本轮用户指定的技能和执行步骤：\n" + steps
        )
        # The selection is user input alongside the typed text. Add it only to the
        # outgoing request; graph checkpoints keep the original conversation.
        messages = list(request.messages)
        for i in range(len(messages) - 1, -1, -1):
            if isinstance(messages[i], HumanMessage):
                notice = (
                    f"\n\n[本轮界面选择] 我已选择技能 {names}。"
                    "请实际执行该技能正文规定的步骤，再给我交付结果。"
                    "需要调用工具时请使用本轮可用工具，等待执行回执。"
                )
                content = messages[i].content
                content = (
                    content + notice
                    if isinstance(content, str)
                    else [*content, {"type": "text", "text": notice}]
                )
                messages[i] = messages[i].model_copy(update={"content": content})
                break
        return await handler(
            request.override(tools=tools, system_message=system, messages=messages)
        )

    async def awrap_tool_call(self, request, handler):
        call = request.tool_call
        if call["name"] not in self.enabled:
            return ToolMessage(
                content=f"此工具已关闭：{call['name']}",
                tool_call_id=call["id"],
                name=call["name"],
                status="error",
            )
        return await handler(request)


class CallEvidence(AsyncCallbackHandler):
    """Inspect the bound model invocation; retain names and instruction hashes only."""

    run_inline = True

    def __init__(self, skills):
        self.skills = skills
        self.calls = {}

    async def on_chat_model_start(
        self,
        serialized,
        messages,
        *,
        run_id,
        invocation_params=None,
        metadata=None,
        **kwargs,
    ):
        params = invocation_params or {}

        def supplied(skill):
            for batch in messages:
                for msg in batch:
                    if msg.type == "system" and skill["body"] in msg.text:
                        return True
            return False

        self.calls[str(run_id)] = {
            "requested_model": params.get("model")
            or (metadata or {}).get("ls_model_name"),
            "response_model": None,
            "offered_tools": [tool_name(t) for t in params.get("tools", [])],
            "loaded_skills": [
                {"name": s["name"], "sha256": s["sha256"]}
                for s in self.skills
                if supplied(s)
            ],
        }

    async def on_llm_end(self, response, *, run_id, **kwargs):
        call = self.calls.get(str(run_id))
        if call and response.generations and response.generations[0]:
            msg = getattr(response.generations[0][0], "message", None)
            if msg:
                call["response_model"] = msg.response_metadata.get(
                    "model_name"
                ) or msg.response_metadata.get("model")


class RuntimeSettings:
    def __init__(self, db, model, names):
        self.db = db
        self.env = Settings()
        self.base_model = model
        self.lab_key = os.getenv("LAB_MODEL_API_KEY") or ""
        self.base_url = normalize_api_base(
            os.getenv("LAB_MODEL_BASE_URL") or self.env.dashscope_base_url
        )
        provider = (
            "dashscope"
            if self.base_url == normalize_api_base(self.env.dashscope_base_url)
            else "custom"
        )
        self.defaults = AgentSettings(
            provider=provider,
            api_base=self.base_url,
            model=getattr(model, "model_name", None) or "test",
            system_prompt=BASE_PROMPT,
            enabled_tools=list(names),
            thinking_effort="off",
        )
        self.names = set(names)

    def current(self):
        saved = self.db.execute(
            "SELECT data FROM runtime_settings WHERE id=1"
        ).fetchone()
        return (
            AgentSettings.model_validate_json(saved["data"])
            if saved
            else self.defaults.model_copy(deep=True)
        )

    def endpoint(self, settings):
        _, base = resolve_credentials(
            provider=settings.provider,
            api_base=settings.api_base,
            api_key="",
            settings=self.env,
        )
        return base.rstrip("/")

    def credentials(self, settings):
        base = self.endpoint(settings)
        saved = self.db.execute(
            "SELECT secret FROM runtime_keys WHERE provider=? AND base=?",
            (settings.provider, base),
        ).fetchone()
        key = settings.api_key or (saved["secret"] if saved else "")
        if (
            not key
            and settings.provider == self.defaults.provider
            and base == self.base_url
        ):
            key = self.lab_key
        if not key:
            env_key, trusted_base = resolve_credentials(
                provider=settings.provider, api_base="", api_key="", settings=self.env
            )
            if base == trusted_base.rstrip("/"):
                key = env_key
        return key, base

    def save(self, settings, stamp):
        unknown = set(settings.enabled_tools) - self.names
        if unknown:
            raise HTTPException(
                422, "未知的 Deep Agents 工具：" + ", ".join(sorted(unknown))
            )
        key, base = self.credentials(settings)
        if isinstance(self.base_model, ChatOpenAI) and (not key or not base):
            raise HTTPException(422, "请为所选供应商和接口地址配置 API Key。")
        if settings.api_key:
            self.db.execute(
                "INSERT OR REPLACE INTO runtime_keys VALUES(?,?,?)",
                (settings.provider, base, settings.api_key),
            )
        self.db.execute(
            "INSERT OR REPLACE INTO runtime_settings VALUES(1,?,?)",
            (json.dumps(settings.snapshot_dict(), ensure_ascii=False), stamp),
        )

    def public(self, settings):
        result = settings.public_dict()
        result["api_key_set"] = bool(self.credentials(settings)[0])
        return result

    def providers(self):
        rows = provider_payload(self.env)
        for row in rows:
            if row["id"] == self.defaults.provider:
                row["env_key_set"] |= bool(self.lab_key)
                names = [self.defaults.model]
                if row["id"] == "dashscope":
                    names.extend(["qwen-plus", "qwen-flash"])
                existing = {m["id"] for m in row["models"]}
                for name in dict.fromkeys(names):
                    if name not in existing:
                        row["models"].append(
                            {
                                "id": name,
                                "label": name,
                                "description": "",
                                "tools": True,
                                "image": False,
                            }
                        )
        return rows

    def make_model(self, settings):
        if not isinstance(self.base_model, ChatOpenAI):
            return self.base_model
        key, base = self.credentials(settings)
        if not key or not base:
            raise HTTPException(422, "所选模型缺少接口地址或 API Key。")
        return ChatOpenAI(
            model=settings.model,
            api_key=key,
            base_url=base,
            streaming=True,
            temperature=settings.temperature,
            max_tokens=settings.max_output_tokens,
            max_retries=1,
            timeout=60,
        )

    async def select_skills(self, names):
        if (
            not isinstance(names, list)
            or len(names) > 32
            or not all(
                isinstance(n, str)
                and len(n) <= 64
                and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", n)
                for n in names
            )
        ):
            raise HTTPException(422, "无效的本轮技能名称")
        chosen = []
        for name in dict.fromkeys(names):
            skill = find_in_catalog(
                resolve_skills_dir(self.env), resolve_user_skills_dir(self.env), name
            )
            if skill is None:
                raise HTTPException(422, f"技能不存在：{name}")
            if skill.source == "market":
                async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
                    try:
                        response = await client.get(
                            os.getenv("LAB_VALET_API", "http://127.0.0.1:8000").rstrip(
                                "/"
                            )
                            + "/api/skills/"
                            + name
                        )
                        response.raise_for_status()
                    except httpx.HTTPError as exc:
                        raise HTTPException(503, "无法核对市场技能安装状态") from exc
                if not response.json().get("installed"):
                    raise HTTPException(422, f"技能尚未安装：{name}")
            chosen.append(
                {
                    "name": name,
                    "body": skill.body,
                    "sha256": hashlib.sha256(skill.body.encode()).hexdigest(),
                }
            )
        return chosen
