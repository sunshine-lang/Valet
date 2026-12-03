"""The configuration shared by Valet's settings UI and each Deep Agents turn."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
from plan import PLAN_MODE_TEXT, WRITE_TOOLS
from fastapi import HTTPException
from langchain.agents.middleware import AgentMiddleware
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI

BASE_PROMPT = (
    "你是 Valet 中文助手。普通聊天直接回答。对于翻倍和便签请求，使用本轮提供的相应工具。"
    "若相应工具不可用，如实告诉用户。保存操作由系统审批，只根据工具回执报告成功。简短回答。"
)


@dataclass(frozen=True)
class TurnDate:
    zone: str
    date: str

    @classmethod
    def at(cls, stamp: str, zone: str):
        try:
            tz = ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise HTTPException(
                422, "无法识别用户时区，请使用 IANA 时区名称。"
            ) from exc
        return cls(
            tz.key, datetime.fromisoformat(stamp).astimezone(tz).date().isoformat()
        )

    @property
    def label(self):
        return (
            f"本轮用户当地日期：{self.date}（{self.zone}），今年是 {self.date[:4]} 年。"
        )

    def instructions(self, question: str):
        general = self.label + (
            "按此日期解释今天、今年、去年等相对时间，搜索时写入对应的具体日期或年份；用户明确指定的历史年份优先。"
            "对有时间范围的推荐，逐项核对事件实际发生的时间和地区，给出具体日期与可核查的来源链接，优先原始来源。"
        )
        if not re.search(
            r"电影|影片|\b(?:movies?|films?)\b", question, flags=re.IGNORECASE
        ):
            return general
        return general + (
            f"例如用户问今年的电影，按具体上映地区查原始数据，例如中国内地可查「猫眼专业版 {self.date[:4]}年电影票房排行榜 上映日期」，"
            "如果用户没限定数量，核实两部就给出结果。选同时有上映年月日、实际票房或上映后记录的片子。每部写明：片名、具体公映日期、地区、理由、来源链接。避免未经核对的排名或主创信息。"
            "上榜日和榜单统计周不能推断公映日；来源只支持年份时就只报告年份。不能把期待片单、重映和未来档期当成已上映新片。首轮只有预告时，立即换词查票房实绩、片方发行记录或按片名查询；"
            "有搜索工具时自行完成核验，不要把查证留给用户。摘要不够时读取原文，查不到的影片或评分省略。"
        )


def tool_name(tool):
    if isinstance(tool, dict):
        return (tool.get("function") or tool).get("name")
    return tool.name


class TurnPolicy(AgentMiddleware):
    def __init__(self, enabled, skills, calendar, files=(), workspace="", plan=(), plan_mode=False):
        self.calendar = calendar
        self.enabled = frozenset(enabled)
        self.skills = skills
        self.files = list(files)
        self.workspace = workspace
        self.plan = list(plan)
        self.plan_mode = bool(plan_mode)

    async def awrap_model_call(self, request, handler):
        tools = [t for t in request.tools if tool_name(t) in self.enabled and not (self.plan_mode and tool_name(t) in WRITE_TOOLS)]
        messages = list(request.messages)
        i = next(
            (
                i
                for i in range(len(messages) - 1, -1, -1)
                if isinstance(messages[i], HumanMessage)
            ),
            None,
        )
        question = messages[i].text if i is not None else ""
        system = append_to_system_message(
            request.system_message, self.calendar.instructions(question)
        )
        notice = ""
        if self.workspace:
            system = append_to_system_message(
                system,
                f"工作目录：{self.workspace}。点名的项目文件只来自这个目录，不能读取目录之外的文件。",
            )
        if self.plan_mode:
            system = append_to_system_message(system, PLAN_MODE_TEXT)
        if self.plan:
            lines = "\n".join(f"{index}. {step}" for index, step in enumerate(self.plan, start=1))
            system = append_to_system_message(
                system, "已确认的计划，按这个顺序执行，不要增删步骤：\n" + lines
            )
        if self.files:
            blocks = []
            for item in self.files:
                block = f"### {item['path']}\n{item['text']}"
                if item.get("truncated"):
                    block += "\n…（只附上前面一段）"
                blocks.append(block)
            system = append_to_system_message(
                system, "本轮用户点名的文件，内容如下：\n\n" + "\n\n".join(blocks)
            )
            names = "、".join(item["path"] for item in self.files)
            notice += (
                f"\n\n[本轮界面选择] 我点名了这些文件：{names}。"
                "请直接依据上面附上的文件内容回答，不要说没有读到。"
            )
        if self.skills:
            names = "、".join(skill["name"] for skill in self.skills)
            steps = "\n\n".join(f"### {s['name']}\n{s['body']}" for s in self.skills)
            system = append_to_system_message(
                system, "本轮用户指定的技能和执行步骤：\n" + steps
            )
            notice += (
                f"\n\n[本轮界面选择] 我已选择技能 {names}。"
                "请实际执行该技能正文规定的步骤，再给我交付结果。"
                "需要调用工具时请使用本轮可用工具，等待执行回执。"
            )
        # Keep the stored user text intact. Anchor relative-time references right next
        # to this turn's request, even when older tool receipts contain other years.
        if i is not None:
            if re.search(
                r"今年|本年|今天|今日|昨天|昨日|去年|明年|上周|本周|本月|\b(?:today|yesterday|this year|last year)\b",
                question,
                flags=re.IGNORECASE,
            ):
                notice += (
                    f"\n\n[应用时间上下文] {self.calendar.label}"
                    "如果需要联网核对，请把相对时间换算为具体日期，并在最终回答中给每个推荐项列出已核实的日期、地区和来源 URL。"
                    "若首批只有预测或定档，就查已发生的记录。少量项目已核实即可作答，优先给两项可靠结果，避免继续扩充清单或补查无关排名。"
                )
            if notice:
                content = messages[i].content
                content = (
                    content + notice
                    if isinstance(content, str)
                    else [*content, {"type": "text", "text": notice}]
                )
                messages[i] = messages[i].model_copy(update={"content": content})
        return await handler(
            request.override(tools=tools, system_message=system, messages=messages)
        )

    async def awrap_tool_call(self, request, handler):
        call = request.tool_call
        if self.plan_mode and call["name"] in WRITE_TOOLS:
            return ToolMessage(
                content="计划模式下不能修改文件",
                tool_call_id=call["id"],
                name=call["name"],
                status="error",
            )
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

    def __init__(self, skills, calendar, files=(), workspace="", plan=(), plan_mode=False):
        self.calendar = calendar
        self.skills = skills
        self.files = list(files)
        self.workspace = workspace
        self.plan = list(plan)
        self.plan_mode = bool(plan_mode)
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

        def supplied(text):
            for batch in messages:
                for msg in batch:
                    if msg.type == "system" and text in msg.text:
                        return True
            return False

        self.calls[str(run_id)] = {
            "user_date_context": self.calendar.label
            if supplied(self.calendar.label)
            else None,
            "requested_model": params.get("model")
            or (metadata or {}).get("ls_model_name"),
            "response_model": None,
            "offered_tools": [tool_name(t) for t in params.get("tools", [])],
            "loaded_skills": [
                {"name": s["name"], "sha256": s["sha256"]}
                for s in self.skills
                if supplied(s["body"])
            ],
            "loaded_files": [
                {"path": item["path"], "sha256": item["sha256"]}
                for item in self.files
                if supplied(item["text"] or f"### {item['path']}")
            ],
            "workspace": self.workspace if self.workspace and supplied(f"工作目录：{self.workspace}") else None,
            "plan": self.plan if self.plan and supplied("已确认的计划") else [],
            "plan_mode": self.plan_mode and supplied("计划模式"),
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
        if "siliconflow." in self.base_url:
            provider = "siliconflow"
            if not self.lab_key:
                self.lab_key = os.getenv("SILICONFLOW_API_KEY") or self.env.siliconflow_api_key
        elif self.base_url == normalize_api_base(self.env.dashscope_base_url):
            provider = "dashscope"
        else:
            provider = "custom"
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
