# 001 · 主分支合并记录

[交付流程](../README.md#按节点提交合并和回退) · [任务清单](tasks.md) · [功能验收](acceptance.md)

## 第一阶段

2026-12-13，`codex/shadcn-vue-ui` 的 9 个已有提交按依赖拆成 6 次合并。合并前的 `main` 为 `883a155`。表中标签指向合并后的版本，回退该节点时以第一父提交为基准。

| 节点 | 开发提交 | 主线合并提交 | 合并后标签 | 验证结果 |
| --- | --- | --- | --- | --- |
| 导航和管理页基础 | `7f95f92` | [`90e653b`](https://github.com/sunshine-lang/Valet/commit/90e653b33c4fd7557a2a6dd69f6d1d8e780eaf3c) | `sdd/001/base-navigation` | 前端 27 项，后端 328 项 |
| 聊天、审批和追踪基础 | `5176880` | [`82624e9`](https://github.com/sunshine-lang/Valet/commit/82624e91e5f79e0602ab79bf41981083e4021214) | `sdd/001/base-chat` | 前端 29 项 |
| T01–T02 布局、首页与导航 | `8e78a32`、`7ed75d9` | [`319b7f1`](https://github.com/sunshine-lang/Valet/commit/319b7f1e6f94215bae54997fc4a24db14718eaf7) | `sdd/001/t01-t02` | 前端 37 项 |
| T03–T04 设置、外观与快捷键 | `a59211c`、`e4e6ab8` | [`1fa6549`](https://github.com/sunshine-lang/Valet/commit/1fa6549d5be3e5784fd31b5c104d5b1d67e06e05) | `sdd/001/t03-t04` | 前端 46 项 |
| T05 后端连接与凭证 | `b91f28b` | [`1ca0a95`](https://github.com/sunshine-lang/Valet/commit/1ca0a9503647d569dae21f0c3880500d9a66b603) | `sdd/001/t05-api` | 前端 46 项，后端 347 项 |
| T05 前端配置、会话权限与验收资料 | `8655448`、`e0453ba` | [`acc9754`](https://github.com/sunshine-lang/Valet/commit/acc975409e45563ccf8f23526dc7a5ed5574c6ce) | `sdd/001/t05-web` | 前端 62 项，后端 347 项 |

每个节点都通过了前端生产构建及 Git 差异检查。运行后端测试的节点也通过了 Ruff。测试使用待合并文件的独立副本，后端禁用真实环境配置。此处的测试数量包含主线原有的审批、写入回执与失败恢复用例。浏览器实测和产品评审状态见功能验收记录。

合并时保留了主线按步骤审批、写入结果核对、仅补答和重新执行前确认。T01–T02 与 T03–T04 分别沿用原先的联合实现和验收边界。T05 的前端依赖后端，撤销时先退前端。

在临时 Git 索引里，从 `acc9754` 开始逆序应用每个合并相对第一父提交的反向差异。每一步均与对应父提交的文件树一致，最终还原到 `883a155` 的文件树 `a4e31c188347babd5a0f0a91f4bb03190cd928c7`。演练未改动主分支或运行数据。

## 第二阶段

各标签指向对应的独立合并提交。点开标签查看主线版本和父提交。

| 节点 | 实现提交 | 主线合并 | 合并后标签 | 验收 |
| --- | --- | --- | --- | --- |
| T06 会话草稿 | `4131bf0`、`8902781` | `98cc77e` | [sdd/001/t06](https://github.com/sunshine-lang/Valet/commit/98cc77e2293629d852337face564926344aee4ac) | [首发与恢复](evidence/t06/README.md) |
| T07 输入与发送 | `fb1859f` | `bf08e49` | [sdd/001/t07](https://github.com/sunshine-lang/Valet/commit/bf08e494bc4aba2c532ea28f3e982be6c8a5b7f4) | [前端 77 项与构建](evidence/t07/README.md) |
| T08 中途控制 | `740a815`、`d5fadb9`、`9361170` | `6b0eaf7` | [sdd/001/t08](https://github.com/sunshine-lang/Valet/commit/6b0eaf7f462610f17bf7cd89e501bf038a566740) | [前端 82 项、后端 353 项、构建与 Ruff](evidence/t08/README.md) |
| T09 消息与详情 | `6ef1b8d`、`7fb495c` | `sdd/001/t09^{commit}` | [sdd/001/t09](https://github.com/sunshine-lang/Valet/tree/sdd/001/t09) | [前端 89 项、构建与本地模型验证](evidence/t09/README.md) |

按 T09、T08、T07 的顺序撤销可回到 T06。第二阶段未新增数据库列。回退前须核对未结束的运行、待处理输入及待确认写入。已完成的文件写入不会随代码回退。

## 第三阶段

各标签指向对应的独立合并提交。点开标签查看主线版本和父提交。

| 节点 | 实现提交 | 主线合并 | 合并后标签 | 验收 |
| --- | --- | --- | --- | --- |
| T10 标签容器 | `75a8a30` | `sdd/001/t10^{commit}` | [sdd/001/t10](https://github.com/sunshine-lang/Valet/tree/sdd/001/t10) | [前端 98 项、构建与浏览器实测](evidence/t10/README.md) |
| T11 查找与访问边界 | `b221726`，复查修复 `ab26a50` | `sdd/001/t11^{commit}`，修复随后合入主线 | [sdd/001/t11](https://github.com/sunshine-lang/Valet/tree/sdd/001/t11) | [后端 364 项、Ruff、前端 98 项与构建回归](evidence/t11/README.md) |

T10 未改动后端、接口或数据库。标签、草稿和宽度只存在当前页面的内存里，回退不涉及服务端数据。需要回退时在最新主线按 `git revert -m 1 sdd/001/t10` 撤销，随后按 T09–T06 的顺序处理第二阶段节点。

T11 新增只读查找与目录枚举接口，未新增数据库列或迁移，也未改前端。审查发现的项目 `uploads/`、`outputs/` 与会话别名冲突由 `ab26a50` 修复，项目区路径统一为 `/workspace/...`；该修复保留原 T11 标签，不移动已发布回退点。回退时先撤销依赖它的 T12 页面接入，再按 `git revert -m 1 sdd/001/t11` 撤销。旧会话文件接口保持兼容；`.valet` 受限规则属于访问边界修复，如单独撤销须同步核对其他会话文件的可见性。
