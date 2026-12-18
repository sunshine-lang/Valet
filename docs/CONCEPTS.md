# Valet 核心名词与编号

接手第一站。代码里遇到名词或编号拿不准，以这份表为准；它与历史材料冲突时，历史材料标注「历史快照」，不改原始数据。

## 八个核心名词

| 名词 | 一句话 | 代码位置 |
| --- | --- | --- |
| **Session（会话）** | 一个聊天窗口，装着多条消息和多次运行 | `models.py` · `chat_sessions` |
| **Run（运行）** | 用户点一次发送后，AI 从思考到停下来的一整轮 | `models.py` · `runs` |
| **Step（步骤）** | 运行里的一次模型请求或一次工具执行 | `models.py` · `steps` |
| **Message（消息）** | 对话中的一条内容，含用户、AI 与工具结果 | `models.py` · `messages` |
| **InputReceipt（收件记录）** | 运行中用户补发要求的凭据，用于重试去重和重启恢复 | `models.py` · `chat_inputs`；`agent/inbox.py` |
| **WriteReceipt（写入回执）** | 文件写入的凭证，记录写了什么、当时版本、后来是否被改 | `agent/writes.py` · `list_write_receipts`，沿用步骤表 |
| **Delivery（交付）** | 用户最终拿到的可下载文件，以及对它是否合格的核对 | 见下方「交付一词的边界」 |
| **Workspace（工作区）** | AI 能读写的文件范围，分三个区：`/workspace`（项目文件）、`/uploads`（会话附件）、`/outputs`（会话产物） | `workspace.py` · `Workspace`；`file_lookup.py` |

用语约定：文件写入凭证统一叫「写入回执」，不再混用「凭证 / 记录 / receipt」；用户拿到的结果统一叫「交付」，不再叫「交付物 / 成果 / 产出」。「回执」只用于写入，「收件记录」只用于用户补发的要求。

### 交付一词的边界

主线目前没有独立的 Delivery 数据模型：可下载文件放在当前会话的 `/outputs/`，核对依据是 `write_receipts` 和下载接口 `/api/sessions/{id}/files/content`。`codex/p0-03-delivery` 分支正在引入 `delivery` 清单、`deliveries` 与版本化下载，尚未合入主线，属于进行中的设计。

历史代码里还有一个例外：`test_message_delivery.py` 与 `agent/inbox.py` 中的 delivery 指「用户补充要求送达模型」，属消息投递，与文件交付无关。涉及这类代码时写「插话送达」，不要简称「交付」。

## 编号对照

| 前缀 | 含义 | 出现位置 | 能否改 |
| --- | --- | --- | --- |
| `R01`–`R22` | 需求编号 | `docs/specs/001-valet-workspace/spec.md` | 不能改，回退依赖 |
| `A01`–`A22` | 验收用例 | `docs/specs/001-valet-workspace/acceptance.md` | 不能改，回退依赖 |
| `T01`–`T18` | **规格开发任务** | `tasks.md`、13 个 `sdd/001/*` 标签 | 不能改，回退依赖 |
| `T01`–`T12` | **评测基础题**（历史） | `evals/cases.jsonl`、`docs/spikes/001` | 历史数据，不重编 |
| `S01`–`S11` | 评测脚本场景 | `evals/cases.jsonl` | 历史数据，不重编 |
| `B01`–`B06` | 评测时序边界 | `evals/test_boundaries.py` | 历史数据，不重编 |
| `H01` | 评测纠错注入组 | `evals/cases.jsonl` | 历史数据，不重编 |
| `E01`–`E20` | P0-03 交付核对案例 | `docs/spikes/001/P0-03-delivery-verification.md` | 历史数据，不重编 |
| `P0-01`–`P0-03` | 研究课题 | `docs/spikes/001/` | 不再新增，新课题另立编号 |

**最容易踩的坑**：`T11` 在规格里是「T11 查找与访问边界」开发任务，在评测里是「原样复制两个文本并保留换行」题目，两者毫无关系。

## 从今天起的约定

1. 引用任务或题目时写全「规格 T11」「评测 T11」，不裸写 `T11`。
2. 新评测题目一律用 `Q-xx` 前缀（`E-xx` 已被 P0-03 案例占用），不要复用 `T/S/B/H/E` 前缀。
3. 历史编号不重编：`evals/results/` 的运行结果、`docs/spikes/001/summary.json` 与研究报告表格都绑定原编号，改号会毁掉可复现性。
4. 规格编号 `R/A/T` 与 `sdd/001/*` 标签只能加索引，不能改编号或重新打标签。
