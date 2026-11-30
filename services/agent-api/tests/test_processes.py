import asyncio
import shlex
import sys
import uuid

import pytest

from agent_api.agent.guardrails import Guardrails
from agent_api.tools import ToolContext, ToolError
from agent_api.tools.processes import ExecCommand, Process, ProcessManager
from agent_api.workspace import Workspace


def python_command(source):
    return shlex.join([sys.executable, "-u", "-c", source])


@pytest.fixture
async def process_context(tmp_path):
    manager = ProcessManager()
    session_id = uuid.uuid4()
    ctx = ToolContext(
        session_id, uuid.uuid4(), workspace=Workspace.open(tmp_path, session_id), processes=manager
    )
    try:
        yield ctx
    finally:
        await manager.close()


async def execute(ctx, source, **kwargs):
    return await ExecCommand().run(ExecCommand.Args(command=python_command(source), **kwargs), ctx)


async def test_exit_code_stdout_stderr_cwd_and_environment(process_context, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-only-key")
    result = await execute(
        process_context,
        (
            "import os,sys; print('中文'); print(os.getcwd()); "
            "print('DASHSCOPE_API_KEY' in os.environ); "
            "print('error detail',file=sys.stderr); sys.exit(7)"
        ),
        cwd="/outputs",
    )
    assert result["status"] == "completed" and result["exit_code"] == 7
    assert "中文" in result["stdout"] and "False" in result["stdout"]
    assert str(process_context.workspace.outputs) in result["stdout"]
    assert result["stderr"] == "error detail\n"


async def test_background_input_output_and_cross_session_access(process_context):
    started = await execute(
        process_context, "print('ready'); print('got:'+input())", yield_time_ms=1
    )
    assert started["status"] == "running"
    output = await Process().run(
        Process.Args(
            process_id=started["process_id"],
            action="write",
            input="hello\n",
            stdout_offset=started["stdout_next_offset"],
        ),
        process_context,
    )
    assert output["status"] == "completed" and output["exit_code"] == 0
    assert started["stdout"] + output["stdout"] == "ready\ngot:hello\n"
    other = ToolContext(uuid.uuid4(), uuid.uuid4(), processes=process_context.processes)
    with pytest.raises(ToolError, match="不属于"):
        await Process().run(Process.Args(process_id=started["process_id"]), other)


async def test_output_pages_have_no_duplicate_or_missing_characters(process_context):
    result = await execute(process_context, "print('中文abc'*40, end='')", max_output_chars=7)
    parts = [result["stdout"]]
    while result["stdout_has_more"]:
        result = await Process().run(
            Process.Args(
                process_id=result["process_id"],
                stdout_offset=result["stdout_next_offset"],
                max_output_chars=7,
            ),
            process_context,
        )
        parts.append(result["stdout"])
    assert "".join(parts) == "中文abc" * 40


async def test_output_buffer_is_bounded_and_loss_reported(process_context):
    result = await execute(process_context, "print('x'*300000,end='')", max_output_chars=50000)
    assert result["stdout_discarded"]
    assert result["stdout_start_offset"] == 100000
    assert len(result["stdout"]) == 50000


async def test_timeout_terminates_process(process_context):
    result = await execute(process_context, "import time; time.sleep(30)", timeout_s=0.1)
    assert result["status"] == "timed_out"
    assert result["exit_code"] is not None and result["exit_code"] < 0


async def test_cancelling_exec_cleans_up_process(process_context, monkeypatch):
    manager = process_context.processes
    started = asyncio.Event()
    original_start = manager.start

    async def start(*args, **kwargs):
        item = await original_start(*args, **kwargs)
        started.set()
        return item

    monkeypatch.setattr(manager, "start", start)
    task = asyncio.create_task(
        execute(process_context, "import time; time.sleep(30)", yield_time_ms=10000)
    )
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert all(
        item.done.is_set() and item.process.returncode is not None
        for item in manager._records.values()
    )


async def test_terminate_kills_descendant_process_group(process_context):
    marker = process_context.workspace.root / "should-not-exist"
    child = (
        "import signal,time,pathlib; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        f"time.sleep(1.2); pathlib.Path({str(marker)!r}).write_text('leaked')"
    )
    source = (
        "import subprocess,sys,signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        f"subprocess.Popen([sys.executable,'-c',{child!r}]); print('started'); time.sleep(30)"
    )
    started = await execute(process_context, source, yield_time_ms=100)
    result = await Process().run(
        Process.Args(process_id=started["process_id"], action="terminate"), process_context
    )
    assert result["status"] == "terminated" and result["exit_code"] < 0
    await asyncio.sleep(0.8)
    assert not marker.exists()


def test_command_permissions_and_read_only_process_actions(process_context):
    guard = Guardrails(["exec_command", "process"])
    args = ExecCommand.Args(command="pwd")
    assert guard.before_tool_call(ExecCommand(), args, process_context).action == "confirm"
    guard.grants.add("command")
    assert guard.before_tool_call(ExecCommand(), args, process_context).action == "allow"
    guard.grants.clear()
    for action in ("read", "wait", "terminate"):
        args = Process.Args(process_id="owned", action=action)
        assert guard.before_tool_call(Process(), args, process_context).action == "allow"
    args = Process.Args(process_id="owned", action="write", input="x")
    assert guard.before_tool_call(Process(), args, process_context).action == "confirm"
    outside = guard.before_tool_call(
        ExecCommand(), ExecCommand.Args(command="pwd", cwd="/tmp"), process_context
    )
    assert outside.outside and outside.action == "confirm"


async def test_session_cleanup_invalidates_handles(process_context):
    result = await execute(process_context, "import time; time.sleep(30)", yield_time_ms=0)
    manager = process_context.processes
    record = manager.get(result["process_id"], process_context.session_id)
    await manager.stop_session(process_context.session_id)
    assert record.done.is_set() and record.process.returncode is not None
    with pytest.raises(ToolError, match="不存在"):
        manager.get(result["process_id"], process_context.session_id)
