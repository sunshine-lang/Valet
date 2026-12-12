"""同一条模型回复里的调用编号必须能唯一对应工具、参数和回执。"""

import json
from collections import Counter
from typing import Any

from agent_api.llm import ToolCall
from agent_api.tools import ToolRegistry


class ToolCallConflict(Exception):
    pass


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # json.loads 默认只保留最后一个同名字段，不能用这个结果判断两次写入相同。
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("工具参数存在重复字段")
    return fields


def _arguments(call: ToolCall, registry: ToolRegistry) -> str:
    tool = registry.get(call.name)
    if tool is None:
        raise ToolCallConflict("重复编号指向未知工具，已停止本批操作")
    try:
        raw = json.loads(call.arguments, object_pairs_hook=_unique_fields)
        args = tool.Args.model_validate(raw).model_dump()
        if not isinstance(raw, dict) or not isinstance(args, dict) or raw.keys() - args.keys():
            raise ValueError("存在无法比较的参数")
        # 按实际执行参数（含默认值）比较。只排序字段，不改正文、路径或数组顺序。
        return json.dumps(args, sort_keys=True, allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ToolCallConflict("无法核对重复编号的工具参数，已停止本批操作") from exc


def normalize_calls(calls: list[ToolCall], registry: ToolRegistry) -> list[ToolCall]:
    """在执行和审批前检查完整批次，保留首次出现的调用，不修改原始追踪。"""
    counts = Counter(call.id for call in calls)
    seen: dict[str, tuple[str, str]] = {}
    result = []
    for call in calls:
        if counts[call.id] > 1:
            if not call.id.strip():
                raise ToolCallConflict("工具调用编号为空，已停止本批操作")
            signature = (call.name, _arguments(call, registry))
            if call.id in seen:
                if seen[call.id] != signature:
                    raise ToolCallConflict("同一编号对应不同的工具或参数，已停止本批操作")
                continue
            seen[call.id] = signature
        result.append(call)
    return result
