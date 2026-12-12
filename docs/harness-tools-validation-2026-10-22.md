# 四组 Harness 工具分组验收

验收日期：2026-10-21 至 2026-10-22。

结论：文件检索、文件分页、网页读取，以及命令权限、输出、EOF、退出码、超时、终止和清理路径均已验证。真实模型的 stdin 换行输入用例未通过，保留为待排查项，不能将本轮标为所有用例全部通过。

## 验收环境与证据边界

- 工作区：验收时 `/Users/sunshine/Valet` 的未提交改动。
- 使用当前代码、重新构建的前端、独立 SQLite 和固定测试目录，启动 5181 端口验收实例。
- 浏览器使用 Ego Lite；模型使用现有 DashScope 的 `deepseek-v4.1-flash`，思考档位为高。
- 操作经过实际输入框、确认按钮、停止按钮、会话删除按钮和追踪面板；文件、HTTP 和子进程均真实执行。
- 模型按明确的测试指令调用工具。这不等于自主选工具能力的统计评估。
- 沿用模型连接时凭据仅在服务内存中使用，未写入证据文件或测试数据库。
- 命令执行仍在后端主机运行；本轮不包含沙箱或知识库验收。

## 分组步骤和结果

| 组别 | 浏览器操作 | 核对标准 | 结果 |
| --- | --- | --- | --- |
| 工具和配置 | 打开工具页，关闭 web_fetch，刷新，再恢复 | 15 个工具及新增参数可见；关闭状态刷新后保留 | 通过 |
| 文件检索 | 对固定目录执行 glob、grep，每页只取 1 条，按 next_offset 继续 | 2 个 Markdown 文件、3 处匹配；路径、行号和上下文准确；依赖目录过滤 | 通过 |
| 文件分页 | 对 6 行中文文本按每页 3 行读取，再读取第 7 行 | 两页完整拼接；续读位置正确；超出末尾为空 | 通过 |
| 网页读取 | 固定 HTML 经重定向后分页读取；读取一个公网示例页；触发 404 和不支持的类型 | 标题、正文、最终 URL 和分页准确；错误明确显示 | 通过 |
| 命令和进程 | 拒绝命令；允许后台命令；分页读输出；写输入、EOF、等待、终止；验证非零退出和超时 | 确认前未执行；真实输出和退出码准确；状态卡片正确 | 工具路径通过；模型换行输入用例失败 |
| 清理和追踪 | 取消运行、删除测试会话；查看工具追踪记录 | 对应进程关闭；步骤起止时间和取消状态正确 | 通过 |

## 已完成的浏览器结果

### 1. 工具和文件检索

工具页检查了 15 个工具的参数和开关。web_fetch 关闭后刷新仍为关闭，随后恢复为启用。

文件检索的模型实际发出了 2 次 glob 和 3 次 grep：

- glob 返回 `fixtures/notes.md`、`fixtures/nested/detail.md`。
- grep 命中 notes.md 第 2、5 行，以及 nested/detail.md 第 1 行。
- next_offset 连续推进，末页为 null；依赖目录的同标记文件未出现在结果中。
- 保存的工具原始结果已独立断言核对，未仅凭模型文字总结判断通过。

### 2. 文件分页

实际调用了 offset=1、4、7，limit=3。前两页拼接后与原文件逐字符相同，total_lines 均为 6；第 1 页 next_offset=4，第 2 页结束，第 7 行返回空内容。

### 3. 网页读取

- `/qa-redirect` 重定向至 `/qa-source`，标题与最终 URL 正确，HTTP 200。
- 40 字符正文分为 offset=0、20 两页，拼接后与固定正文一致；script/style 内容未进入正文。
- 公网示例页 `https://example.com` 返回 HTTP 200，标题与正文可读；这只验证单个公网样本，不代表所有网站兼容。
- 404 和 application/pdf 均返回明确的 tool_error，界面卡片显示“失败”及真实原因。

### 4. 命令和进程

- 确认前、点击“拒绝”后，命令的标记文件均不存在；返回 rejected_by_user，卡片显示“已拒绝”。
- 点击“本次允许”后返回进程句柄，卡片显示“已转后台”。同一会话下一轮通过该句柄读出输出。
- stdout 按 8 字符分页，offset 依次为 0、8、15，拼接得到完整的 `READY-20261022\n`。
- process.write 再次要求授权，证明“本次允许”未变成整段会话授权；点击“本对话允许”后后续命令无需重复确认。新建的另一会话仍要求确认，授权未跨会话继承。
- 发送 EOF 后，返回 stdout `ECHO:HELLO-20261022\n`、stderr `STDERR-20261022\n`，退出码 0。
- 非零命令保留 stdout/stderr 和退出码 7，卡片显示“失败 / 命令退出码 7”。
- 0.5 秒时限的命令约 501 ms 后返回 timed_out、退出码 -15，卡片显示“超时”。
- process.terminate 返回 terminated；页面停止按钮使运行变为 cancelled。均从操作系统层面确认对应 PID 已退出。
- 删除专用测试会话前，进程存活且会话目录存在；删除后接口返回 404，进程退出，会话目录移除。

### 5. 追踪

核对了两条并发命令的不同完成时间，以及取消步骤的开始、结束和 cancelled 状态。浏览器追踪面板显示取消的 exec_command 耗时约 1.15 秒，数据库记录一致。

命令非零退出和命令自身超时由结果字段及会话工具卡片表达；追踪步骤的 ok 表示工具成功返回结果，不能单凭它判断命令是否成功。

## 待排查：真实模型没有传入请求的换行

初次要求写入 HELLO-20261022 加换行，收到的工具参数却是：

```json
{"action":"write","input":"HELLO-20261022"}
```

模型回复声称“按约定以换行结尾”，与实际参数不一致。明确要求补发单个 LF 后，收到的参数仍为：

```json
{"action":"write","input":""}
```

进程保持 running，没有回显，符合其仍在等待行结束的行为。改为 close_stdin=true 发送 EOF 后，先前输入得到正确回显并正常退出。

当前只能确认：这次模型连接返回的工具参数遗漏了换行，且模型的文字报告不可靠。Valet 适配器按流拼接参数，执行层按参数写入，没有发现本地将换行 strip 的逻辑；不能据此断言问题一定在模型还是供应商层。自动化中显式包含换行的真实子进程测试通过。

此项仍未修复。下一步应单独验证该模型连接对控制字符的参数生成，并考虑明确的“发送一行”输入方式或对空 write 给出可恢复错误。本轮没有修改工具协议来掩盖失败。

证据：[初次写入与报告](qa/harness-tools-2026-10-21/11-process-input.json)、[补发换行的实际参数](qa/harness-tools-2026-10-21/12-process-newline.json)、[EOF 对照结果](qa/harness-tools-2026-10-21/13-process-eof.json)。

## 自动化验证

2026-10-21 在同一工作区重新执行：

- 后端完整测试：132 项通过，耗时 12.68 秒。
- 本次新增的 4 个测试文件共 39 项：文件检索/分页 12 项、网页 11 项、进程 9 项、Agent 集成 7 项。
- Ruff 检查通过。
- 前端 Node 测试 1 项通过；Vue/TypeScript 检查和 Vite 生产构建通过。
- git diff --check 通过。

自动化覆盖超长单行、中文、CRLF、GBK、二进制拒绝、网页重定向与错误、输出截断续读、stdin、超时、进程组终止、跨会话拒绝、取消和删除会话清理、升级迁移与工具开关保留。

[后端 JUnit 原始记录](qa/harness-tools-2026-10-21/automated-tests.xml)；[固定文件样例](qa/harness-tools-2026-10-21/fixtures.json)；[命令测试脚本](qa/harness-tools-2026-10-21/process_probe.py)。测试脚本仅应放入独立测试工作区使用。

环境提示：虚拟环境中的 pytest 可执行脚本仍引用旧目录，使用 `.venv/bin/python -m pytest` 正常完成测试。前端构建提示未来 Vite 原生配置加载器不支持 __dirname，当前构建成功。

## 证据索引

以下 17 张截图保存在[验收提交 `9d230a8`](https://github.com/sunshine-lang/Valet/tree/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21) 中，原始工具结果、测试脚本和 JUnit 记录仍随仓库提供。

| 操作 | 验收截图 | 原始记录 |
| --- | --- | --- |
| 工具与文件 | [工具开关](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/01-tools.png)、[文件检索](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/02-files.png)、[分页读取](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/03-read-pages.png) | [文件检索结果](qa/harness-tools-2026-10-21/02-files.json)、[分页内容](qa/harness-tools-2026-10-21/03-read-pages.json) |
| 网页读取 | [网页读取](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/04-web-success.png)、[网页错误](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/05-web-errors.png) | [成功结果](qa/harness-tools-2026-10-21/04-web-success.json)、[错误信息](qa/harness-tools-2026-10-21/05-web-errors.json) |
| 命令审批 | [命令确认](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/06-command-pending.png)、[拒绝命令](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/07-command-rejected.png) | [待确认](qa/harness-tools-2026-10-21/06-command-pending.json)、[已拒绝](qa/harness-tools-2026-10-21/07-command-rejected.json) |
| 后台进程 | [进程转入后台](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/09-background-started.png) | [启动前](qa/harness-tools-2026-10-21/08-background-pending.json)、[启动后](qa/harness-tools-2026-10-21/09-background-started.json) |
| 进程输入 | [写入输入](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/11-process-input.png)、[补发换行](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/12-process-newline.png)、[发送 EOF](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/13-process-eof.png) | [写入前](qa/harness-tools-2026-10-21/10-process-write-pending.json)、[初次输入](qa/harness-tools-2026-10-21/11-process-input.json)、[缺失的换行](qa/harness-tools-2026-10-21/12-process-newline.json)、[EOF 结果](qa/harness-tools-2026-10-21/13-process-eof.json) |
| 退出与终止 | [退出码与超时](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/14-command-errors.png)、[主动终止](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/15-process-terminated.png) | [退出码与超时](qa/harness-tools-2026-10-21/14-command-errors.json)、[终止结果](qa/harness-tools-2026-10-21/15-process-terminated.json) |
| 取消与追踪 | [取消运行](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/16-run-cancelled.png)、[取消追踪](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/17-cancel-trace.png) | [取消结果](qa/harness-tools-2026-10-21/16-run-cancelled.json)、[PID 与追踪核对](qa/harness-tools-2026-10-21/18-lifecycle-checks.json) |
| 删除会话 | [删除前](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/20-cleanup-started.png)、[删除后](https://github.com/sunshine-lang/Valet/blob/9d230a82258990bb84c3e0e60bf2a4ab6ae3d120/docs/qa/harness-tools-2026-10-21/21-session-deleted.png) | [待确认](qa/harness-tools-2026-10-21/19-cleanup-pending.json)、[清理前](qa/harness-tools-2026-10-21/20-cleanup-started.json)、[清理后](qa/harness-tools-2026-10-21/21-delete-checks.json) |

## 中断及结束状态

- 10 月 21 日发送文件分页任务前，自动审批因额度限制未完成，指令未执行。
- 10 月 22 日恢复时，临时服务和数据仍存在，但原 Ego Lite TaskSpace 已不存在；用户明确授权后新建空间 7 完成剩余测试。
- 工具开关恢复为 15 个启用。
- Ego Lite 验收空间 7 已关闭；临时服务正常退出，5181 端口已释放。
- 日常 8000 端口后端复核仍是 10 个工具，需重启才会加载本次新增工具；本轮验收使用独立实例。
- 验收阶段只新增文档和证据，未修改产品实现。

[最终状态核对](qa/harness-tools-2026-10-21/22-final-state.json)。
