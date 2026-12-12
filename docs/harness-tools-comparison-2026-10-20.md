# Valet 内置工具与同类 harness 对比

> 此文保留实施前提交的核查快照。后续已实现四组 P0 工具，正式工具增至 15 个；最新接口、权限与边界见[工具使用说明](harness-tools-usage.md)。

核查日期：2026-10-20。Valet 当前检出提交：`720b3c3876cda7c0e19ade6f2da9974fe500cdc7`。

本文以当前源码和实际注册表为准；同类项目的官方来源和固定提交见后文。已执行本地 Python 导入，确认注册表数量、名称、工具属性和新建 Agent 的默认启用列表。没有调用真实模型、外部搜索/天气 API，也没有验证某个运行中实例的持久化工具开关。

## 一、Valet 当前正式工具：10 个

[注册入口](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/tools/__init__.py) 第 8–9 行合并四组工具；[默认配置](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/agent/settings.py) 第 133–137 行默认启用这 10 个。执行时还受 Agent 工具开关、模型 tool-calling 能力、参数校验和权限规则影响。

| 分组 | 工具 | 已实现能力与边界 |
| --- | --- | --- |
| 基础 | `get_current_time` | 按 IANA 时区查询日期、时间和星期。 |
| 基础 | `calculator` | AST 算术计算，支持数字、括号和基本运算符；不执行任意 Python。 |
| 联网 | `get_weather` | Open-Meteo 城市定位、当前天气及 1–7 天预报。 |
| 联网 | `web_search` | 优先博查，否则 Tavily；需对应 API Key。返回标题、URL、摘要，没有网页全文读取。 |
| 文件 | `ls` | 列出单个目录，不提供递归 glob 或内容搜索。 |
| 文件 | `read_file` | 读取文本，最多返回前 100,000 字节；没有 offset、limit 或按行分页，拒绝二进制。 |
| 文件 | `write_file` | 写入完整文本；覆盖前要求先读取；不生成二进制文档。 |
| 文件 | `str_replace` | 在已读取文件里替换唯一匹配的原文，匹配零次或多次均报错。 |
| 技能 | `read_skill` | 按名称读取可用技能正文，校验安装范围。 |
| 技能 | `create_skill` | 在用户技能目录创建或更新 SKILL.md，不能改内置技能；不运行技能脚本。 |

实现来源：[基础工具](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/tools/probes.py)、[联网工具](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/tools/live.py)、[文件工具](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/tools/files.py)、[技能工具](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/tools/skills.py)、[实际文件读写](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/workspace.py)。

### 容易与工具混淆的已有能力

- **附件处理**：上传 PDF/DOCX 时抽取正文，抽出的正文最多保留 20,000 字符；没有 PDF 页面渲染、扫描件 OCR、原生 Office/PDF 导出。图片附件可以在模型支持并启用 image_input 时直接发给模型，但没有供模型自主调用的本地图片查看工具。见 [uploads.py](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/uploads.py) 第 79–96、117–179、195–246 行。
- **内置技能**：read-uploads、write-output、pdf、docx、pptx、skill-creator 共 6 个。这些是说明与工作流，复用已有工具；[PPT 技能](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/skills/builtin/pptx/SKILL.md) 明确只能整理 Markdown 大纲，[Word 技能](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/skills/builtin/docx/SKILL.md) 产出文本而非二进制 DOCX，[技能创建说明](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/skills/builtin/skill-creator/SKILL.md) 明确不会执行 scripts。
- **定时任务**：已有后端 REST API 和进程内调度器，但没有注册 schedule 类 LLM 工具；模型不能通过当前这 10 个工具直接创建或修改日程。见 [api.py](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/api.py) 第 768–801 行和 [schedules.py](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/schedules.py)。
- **确认、取消、追踪、上下文裁剪**：属于运行时能力，不增加正式工具数量。
- **测试探针**：slow_task、flaky_task、send_notification 只存在于 [tests/probe_tools.py](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/tests/probe_tools.py)，不在正式注册表中。
- [电商客服方案](archive/ecommerce-agent-design-2026-10.md)中提及的 `search_knowledge`、订单和售后提议等工具属于早期设想。该方案现已归档。

当前代码未提供 shell/exec、进程管理、grep/glob、web_fetch、浏览器、MCP 客户端、ask_user、plan/todo、子代理、会话搜索或长期记忆工具。此结论来自完整注册表核查，不代表这些能力不能随后通过适配层接入。

## 二、同类 harness 的官方源码核验

上游源码固定到查询时的 HEAD；这是源码审查，未运行上游产品，也不代表其稳定发行版或某个部署的实际开关。工具、运行时、Skill、MCP 接入分别计算。

### 上游核验范围

| 对标对象 | 本次固定提交 | 审查层级 |
|---|---|---|
| Pi | `73f8de80bc87021375f8b525292ac07492253002` | coding-agent 工具注册、CLI/MCP 文档；旧 `badlogic/pi-mono` 已重定向至 `earendil-works/pi` |
| DeerFlow | `2c880a3133439c319ec5e0e2b258d59b081b6819` | 2.x harness 工具组装、示例配置、lead-agent 条件注入 |
| OpenHands | `33d8aa29c3078d074799e2fbf5e847aeb2d71360` | Software Agent SDK 的核心 built-ins 与 `get_default_tools()` helper |

以上 SHA 通过官方仓库的只读 `git ls-remote ... HEAD` 获取。OpenHands 的 helper 默认值不能直接推成整个 OpenHands 产品默认；DeerFlow 的示例配置也不能直接推成用户部署配置。[Pi 仓库][P0]、[OpenHands 仓库边界][O0]。

### 已确认的上游工具面

| 能力 | Pi coding-agent | DeerFlow 2.x | OpenHands Software Agent SDK |
|---|---|---|---|
| 文件读取与修改 | 默认 `read`、`write`、`edit`；`read` 支持行范围 | 示例配置提供 `read_file`、`write_file`、`str_replace` | helper 包含 `FileEditorTool`；支持 `view/create/str_replace/insert/undo_edit` 与行范围 |
| 路径与内容检索 | 内置 `ls`、`find`、`grep`，默认集未开启 | 示例配置提供 `ls`、`glob`、`grep` | 上述 helper 不单列 grep/glob；可通过 terminal 执行命令 |
| 命令执行 | 默认 `bash`；另有 Windows `powershell` | 示例配置列出 `bash`，实际暴露还受 sandbox 安全条件约束 | helper 包含 `TerminalTool`，使用持久终端会话 |
| 长任务与进程交互 | `bash` 有输出更新、可选 timeout、abort 杀进程树；上述内置注册表没有单独的 process poll/input 工具 | 本次确认到 sandbox bash 与条件后台任务工具；没有据此宣称其具备统一的 shell 进程控制接口 | terminal 可用空 command 继续取日志，用 `is_input` 送输入和 `C-c` 等控制键 |
| 搜索与网页正文 | 上述 8 项原生注册表没有专门 web search/fetch；可由 MCP、扩展或 shell 提供 | 示例配置提供 `web_search`、`web_fetch`、`image_search` | helper 的 BrowserToolSet 默认参数开启；官方另有显式接入 fetch MCP 的样例 |
| 浏览器操作 | 不在上述原生注册表中 | 示例配置有 browser 工具组，但本次核验的活动工具条目不能证明已配置浏览器操作工具 | `get_default_tools(enable_browser=True)` 包含 BrowserToolSet |
| 模型主动看本地图片 | `read` 返回图片内容，模型需支持图像输入 | `view_image` 仅在模型配置 `supports_vision` 时加入 | FileEditorTool 在模型视觉能力开启时支持图片 `view` |
| 向用户澄清 | 不在上述原生注册表中，可由扩展实现 | 基础 built-ins 包含 clarification 工具 | 上述核心 built-ins 与 helper 未确认专门 ask-user 工具；不能据此断言整个产品没有交互机制 |
| 计划与任务清单 | 产品 README 明确不内置 plan mode；可扩展 | `is_plan_mode=True` 时注入 `write_todos`；lead-agent 读取默认值为 False | helper 包含 TaskTrackerTool |
| 子代理 | 产品 README 明确不内置 sub-agents；可扩展 | `subagent_enabled` 时加入 `task`，组装函数参数默认 False | helper 的 `enable_sub_agents=False`；开启后加入 TaskToolSet |
| MCP 接入与发现 | 当前主线已内置 MCP 支持；配置 server 后接入，不应沿用旧版“无 MCP”判断 | `include_mcp=True` 表示允许组装已启用、已初始化的 MCP；deferred 工具搜索由配置控制 | 官方样例通过 Agent 的 `mcp_config` 显式接入 MCP；这不等于默认连接所有 MCP |

表中 Pi 证据：[原生注册与默认工厂][P1]、[CLI 工具选择][P2]、[shell 实现][P3]、[图片与分页读取][P4]、[MCP][P5]。DeerFlow 证据：[示例工具配置][D1]、[工具组装][D2]、[lead-agent 条件注入][D3]。OpenHands 证据：[默认 helper][O1]、[文件编辑器][O2]、[终端 schema][O3]、[MCP 样例][O5]。

### 必须保留的默认值边界

#### Pi：最小集仍是四项，内置扩展需要另算

固定提交的 `createCodingTools()` 与 `createCodingToolDefinitions()` 均返回 `read/bash/edit/write`；原生 `ToolName` 总表为 `read/bash/powershell/edit/write/grep/find/ls`。`powershell` 是可选 Windows shell，不应算作所有平台默认。默认集可以被设置、CLI、SDK 工具选择覆盖。[P1][P2]

`codemode` 和 `tool_search` 属于随项目提供的内置扩展，默认 inactive；启用 MCP server 时，MCP 扩展可按该 server 的暴露方式开启所需工具。Pi 当前主线支持 MCP tools/resources，配置项、自动发现和模型工具声明是三件不同的事。[P2][P5]

其 README 将子代理和计划模式留给扩展；这说明同类 harness 不必把所有工作流都硬编码成原生工具，但仍需要可靠的执行原语。[P0] 这里“执行原语”的产品建议是本报告推论。

#### DeerFlow：配置工具、基础 built-ins、条件工具分层组装

示例配置的活动条目包括搜索、正文获取、图片搜索、文件读写、glob/grep 和 bash。`bash` 即使写在配置里，LocalSandboxProvider 下仍默认受 `allow_host_bash: false` 限制；隔离 shell sandbox 或显式 host 授权才满足对应暴露条件。[D1][D2]

`BUILTIN_TOOLS` 包括文件呈现、澄清、Skill 包审查；上传文件列表、视觉、子代理、调度、MCP 后台任务、Skill 演进工具分别受 runtime/model/config 条件控制。`include_mcp=True` 不代表已配置或已连接 MCP。`task_status` 的源码注释明确不再直接暴露给模型，由后端处理轮询。[D2]

lead-agent 默认以 False 读取 `is_plan_mode` 和 `subagent_enabled`；前者控制 Todo 中间件，后者还受允许的子代理策略限制。`tool_search` 来自 deferred-tool 组装，并非基础常驻工具。[D3]

#### OpenHands：SDK 核心 built-ins 与环境工具是两层

核心 `BUILT_IN_TOOLS` 为 FinishTool、ThinkTool；InvokeSkillTool、SwitchLLMTool、VisionInspectTool 等列在可选 built-in 类型映射中，不能一并算成每次都开启。[O4]

`get_default_tools(enable_browser=True, enable_sub_agents=False)` 返回 TerminalTool、FileEditorTool、TaskTrackerTool，加条件 BrowserToolSet；子代理 TaskToolSet 需要显式启用。直接构造 Agent 可以传入另一套 tools；官方 README 的 quick start 就显式选择三个环境工具。[O0][O1]

TerminalTool 有持久会话与继续读取/输入语义，FileEditorTool 有行范围与图片查看语义。这些比“存在执行命令/读取文件”更能说明可恢复工作的实际边界。[O2][O3] 后一句是对接口价值的推论。

### 对 Valet 工具设计的可复用结论

以下是从上游接口形态提炼的设计建议，不是上游统一要求：

- 文件工具应同时覆盖“定位文件、定位内容、分段读取、精确修改、回读”；只提供目录列表和整段文本读写会增加无效上下文。
- 网页搜索与网页正文读取应分开；搜索结果中的标题和摘要不能充当原文证据。
- 命令执行如果面向长任务，应提供进程句柄、增量输出、继续等待、输入、终止与明确退出状态。只有一次性 shell 函数不能自动算完成这组能力。
- 用户上传时预抽文本，与模型主动按页读取 PDF、查看本地图像，是不同能力。本次三者的最小工具集合不能作为“都默认提供通用 PDF 解析”的证据；PDF/Office 实现仍需单独核验或通过执行器、Skill、外接工具接入。
- ask-user、task/todo、subagent 可以按产品场景开放；MCP 的接入、权限过滤、工具发现与延迟声明需单独设计。
- Skill 是操作说明或可复用工作流。只有宿主实际提供执行工具或对应连接器，Skill 里的脚本步骤才能执行；不能用 Skill 文档替代运行时工具。


## 三、面向 Valet 的补充建议

以下是实现建议，均未在本次修改中开发。按 README 的通用 Agent 工作台定位排序。

| 优先级 | 建议工具或增强 | 解决当前什么问题 | 最小验收 |
| --- | --- | --- | --- |
| P0 | `glob`、`grep` | 无法按文件模式或正文定位资料，只能逐目录 ls、逐文件读。 | 返回路径、行号、上下文；支持限量/分页，沿用路径权限与敏感文件过滤。 |
| P0 | 增强 `read_file` | 超过前 100 KB 的内容无法继续读取。 | 增加按行 offset/limit、总行数、截断标志；可读取文件中段和末尾。 |
| P0 | `web_fetch` | web_search 找到链接后无法读取原文或继续核对来源。 | URL → 正文、最终 URL、标题与抓取状态；有超时、大小限制与重定向检查。动态页面后续交给浏览器。 |
| P0 | `exec_command` 与进程管理（poll/read、stdin、cancel） | 无法运行 Python/Node、测试或技能脚本，也无法生成后验证二进制成果。 | 返回退出码与 stdout/stderr；长任务返回 run/session handle；可以读增量输出和停止整个进程组；在隔离执行环境内遵守路径和网络策略。 |
| P1 | `view_image`、按页 `read_document` | 看不到自己生成的图像或 PDF 页面；上传抽取文本不足以核对布局与扫描件。 | 模型能读取本地图片和选定 PDF 页面；图片以受控内容块传递；OCR 是后续可选能力，抽取失败需明确。 |
| P1 | `ask_user`、`update_plan` | 目前可以用普通回复提问，但没有可恢复的结构化问题、选项和任务进度状态。 | 提问等待期间可恢复；用户答复能续跑；计划和进度随会话保存。权限确认仍复用现有护栏。 |
| P1 | MCP 接入与按需工具发现 | 每接一个外部服务都要写本地 Tool 类。 | list/discover/call 适配到统一注册表，包含名称空间、认证、启用开关、超时、权限和追踪；避免把所有 schema 常驻上下文。 |
| P1，按实际任务启用 | 浏览器操作 | 纯 HTTP 抓取不能完成登录后的页面、动态页面或点击填写。 | 先接一个浏览器 provider/MCP；导航、读取、截图和操作可追踪。对外提交沿用权限与确认机制。 |
| P2 | `spawn_agent`、`wait_agent`、`cancel_agent` | 并行复杂子任务需要独立上下文和生命周期。 | 子任务继承权限上限与预算，父任务可收取结果、取消和查看追踪。 |
| P2 | `search_history` / `search_knowledge` | 当前文件读取和上下文裁剪不提供历史会话或知识库检索。 | 分清会话历史与外部知识数据源；检索结果可回溯，遵守归属与读取范围。长期偏好写入另行设计。 |
| P2 | schedule 工具适配 | 调度页面已有能力，但模型不能通过工具管理日程。 | 将现有列表、创建、修改、取消 API 包装成受控工具；写后读回，不另造调度器。 |

### 下一轮建议范围

先完成 `web_fetch`、`glob/grep`、`read_file` 分页，以及受控的命令执行和进程管理；随后接图片/PDF 查看，形成“查找 → 读取 → 处理 → 验证”的任务链路。

`str_replace` 已能完成局部编辑，暂时没有必要仅为对齐名称再加同义 edit 工具。需要多文件统一补丁、冲突校验或原子回滚时再增加 apply_patch。Git、测试、Python 数据处理和 Office 导出可优先通过命令执行加依赖库与 Skills 组合；有独立持久执行状态需求时再考虑 Python REPL。

时间、计算器、天气可保留为轻量实用工具，但后续扩展重点应是可组合的通用操作。文件查找和内容搜索虽可通过 shell 实现，独立的只读接口仍便于约束权限、分页结果和降低调用成本。

### 工具扩展需要同步处理的运行时部分

1. **执行边界**：当前权限分类预留了 `command` 类别，但没有真正的命令执行后端或 OS/容器沙箱。增加 shell 前，应落实统一真实路径/只读策略和隔离执行、环境变量注入、子进程清理。原有路径与技能安装的已知保护缺口见 [README 迭代计划](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/README.md) 第 225–235 行；本次未修复。
2. **事件与取消**：当前 [loop.py](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/agent/loop.py) 第 568–589 行先 await gather 执行工具，再记录 tool_call 的开始步骤。应改为执行前发开始、执行中发进度、结束/失败/超时/取消均闭合事件；否则命令执行耗时和活动状态不能可信显示。
3. **返回值与附件**：当前 [loop.py](https://github.com/sunshine-lang/Valet/blob/720b3c3876cda7c0e19ade6f2da9974fe500cdc7/services/agent-api/src/agent_api/agent/loop.py) 第 706–711 行把全部工具返回值 JSON 化为文本。要支持图片、浏览器截图与大体积输出，需要内容块或 artifact 引用；同时控制输出预算，避免把图片 base64 或整份文件塞进普通追踪文本。
4. **运行恢复与预算**：活动任务和进程句柄、结构化等待状态需要持久化或明确不可恢复策略；按 run 和子任务核算预算。MCP 和 subagent 接入应复用这些机制，不各自再建一套。

本次产出是源码核查与研究报告，未改变工具实现、配置或运行服务；未运行完整测试套件。

## 四、上游证据索引

- [P0] Pi README：产品定位、扩展、sub-agents/plan-mode 边界。[官方固定提交][P0]
- [P1] Pi `tools/index.ts`：原生工具类型、工厂、默认四项。[官方固定提交][P1]
- [P2] Pi CLI：工具默认集、可选 PowerShell、codemode/tool_search 内置扩展。[官方固定提交][P2]
- [P3] Pi `bash.ts`：timeout、输出更新、abort、进程树处理。[官方固定提交][P3]
- [P4] Pi `read.ts`：offset/limit、图像内容与模型能力提示。[官方固定提交][P4]
- [P5] Pi MCP 文档：server 配置、连接、资源与 exposure。[官方固定提交][P5]
- [D1] DeerFlow 示例配置：工具条目、host bash 默认限制。[官方固定提交][D1]
- [D2] DeerFlow `tools.py`：基础/条件工具、MCP 和 runtime 开关。[官方固定提交][D2]
- [D3] DeerFlow lead-agent：plan/subagent/deferred-tool 组装。[官方固定提交][D3]
- [O0] OpenHands README：显式 tools 示例、SDK/Canvas/Automation 仓库边界。[官方固定提交][O0]
- [O1] OpenHands default preset：helper 默认值与工具选择。[官方固定提交][O1]
- [O2] OpenHands FileEditorTool：命令、行范围、条件图像读取。[官方固定提交][O2]
- [O3] OpenHands TerminalTool：持久终端、继续输出、输入与控制键。[官方固定提交][O3]
- [O4] OpenHands core built-ins：常驻与可选类型分离。[官方固定提交][O4]
- [O5] OpenHands MCP integration：显式 `mcp_config` 的官方示例。[官方固定提交][O5]

[P0]: https://github.com/earendil-works/pi/blob/73f8de80bc87021375f8b525292ac07492253002/README.md
[P1]: https://github.com/earendil-works/pi/blob/73f8de80bc87021375f8b525292ac07492253002/packages/coding-agent/src/core/tools/index.ts
[P2]: https://github.com/earendil-works/pi/blob/73f8de80bc87021375f8b525292ac07492253002/packages/coding-agent/docs/cli.md
[P3]: https://github.com/earendil-works/pi/blob/73f8de80bc87021375f8b525292ac07492253002/packages/coding-agent/src/core/tools/bash.ts
[P4]: https://github.com/earendil-works/pi/blob/73f8de80bc87021375f8b525292ac07492253002/packages/coding-agent/src/core/tools/read.ts
[P5]: https://github.com/earendil-works/pi/blob/73f8de80bc87021375f8b525292ac07492253002/packages/coding-agent/docs/mcp.md
[D1]: https://github.com/bytedance/deer-flow/blob/2c880a3133439c319ec5e0e2b258d59b081b6819/config.example.yaml
[D2]: https://github.com/bytedance/deer-flow/blob/2c880a3133439c319ec5e0e2b258d59b081b6819/backend/packages/harness/deerflow/tools/tools.py
[D3]: https://github.com/bytedance/deer-flow/blob/2c880a3133439c319ec5e0e2b258d59b081b6819/backend/packages/harness/deerflow/agents/lead_agent/agent.py
[O0]: https://github.com/OpenHands/software-agent-sdk/blob/33d8aa29c3078d074799e2fbf5e847aeb2d71360/README.md
[O1]: https://github.com/OpenHands/software-agent-sdk/blob/33d8aa29c3078d074799e2fbf5e847aeb2d71360/openhands-tools/openhands/tools/preset/default.py
[O2]: https://github.com/OpenHands/software-agent-sdk/blob/33d8aa29c3078d074799e2fbf5e847aeb2d71360/openhands-tools/openhands/tools/file_editor/definition.py
[O3]: https://github.com/OpenHands/software-agent-sdk/blob/33d8aa29c3078d074799e2fbf5e847aeb2d71360/openhands-tools/openhands/tools/terminal/definition.py
[O4]: https://github.com/OpenHands/software-agent-sdk/blob/33d8aa29c3078d074799e2fbf5e847aeb2d71360/openhands-sdk/openhands/sdk/tool/builtins/__init__.py
[O5]: https://github.com/OpenHands/software-agent-sdk/blob/33d8aa29c3078d074799e2fbf5e847aeb2d71360/examples/01_standalone_sdk/07_mcp_integration.py
