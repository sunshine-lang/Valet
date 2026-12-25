# 接手 Valet

第一站先读[核心名词与编号](CONCEPTS.md)：`Run`、`Step`、`InputReceipt`、`WriteReceipt`、`Delivery` 这些词在代码里有固定含义，编号 `T11` 有两套含义，不先看会走错路。本页只给最短路径，细节回到 [README](../README.md)。

## 5 分钟跑起来

需要 Python 3.12+、uv、Node.js 22+、pnpm。默认用本地 SQLite，不用 Docker。

```sh
git clone https://github.com/sunshine-lang/Valet.git && cd Valet
cp -n .env.example .env          # 填 DASHSCOPE_API_KEY，也可启动后在页面「设置 → 模型服务」配置

# 终端一
cd services/agent-api && uv sync --frozen
uv run uvicorn agent_api.main:app --host 127.0.0.1 --port 8000

# 终端二（仓库根目录）
cd web && pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --strictPort
```

前端 http://localhost:5173 ，接口文档 http://127.0.0.1:8000/docs 。完整配置与常见问题见 [README 快速开始](../README.md#快速开始)。

## 30 秒看懂结构

用户发一条消息 → 后端建一次 `Run` → 主循环反复「请求模型 → 校验参数与权限 → 执行工具 → 回填结果」→ 每一步写进 `Step` 和 `Message` → 前端通过 SSE 展示。需要确认时运行暂停等待用户选择。

| 目录 | 干什么 |
| --- | --- |
| `services/agent-api/src/agent_api/agent/` | 主循环、运行管理、上下文、护栏、写入回执 |
| `services/agent-api/src/agent_api/tools/` | 工具定义与注册表（同一份 Pydantic 参数用于模型和服务端） |
| `services/agent-api/src/agent_api/api.py` | 34 个 HTTP 路由 |
| `web/src/views/`、`components/` | 8 个页面、30 个业务组件；`components/ui/` 是生成的 109 个基础组件，通常不用改 |
| `web/src/stores/`、`lib/` | Pinia 状态与纯函数 |
| `skills/`、`evals/`、`docs/` | 技能目录、评测脚本、规格与证据 |

## 改一个功能该跑什么

| 改了什么 | 必跑 |
| --- | --- |
| 后端 Python | `cd services/agent-api && uv run pytest` 和 `uv run ruff check src tests` |
| 前端 | `cd web && pnpm test` 和 `pnpm build` |
| 评测题目或判分 | 按 [evals/README](../evals/README.md) 的复现命令，含 `evals/test_boundaries.py`、`test_evidence.py` |
| 规格行为变更 | 先更新 `docs/specs/001-valet-workspace` 的需求与验收用例，再改代码并补证据 |

后端 27 个 pytest、前端 15 个 `.test.mjs`、evals 7 个脚本是三套独立体系，没有统一入口：按上表对号入座即可。真实模型连通性、模型决策质量和线上稳定性不在自动化测试覆盖内。

## 现在哪些是活的

- **分支**：`main` 是主线；`origin/codex/term-card-and-schedule-retry-pr`（2 个独有提交）与本地 worktree 中的 `codex/p0-03-delivery`（交付核对）都待决策，尚未合入。4 条实验线已删，代码由 `archive/lab/*` 标签保留。
- **规格**：SDD 001 完成 11/18 任务，下一阶段从 T12 统一搜索与预览开始；入口 [docs/specs/README](specs/README.md)。
- **研究**：[SPIKE-001](spikes/001/README.md) 的 P0-01~03 是方案研究，报告里的代码链接是 2026-12-12 的历史快照。
- **验收记录**：`docs/specs/001-valet-workspace/evidence/` 保留文字结论和测量表。截图、录屏和 10 月历史材料已从主树移除，需要时从 Git 历史取回。
- **回退点**：13 个 `sdd/001/*` 标签。用 `git log --first-parent --merges --oneline origin/main` 定位合并提交，逆向 `git revert -m 1 <合并提交>`；保留标签和公共历史，不强推 main。

## 提交约定

一项可独立验证的改动单独提交并推送开发分支；在最新 `main` 上按依赖顺序合并，保留独立合并提交，打 `sdd/<规格>/<节点>` 带注释标签后推送并核对远端。只提交本任务相关文件，不提交 `.env`、数据库、私人会话或本地预览产物。完整流程见 [docs/specs/README](specs/README.md#按节点提交合并和回退) 与 [AGENTS.md](../AGENTS.md)。

## 几个常见的坑

- 裸写 `T11` 会歧义：规格里是「查找与访问边界」，评测里是「原样复制两个文本」。写全「规格 T11」「评测 T11」。
- spike 报告里指向固定 commit 和行号的链接只用于还原当时现场，当前代码以工作区为准。
- 移动目录后报 `No module named 'agent_api'`：在 `services/agent-api` 重新执行 `uv sync --frozen`。
- 修改后端端口要同步 `web/vite.config.ts` 代理；修改前端来源要同步 `WEB_ORIGIN`。
