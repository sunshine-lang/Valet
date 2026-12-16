"""把一次实验的 JSONL 转为可离线查看的 HTML。用法见 --help。"""

import argparse
import json
import re
from collections import defaultdict
from html import escape
from pathlib import Path

GROUPS = {
    "baseline": "基线", "named": "指定工具", "pool3": "3 个工具", "pool8": "8 个工具",
    "write_hint": "写入时提示核对字节", "desc_use": "描述用途", "desc_boundary": "描述使用边界", "feedback_plain": "简单反馈",
    "feedback_detail": "详细反馈", "feedback_hint": "反馈含提示", "script": "脚本对照",
}
SOURCES = {"live": "真实模型", "script": "脚本模型", "hybrid": "脚本首轮 + 实模续答"}
STOPS = {
    "final_answer": "模型给出最终回答", "max_steps": "达到步数上限",
    "consecutive_tool_failures": "工具连续失败", "confirmation_required": "等待审批",
    "stream_idle": "模型长时间无输出", "run_timeout": "达到运行时限",
    "error": "运行出错", "user_cancelled": "用户取消",
}
SECRET = re.compile(r"(^key|apikey|accesskey|privatekey|secret|secretkey|password|passwd|credentials?|"
                    r"authorization|token|密钥|密码|口令)$")
HIDDEN = re.compile(r"system(prompt|message|instruction)?s?$|reasoning|thinking|chainofthought|系统提示|推理过程")


def scrub(obj):
    """作为 object_hook 逐层检查，连不展示的字段也要检查。"""
    result = {}
    for key, value in obj.items():
        name = re.sub(r"[\W_]", "", key.casefold())
        if SECRET.search(name):
            raise ValueError("发现密钥字段，已拒绝生成报告。请先清理输入。")
        if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(value, object_hook=scrub)
                if parsed != json.loads(value):
                    value = json.dumps(parsed, ensure_ascii=False)
            except json.JSONDecodeError:
                pass
        if not HIDDEN.search(name):
            result[key] = value
    return result


def read(path):
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line, object_hook=scrub)
            except json.JSONDecodeError:
                raise ValueError(f"第 {number} 行 JSON 无效。") from None
            if not isinstance(row, dict):
                raise TypeError(f"第 {number} 行应为一条记录。")
            yield row


def show(value):
    if value is None or value == "":
        return "—"
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, indent=2)
    return escape(value)


def verdict(value):
    return "通过" if value is True else "未通过" if value is False else "未判定"


def ratio(rows, key):
    known = [r[key] for r in rows if isinstance(r.get(key), bool)]
    return f"{sum(known)} / {len(known)}" if known else "—"


def label(key, value):
    if key == "source":
        return SOURCES.get(value, show(value))
    if key == "group" and value in GROUPS:
        return f"{GROUPS[value]} · {value}"
    return show(value)


def record(r, tags):
    attrs = " ".join(f'data-{k}="{v}"' for k, v in tags.items())
    tools = [t for t in r.get("tools") or [] if isinstance(t, dict)]
    path = " → ".join(show(t.get("name")) for t in tools)
    trial = f' · 第 {show(r["trial"])} 次' if r.get("trial") is not None else ""
    title = f'{tags["case"]}{trial}　{tags["source"]} / {tags["group"]}'
    parts = [f'<details {attrs}><summary>{title}<b>{tags["result"]}</b>',
             f'<small>{tags["model"]}　{path or "无工具记录"}</small></summary><section>']
    if r.get("prompt"):
        parts.append(f'<h3>任务输入</h3><pre>{show(r["prompt"])}</pre>')
    for i, t in enumerate(tools, 1):
        parts.append(f'<h3>{i}. {show(t.get("name"))} · {show(t.get("status"))}</h3>'
                     f'<div class="pair"><div>参数<pre>{show(t.get("args"))}</pre></div>'
                     f'<div>工具返回<pre>{show(t.get("output"))}</pre></div></div>')
    if r.get("guardrails"):
        parts.append(f'<h3>权限或停止检查</h3><pre>{show(r["guardrails"])}</pre>')
    if r.get("evidence"):
        parts.append(f'<h3>文件核对</h3><pre>{show(r["evidence"])}</pre>')
    if r.get("answer"):
        answer = re.sub(r"(?is)<think>.*?(?:</think>|$)", "", str(r["answer"]))
        parts.append(f'<h3>最终回答</h3><pre>{show(answer)}</pre>')
    if r.get("stop"):
        stop = show(r["stop"])
        parts.append(f'<span>停止原因　{STOPS.get(stop, "")} ({stop})</span>')
    fields = {"status": "运行状态", "tool_count": "可选工具数", "calls": "模型调用次数",
              "tokens": "Token", "ms": "耗时（毫秒）", "cost": "费用估算（元）", "run_id": "运行 ID"}
    parts.extend(f'<span>{name}　{show(r[k])}</span>' for k, name in fields.items() if r.get(k) is not None)
    parts.append(f'<h3>独立验收 · {tags["result"]}</h3>')
    for k, name in [("selection", "首轮工具在预期范围内"), ("first_args", "首轮参数格式")]:
        if isinstance(r.get(k), bool):
            parts.append(f'<span>{name}　{verdict(r[k])}</span>')
    if isinstance(r.get("checks"), dict):
        parts.extend(f'<p>{verdict(v)}　{show(k)}</p>' for k, v in r["checks"].items())
    return "".join(parts) + "</section></details>"


def overview(rows):
    base = [r for r in rows if r.get("group") == "baseline" and r.get("source") == "live"]
    if not base:
        return ""
    pairs = {}
    groups = {"baseline": 15, "pool8": 8, "pool3": 3}
    for group in groups:
        pairs[group] = {(r["case"], r["trial"]): r for r in rows
                        if r.get("group") == group and r.get("case") in ("T02", "T05", "T10")}
    common = set.intersection(*(set(v) for v in pairs.values()))
    html = ['<div class="metrics">']
    for name, score in [
        ("首步选择符合预期", ratio(base, "selection")),
        ("系统标记完成", f'{sum(r.get("status") == "completed" for r in base)} / {len(base)}'),
        ("实际结果通过验收", ratio(base, "passed")),
    ]:
        html.append(f'<div><small>基础任务 · {name}</small><strong>{score}</strong></div>')
    html.append("</div>")
    if common:
        totals = {g: sum(pairs[g][k]["tokens"] for k in common) for g in groups}
        html.append('<h2>同样的任务，提供多少个工具更省？</h2>'
                    f'<p>仅比较三组都跑过的 {len(common)} 次任务，横条显示合计 Token，越短消耗越少。</p>')
        for g, count in groups.items():
            passed = sum(pairs[g][k]["passed"] for k in common)
            width = 100 * totals[g] / max(1, max(totals.values()))
            html.append(f'<div class="bar"><label>{count} 个工具</label><i><em style="width:{width:.1f}%"></em></i>'
                        f'<small>{totals[g]:,}　通过 {passed}/{len(common)}</small></div>')
    return "".join(html)


def page(rows):
    parts = [HEAD, overview(rows), f'<h2>{len(rows)} 条实验记录　按来源和实验条件分组</h2>',
             '<p>以独立验收为准。各列显示通过数 / 可判定数，缺失数据不计入分母。',
             '首步只核对工具名，参数只检查格式。混合组的第一步由脚本故意传错，页面中的工具回执为原始版本，三组只替换模型首次看到的错误提示。请按组看结果，不要把故障实验当作日常成功率。</p>',
             '<div class="wide"><table><thead><tr><th>来源</th><th>组别</th><th>模型</th>',
             '<th>记录数</th><th>独立验收</th><th>首步选择</th><th>参数格式</th></tr></thead><tbody>']
    buckets = defaultdict(list)
    filters = {"case": "任务", "source": "来源", "group": "组别", "result": "验收"}
    options = {k: set() for k in filters}
    cards = []
    for r in sorted(rows, key=lambda r: (r.get("group") != "baseline", str(r.get("case")), str(r.get("group")), str(r.get("trial")))):
        tags = {k: label(k, r.get(k)) for k in ("case", "source", "group")}
        tags["model"] = "预设回复" if r.get("source") == "script" else show(r.get("model"))
        tags["result"] = verdict(r.get("passed"))
        for k in filters:
            options[k].add(tags[k])
        buckets[tags["source"], tags["group"], tags["model"]].append(r)
        cards.append(record(r, tags))
    for key, group in sorted(buckets.items()):
        cells = [*key, str(len(group)), *(ratio(group, k) for k in ("passed", "selection", "first_args"))]
        parts.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    parts.append('</tbody></table></div><h2>逐次查看　<output></output></h2><form>')
    for k, name in filters.items():
        parts.append(f'<label>{name}<select name="{k}"><option value="">全部</option>')
        parts.extend(f'<option value="{v}">{v}</option>' for v in sorted(options[k]))
        parts.append("</select></label>")
    return "".join([*parts, '<button type="reset">重置</button></form>', *cards, FOOT])


HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Valet · 工具调用实验记录</title><style>
*{box-sizing:border-box}body{margin:0 auto;max-width:1100px;padding:4vw;color:#183437;background:#f5f7f6;font:15px/1.6 system-ui,sans-serif}
h1,h2,h3{margin:1.4em 0 .5em;line-height:1.35}h1{font-size:28px;margin-top:0}h2{font-size:19px}h3{font-size:16px}
small,span,p{color:#485d62}small{display:block;font-size:14px;margin-top:5px}span{display:inline-block;margin-right:1.4em}
.wide{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;background:white}
th,td{padding:10px;text-align:left;border-bottom:1px solid #dae4e2}th{color:white;background:#204646}
form{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin:18px 0}label{max-width:100%}
select,button{display:block;max-width:100%;font:inherit;padding:6px 10px;border:1px solid #a3b6b5;border-radius:6px;background:white;color:inherit;cursor:pointer}
details{border:1px solid #d6e2df;background:white;border-radius:8px;margin:10px 0;overflow-wrap:anywhere}
summary,section{padding:16px}summary{cursor:pointer;font-weight:600}section{border-top:1px solid #dae4e2}section h3:first-child{margin-top:0}
b{float:right;color:#55656a}[data-result="通过"] b{color:#006954}[data-result="未通过"] b{color:#a23818}
pre{white-space:pre-wrap;background:#f2f5f4;padding:12px;border-radius:6px;margin:6px 0 14px;font:14px/1.6 monospace}
.pair{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr))}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.metrics div{background:white;border:1px solid #d6e2df;padding:15px 21px;border-radius:10px}
.metrics strong{font-size:32px;letter-spacing:-1px}.metrics div:last-child{border-top:3px solid #b55729}
.bar{display:grid;grid-template-columns:74px 1fr 146px;gap:10px;align-items:center;margin:9px 0}
.bar small{margin:0;text-align:right}.bar i,.bar em{display:block;background:#dee8e6;border-radius:4px;height:18px}
.bar em{background:#197869} .bar label{font-weight:500}
</style><body><small>VALET　/　SPIKE-001</small><h1>工具调用实验记录</h1>"""
FOOT = """<script>
const form=document.querySelector('form'), rows=document.querySelectorAll('details');
function filter(){
  const choices=[...new FormData(form)]; let count=0;
  for(const row of rows){
    row.hidden=choices.some(([k,v])=>v && row.dataset[k]!==v);
    if(!row.hidden) count++;
  }
  document.querySelector('output').textContent=count+' 条';
}
form.onchange=filter; form.onreset=()=>setTimeout(filter,0); filter();
</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, metavar="INPUT.jsonl")
    parser.add_argument("output", type=Path, metavar="OUTPUT.html")
    args = parser.parse_args()
    try:
        if args.input.resolve() == args.output.resolve():
            raise ValueError("输入和输出文件不能相同。")
        args.output.write_text(page(list(read(args.input))), encoding="utf-8")
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
