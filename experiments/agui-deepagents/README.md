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

审批使用 Deep Agents 的 `interrupt_on`。页面通过 AG-UI 的 interrupt ID 恢复同一次等待，并将决定传给后端。服务重启会清空会话检查点和便签，刷新页面会开始新的聊天。实验仅供本机单用户使用。Langfuse 的三个环境变量保留在模板中，目前没有加载 SDK 或注册回调。

## 验证

`uv run --locked python -m unittest -v test_lab` 在内存中启动真实 HTTP 适配器和 Deep Agents，使用脚本模型验证聊天、翻倍、批准前零写入、批准保存和拒绝零写入。生产构建使用 `cd web && npm run build`。浏览器中的真实模型验收使用上表的四个输入。

## 用 Valet 原聊天页访问实验后端

先按上文启动 Deep Agents 服务（8311）。在这个实验工作树的仓库根目录另开终端启动 Valet 会话 API：

```sh
cd services/agent-api
uv sync --locked
AG_UI_AGENT_URL=http://127.0.0.1:8311/api/agent DASHSCOPE_MODEL=qwen-plus \
  uv run --locked uvicorn agent_api.main:app --host 127.0.0.1 --port 8000
```

再从仓库根目录启动原网页，用浏览器打开 <http://127.0.0.1:5312/>：

```sh
cd web
pnpm install --frozen-lockfile
NODE_OPTIONS=--dns-result-order=ipv4first pnpm dev --host 127.0.0.1 --port 5312 --strictPort
```

原聊天页沿用 Valet 的会话、工具卡片、审批卡和数据库。接入模式下，Valet 将本轮聊天历史通过 AG-UI 发给 Deep Agents，审批选择带上原中断 ID 恢复；模型和工具由 8311 服务配置。用「本次允许」或「拒绝」测试便签。可在等待确认时刷新并继续，前提是 Deep Agents 进程仍保有检查点。此实验覆盖文本聊天、工具调用和审批；附件、点选技能、运行中插话仍属于原生运行模式。移除 AG_UI_AGENT_URL 并重启 Valet API 即可使用原生模式。
