# 通用工具使用说明

本文介绍文件检索、文件分页、静态网页正文读取、主机命令与进程管理。工作台内置 15 个工具，另可接入[本地 MCP 工具](../README.md#核心能力)。

## 工具开关与权限

新配置默认启用内置工具，本地 MCP 工具需要单独启用。从早期版本升级时，工作台会补入 `glob`、`grep`、`web_fetch`、`exec_command`、`process`，之后保留手动关闭的开关。

文件检索与读取沿用 Workspace 的路径权限和敏感文件过滤。`web_fetch` 属于 network：`ask` 模式需确认，`assist/full` 直接执行。`exec_command` 与 `process.write` 属于 command：`ask/assist` 需本次或本会话确认，`full` 直接执行。读取、等待和终止当前会话已有进程不重复申请命令授权，句柄归属仍由后端验证。

命令使用后端主机的 `/bin/sh`，支持 macOS/Linux，无 TTY。`cwd` 只指定工作目录，不限制命令访问的文件和网络；本轮没有沙箱。子进程保留 PATH、HOME、语言、临时目录、代理等基础环境，不自动透传模型 Key 等其他服务端环境变量。停止、超时和取消会终止该进程组；主动脱离进程组的守护进程不属于本轮隔离能力。

## 1. 文件检索

```json
{"name":"glob","arguments":{"path":"/","pattern":"**/*.py","limit":100,"offset":0}}
```

`pattern` 相对于 `path`；`*` 匹配一个路径段，`**` 匹配任意深度。返回 `paths`。结果未完时，使用 `next_offset` 继续查询。依赖、构建产物、密钥、符号链接和项目根下其他会话的 `.valet` 目录不会被递归扫描；当前会话资料可显式指定 `/uploads` 或 `/outputs`。

```json
{"name":"grep","arguments":{"path":"/","pattern":"任务完成","include":"**/*.md","case_sensitive":false,"context_lines":1,"limit":50,"offset":0}}
```

`grep` 第一版做字面文本搜索，不解释正则表达式。返回匹配文件路径、1 起始行号和上下文；长行片段最多 1000 字符，并带截断标志。使用 `offset/limit` 分页。

扫描最多 20,000 个文件；grep 跳过超过 2 MB 的单文件，读取预算为 20 MB。结果字符数最多 50,000，`scan_truncated`、`skipped_large_files` 会报告未完整覆盖的范围。分页以本次扫描顺序为准，搜索期间文件发生变化时不是固定快照。

## 2. 文件分页

```json
{"name":"read_file","arguments":{"path":"README.md","offset":1,"limit":100}}
```

`offset` 是 1 起始行号，`limit` 默认 2000、最多 10000 行。正文仍在 `content`；返回 `total_lines`、`end_line`、`truncated`、`next_offset` 和 `next_column`。单页正文最多 100,000 个 UTF-8 字节。

若超长单行触发字节上限，将上次的 `next_offset` 与 `next_column` 原样传回即可续读同一行；普通分页的 `next_column` 为 0。超过文件末尾返回空正文。支持 UTF-8/BOM、GBK，二进制拒绝。读取仍计入覆盖已有文件之前的已读检查。

## 3. 网页正文

```json
{"name":"web_fetch","arguments":{"url":"https://example.com/article","offset":0,"max_chars":20000}}
```

支持 HTTP/HTTPS 的 HTML、纯文本、JSON 和 XML；HTML 提取标题和文本正文，移除 script/style 等非正文内容。不运行 JavaScript、不携带登录态、不处理 PDF/Office 二进制。返回请求 URL、最终 URL、HTTP 状态、内容类型、标题和正文。

正文按字符分页，使用 `next_offset` 继续，单页最多 50,000 字符。响应读取上限 2 MB，最多跟随 5 次重定向；每个目标重新校验 URL 协议且拒绝 URL 内嵌凭据。HTTP 错误、不支持的类型和超限都会明确报错，不返回伪成功正文。每次翻页重新请求网页，动态来源内容可能变化。

## 4. 命令执行与进程管理

```json
{"name":"exec_command","arguments":{"command":"python -u scripts/check.py","cwd":"/","yield_time_ms":1000,"timeout_s":300,"max_output_chars":12000}}
```

短任务返回 `status: completed`、`exit_code`、`stdout/stderr`；命令非零退出仍保留真实输出与退出码。长任务返回 `status: running` 和 `process_id`，后续通过 `process` 操作。可用的状态还有 `timed_out`、`terminated`。

```json
{"name":"process","arguments":{"process_id":"上次返回的句柄","action":"wait","stdout_offset":12000,"stderr_offset":0,"yield_time_ms":1000}}
```

- `read`：立即读取已有输出。
- `wait`：等待退出或到达本次 `yield_time_ms`，再返回当前状态。
- `write`：把 `input` 写入 stdin，换行需显式包含；`close_stdin: true` 可以发送 EOF。
- `terminate`：向整个进程组发 SIGTERM，必要时升级 SIGKILL，并等待关闭。

每次返回 `stdout_next_offset`、`stderr_next_offset`，后续分别作为 `stdout_offset`、`stderr_offset` 续读；偏移是字符数。默认每路最多返回 12,000 字符，最多 50,000。每路输出只保留最近 200,000 字符；读取已被丢弃的旧偏移时，`*_discarded` 为 true，`*_start_offset` 给出实际起点，`*_has_more` 标记还有未返回内容。

每会话最多 8 个活动进程，全局最多保留 64 条进程记录；新启动时优先淘汰已完成记录。命令总时限默认 300 秒，最多 3600 秒；单次工具等待最多 10 秒。活动运行被取消或失败时清理该运行启动的进程；删除会话、正常关闭后端时清理对应进程。正常结束的 Agent 运行允许已返回句柄的后台命令继续，直到显式终止或命令超时。

进程句柄按会话隔离，可跨同会话的对话轮次使用；后端重启或记录淘汰后失效。它不提供持久终端或跨重启恢复。

工具步骤现在在执行前产生开始事件，各工具按实际完成时间结束；取消会闭合未结束的步骤。前端把已返回句柄的长任务标为“已转后台”，表示该次调用的返回状态；后续状态由 process 继续读取。命令超时和非零退出显示为对应状态。

## 验证方式

新增测试覆盖分页连续性、中文和超长单行、CRLF、路径过滤、网页提取/重定向/失败、真实子进程输出与输入、超时和进程组终止、会话归属、运行取消、会话删除、配置升级与开关保留。Agent 集成测试使用脚本化模型，实际文件与子进程均真实执行；不把这些测试当作真实模型选工具效果验证。

实现参考：[Python asyncio subprocess](https://docs.python.org/3.12/library/asyncio-subprocess.html)、[HTTPX 异步流式响应](https://www.python-httpx.org/async/)。

### 真实模型分组验收（2026-10-21 至 22）

Ego Lite 与真实模型已验证文件检索、分页读取、网页正文及失败展示，以及命令权限、后台输出、EOF、非零退出、超时、终止、取消和删除会话清理。完整步骤、截图和原始工具参数见[验收报告](harness-tools-validation-2026-10-22.md)。

stdin 换行用例仍未通过：模型声称发送了换行，但实际参数未包含换行，补发时又传入空字符串。显式发送 EOF 后进程正常完成；自动化中显式传入换行的测试通过。当前未确定模型或供应商层原因，尚未修复。

### 早期脚本化模型验收（2026-10-20）

- 后端完整回归：132 项通过；Ruff 检查通过。
- 前端 Node 测试、Vue/TypeScript 检查与生产构建通过。
- Ego Lite 实浏览器：确认 15 个工具及其参数可见；默认命令权限显示确认卡；确认后长命令显示“已转后台”；下一轮 process 读取到真实 stdout `ready\ndone\n`、退出码 0；再下一轮 web_fetch 通过真实 HTTP 读取测试页，状态 200、标题与正文一致。
- 跨轮次工具调用 ID 重复时，后端仅在当前 assistant 调用范围内判断完成状态，前端按所属 assistant 消息匹配结果；回归与浏览器场景均已覆盖。
- 浏览器验收使用临时数据库、脚本化模型和真实工具；未调用真实大模型，也未验证公网网站兼容性。验收服务和浏览器空间已关闭。
