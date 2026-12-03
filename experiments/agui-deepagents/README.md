# Valet · AG-UI 实验页

实验页使用原来的 Valet 对话壳。浏览器通过 AG-UI 连接本目录的 FastAPI，由官方 LangGraph 适配器运行 Deep Agents。对话、模型和技能都不经过主后端 `services/agent-api`。文件工具写进当前选中的工作目录，路径不能离开这个目录；点文件和密钥不会被读写。

## 运行

启动前配置密钥。复制模板后编辑 `.env`，填入 `LAB_MODEL_API_KEY`。也可以不写这一项，改为在环境变量里提供 `DASHSCOPE_API_KEY`。默认模型是百炼的 `qwen-plus`。更换模型时同时设置 `LAB_MODEL` 和 `LAB_MODEL_BASE_URL`，并选择支持流式输出和工具调用的 Chat Completions 模型。密钥只由后端读取，页面不显示配置框。

```sh
cp .env.example .env
```

```dotenv
LAB_MODEL_API_KEY=你的硅基流动密钥
SILICONFLOW_API_KEY=你的硅基流动密钥
LAB_MODEL=Qwen/Qwen3.8-27B
LAB_MODEL_BASE_URL=https://api.siliconflow.cn/v1
```

`LAB_MODEL_API_KEY` 和 `SILICONFLOW_API_KEY` 填同一个密钥即可，留一个也行。密钥在 [硅基流动控制台](https://cloud.siliconflow.cn/account/ak) 创建。默认模型 `Qwen/Qwen3.8-27B` 支持工具调用。Qwen2.5 7B 在流式工具调用时会把 `</tool_call>` 留在正文里，所以不再用它做默认模型。

然后安装并启动。需要 Python 3.12 或 3.13、uv、Node.js 22.12+ 和 npm。

```sh
uv sync --locked
uv run --locked uvicorn server:create_app --factory --host 127.0.0.1 --port 8311
```

另开终端，从本目录运行：

```sh
cd web
npm ci
npm run dev
```

打开 <http://127.0.0.1:5311/>。页面将 `/api/agent` 代理到本机 8311 端口。没有独立的 Node 后端。

## 试一遍

| 输入 | 应观察到的结果 |
| --- | --- |
| 请只回复“连接成功” | 聊天区显示模型回复 |
| 请用 double_number 把 21 翻倍 | 后端工具返回 42，助手据此回答 |
| 保存便签：明天检查构建 | 出现待保存内容，点击批准后写入本次会话的内存 |
| 保存便签：这个操作要拒绝 | 点击拒绝后，后端跳过工具，模型收到拒绝结果 |

审批使用 Deep Agents 的 `interrupt_on`。页面通过 AG-UI 的 interrupt ID 恢复同一次等待，并将决定传给后端。服务将 LangGraph 检查点、审批关联和便签存入本实验目录的 `.valet/agent.sqlite3`。可用 `LAB_STATE_DB` 指定绝对路径。单进程启动；独立示例页面刷新会创建临时聊天，原聊天页的会话 URL 支持刷新恢复。实验仅供本机单用户使用。Langfuse 的三个环境变量保留在模板中，目前没有加载 SDK 或注册回调。

## 验证

`uv run --locked python -m unittest -v test_lab` 启动真实 HTTP 适配器和 Deep Agents，在审批用例中用临时 SQLite 文件重建应用，使用脚本模型验证聊天、翻倍、批准前零写入、批准保存和拒绝零写入。生产构建使用 `cd web && npm run build`。浏览器中的真实模型验收使用上表的四个输入。

## 用 Valet 原聊天页访问实验后端

先启动上文的 Deep Agents 服务（8311）。从仓库根目录启动 Valet API（8000），供设置和旧记录页面使用。

```sh
cd services/agent-api
uv sync --locked
uv run --locked uvicorn agent_api.main:app --host 127.0.0.1 --port 8000
```

另开终端，从仓库根目录启动 Vue 页面：

```sh
cd web
pnpm install --frozen-lockfile
pnpm dev:agui
```

打开 <http://127.0.0.1:5312/> 并新建聊天。这个地址使用原来的 Valet 对话页。密钥在启动 8311 之前写入本目录的 `.env`，主界面不显示配置提示。Vue 通过 AG-UI HttpAgent 向 `POST /api/agent` 发请求，本机 Vite 将这条路径原样代理到 8311。新聊天 URL 中的 `ag-…` 就是 Deep Agents 的 threadId。每次发送和恢复审批各有独立 runId。刷新时，页面从 8311 读取已保存的消息和审批；旧 Valet 会话可继续查阅。在原页面的模型菜单、工具设置和技能选择器中配置运行；本实验仍仅支持文本输入。

在同一聊天里先给模型一个暗号，再让它复述或使用上轮信息调用工具。要求保存一条便签，出现审批卡后刷新，然后停止并用原命令、同一数据库重启 8311。再打开相同聊天 URL，批准或拒绝。已消费的 interruptId 再次提交应返回 HTTP 409。检查工具实际调用次数可在实验目录运行：

```sh
sqlite3 .valet/agent.sqlite3 'select thread, call_id, text, invocations from notes;'
```

批准应新增一条便签且 `invocations = 1`；拒绝的工具调用应无记录。重复写入会增加调用计数，即使便签唯一键阻止重复行。

### 真实模型验收记录

2026-11-30，用 Chrome 和百炼 `qwen-plus` 在原聊天页完成四轮对话。第二轮只发送新问题，模型正确复述第一轮的随机验证码。两条保存便签请求分别在等待审批时刷新页面、重启 8311，再用全新浏览器打开原会话 URL。检查点恢复的两个中断 ID 均与重启前一致。

| 决定 | 便签行数 | 按工具调用 ID 核对的实际调用次数 | 重放已消费的审批 |
| --- | ---: | ---: | --- |
| 本次允许 | 1 | 1 | HTTP 409 |
| 拒绝 | 0 | 0 | HTTP 409 |

浏览器记录了六次 `POST /api/agent`：四次新消息、两次审批恢复，threadId 相同，runId 各不相同。测试同时检查没有向旧的发送或审批接口提交。最终四轮均完成，刷新后工具卡和最终答复可见。

## 模型、工具和本轮技能

直连模式使用 8311 的 `/api/agent/config`、`/providers`、`/tools` 配置接口（后两者同样在 `/api/agent` 下）。模型菜单复用 Valet 的 OpenAI 兼容供应商目录。环境变量或设置页保存的密钥只用于对应供应商和接口地址。原生模式继续读取 8000 的配置。

工具开关来自当前 Deep Agents 图注册的工具。关闭工具会影响后续运行的模型请求和实际执行，包括委派给通用子代理的调用。文件工具操作实验虚拟文件系统。每轮发送时，设置和选中技能正文冻结到本轮；审批恢复沿用原配置。LLM 请求中的技能说明只在本轮临时附加，重新打开对话仍能看到当时选中的技能标签。

技能读取沿用 Valet 对内置、市场和用户目录的解析规则。市场技能的安装状态由 Valet 辅助服务核对（默认 `http://127.0.0.1:8000`，可用 `LAB_VALET_API` 配置）。线程详情的 `turns[].model_calls` 包含实际请求模型、供应商回报模型、提供的工具名，以及该次模型请求中出现的技能名和正文摘要值。这份记录省略了密钥和完整提示词。

### 2026-12-01 浏览器验收

使用 Chrome 在原聊天页操作；结束后恢复了验收前的设置。

| 操作 | 已核对的结果 |
| --- | --- |
| 同一聊天由 `qwen-plus` 改为 `qwen-flash` | 两次相同输入的请求模型和供应商回报模型分别匹配菜单选择 |
| 关闭、重新启用 `double_number`，两次均要求将 21 翻倍 | 关闭时请求中未提供该工具且零次调用；开启后收到工具结果 42 |
| 在两个新聊天里用相同文字整理进度，分别不选和点选内置 `write-output` | 未选时直接回复文字；选中时能在模型请求中核对到技能正文，随后实际调用 `write_file`，收到 `Updated file /outputs/progress_summary.txt` |

断言另覆盖工具被关闭时的强制调用、未知技能被拒绝、上一轮选中的技能在下一轮不再注入，以及暂停后修改设置并重启仍能用原审批恢复。

## 联网搜索和网页读取

在实验后端环境或本目录的 `.env` 中设置 `TAVILY_API_KEY`，并重启 8311 服务。打开原聊天页的「设置 → 工具」，分别开启 `web_search` 和 `web_fetch`。已保存的工具选择会保留，新工具可以在这里打开。

- `web_search` 使用 Tavily 搜索关键词，默认返回 5 条结果（可选 1–8 条），包含标题、来源链接和摘要。密钥只由后端读取。
- `web_fetch` 读取公开静态网页正文，并沿用 Valet 已有的地址检查、重定向检查、大小限制和分页。网页不需要 Tavily 密钥。
- 可以问「请搜索 Python PEP 20，打开官方页面，核对英文标题和作者，并附上来源链接」。运行时可展开搜索和读取卡片查看实际参数与结果。查找依赖搜索，已知网址可以直接读取。

聊天浏览器通过 `X-Valet-Time-Zone` 发送 IANA 时区。服务端用收到本轮消息时的 UTC 时间计算当地日期，向本轮每次模型调用提供日期和年份。未发送时区的客户端沿用服务端的 `DISPLAY_TIMEZONE`。审批恢复以原请求的当地日期解释时间。线程详情的 `config_snapshot.local_date`、`config_snapshot.time_zone` 和 `model_calls[].user_date_context` 可用于核对。
