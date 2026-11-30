# Valet · AG-UI 实验页

独立的 Vue 页面使用 CopilotKit 的 `CopilotChat`，通过 AG-UI 的 `HttpAgent` 连接 Python/FastAPI。后端使用官方 LangGraph AG-UI 适配器运行 Deep Agents。两个进程均只监听本机，独立于 Valet 主应用。

## 运行

在本目录准备后端。需要 Python 3.12 或 3.13、uv、Node.js 22.12+ 和 npm。

```sh
cp .env.example .env
uv sync --locked
```

在 `.env` 填写 `LAB_MODEL_API_KEY`，也可通过环境变量传入 `DASHSCOPE_API_KEY`。默认使用百炼的 `qwen-plus`。更换模型时同时设置 `LAB_MODEL` 和 `LAB_MODEL_BASE_URL`，选择支持流式输出及工具调用的 Chat Completions 模型。密钥由后端读取。

```sh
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

打开 <http://127.0.0.1:5312/> 并新建聊天。Vue 使用 AG-UI HttpAgent 向 `POST /api/agent` 发请求，本机 Vite 将这条路径原样代理到 8311。新聊天 URL 中的 `ag-…` 就是 Deep Agents 的 threadId。每次发送和恢复审批各有独立 runId。刷新时，页面从 8311 读取已保存的消息和审批；旧 Valet 会话可继续查阅。模型、工具由实验后端配置，附件和点选技能属于后续工作。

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
