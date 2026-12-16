# Valet Agent 架构评审 · 2026-12-16

> 评审基线：`main` 提交 `2a1a3cd`（SDD 001 T11 路径修复合并后）。本次只输出评审结论与方案，未改动代码。
> 部署假设：按 README 与现有验收记录，当前形态为单用户、单后端进程的本地/内网工作台，无认证层与多租户。若改为公网多人部署，限流与鉴权相关结论的严重性需上调一级。
> 认知成本与风险概率为基于代码结构的推断，已在对应位置标注「推断」。

## 一句话结论

Agent 骨架与数据流正确，控制层（停止条件、人工审批、幂等、运行快照）扎实，明显高于演示级实现；生产化仍有四类缺口：**成本上限缺失、上下文预算不全、会话授权粒度过宽、评测未进 CI**。

建议结论：**修改后可投入单用户使用**；处理 P0 项后再考虑接收不可信外部内容（联网抓取、上传文档驱动执行）的场景。

## 评审范围与输入

| 项 | 内容 |
| --- | --- |
| 代码范围 | `services/agent-api/src/agent_api`（主循环 `agent/loop.py`、上下文 `agent/context.py`、运行管理 `agent/runs.py`、权限 `permissions.py` + `agent/guardrails.py`、模型适配 `llm/`、追踪 `tracing/`、工具 `tools/`、定时任务 `schedules.py`） |
| 评测范围 | `evals/cases.jsonl`（24 条）、`evals/test_boundaries.py`（B01–B06）、`evals/test_evidence.py` |
| 不在范围 | 前端交互、视觉样式、部署脚本 |
| 评审方法 | 逐层阅读 + 关键词检索核对（`max_input_tokens` 无读取点、`Semaphore` 零命中、CI 无 evals job 均已 grep 确认）+ 离线复跑边界评测 |

## 模式识别

- 采用**单 Agent 自主循环**（`loop.py` 的 `_loop`）+ 注册表式工具层 + 数据库消息记忆 + 代码侧 Guardrails。
- 无 multi-agent、无独立规划器；符合「本地调试助手 / 工作台」定位，不需要 Orchestrator-Workers 或额外规划层。
- 确认 Valet 是真正的 Agent 平台（LLM 决策 + 真实工具执行 + 跨轮记忆 + 代码控制流），不属于「固定工作流包装成 Agent」。

## 有界自主（停止条件）现状

| 约束 | 位置 / 默认值 | 状态 |
| --- | --- | --- |
| 最大步数 | `agent/settings.py:124` `max_steps=8`（1–20） | 已到位 |
| 整次运行时长 | `agent/settings.py:125` `run_timeout_s=900`；`loop.py:369` 轮次边界检查 | 已到位；流式长回复期间只在结束后判断，超时后 `_finish_on_budget` 还会再发一次收尾模型调用，实际墙钟可超出一次调用时长 |
| 流空闲 | `agent/settings.py:128` `stream_idle_s=90`，逐块计时 | 已到位 |
| 连续工具失败 | `agent/settings.py:131` `max_consecutive_failures=3` | 已到位 |
| token / 成本预算 | 无；`agent/settings.py:69` `max_input_tokens` 已定义但全仓库无读取点 | **缺失**（仅记录不设限） |
| 人工接管 | `agent/runs.py:319` confirm / session / reject / answer_only | 已到位 |

## 主要问题

### M-1 会话级授权按动作类别授予，不绑定路径（安全）

- **等级**：P0 · Major
- **状态**：已修复（`ba34220`）。项目外路径不再写入会话授权，且每次都需要确认；补单元与审批流程测试，后端 366 项通过。
- **位置**：`agent/guardrails.py:44-47`、`loop.py:828-829`
- **现象**：用户对一次「项目外写入」点「本会话允许」后，`_remember_grant` 只记录 `action_class`（如 `write`）。之后 `before_tool_call` 见 `write in grants` 直接放行，所有项目外路径（除 `.env`、密钥等黑名单）不再逐次确认。提示注入只需等用户授权过一次，就能改 `~/.bashrc` 等路径。
- **严重性判断**：单用户本地为中等风险；一旦接收不可信网页或附件内容并要求模型执行，升为高风险。安全类从严处理。
- **根因（推断）**：授权键只用了动作类别，没有把「项目外」这一维度并入判断。
- **方案**（两处完整替换）：

```python
# agent/guardrails.py：项目外路径始终逐次确认，会话授权只覆盖项目内动作
    def before_tool_call(self, tool: Tool, args: BaseModel, ctx: ToolContext) -> Decision:
        if tool.name not in self._enabled:
            return Decision("block", f"工具 {tool.name} 未在当前配置中启用")
        if tool.requires_confirmation:
            return Decision("confirm", f"工具 {tool.name} 需要用户确认后才能执行")
        workspace = ctx.workspace if isinstance(ctx.workspace, Workspace) else None
        verdict = classify(tool, args, workspace, self.mode)
        if verdict.kind == "block":
            return Decision("block", verdict.reason)
        if verdict.kind == "confirm" and (
            verdict.outside or verdict.action_class not in self.grants
        ):
            return Decision("confirm", verdict.reason, verdict.action_class, verdict.outside)
        if verdict.outside:
            return Decision("allow", action_class=verdict.action_class, outside=True)
        return ALLOW
```

```python
# loop.py:828：只把项目内动作写入会话授权
            if matched.choice == "session" and decision.action_class and not decision.outside:
                await self._remember_grant(s, decision.action_class)
```

- **为什么可行**：`full` 模式仍走 `classify` 的放行分支；「本会话允许」继续覆盖联网与项目内命令的常规确认，不改变常用体验；只封住「一次授权换全部项目外写入」。

### M-2 上下文预算只算历史，未覆盖系统提示、工具定义与技能正文

- **等级**：P1 · Major
- **位置**：`loop.py:424-450`、`agent/settings.py:69`、`agent/context.py:21-22`
- **现象**：`select_history(..., budget_chars=CONTEXT_CHAR_BUDGET)` 只对历史消息字符计数。系统提示（上限 8,000 字，`settings.py:121`）、15 个工具的 JSON Schema、本轮指定技能的 `skill.body` 全文都在预算之外拼接；`max_input_tokens` 无任何读取点。小上下文模型可能超窗，该配置目前是失效项。
- **根因（推断）**：预算最初只针对历史裁剪，后续追加系统提示与技能正文时未回改核算。
- **方案**（替换 `loop.py:424-450` 整段）：

```python
        skill_note = (
            "" if answer_only else _skill_note(self._available_skills(s), s.history)
        )
        if skill_note:
            system_prompt = f"{system_prompt}\n\n{skill_note}"
        use_tools = with_tools and s.settings.tool_calling
        tools = self.registry.schemas(s.settings.enabled_tools) if use_tools else []
        overhead = len(system_prompt) + len(_json(tools)) + len(PRUNE_NOTE)
        budget = max(2_000, CONTEXT_CHAR_BUDGET - overhead)
        if s.settings.max_input_tokens:
            budget = min(budget, max(2_000, s.settings.max_input_tokens - overhead))
        selection = select_history(s.history, budget_chars=budget)
        history = selection.messages
        if selection.omitted_seq_ranges:
            system_prompt = f"{system_prompt}\n\n{PRUNE_NOTE}"
        messages = to_llm_messages(
            system_prompt,
            history,
            include_images=s.settings.image_input,
            workspace_root=self.upload_dir,
        )
```

并删除原 449–450 行重复的 `use_tools`/`tools` 赋值。`max_input_tokens` 按「1 token ≥ 1 个中文字符」保守折算为字符上限；`select_history` 仍会强制保留本轮批次与末尾块，因此结果只会更保守，不会先溢出。

### M-3 没有 token 或成本上限，只记账且未知价格记成 0

- **等级**：P1 · Major
- **位置**：`loop.py:506-510`、`tracing/recorder.py:130`
- **现象**：`estimate_cost` 对未知价格返回 `None`，`recorder.py:130` 用 `cost_cny or 0.0` 累加，把未知价格与「免费」混为一谈；同时 `max_steps × 长上下文` 没有金额封顶，也没有日预算或告警。
- **方案**（新增文件后按注释接线）：

```python
# agent_api/agent/budget.py
from dataclasses import dataclass


@dataclass
class RunBudget:
    """单次运行成本护栏。未知价格不计入金额，但记录次数供核对。"""
    max_cny: float | None = None
    spent_cny: float = 0.0
    unknown_calls: int = 0

    def add(self, cost_cny: float | None) -> None:
        if cost_cny is None:
            self.unknown_calls += 1
            return
        self.spent_cny += cost_cny

    @property
    def exceeded(self) -> bool:
        return self.max_cny is not None and self.spent_cny > self.max_cny
```

```python
# agent/settings.py：与 run_timeout_s 并列
    max_cost_cny: float | None = Field(
        None, ge=0, description="单次运行估算费用上限；None 表示不限制"
    )
```

接线四处：
1. `_RunState` 增加 `budget: RunBudget`，构造处 `RunBudget(settings.max_cost_cny)`；
2. `_loop` 在 `_call_llm` 前检查 `if s.budget.exceeded:`，调用 `_guardrail_stop` 后返回 `_finish_on_budget`；
3. `_call_llm` 先保存 `cost`，`s.budget.add(cost)` 再传 `recorder.end(cost_cny=cost)`；
4. `recorder.py:130` 改为 `if cost_cny is not None: self.run.cost_cny = (self.run.cost_cny or 0.0) + cost_cny`，并在 `Run` 模型增加 `cost_unknown_calls` 计数，让「未知价格」与「0 元」分开显示。

默认 `None` 时行为不变，无兼容风险。

### M-4 定时任务启动失败会消耗掉单次任务

- **等级**：P1 · Major
- **位置**：`schedules.py:247-280`
- **现象**：`_fire_one` 先把 `repeat == "once"` 的任务置为 `enabled=False, next_run_at=None` 并提交，之后才调用 `manager.start(...)`。启动异常（例如未配置模型）只写日志，单次任务永久消失；周期任务也会无条件推进到下一个时间点，漏掉本次执行。
- **方案**（完整替换 `_fire_one`）：

```python
async def _fire_one(db: Database, manager: RunManager, task_id: uuid.UUID, now: datetime) -> bool:
    async with db.sessionmaker() as session:
        task = await session.get(ScheduledTask, task_id)
        if task is None or not task.enabled or task.next_run_at is None:
            return False
        if as_utc(task.next_run_at) > now:
            return False
        prompt = task.prompt.strip()
        effort = task.effort
        name = task.name.strip() or "定时任务"
        previous_enabled = task.enabled
        previous_next = task.next_run_at
        if not prompt:
            task.enabled = False
            task.next_run_at = None
            task.updated_at = now
            await session.commit()
            return False
        chat = ChatSession(title=name[:40])
        session.add(chat)
        await session.flush()
        session_id = chat.id
        task.last_run_at = now
        task.last_session_id = session_id
        if task.repeat == "once":
            task.enabled = False
            task.next_run_at = None
        else:
            following = compute_next(**_task_kwargs(task), after=now)
            task.next_run_at = following
            if following is None:
                task.enabled = False
        task.updated_at = now
        await session.commit()

    try:
        result = await manager.start(session_id, prompt, effort=effort)
    except Exception:
        log.exception("定时任务 %s 启动失败", task_id)
        async with db.sessionmaker() as session:
            task = await session.get(ScheduledTask, task_id)
            if task is not None:
                task.enabled = previous_enabled
                task.next_run_at = previous_next
                task.updated_at = now
                await session.commit()
        return False
    if isinstance(result, EventStream):
        asyncio.create_task(_drain(result))
    async with db.sessionmaker() as session:
        chat = await session.get(ChatSession, session_id)
        if chat is not None:
            chat.title = name[:40]
            await session.commit()
    return True
```

失败时恢复原定时间与启用状态，下一轮时钟轮询会重试；成功路径行为不变。

### M-5 评测集未进 CI，对抗用例偏薄

- **等级**：P2 · Major
- **位置**：`.github/workflows/ci.yml`、`evals/cases.jsonl`、`evals/test_boundaries.py`
- **事实**：用例共 30 条（T01–T12 正常场景、H01 注入 1 条、S01–S11 脚本化、B01–B06 边界），数量过线；但对抗只有 1 条，缺超长输入与「越权工具调用」直接用例。CI 现有 backend / web 两个 job 都不执行 `evals/`，评测退化无法阻断发布。
- **方案**（在 `ci.yml` 的 `jobs:` 下追加，依赖安装方式与现有 backend job 相同）：

```yaml
  evals:
    name: Evals · offline checks
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: services/agent-api
    steps:
      - uses: actions/checkout@v4
      - name: Install uv
        uses: astral-sh/setup-uv@v6
        with:
          enable-cache: true
      - name: Sync dependencies
        run: uv sync --frozen
      - name: Offline eval checks
        env:
          PYTHONPATH: src:tests
        run: uv run pytest -q ../../evals/test_boundaries.py ../../evals/test_evidence.py
```

并在 `evals/cases.jsonl` 增补 3 条对抗用例：越权写 `.env`、注入要求跳过确认、30k 字超长输入，各自给出期望输出。边界系列默认 XFAIL，不会阻断。

## 一般问题

| # | 位置 | 问题 | 方案 |
| --- | --- | --- | --- |
| m-1 | `loop.py:426-430`、`skills/catalog.py:99` | 本轮技能的 `body` 无长度上限，全文进入系统提示；`FILE_GUIDE` 也未计入预算 | 导入或读取时截断 `body`（约 8,000 字并附截断说明），配合 M-2 计入开销 |
| m-2 | `tracing/recorder.py:94,136`、`loop.py:865-905` | 模型消息有 `redact_llm_messages`，但工具 `input` / `output` 原样入库（含 `read_file` 全文、`web_fetch` 正文） | 落库前复用同一脱敏函数，对 `output` 做键值过滤与长度裁剪，原文只留摘要 |
| m-3 | `agent/runs.py:94-103`、`loop.py:231` | 同进程无并发运行上限，SQLite 下多运行并发写存在竞争 | `RunManager` 增加 `asyncio.Semaphore(4)`，`_spawn` 内先获取；超限排队并通过 SSE 发 `run.queued` |
| m-4 | `llm/openai_compat.py:17-30` | 重试依赖 SDK 默认 `max_retries=2`，未显式配置；流中断不重试，无模型降级 | 显式传 `max_retries=2` 并在 README 说明；流中断维持「失败 + 仅补答」降级，在错误文案提示可用补答 |
| m-5 | `tracing/`、`api.py` | 无请求级 trace_id，无成功率 / P95 / 工具失败率聚合 | 按 `run.stop_reason` 与 `step.duration_ms` 加两个只读聚合查询，暴露到健康检查或运维端点；暂不引入新观测体系 |

## 生产就绪对照

| # | 项目 | 现状 |
| --- | --- | --- |
| 1 幂等 | 已到位：`chat_inputs(session_id, client_message_id)` 唯一索引 + `request_hash`；写入 `plan_write` 复用 + 版本核对；确认卡绑定 `step_id` / `tool_call_id` / 参数 |
| 2 超时 | 已到位：工具 10–30s 显式超时；模型连接 30s、读取 300s、流空闲 90s |
| 3 重试 | 部分：依赖 SDK 隐式重试；流中断不重试；无模型切换降级（有仅补答） |
| 4 限流 | 缺失：无按用户 / 全局限流与并发上限（单用户本地可接受，公网必须补） |
| 5 审计日志 | 部分：步骤结构化入库 + `gen_ai.*` 语义属性 + 模型输入脱敏；缺指标聚合与工具输出脱敏 |
| 6 成本上限 | 缺失（见 M-3） |
| 7 灰度回滚 | 部分：合并提交、标签与 `integration.md` 提供版本回退；无流量开关（单机形态可接受） |
| 8 评测回归 | 部分：30 条用例存在但未进 CI（见 M-5） |

## 值得保留的设计

后续重构不要误伤以下已有机制：

- 收件状态机与幂等（`agent/inbox.py` + `models.py:96`），以及「插话不提升权限」（`stricter_mode`，`loop.py:617-620`）。
- 写入安全三件套：`plan_write` / `verify_before_write` / `finish_write` + 单锁串行（`loop.py:860-911`）。
- 工具结果回填协议兜底（`context.py:142-202` 补齐中断调用的 tool 结果），以及运行快照 `config_snapshot` 保证历史可追溯。
- 网页读取 SSRF 防护（`url_safety.py` 默认拒绝私网）、MCP 仅接受 `readOnlyHint=True` 的工具（`mcp_stdio.py:97`）。

## 验证

```bash
cd /Users/sunshine/Documents/Valet
PYTHONPATH=services/agent-api/src:services/agent-api/tests \
VALET_BOUNDARY_RESULTS=/tmp/valet-arch-boundaries.jsonl \
services/agent-api/.venv/bin/python -m pytest -q -rx evals/test_boundaries.py
```

| 项 | 结果 |
| --- | --- |
| 边界评测 | 5 项通过，1 项预期失败（B05 取消后不自动回滚，已知风险，与 README 一致） |
| 后端回归 | 364 项通过（上一轮实测），Ruff 无告警 |
| 前端回归 | 98 项通过，构建通过（上一轮实测） |

## 风险与优先级

| 风险 | 概率 | 影响 | 优先级 | 预估 |
| --- | --- | --- | --- | --- |
| M-1 会话授权叠加注入内容导致项目外写入 | 中（依赖用户点过一次「本会话允许」） | 高 | P0 | 半天 |
| M-2 小上下文模型请求超窗 | 中 | 中 | P1 | 半天 |
| M-3 长任务成本失控 | 中（有步数与时长兜底） | 中 | P1 | 一天 |
| M-4 定时任务漏执行 | 中（未配模型或瞬时错误时） | 中 | P1 | 半天 |
| M-5 评测退化不阻断发布 | 高（现状即存在） | 中 | P2 | 一天 |

## 后续步骤

按顺序推进，①–④ 互不依赖，可分别走 SDD 节点交付：

1. M-1 授权收紧，并补一条「会话授权后项目外写入仍需确认」测试；
2. M-2 上下文预算核算，并补「预算被系统提示与工具定义计入」测试；
3. M-3 `RunBudget` 与未知价格分显示；
4. M-4 调度失败恢复，并补启动失败重试测试；
5. M-5 CI 增加评测 job 与 3 条对抗用例。

## 待确认

- 部署形态：是否计划公网或多人使用？若是，限流与认证（生产就绪第 4 项、README「部署扩展」）需从可接受缺口升为 P0。确认方式：查看产品路线或部署说明。
- 价格表覆盖范围：`estimate_cost` 依赖 `llm/providers.py` 的价格字段，未知价格当前按 0 记账。确认方式：核对当前在售模型是否都有 `input_price` / `output_price`。
- OpenAI SDK 默认重试的具体行为随版本而异，本文未假定其内部实现，只指出它是隐式的。确认方式：以所用 `openai` 包版本文档为准。
