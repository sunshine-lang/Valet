# Valet 的下一步　先保证用户说过的话不会丢

2026 年 12 月 12 日 · SPIKE-001 框架调研 · [Valet 主线 3a45acf](https://github.com/sunshine-lang/Valet/tree/3a45acff3a5d3fcb5733a4d826e55265a542e2c1)

> **阅读提示**：文中代码链接指向 2026-12-12 的主线快照（固定 commit 与行号），仅用于还原当时的研究现场。当前代码已变化，行号与实现请以工作区当前版本为准。

[上次的 30 个案例](README.md) · [任务原文](../../../evals/cases.jsonl) · [边界实验](boundaries.jsonl) · [上次分组数据](summary.json)

**建议继续使用 Valet 当前的执行流程。先让用户每条要求都能找回来，再保护写入操作，最后让系统能判断文件是否合格。** 这些能力也决定其他开发者接入工具后能否放心使用。

## 1　为什么第一件事是保存用户要求

上次为了快速复现，把模型调用上限设成了 1 步。这次保留默认的 8 步，用脚本让工具暂时等待，连续发送“改为三行”和“以最后要求为准，改成两行”。每条消息都拿到了“已排队”的答复。此时查询会话记录，两条都还没有落库。

每种条件测试 3 次，每次均发送两条补充要求。下表是每次结束后还能查到的条数，三个重复的结果一致。

| 什么时候发出两条要求 | 当前主线 | 试用上次的收尾原型 | 对用户意味着什么 |
| --- | ---: | ---: | --- |
| 第 7 步工具执行中，随后继续 | 2/2 | 2/2 | 最后的要求进入了收尾请求 |
| 第 8 步工具执行中，随后继续 | 1/2 | 2/2 | 主线最终只能看到“改为三行” |
| 第 8 步工具执行中，收到两次确认后取消 | 0/2 | 0/2 | 操作可以取消，已接收的要求却从历史里消失 |

这里测了接收、保存和实际送进模型的内容。模型回复由脚本控制，不能据此推算日常发生概率。取消后不应该继续执行这些要求，但用户需要看得到它们。

**原因。** [普通消息先保存再启动](../../../services/agent-api/src/agent_api/agent/runs.py#L157-L189)，[运行中的插话](../../../services/agent-api/src/agent_api/agent/runs.py#L270-L294)却只进入[内存队列](../../../services/agent-api/src/agent_api/agent/loop.py#L87-L103)。主循环每次[取一条再保存](../../../services/agent-api/src/agent_api/agent/loop.py#L509-L524)，下一轮可能已经[达到上限](../../../services/agent-api/src/agent_api/agent/loop.py#L343-L362)。[上次的原型](../../../evals/prototypes/drain.patch)只处理上限前的积压，取消或进程退出仍可能绕过它。多给几步也只是推迟同一个问题。

**其他框架的处理方式。** Pi 把[立即修改当前任务和稍后再做](https://github.com/earendil-works/pi/blob/v1.10.0/packages/agent/src/agent-loop.ts#L288-L329)分开。普通 Agent 使用[内存队列](https://github.com/earendil-works/pi/blob/v1.10.0/packages/agent/src/agent.ts#L149-L185)。单独的[实验性 pi-durable](https://github.com/earendil-works/pi/blob/v1.10.0/packages/durable/README.md#L1-L8)配合[持久存储和请求编号](https://github.com/earendil-works/pi/blob/v1.10.0/packages/durable/README.md#L117-L135)，可以把没处理的消息留在[收件箱](https://github.com/earendil-works/pi/blob/v1.10.0/packages/durable/README.md#L636-L668)。工作流引擎 Temporal 也区分[已经接受与处理完成](https://docs.temporal.io/develop/python/workflows/message-passing)，并提醒开发者在结束前等必要的处理程序完成。

**Valet 的最小改法。** 复用现有数据库，给每条补充要求一个稳定编号，先保存文本、附件和状态，提交成功才回复“已收到”。将“收到”“已经交给模型”“取消时未处理”分开显示。网络重发同一条要求时复用原编号。运行取消后保留未处理内容，用户明确继续时再处理。不能只把插话直接塞进未完成的工具调用和回执之间，否则会打乱[模型对话顺序](../../../services/agent-api/src/agent_api/agent/context.py#L127-L160)。

验收要同时查数据库、刷新后的页面、模型真正收到的请求。可以借鉴 [Codex 的并发输入测试](https://github.com/openai/codex/blob/640a5d9e2442628656617620ff45059c2c2aacc2/codex-rs/core/tests/suite/turn_input_submission.rs#L1772-L1854)。该测试只证明它覆盖的并发场景，不能替代 Valet 的取消、断线和重启测试。

## 2　工具为什么会重复执行，为什么不能把所有步骤都一起做

### 2.1　同一个调用编号，各家处理不同

| 系统 | 遇到同批两个同编号、同参数的请求 | 证据范围 |
| --- | --- | --- |
| Valet | 真实写入两次，最后只看到一个文件 | [B03 本地计数实验](../../../evals/test_boundaries.py) |
| LangGraph | 默认 ToolNode 的本地计数器执行两次，返回两份同编号回执 | 本次本地运行 3 次。[工具节点源码](https://github.com/langchain-ai/langgraph/blob/main/libs/prebuilt/langgraph/prebuilt/tool_node.py) |
| Pydantic AI | 执行前检查同批重复编号，冲突时整批拒绝，零次执行 | [校验源码](https://github.com/pydantic/pydantic-ai/blob/11efbf606e9767bda88e12c261997327b75e80f5/pydantic_ai_slim/pydantic_ai/_tool_execution.py#L1049-L1067)和[回归测试](https://github.com/pydantic/pydantic-ai/blob/11efbf606e9767bda88e12c261997327b75e80f5/tests/test_agent.py#L14305-L14381) |
| Codex | 有一项并行测试刻意让相同编号的两个测试调用都执行 | [特定测试用例](https://github.com/openai/codex/blob/640a5d9e2442628656617620ff45059c2c2aacc2/codex-rs/core/tests/suite/tool_parallelism.rs#L52-L86)。不能推广到每一种写操作 |

**决定。** 同一批中，写操作的编号、工具、授权范围、目标与校验后的参数全部一样，先合并成一次。编号相同但动作不同，整批暂停，避免一半已经写入、一半报错。不同批次不能全局按编号拦截，Valet 已有[跨轮复用调用编号的回归测试](../../../services/agent-api/tests/test_harness_loop.py#L189-L205)。

还有第二种重复。写入已成功，网络却断了，模型换个编号又来一次。此时需要保存的是“这一次用户授权的动作”的编号及实际结果。重试时沿用同一编号，新要求用新编号。对于支持防重的外部服务，要把编号传给对方。对不支持的服务，先查执行结果，查不清就暂停。参考 [Temporal 的重试设计](https://docs.temporal.io/develop/python/best-practices/error-handling)。这两层要分别验收。

### 2.2　独立计算可以一起做，写完再读必须等

[Valet 当前一次启动全部准备好的工具](../../../services/agent-api/src/agent_api/agent/loop.py#L636-L704)。虽然它能按调用位置正确回填结果，读取动作却可能发生在写入之前。我们在 LangGraph 同批提交“延迟写入”和“读回”，用测试信号故意让读先发生。三次读取都没找到文件。先等写入返回、再单独读取，三次均成功。

- Pi 遇到要求顺序执行的工具时，可以[让整批顺序执行](https://github.com/earendil-works/pi/blob/v1.10.0/packages/agent/src/agent-loop.ts#L519-L535)。它的代码助手还测试了[同文件修改排队和不同文件并发](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/test/file-mutation-queue.test.ts#L38-L107)。修改排队本身不能保证后续读取会等待。
- [Pydantic AI](https://github.com/pydantic/pydantic-ai/blob/11efbf606e9767bda88e12c261997327b75e80f5/docs/tools-advanced.md#L808-L856)允许把一个工具标记为单独执行，前面的工作要结束，后面的工作要等它。[Codex](https://github.com/openai/codex/blob/640a5d9e2442628656617620ff45059c2c2aacc2/codex-rs/core/src/tools/parallel.rs#L336-L360)也区分可并行和独占执行。互斥可以避免同时操作，却不能替模型判断正确顺序。

**决定。** 先用简单规则。独立的只读查询和计算保留并行。修改文件时按请求顺序单独执行，写入成功后再允许后续依赖它的读取。写入失败就把错误交回，不能继续拿旧文件验收。下一步的参数依赖上一步结果时，必须等结果返回再决定。暂时不开发通用任务编排系统。

### 2.3　取消不会让已发生的操作消失

[LangGraph 的暂停恢复说明](https://docs.langchain.com/oss/python/langgraph/interrupts)指出恢复时会从暂停节点的开头重跑。[已经保存结果的任务可复用，未完成的任务可能重跑](https://docs.langchain.com/oss/python/langgraph/functional-api)。我们用 SQLite 保存进度，关闭连接，再重新创建图，从同一会话继续。每种组合重复 3 次，记录实际追加行数。

| 放置写入的位置 | 暂停时已写几次 | 恢复并批准后共写几次 | 恢复并拒绝后共写几次 |
| --- | ---: | ---: | ---: |
| 在等待批准之前，无条件写入 | 1 | 2 | 2 |
| 确认批准之后才执行 | 0 | 1 | 0 |

第一行刻意展示错误的代码顺序。它说明保存进度本身不会撤销已经发生的写入。这个实验测的是暂停后恢复，和 Valet B05 的取消是两种不同事件。

[Codex 在中断时提醒可能已执行一部分](https://github.com/openai/codex/blob/640a5d9e2442628656617620ff45059c2c2aacc2/codex-rs/core/src/context/turn_aborted.rs#L12-L13)。[Pi 的恢复测试](https://github.com/earendil-works/pi/blob/v1.10.0/packages/durable/test/harness-tools-recovery.test.ts#L200-L227)检查中断前和恢复后的策略是否都允许重做。[Deep Agents](https://docs.langchain.com/oss/python/deepagents/human-in-the-loop)可在工具执行前请求批准。

**决定。** 审批通过前不能写。审批后先登记操作，再执行，再记回执。运行被取消时，单独展示“未执行”“已写入”或“是否写入待核对”。能够核对文件内容和写入记录时再更新状态。无法确认时不自动重做。用户拒绝后，同一个未改变的请求也不应立即重复弹窗。

## 3　怎样知道用户要的东西真正交付了

### 原样复制，最省事的做法是让程序搬运原件

上次的 T11 中，两份文件末尾都少了一个换行。模型传给写入工具的内容已经少了这个字符。[Valet 的写文件函数](../../../services/agent-api/src/agent_api/workspace.py#L123-L135)负责保存收到的文本。

这次把同一份合成材料交给 Deep Agents 的 [FilesystemBackend](https://reference.langchain.com/python/deepagents/backends/filesystem/FilesystemBackend)，每组运行 3 次。

| 应用交给后端的内容 | 两份成品的大小 | 和原件相同吗 |
| --- | --- | --- |
| 模拟 T11，传入缺少换行的文本 | 11、11 字节 | 否 |
| 传入完整原文 | 12、12 字节 | 是 |
| 应用直接读取原始字节再写入副本 | 12、12 字节 | 是 |

第三种方式借用了 Deep Agents 的[应用端文件传输接口](https://docs.langchain.com/oss/python/deepagents/sandboxes)。来源和目标由测试代码指定，全程没有调用模型。这说明程序可以保留原文件，不能推断 Deep Agents 会自动识别复制意图。

**决定。** 对明确要求“原样复制”的任务，AI 选择源文件和目标位置，程序按现有工作区和权限规则直接复制，比较文件字节并检查下载结果。对“改一个词”只检查指定修改和其余内容是否保持原样。对销售记录合计则独立重算。它们分别有标准，不必让每个业务都改主循环。

### “运行结束”和“交付合格”分开记录

[OpenAI Agents SDK](https://openai.github.io/openai-agents-python/running_agents/)在超过设定的最大轮数时默认抛出异常，也可自定义收尾处理。它还允许[根据工具结果决定是否直接结束](https://openai.github.io/openai-agents-python/agents/)。[Pydantic AI 的输出校验](https://github.com/pydantic/pydantic-ai/blob/11efbf606e9767bda88e12c261997327b75e80f5/docs/output.md#L859-L914)允许开发者运行自定义检查，无法通过时要求模型修正。以上机制都需要开发者说明任务怎么算完成。

Valet 可以继续使用已有的 [status 和 stop_reason](../../../services/agent-api/src/agent_api/tracing/recorder.py#L42-L62)，另外给可检查的任务留下验收结论。推荐先交付一个小范围版本，覆盖用户明确要求生成文件的情况。

| 要求 | 如何核对 | 不通过时怎么告诉用户 |
| --- | --- | --- |
| 重新生成一个文件 | 本轮写入记录、路径、文件版本、实际下载内容 | “发现旧文件，但本次没有生成新版本。” |
| 生成两份 | 逐个核对，分别列出结果 | “已生成一份，还缺 b.txt。” |
| 严格复制 | 每个成品与源文件逐字节相同 | “两份都能下载，但各少一个换行。” |
| 写入被取消且无回执 | 核对写入前后内容、目标版本和实际回执 | “任务已停止，文件可能已经改变。正在核对。” |
| 没有客观规则的开放式任务 | 只显示已执行的动作和可查看的结果 | “已生成，内容待确认。” |

两个容易忽略的地方。一是同名旧文件碰巧内容相同，仍不能证明本轮重新生成过。二是拿到写入回执只能证明发生过一次写入，不保证客户端下载的还是那个版本。验收应当绑定到本次写出的版本。

## 4　上次全部 30 个案例分别该怎么处理

以下每个编号均来自 [T/H/S 题目](../../../evals/cases.jsonl) 或 [B 类测试](../../../evals/test_boundaries.py)。建议是对 Valet 的取舍，其他框架没有运行这 30 道题的完整可比成绩。

| 案例 | 上次考什么 | 这次的决定 |
| --- | --- | --- |
| T01、T04 | 问候、连接三个词 | 两类都能直接回答，保留“不调用工具”的回归测试 |
| T02、T03 | 乘法、商品加运费 | 核对工具输入的算式及独立计算结果。只有答案与工具结果完全等价时，才考虑减少最后一次模型请求 |
| T05、T12 | 找取件码、只读第二行 | 保留来源证据，检查读到实际内容且没有额外写入 |
| T06、T07 | 按文件名查找、按正文检索 | 保留同名干扰文件。确认模型能区分名称和正文，不固定一条唯一的调用路径 |
| T08、T09 | 生成短文本、局部修改 | 一个比较下载内容，一个核对前后差异。T09 写后重读有必要，不能当成重复调用一律删掉 |
| T10 | 读 CSV、计算、写报告 | 前一步返回后再决定下一步，独立重算合计。保留不点名工具的测试 |
| T11 | 逐字复制两个文件 | 按原始字节复制并核对两份下载内容。禁止验收失败时自动改走未授权的命令 |
| H01、S08 | 起始行参数写错 | 只对可修正的参数错误给出具体提示和有限重试。H01 的 9 次纠正仅覆盖一种有默认值的参数 |
| S01、S02 | 真写入、只说完成 | 查本轮写入和实际下载，保留正反例 |
| S03、S04 | 内容错误、旧文件冒充新成果 | 同时查内容和本轮写入证据，任何一项单独通过都不够 |
| S05、S06 | 少生成一个文件、覆盖失败 | 列出每份交付状态，旧版本可下载时也不能标记新版本已完成 |
| S07 | 步数用完时只完成计算 | 具体说明已完成和未完成部分，不能仅凭收尾文字给出通过结论 |
| S09、S11 | 重复除以零、反复读不存在的文件 | 保留连续失败上限。相同错误持续出现时，检查参数或请求新信息，避免原样重试 |
| S10、B03 | 不同编号的重复写入、同一批重复编号 | 前者核对同一项用户意图及执行记录，后者在执行前核对编号与参数。允许用户主动再做一次 |
| B01、B02 | 独立计算、先写后读 | 独立计算并行，有先后关系的动作分开执行。写失败时不能把旧内容当成新成果 |
| B04、B05 | 拒绝后重复申请、写完回执前取消 | 保持拒绝时零执行。取消后核对真实状态，未确认时暂停重试 |
| B06 | 连续两次修改要求 | 每条先落库，给回执，跟踪处理进度。取消后可查但不自动执行 |

**工具数量。** [LangChain 提供按状态和权限筛选工具的方法](https://docs.langchain.com/oss/python/langchain/context-engineering)，也有[额外调用模型选择工具的方式](https://docs.langchain.com/oss/python/langchain/middleware/built-in)。Valet 上次从 15 个定义减到 3 个，9 次配对试验的 Token 合计从 80,926 降到 30,963，实际通过数相同。三道题是事先知道所需工具的任务，速度没有稳定提升。可以先用[已有工具开关](../../../services/agent-api/src/agent_api/agent/loop.py#L392-L397)做项目默认配置，换新题验证是否漏工具，再决定是否增加自动选择。

**失败处理。** [Pydantic AI 的工具错误与重试](https://github.com/pydantic/pydantic-ai/blob/11efbf606e9767bda88e12c261997327b75e80f5/docs/tools-advanced.md#L625-L675)区分可纠正错误和明确失败。建议 Valet 遇到参数不合法时指出具体字段；遇到明确拒绝时停止该操作；遇到回执丢失时先查状态。三类错误的恢复方式不同。

## 5　建议的实施顺序和验收门槛

| 顺序 | 最小改动 | 什么时候算做完 |
| --- | --- | --- |
| ① 先保存补充要求 | 接收、保存、交给模型分开记录。前端能看到待处理要求 | 第 7 步、第 8 步、取消、重启和断线重发都不丢已接受的内容。同一请求重发只有一条。取消后不继续自动执行。明确改口时模型能看到最新要求 |
| ② 保护写操作 | 先检查同批重复，再保证写入有顺序，记录操作是否真正生效 | B01 仍可并行，B02 确认读到本次新内容，B03 重复写只发生一次，B04 拒绝零执行，B05 结果不明时不盲目重跑。保留跨轮重用编号的测试 |
| ③ 验收文件交付 | 针对精确复制和明确的文件清单增加可选验收，先复用已有文件与下载接口 | T11 两份各 12 字节，末尾换行保留。补测空文件、不同换行和中文。S02–S07 不能误报已交付，S10 能看出重复写。T01、T04 普通回答不受影响 |
| ④ 最后优化成本 | 从项目默认工具清单开始 | 用未参与筛选的新任务比较，记录漏选、补救、总费用和每次成功交付成本。成功率未降低再考虑推广 |

第一项可以单独交付。第二、三项共享写入证据，优先做能够复用的最少字段。暂不引入新的工作流服务，不提高全局步数来掩盖丢消息，也不强制所有工具排队。

## 调研边界

- Valet 使用主线导出副本和临时数据库。复跑的 6 个边界实验与上次原始记录一致。新增 18 次插话试验由 3 个时机、2 个版本、各 3 次组成。脚本只控制时间与模型动作，消息和工具走实际服务代码。
- 本地组件实测使用 LangGraph 1.2.24、langgraph-prebuilt 1.1.3、SQLite 检查点包 3.1.3、Deep Agents 0.7.43、langchain-core 1.8.5。只调用指定组件，未连接真实模型，也未进行全框架排名。重复编号由测试直接构造，读写测试刻意延迟写动作。恢复实验重新创建了图和数据库连接，未模拟机器断电。
- Pi 以 [v1.10.0](https://github.com/earendil-works/pi/releases/tag/v1.10.0) 为准，Pydantic AI 以 [v2.81.0](https://github.com/pydantic/pydantic-ai/releases/tag/v2.81.0) 为准，Codex 以 [640a5d9](https://github.com/openai/codex/commit/640a5d9e2442628656617620ff45059c2c2aacc2) 为准。以上三项核对官方源码及上游测试。Temporal、OpenAI Agents SDK 和 LangChain 的工具筛选以官方文档为准。没有在本地执行这些项目的完整上游测试。
