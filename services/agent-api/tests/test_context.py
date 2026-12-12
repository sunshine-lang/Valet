import uuid

from agent_api.agent.context import select_history, to_llm_messages
from agent_api.llm import reasoning_params
from agent_api.models import Message


def test_reasoning_is_sent_back_with_tool_calls():
    session_id = uuid.uuid4()
    history = [
        Message(session_id=session_id, seq=1, role="user", content="现在北京天气怎么样"),
        Message(
            session_id=session_id,
            seq=2,
            role="assistant",
            content="",
            reasoning="需要调用天气工具",
            tool_calls=[{"id": "c1", "name": "get_weather", "arguments": "{}"}],
        ),
    ]
    messages = to_llm_messages("你是 Valet", history)
    assistant = messages[2]
    assert assistant["reasoning_content"] == "需要调用天气工具"
    assert messages[3]["role"] == "tool"


def test_prune_keeps_recent_messages_and_tool_pairs():
    session_id = uuid.uuid4()
    history = [
        Message(session_id=session_id, seq=1, role="user", content="旧" * 100),
        Message(
            session_id=session_id,
            seq=2,
            role="assistant",
            content="",
            tool_calls=[{"id": "c1", "name": "calculator", "arguments": "{}"}],
        ),
        Message(
            session_id=session_id,
            seq=3,
            role="tool",
            content="14",
            tool_call_id="c1",
            tool_name="calculator",
        ),
        Message(session_id=session_id, seq=4, role="user", content="新问题"),
    ]
    kept = select_history(history, budget_chars=20)
    assert kept.omitted_seq_ranges == [[1, 3]]
    assert [message.seq for message in kept.messages] == [4]
    wide = select_history(history, budget_chars=10_000)
    assert wide.omitted_seq_ranges == []
    assert [message.seq for message in wide.messages] == [1, 2, 3, 4]
    paired = select_history(history, budget_chars=80)
    assert paired.omitted_seq_ranges == [[1, 1]]
    assert [message.seq for message in paired.messages] == [2, 3, 4]


def test_reasoning_effort_maps_per_model_family():
    assert reasoning_params("deepseek-v4-flash-0731", "off") == {"enable_thinking": False}
    assert reasoning_params("deepseek-v4-flash-0731", "max")["reasoning_effort"] == "max"
    assert reasoning_params("qwen3.8-max-0902", "high")["reasoning_effort"] == "xhigh"
    assert reasoning_params("deepseek-v4.1-flash", "medium")["reasoning_effort"] == "high"


def test_pruning_keeps_parallel_results_and_replaces_task_on_new_user():
    def msg(seq, role, content="", **kwargs):
        return Message(seq=seq, role=role, content=content, **kwargs)

    def tool_call(call_id):
        return {"id": call_id, "name": "calculator", "arguments": "{}"}

    history = [
        msg(1, "user", "上一轮"),
        msg(2, "assistant", "已结束"),
        msg(3, "user", "这次的任务"),
        msg(4, "assistant", tool_calls=[tool_call("early")]),
        msg(5, "tool", "4", tool_call_id="early"),
        msg(6, "assistant", tool_calls=[tool_call("a"), tool_call("b")]),
        msg(7, "tool", "7", tool_call_id="b"),
        msg(8, "tool", "6", tool_call_id="a"),
    ]
    selection = select_history(history, budget_chars=1)
    assert [m.seq for m in selection.messages] == [3, 6, 7, 8]
    assert selection.omitted_seq_ranges == [[1, 2], [4, 5]]
    outbound = to_llm_messages("测试", selection.messages)
    assert [m["tool_call_id"] for m in outbound if m["role"] == "tool"] == ["b", "a"]

    pending = [*history, msg(9, "assistant", tool_calls=[tool_call("waiting")])]
    unfinished = select_history(pending, budget_chars=1)
    assert [m.seq for m in unfinished.messages] == [3, 6, 7, 8, 9]
    assert to_llm_messages("测试", unfinished.messages)[-1]["tool_call_id"] == "waiting"

    steered = select_history([*history, msg(9, "user", "新")], budget_chars=1)
    assert [m.seq for m in steered.messages] == [9]
    assert steered.omitted_seq_ranges == [[1, 8]] and steered.over_budget_chars == 0
