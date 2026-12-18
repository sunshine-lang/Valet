# Valet MVP

最小可运行的 AI 工作台：一个聊天页 + 一个会调工具的 agent 循环。
`main` 分支是完整版，本分支只保留内核，用于验证"砍掉过度设计后还剩什么"。

## 跑起来

```bash
# 后端
cd services/agent-api
cp ../../.env.example ../../.env   # 填入 API_KEY
uv sync --group dev
uv run uvicorn agent_api.main:app --host 127.0.0.1 --port 8000

# 前端（另一个终端）
cd web
pnpm install --frozen-lockfile
pnpm dev
```

打开 http://localhost:5173 。前端把 `/api` 代理到 8000 端口。

## 有什么

| 部分 | 内容 |
|---|---|
| 接口 | 6 个：健康检查、会话增删改查、发消息 |
| 数据表 | 2 张：`chat_sessions`、`messages` |
| 工具 | 3 个：`read_file`、`write_file`、`calculate` |
| 循环 | 想一下 → 调工具 → 看结果 → 再想，最多 8 步，非流式 |
| 配置 | 一个模型、一个地址、一个数据库，全在 `.env.example` |

后端约 470 行、前端约 250 行。路径越界和 `.env` 读取仍被拦住，这是最低限度的安全边界。

## 砍掉了什么

对照 `main`：写入回执与交付核对、审批与仅补答、输入回执与草稿恢复、步骤追踪、定时任务、
技能市场与导入、本地 MCP、运行记录与对照、多供应商与模型配置、权限模式、旧库迁移、
评测框架、证据文档与 CI、shadcn 组件库、三套测试体系。

`main` 及其 13 个 `sdd/001/*` 回退标签完全未动，随时可切回去对照。

## 验证

```bash
cd services/agent-api
uv run --no-sync python -m ruff check src tests
uv run --no-sync python -m pytest -q --basetemp=/tmp/valet-mvp-pytest
cd ../../web && pnpm build
```
