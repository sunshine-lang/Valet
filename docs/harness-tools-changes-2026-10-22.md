# 四组 Harness 工具变更总览

本轮从 `720b3c3876cda7c0e19ade6f2da9974fe500cdc7` 开始扩展工具能力，正式工具由 10 个增加到 15 个，同时扩展原有 `read_file`。交付分支为 `codex/harness-tools`。

## 改了什么

| 能力 | 修改前 | 修改后 | 主要代码 |
| --- | --- | --- | --- |
| 文件检索 | 只能列目录，再逐个读取文件 | 新增 `glob` 按路径模式查找、`grep` 按字面内容查找；返回行号、上下文和分页位置 | [file_search.py](../services/agent-api/src/agent_api/tools/file_search.py) |
| 文件读取 | 最多读取前 100,000 字节，截断后缺少续读位置 | `read_file` 支持行号、行数、超长单行的列偏移；可连续读取中文、GBK 和 CRLF 文本 | [files.py](../services/agent-api/src/agent_api/tools/files.py)、[workspace.py](../services/agent-api/src/agent_api/workspace.py) |
| 网页正文 | 搜索返回摘要，不能直接读取网页全文 | 新增 `web_fetch`，支持静态 HTML、文本、JSON、XML，提供标题、最终 URL、正文分页和明确的失败原因 | [web_fetch.py](../services/agent-api/src/agent_api/tools/web_fetch.py) |
| 命令与进程 | 没有命令执行和进程控制工具 | 新增 `exec_command`、`process`；支持后台句柄、增量 stdout/stderr、stdin、EOF、等待、超时和终止 | [processes.py](../services/agent-api/src/agent_api/tools/processes.py) |

四组能力共享以下运行时改动：

- 工具注册与默认配置统一；首次升级补入新增工具，之后保留用户关闭的开关。
- 文件工具沿用路径权限；命令及 stdin 写入按权限模式请求确认，进程句柄校验会话归属。
- 取消、失败、删除会话及正常关闭后端时清理对应进程；删除会话时清理正确的会话目录。
- 工具追踪在执行前记录开始，各工具按实际完成时间结束，取消时闭合仍在运行的步骤。
- 修复跨轮复用 tool-call ID 时跳过执行、前端匹配到其他轮次结果的问题。
- 前端增加“已转后台”、超时和非零退出状态，确认卡只关联当前调用。

## 提交怎么分

| 顺序 | 提交标题 | 范围 |
| --- | --- | --- |
| 1 | `feat(tools): 新增四组 harness 工具并接入运行时` | 后端工具、权限、配置迁移、生命周期、追踪及 39 项新增测试。共享接入代码保留在同一提交，避免中间版本出现已注册但不能执行的工具。 |
| 2 | `fix(web): 正确展示进程状态并关联跨轮工具结果` | 工具卡片、消息与结果的匹配、工具页说明。 |
| 3 | `docs(harness): 补充变更总览、使用说明与浏览器验收证据` | README、技能说明、对标快照、使用说明、验收报告、截图和原始工具结果。 |

这三条提交构成一个完整交付；按顺序查看可以区分后端能力、前端表现和验收证据。

## 验证与未完成项

自动化验证在 2026-10-21 完成：后端 132 项测试通过，其中本轮新增 39 项；Ruff、前端 1 项测试、Vue/TypeScript 检查和生产构建通过。之后只整理文档与证据，产品代码未变。

2026-10-21 至 22 日通过 Ego Lite 和真实模型完成分组验收。文件检索、分页读取、网页成功及错误路径通过；命令确认、后台输出、EOF、非零退出、超时、终止、取消及删除会话清理均已核验。原始结果与截图见[验收报告](harness-tools-validation-2026-10-22.md)。

**仍未解决：**真实模型的 stdin 换行用例中，实际工具参数遗漏换行，补发时返回空字符串，但模型文字声称已经发送。显式发送 EOF 能正确完成进程，自动化中显式传入换行的测试也通过；目前没有足够证据区分模型与供应商层原因。本次提交保留失败证据，未将该项标为通过。

命令在后端主机执行，工作目录不提供隔离；沙箱和知识库留待后续。进程句柄不跨后端重启持久化，也不提供 TTY。详细参数和限制见[工具使用说明](harness-tools-usage.md)。

## 如何查看完整差异

GitHub 上比较 `main...codex/harness-tools`，可以查看三条提交和全部文件差异。固定基线的本地查看方式：

```sh
git log --reverse --format=fuller 720b3c3..codex/harness-tools
git diff --stat 720b3c3...codex/harness-tools
git diff 720b3c3...codex/harness-tools -- services/agent-api web/src
```

提交和推送不会重启正在运行的后端。验收结束时日常 8000 端口仍加载旧的 10 个工具，使用新增能力需要单独重启服务。
