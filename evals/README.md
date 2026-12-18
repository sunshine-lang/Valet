# 在 Valet 中复测一个 Agent 任务

[研究报告](../docs/spikes/001/README.md) · [原始题目](cases.jsonl) · [主循环](../services/agent-api/src/agent_api/agent/loop.py)

这套脚本只用于实验。所有任务使用合成数据，通过服务自己的 HTTP 接口运行。每次试验都创建临时工作区、SQLite 库和会话，结束后清理。不会启动网页服务或修改生产主循环。默认离线，只有指定 `--live` 才会请求百炼。

**编号提示**：本目录的 `T01`–`T12` 是**评测题目编号**，与 `docs/specs/001` 的规格开发任务 `T01`–`T18` 无关（「评测 T11」是原样复制两份文本，「规格 T11」是查找与访问边界）。新题目请用 `Q-xx` 前缀，完整对照见[核心名词与编号](../docs/CONCEPTS.md)。

## 先在本地复现

在仓库根目录使用 Python 3.12 和已有的后端依赖。以下命令面向 macOS 和 Linux。尚未安装依赖时先在 `services/agent-api` 运行 `uv sync --frozen`。

```sh
PY="$PWD/services/agent-api/.venv/bin/python"
OUT="$PWD/evals/results/local"
"$PY" evals/run.py --out "$OUT"
PYTHONPATH=services/agent-api/src:services/agent-api/tests \
  VALET_BOUNDARY_RESULTS="$OUT/boundaries.jsonl" \
  "$PY" -m pytest -q -rx evals/test_boundaries.py evals/test_evidence.py
"$PY" evals/compare.py "$OUT/runs.jsonl" > "$OUT/summary.json"
"$PY" evals/view.py "$OUT/runs.jsonl" "$OUT/explorer.html"
```

- S01–S11 使用预设的模型决策，真实调用工具和下载接口。故意写错、未写或重复写入应被验收程序识别。S08 检验预设纠错流程，不能代表模型的自主能力。
- B01–B06 在 [test_boundaries.py](test_boundaries.py) 中定义，需要暂停或改变执行时序。基线有 4 个已复现的风险，用 XFAIL 标出。每项实际值写入 `boundaries.jsonl`。可加 `--runxfail` 将它们当作普通失败查看。
- [test_evidence.py](test_evidence.py) 单独验证实验设计、判分和 T11 末尾换行正反例。不要把评测器测试通过的数量加到模型成功次数上。

## 再运行真实模型组

先核对当前工作区的 `services/agent-api/src` 与 `skills`。实验会向百炼发送合成题目、内置系统提示、技能说明、工具定义和本轮工具结果。使用干净的代码副本，不要把私有材料放进技能目录。设置 `DASHSCOPE_API_KEY` 或使用根目录 .env 中的同名配置，确认账号额度。模型固定为 `deepseek-v4.1-flash`，本次没有切换供应商、尝试真实命令或发送通知。

```sh
# 接上面的离线组，仅试一道题
"$PY" evals/run.py --live --groups baseline --cases T02 --repeat 1 --out "$OUT"

# 完整组，复用同一目录中已有的结果
"$PY" evals/run.py --live --groups real --repeat 3 --cost-limit 1.5 --out "$OUT"
"$PY" evals/audit.py "$OUT"
"$PY" evals/compare.py "$OUT/runs.jsonl" > "$OUT/summary.json"
"$PY" evals/view.py "$OUT/runs.jsonl" "$OUT/explorer.html"
```

完整组有 90 次任务试验，一次任务可能请求模型多次。费用按仓库价格表估算，每轮开始前检查累计值，不能保证供应商账单封顶。连续两次运行报错会暂停。复用结果目录会跳过已有的任务、组别与轮次组合。要重新采样请使用新目录。程序检查 Git 提交和题目、执行器、评分器的摘要，未提交的后端和技能修改需另行核对。

| 条件 | 题目 | 唯一主动变化 |
| --- | --- | --- |
| baseline | T01–T12 | 用户只提目标，展示全部 15 个工具定义 |
| named | T02、T05、T07、T08 | 用户点名工具，答案不变 |
| pool3 / pool8 | T02、T05、T10 | 只发送对应子集的工具定义 |
| desc_use / desc_boundary | T05、T07 | 分别在原有 read_file 说明末尾补充用途或边界 |
| write_hint | T11 | 补充末尾换行及读写字节核对提示，属于预跑后新增的探索性对照 |
| feedback_plain / feedback_detail / feedback_hint | H01 | 首轮统一注入不合法的起始行，替换真实模型第一次看到的反馈，比较下一步如何纠错 |

3 个工具为 calculator、read_file、write_file。8 个工具再加 ls、glob、grep、str_replace、read_skill。15 个定义与主线一致，实际允许执行的上限是这 8 个本地工具。命令、联网、进程和技能安装等不会真正运行。采用 ask 权限，遇到审批即停止，不自动同意。系统内置的文件指南和技能目录保持不变，可能提及当前未提供的工具。实验只用于可信的合成输入，不提供操作系统层隔离。

## 核对结果

每次运行有一个独立的 JSON 文件。只选取应用交给模型适配器的消息、工具定义、模型返回的文字与工具参数、用量、事件名和检查依据。省略密钥、请求头、模型推理内容和原始二进制数据。模型请求记录不是网络抓包。临时文件已清理，磁盘与下载内容留有 SHA-256 摘要。完整日志只写入被 Git 忽略的 `evals/results/`，分享前应再次检查。

- `grade.py` 先记录文件初始状态，再比较实际文件集合、写入回执、下载内容和预期值。这里的重复写入指工具名与完整参数相同的成功写入。这个规则仅适用于本题集，不能发现所有语义等价的重复操作。
- `audit.py` 复核完整 101 条记录的任务组合、工具定义、首批暴露范围、反馈干预、模型名称、读文件证据和输出摘要。最小离线组或只跑一部分题目时不用执行此命令。
- `compare.py` 只比较同一道题的同一轮次。首步选择检查工具名是否落在预设范围内，允许先定位文件。参数检查只表示格式合法。两者均不能代替任务验收。
- `view.py` 的 HTML 可离线打开。先筛 T11 看失败，再筛 T10 看读、算、写三步。边界实验和原型结果单独见研究报告。

## 临时原型复验

[dedup.patch](prototypes/dedup.patch) 和 [drain.patch](prototypes/drain.patch) 仅用于验证假设。前者按同一模型回复内的调用 ID 和原始参数去重，后者在达到步数上限时继续读取已排队的插话。都未合入主循环。以下命令只改由 Git 导出的临时副本。

```sh
ROOT="$PWD"
PY="$ROOT/services/agent-api/.venv/bin/python"
TMP="$(mktemp -d)"
git archive 3a45acf services/agent-api skills | tar -x -C "$TMP"
cp evals/test_boundaries.py "$TMP/"
(
  cd "$TMP" || exit 1
  export PYTHONPATH="$TMP/services/agent-api/src:$TMP/services/agent-api/tests"
  for mode in base dedup drain both; do
    case "$mode" in
      dedup|both) git apply "$ROOT/evals/prototypes/dedup.patch" || exit 1 ;;
      drain) git apply -R "$ROOT/evals/prototypes/dedup.patch" || exit 1
             git apply "$ROOT/evals/prototypes/drain.patch" || exit 1 ;;
    esac
    VALET_BOUNDARY_RESULTS="$TMP/$mode.jsonl" "$PY" -m pytest -q test_boundaries.py || exit 1
  done
  cd services/agent-api && "$PY" -m pytest -q
)
```
