<div align="center">

<img src="web/public/favicon.svg" alt="Valet" width="64" height="64" />

<h1>Valet</h1>

<p><strong>让智能体的每一步，都看得见。</strong></p>

<p>可复用的 AI Agent 工作台：从模型决策、工具执行，到权限确认与运行追踪。</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/Vue-3-42B883?style=flat-square&logo=vuedotjs&logoColor=white" alt="Vue 3" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-18181B?style=flat-square" alt="Apache License 2.0" /></a>
</p>

<p>
  <a href="#快速开始">快速开始</a> ·
  <a href="#核心能力">核心能力</a> ·
  <a href="#工作原理">工作原理</a> ·
  <a href="#开发与验证">开发与验证</a> ·
  <a href="#当前边界">当前边界</a> ·
  <a href="#迭代计划">迭代计划</a>
</p>

</div>

![Valet 首次启动时的「去配置模型」按钮](docs/assets/valet-first-run.png)

<p align="center"><sub>首次启动时点击「去配置模型」，保存模型设置后即可开始对话。</sub></p>

## 为什么做 Valet

开发 Agent 时，除了得到答案，还需要知道：模型调用了哪个工具、参数是什么、为什么暂停、失败后怎么处理，以及这次运行用了多少 Token。

Valet 把这些环节放进同一个工作台。你可以配置模型与提示词、开关工具、管理 Skills，在对话中查看执行结果，再展开追踪记录检查每一步。它适合学习 Agent 工程、验证工具与护栏，也适合作为业务助手的开发底座。

## 核心能力

| 能力 | 当前实现 |
| --- | --- |
| **Agent 主循环** | 模型原生函数调用、流式输出、上下文裁剪、运行中插话和取消；包含步数、超时与连续失败处理 |
| **工具与权限** | Pydantic 参数定义与校验；工具开关；按权限策略放行、拦截或暂停等待确认 |
| **项目文件** | `ls`、`glob`、`grep`、分页 `read_file`、`write_file`、`str_replace`；支持上传资料与会话交付物，限制敏感路径访问 |
| **联网能力** | 天气查询；通过博查或 Tavily 搜索；`web_fetch` 读取静态网页正文，支持正文分页 |
| **命令与进程** | `exec_command` 执行主机命令；`process` 读取增量输出、等待、写入 stdin 和终止进程组；支持超时、取消与会话清理 |
| **Skills** | 内置、市场、用户导入三类技能；支持 ZIP 导入、按需读取全文，以及本轮指定技能 |
| **本地 MCP 工具** | 在 `.env` 配置 `MCP_STDIO_SERVER`，重启后在工具设置启用所选只读工具。配置格式见 [.env.example](.env.example)。 |
| **运行追踪** | 会话 → 运行 → 步骤；查看输入、输出、耗时、Token、费用估算与配置快照；在运行记录中勾选两条即可并排对照 |
| **定时任务** | 单次、固定间隔，以及每日、每周、隔周、每月、每年执行 |
| **网页工作台** | 对话、工具与确认卡片、会话内追踪、模型设置、技能管理、三种主题偏好与键盘快捷键 |
| **消息反馈** | 用户与 AI 消息复制；AI 回复点赞、点踩；多选反馈原因及 200 字补充说明，反馈随消息保存 |

在对话中点击「查看追踪」，可以检查每次工具调用的参数、耗时、结果和取消状态。需要保存完整记录时，可以通过 `GET /api/runs/{run_id}` 获取 JSON。追踪详情页暂未提供下载按钮。

## 快速开始

已有 Valet 数据的项目，请在启动新版后端前阅读[升级说明](#升级已有项目)。

需要 **Python 3.12+、[uv](https://docs.astral.sh/uv/)、Node.js 22+ 和 pnpm**。先获取项目：

```bash
git clone https://github.com/sunshine-lang/Valet.git
cd Valet
```

### 配置模型并启动

默认使用本地 SQLite，无需 Docker。项目只运行真实模型，未配置密钥时可以启动服务，界面会引导完成模型配置。

在仓库根目录复制配置模板；已有 `.env` 时直接编辑：

```bash
cp -n .env.example .env
```

填写百炼配置：

```dotenv
DASHSCOPE_API_KEY=你的百炼密钥
DASHSCOPE_MODEL=deepseek-v4-flash-0731
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
```

**终端一 · 后端**：

```bash
cd services/agent-api
uv sync --frozen
uv run uvicorn agent_api.main:app --host 127.0.0.1 --port 8000
```

**终端二 · 前端**（从仓库根目录开始）：

```bash
cd web
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --strictPort
```

打开 **[http://localhost:5173](http://localhost:5173)**。后端接口文档位于 [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)。

如果未在 `.env` 中配置模型，点击「去配置模型」，在「设置 → 模型服务」填写 API Key 并选择模型。输入框的模型菜单也可通过「管理供应商」直达该页。页面保存的配置立即生效。如果直接修改了 `.env`，请重启后端并刷新页面。

- **测试连接**会向表单显示的目标发送一次短请求，可能产生费用。测试不会保存配置。更改参数后需重新测试。
- **保存**会更新一份全局连接。聊天快选只列当前供应商的目录和当前手填模型。模型、思考强度、通用参数和工具开关的变更用于下一轮运行。会话权限按对话分别保留。
- **密钥来源**优先使用本次填写的值。留空时只复用同一供应商、同一有效地址的已存密钥。环境密钥仅用于供应商的默认地址，包括显式设置的百炼区域。更换地址时请核对目标主机并填写该接口的密钥。
- **自定义接口**支持兼容 Chat Completions 的地址和手填模型 ID。高级设置可调整输入输出上限。目录外模型还可配置工具、图片和自定义协议。目录内模型的能力由后端目录决定。

点击左下角头像进入「设置」，默认打开「外观」。可选择跟随系统、浅色或深色。快捷键在同一弹窗中查看。按 ⌘K 或 Ctrl K 进入新对话，返回原会话可继续编辑草稿。未发送的文字、附件和技能只保留在当前页面内存中，刷新后会丢失。

最近对话和搜索结果会标出有草稿的会话。首次创建对话失败时，可从「待重试」返回，点击「重试发送」。重试使用原来的文字、附件和技能，发送后继续写的内容仍留在输入框里。

没有配置密钥时，对话和新建定时任务会明确提示先配置模型，不会生成模拟回答；已到点的任务会等待配置，不因缺少密钥被消费。计算、时间、文件与联网工具执行真实操作；模拟通知、慢任务和随机失败工具仅用于自动化测试。

| 配置 | 用途 |
| --- | --- |
| `AGENT_NAME` | 界面名称、接口标题，以及未保存过的默认系统提示词 |
| `DASHSCOPE_API_KEY` | 百炼模型密钥；设置页已保存的密钥优先，前端只接收是否已保存的状态 |
| `DASHSCOPE_MODEL` | 未保存模型配置时的默认模型；当前已保存的选择优先 |
| `DASHSCOPE_BASE_URL` | 百炼接口地址；页面显式地址优先，其次为环境配置，再次为目录默认地址 |
| `BOCHA_API_KEY` / `TAVILY_API_KEY` | 联网搜索二选一；未配置时搜索工具会返回错误 |
| `DATABASE_URL` | 默认使用仓库 `.valet/valet.db`；也可配置 PostgreSQL |
| `WEB_ORIGIN` | 前端 CORS 来源，默认 `http://localhost:5173` |
| `WEB_FETCH_ALLOW_PRIVATE` | 默认 `false`：`web_fetch` 拒绝本机、内网与保留网段（含重定向目标，云元数据地址始终拒绝）；使用 fake-IP 代理或需读取内网页面时设为 `true` |

需要 PostgreSQL 时，在 `.env` 中填写以下连接地址，再运行 `docker compose up -d`。新环境默认使用 `postgres:17`。

```dotenv
DATABASE_URL=postgresql+asyncpg://valet:valet@localhost:5433/valet
```

2026 年 10 月 12 日的[连接测试](docs/egolite-four-items-2026-10-12.md)覆盖了 12 个百炼模型。请在设置页测试当前选择的模型和接入地址。各模型的工具调用、图像输入和长任务表现需要单独验证。

改名后，已保存的系统提示词不会自动改写；请在「设置 → 通用」中同步修改。

### 升级已有项目

1. 先停止旧版后端并备份数据库。默认 SQLite 数据文件为 `.valet/valet.db`。如需在新旧分支之间切换，建议各用一个 `DATABASE_URL`。
2. 使用旧版 Docker 数据卷的项目，在运行 Compose 前先在 `.env` 加入 `VALET_POSTGRES_IMAGE=pgvector/pgvector:pg17`，沿用原镜像和数据卷。确认卷内所有数据库都不依赖向量扩展后，才考虑切换到默认镜像。无需删除数据卷。
3. 首次启动时，[升级逻辑](services/agent-api/src/agent_api/migrations.py)会补齐缺少的列，并保留已保存的工具开关。只有缺少流空闲设置且整轮超时为 120 秒的早期配置，才会升级为 900 秒。旧任务表的 `notify_wechat` 列将被移除。若已有任务，升级会先把任务 ID 与原开关值保存到 `valet_legacy_wechat`。SQLite 升级旧任务表需要 [3.35 或更高版本](https://www.sqlite.org/releaselog/3_35_0.html)。如需退回旧版，请恢复升级前的备份。

定时任务接口会忽略旧请求中的 `notify_wechat`，响应不再返回这个未接入通知服务的字段。使用 Python 内部模块的项目请把 `agent_api.llm.catalog` 导入改到 `agent_api.llm.providers`。用 `select_history()` 的 `messages` 和 `omitted_seq_ranges` 代替 `prune_history()` 的返回值。模型供应商由每轮的 `LLMRequest.provider` 指定，不再传给 `OpenAICompatClient` 构造函数。

## 工作原理

```mermaid
flowchart LR
    UI[Vue 工作台] <-->|HTTP / SSE| API[FastAPI]
    API --> LOOP[Agent 主循环]
    LOOP <-->|流式响应 / 函数调用| LLM[真实兼容模型接口]
    LOOP --> GUARD[参数校验与护栏]
    GUARD --> TOOLS[天气 / 搜索 / 文件 / Skills]
    TOOLS -->|结果回填| LOOP
    LOOP --> TRACE[运行与步骤追踪]
    TRACE --> DB[(PostgreSQL / SQLite)]
    API <--> DB
```

模型提出工具调用，执行层校验参数并判断权限，再执行工具、回填结果。需要确认时，运行暂停等待用户选择；未启用的工具会被拦截。

### 运行怎样停止

| 条件 | 默认值 | 处理方式 |
| --- | --- | --- |
| 模型调用步数 | 8 步 | 停止调用工具，用已有信息再生成一次收尾回复 |
| 整次运行时间 | 900 秒 | 在轮次边界检查预算；到点后不再开新工具，用已有结果收尾 |
| 模型流空闲 | 90 秒 | 持续有新输出就继续；空闲超时则停止并保留已输出内容 |
| 工具连续失败 | 3 次 | 停止继续调用工具，说明失败情况 |

单个工具另有独立超时，错误会交回模型处理。用户也可以主动取消。停止原因会保存在运行记录中。

### 运行中补充要求

发送后，Valet 会先保存原文、附件信息和选择的技能。每次点击都有独立编号。网络中断后，页面先按原编号查收件记录，重试同一条不会重复创建任务。主动再发一遍相同文字会得到新编号。

- **发送中或正在核对**　浏览器还没确认服务端已收到。待发内容仅保留在当前页面，请先不要刷新或关闭。
- **已保存，待处理**　补充要求已入库。工具返回后，下一次模型请求会按顺序带上这批要求。最后一次收尾请求也会检查，但这时已不能再调用工具。
- **尚未收到模型回应**　要求已放入准备发出的模型请求，尚不能确认模型是否收到。如果运行在这时中断，请核对后决定是否继续。
- **已加入本轮的补充要求**　模型已经开始回应。是否满足所有要求，还要看实际结果。

运行结束、取消或服务重启后，尚未处理的补充仍留在原会话，可以逐条继续或放弃。它们不会自动并入下一次提问。放弃会停止处理并隐藏该条附件，删除会话会清理收件记录和会话目录。遇到等待确认的操作，主动发送新要求会使原操作失效。

后端沿用单进程运行方式，启动时在现有数据库新增 `chat_inputs` 表。调用方可在发送时提供 `client_message_id`，插话时附上 `target_run_id`。会话详情的 `pending_inputs` 返回未处理项。旧客户端可以继续发送，但缺少稳定编号时无法保证重试去重。

### 写入记录、审批和仅补答

- 同一批工具指令里，编号相同且校验后的工具和参数相同，只执行一次。参数或目标有冲突时，整批停止。不同批次可以重用编号。
- 每次批准只对应当前确认卡。调用 `POST /api/runs/{run_id}/confirm` 时，请同时提交卡片上的 `step_id`、`tool_call_id` 和 `choice`。旧客户端缺少步骤编号时，若这个调用编号已用于另一张卡，服务会返回 409。刷新后核对新卡再决定。
- `write_file` 与 `str_replace` 按顺序执行，独立计算仍可并行。同一次用户要求里，操作相同且目标版本未变，直接返回上次成功结果。用户有新要求或文件已被其他程序修改时，需要重新判断。相同内容的两次主动发送仍是两个任务。
- 查看会话时，`write_receipts` 按步骤列出已写入、已复用、未写入、待核对或后来已改变的文件。项目外的文件不为验证而额外读取。遇到“写入待核对”，请先看文件再决定下一步。取消任务不会撤销已经完成的写入。
- 模型没有给出有效答复时，最近一次符合条件的任务可以点击一次“仅补答”。`POST /api/runs/{run_id}/answer-only` 使用原会话已有记录发起一次不带工具的模型请求，不重复执行任务。补答仍可能产生模型费用。“重新执行”则会新建任务，可能再次执行操作。

写入记录沿用现有步骤表，从升级后的操作开始积累。文件变动与数据库提交仍有时间差，其他应用也可能同时操作文件。这里的防重复写入覆盖单进程中的本地文件工具，命令、外部服务和其他工具各自需要相应的结果核对机制。文件写入成功也不能证明内容符合全部要求。

### 工具与技能怎样扩展

- **工具**放在 [`tools/`](services/agent-api/src/agent_api/tools/)，继承 `Tool`，用 Pydantic 定义 `Args`，实现 `run()`，再加入注册表。同一份参数定义用于模型 JSON Schema 和服务端校验。
- **内置技能**放在 `skills/builtin/`，启动时可用。
- **市场技能**放在 `skills/market/`，安装后使用。
- **用户技能**写入 `data/skills/`，支持 ZIP 导入，也可通过 `create_skill` 创建。
- 系统提示中只列技能名和使用时机；模型通过 `read_skill` 按需读取全文。输入框选中的技能正文只注入当前一轮。

文件工具默认以仓库为工作区，上传和交付物保存在 `.valet/sessions/{会话}/`。文件工具禁止通过 `/uploads` 写入上传原件。不同路径写法的保护仍需完善。项目外访问与联网由权限策略控制。

## 项目结构

```text
Valet/
├── services/agent-api/
│   ├── src/agent_api/
│   │   ├── agent/          # 主循环、上下文、运行管理与护栏
│   │   ├── llm/            # 模型抽象与供应商目录
│   │   ├── tools/          # 工具定义与注册
│   │   ├── skills/         # 技能目录与导入
│   │   ├── tracing/        # 步骤记录与导出协议
│   │   └── schedules.py    # 定时任务与进程内调度
│   └── tests/              # 后端测试
├── web/                    # Vue 3 + TypeScript + Pinia + Tailwind CSS v4
├── skills/                 # 内置技能与市场技能
├── docs/                   # 工具说明、停止规则、验收记录与历史方案
├── docker-compose.yml      # 本地 PostgreSQL
└── .env.example            # 环境配置示例
```

## 开发与验证

**后端**（从仓库根目录开始）：

```bash
cd services/agent-api
uv run pytest
uv run ruff check src tests
```

**前端**（从仓库根目录开始）：

```bash
cd web
pnpm test
pnpm build
```

后端测试使用脚本模型，覆盖成功、参数错误回填、工具超时、连续失败、最大步数、确认与拒绝、运行中插话、取消、禁用工具、文件、Skills 和定时任务等路径。真实供应商连通性、模型决策质量和线上稳定性需要单独验证。

<details>
<summary><strong>常见启动问题</strong></summary>

- **移动目录后提示 `No module named 'agent_api'`**：在 `services/agent-api` 中重新执行 `uv sync --frozen`，让本地包指向当前目录。
- **Docker 数据库连接失败**：确认 Docker 已启动，并在仓库根目录执行 `docker compose up -d`；也可使用 SQLite 模式。
- **5173 或 8000 已占用**：先检查占用进程。修改后端端口时，要同步调整 `web/vite.config.ts` 中的代理；修改前端来源时，同步调整 `WEB_ORIGIN`。
- **需要停止服务**：在对应终端按 `Ctrl+C`。Docker 数据库可用 `docker compose stop` 停止。

</details>

## 当前边界

文件检索、分页读取、网页读取和命令执行的实现见[变更总览](docs/harness-tools-changes-2026-10-22.md)。[浏览器验收报告](docs/harness-tools-validation-2026-10-22.md)记录了测试结果，包括真实模型遗漏换行的失败用例。

- 新配置默认启用 15 个内置工具。工作台会保留用户保存的开关设置。接入的本地 MCP 工具需要单独启用。
- 命令在后端主机运行，尚未接入沙箱。`ask` 和 `assist` 模式下运行命令和写入 stdin 需要确认，`full` 模式直接执行。工作目录无法限制命令访问其他文件。进程句柄仅在本次后端生命周期内有效，暂不支持 TTY。输出缓存和并发数量上限见[工具使用说明](docs/harness-tools-usage.md)。
- 工作台可以读取会话附件。当前版本不提供[早期电商客服方案](docs/archive/ecommerce-agent-design-2026-10.md)中设想的知识库检索、订单、售后规则和人工坐席功能。
- Word、PDF 技能支持读取抽出的正文并整理成文本；PPT 技能目前只整理演示大纲，不能直接解析二进制 `.pptx`。当前均不包含原生 `.docx`、`.pdf`、`.pptx` 成品生成能力。
- 追踪记录默认保存在数据库中。要发送到外部追踪平台，可实现[导出协议](services/agent-api/src/agent_api/tracing/exporter.py)并替换默认的 `NoopExporter`。费用是估算值，未配置价格的模型不能据此判断实际账单。
- 定时任务由后端进程内调度器执行；后端停止期间不会继续运行。

## 迭代计划

> 2026 年 12 月 12 日核对。以下列出主线仍待完成的工作。

10 月的[后续验收](docs/harness-tools-validation-2026-10-22.md)已核对并发工具耗时、取消步骤、进程停止和会话目录清理。主线也已补上[技能名校验](services/agent-api/tests/test_skills.py)、[`ls` 的目标目录权限检查](services/agent-api/tests/test_harness_files.py)和[重启后保留工具开关](services/agent-api/tests/test_first_start.py)的回归测试。

### 第一阶段：保护数据与用户输入

| 计划 | 验收标准 |
| --- | --- |
| **替换技能失败时保留原件** | 替换同名技能前校验新包的完整内容。校验或安装失败时，原技能仍可用 |
| **统一文件权限判断** | 按实际路径执行只读和敏感文件保护规则。不同路径写法都不能改写上传原件 |

本阶段为上述边界补回归测试，覆盖正常流程、拒绝操作和失败后保留原数据。

### 第二阶段：完善运行可靠性与使用体验

| 计划 | 验收标准 |
| --- | --- |
| **统一上下文预算** | 统计最终请求中的历史、思考、系统提示、工具定义与技能全文；应用输入上限并预留输出空间，前端展示与实际裁剪一致 |
| **刷新与断线恢复** | 重新打开会话可恢复活动运行状态，持续同步进度和最终结果；仍在运行的任务可停止，断线后的事件缓存受控 |
| **定时任务启动失败后可重试** | 区分到点触发和成功创建运行。启动失败时保留原定时间、错误与重试入口，避免跳过单次任务 |
| **明确追踪价格状态** | 未知价格与零费用分别展示，避免把缺少价格目录误认为免费 |

### 第三阶段：建立自动验证与真实任务验收

| 计划 | 验收标准 |
| --- | --- |
| **接入 GitHub Actions** | Push 和 PR 自动执行后端测试、Ruff 与前端构建，依赖按锁文件安装；失败结果可直接定位 |
| **建立真实模型评测集** | 按需运行固定任务，检查工具选择、授权边界和交付物正确性，记录模型配置、耗时、Token 与费用；模拟测试和真实模型结果分别报告 |
| **打通资料整理流程** | 围绕“上传资料 → 按技能整理 → 输出文件 → 追踪复盘”提供可复现样例；交付物可下载，内容可对照输入核验 |

### 部署扩展：按使用规模推进

面向公网、多人或多后端进程部署时，再推进以下能力：

- 身份认证、会话与文件归属校验，以及模型凭据的访问控制。
- 跨进程运行状态协调、定时任务领取与防重复执行机制。
- 数据库迁移、备份与恢复验证，以及负载测试。

## 进一步阅读

- [接手指南（新工程师第一站）](docs/ONBOARDING.md)
- [核心名词与编号对照](docs/CONCEPTS.md)
- [Valet 前端改版规格、设计规范与开发计划（SDD）](docs/specs/README.md)
- [SPIKE-001 任务完成度研究](docs/spikes/001/README.md)
- [Agent 架构评审与 M-1 修复状态](docs/agent-architecture-review-2026-12-16.md)
- [早期电商客服方案（已归档）](docs/archive/ecommerce-agent-design-2026-10.md)
- [Agent 停止规则调研](docs/agent-stop-rules.md)
- [模型与环境配置示例](.env.example)
- [Agent 主循环源码](services/agent-api/src/agent_api/agent/loop.py)

## License

[Apache License 2.0](LICENSE)
