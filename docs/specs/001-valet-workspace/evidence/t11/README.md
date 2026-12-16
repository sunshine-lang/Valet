# T11 · 查找与访问边界

2026-12-16 · 基线 `sdd/001/t10`（`ca6ff62`）· 实现与测试 `b221726` · 路径冲突复查修复 `ab26a50` · 主线标签 `sdd/001/t11`

[任务清单](../../tasks.md) · [验收用例](../../acceptance.md) · [接口契约](../../plan.md#t11-文件查找契约)

## 交付内容

- 新增 `GET /api/files/search`：按文件名或路径查找项目文件、目录，以及当前会话的已收件上传与产物。返回区域、规范化路径、类型、大小和归属会话，按名称完全匹配、前缀、包含、路径包含排序；最多扫描 20,000 项，超过或超出 `limit` 时 `truncated` 为真。项目区统一使用 `/workspace/...`。
- 新增 `GET /api/files/browse`：列出项目、上传或产物目录的直接子项。项目根可用 `/` 或 `/workspace` 浏览，响应统一为 `/workspace`；上传区只显示已收件附件；产物区只显示当前会话目录。
- 路径消歧：项目自身的 `uploads/`、`outputs/` 使用 `/workspace/uploads/...`、`/workspace/outputs/...`，与会话 `/uploads/...`、`/outputs/...` 不重叠。审查中发现旧返回路径会把同名项目文件和会话附件都写成 `/uploads/same.txt`，已在 `ab26a50` 修复并补四条内容逐项核对的回归用例。
- 分区与隔离：`workspace` 为共享项目根，空对话即可查询；`uploads` 只含当前会话已收件附件，未收件文件在搜索、目录与下载中均不可见；`outputs` 只含当前会话产物。没有 `session_id` 时只查项目区，不创建会话、运行、消息、模型请求或磁盘会话目录。
- 访问边界：路径穿越、项目外路径、符号链接、密钥文件、`.git` 与 `.valet` 内部数据统一拒绝（403「该路径不可访问」）。`.valet` 同时加入 [Workspace 受限名称](../../../../services/agent-api/src/agent_api/workspace.py)，`files/content` 与文件工具无法借 `/workspace/.valet/...` 读取其他会话上传、产物或本地数据库。
- 网址分流：形如 `scheme://...` 的查询返回 `intent: "url"` 和空结果，不扫描文件、不请求网络、不调用模型。是否打开网址留给 T12 在用户确认后决定。
- 旧的 `GET /api/sessions/{id}/files` 与 `files/content` 返回格式保持不变，作为兼容接口继续可用。本节点只交付服务端契约与负向用例，未改前端页面。

## A15 · 后端契约与请求计数

[契约测试](../../../../services/agent-api/tests/test_file_lookup.py) 通过 ASGI 真实路由执行 11 组用例：

| 验收关注点 | 用例 | 观察结果 |
| --- | --- | --- |
| 首发前搜索项目路径 | `test_search_before_first_send_lists_project_without_creating_session` | 匹配项目文件与目录；`docs/review` 命中 `/docs/review-guide.md`；会话、运行、模型请求与 `.valet/sessions` 目录数量操作前后不变 |
| 同名文件与来源区分 | `test_search_distinguishes_same_name_and_scopes_session_files` | 项目、上传、产物各有一份 `report.md` 时返回三条不同 `(zone, path, session_id)`；下载分别得到三份内容 |
| 项目目录与会话别名冲突 | `test_workspace_paths_never_collide_with_session_zone_aliases` | 项目自身的 `uploads/`、`outputs/` 与会话同名文件返回四条唯一路径，逐一下载得到四份正确内容；目录浏览与首发前搜索也保持项目区前缀 |
| 其他会话与未收件附件 | 同上、`test_browse_session_zones_show_only_accepted_uploads` | 其他会话的附件和产物在搜索、目录枚举和下载中均不可见；磁盘上存在但无收件记录的 `ghost-report.md` 不出现且下载 404 |
| 敏感路径与越界 | `test_browse_rejects_traversal_secrets_and_other_sessions` | `/../etc`、系统绝对路径、`.env`、`.git`、`.valet`、其他会话目录均 403；缺失目录 404；拿文件当目录 400；`/uploads/ghost.txt` 403 |
| 下载接口边界 | `test_content_respects_zone_and_internal_boundaries` | 通过 `/workspace/.valet/sessions/<other>/...`、`.env`、`/etc/passwd` 及 URL 编码穿越均 404；会话 A 读不到 B 的同名产物 |
| 未知会话不落库 | `test_search_and_browse_reject_unknown_session_without_creating` | 搜索与浏览未知会话 ID 均 404「会话不存在」，会话列表不变 |
| 网址不发网络请求 | `test_url_like_query_returns_intent_without_network` | 拦截 `httpx.AsyncHTTPTransport` 后查询 `https://example.com/example.com.md` 仍返回 200、`intent: "url"`、空结果且模型零请求 |
| 排序、大小写与限额 | `test_search_ranks_case_insensitively_and_limits`、`test_search_stops_at_scan_budget` | 忽略大小写；完全同名、前缀、包含依次排序；超过 `limit` 时截断；空白查询、超长查询和越界 `limit` 返回 422；扫描预算用尽时 `truncated` 为真 |

## 自动化

```sh
(cd services/agent-api && .venv/bin/python -m ruff check src tests && .venv/bin/python -m pytest -q --basetemp=/tmp/valet-pytest-tmp)
(cd web && pnpm test && pnpm build)
```

| 检查 | 结果 |
| --- | --- |
| 后端测试 | 364 项通过（`test_file_lookup.py` 11 项，原 353 项回归通过） |
| Ruff | 无问题 |
| 前端测试 | 98 项通过（前端未改动，回归确认） |
| 前端构建 | 通过（`vue-tsc -b` 与 Vite） |

## 缺口与后续

- 新标签页搜索框、结果列表、目录钻取、文件标签预览和错误提示由 T12 接入，届时在浏览器中复验 A15 与 A14、A16。
- 文件内容预览的大小上限、版本摘要、截断状态与引用载荷属于 T12、T13；本节点只保证查找与下载的可见范围正确。
- 搜索扫描上限 20,000 项只通过缩小预算的测试验证，未在超大型真实项目上测量响应时间；当前返回同步文件系统扫描结果，未做索引。
- 未录屏；本节点为服务端契约与自动化验证，无新增界面截图。
