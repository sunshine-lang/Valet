"""主机命令执行与会话所属的有界进程记录。当前不提供沙箱。"""

import asyncio
import codecs
import contextlib
import os
import signal
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from agent_api.tools.base import Tool, ToolContext, ToolError
from agent_api.tools.files import _workspace
from agent_api.workspace import WorkspaceError

MAX_BUFFER_CHARS = 200000
MAX_PROCESSES = 64
_ENV_NAMES = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "TERM",
        "TMPDIR",
        "TMP",
        "TEMP",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    }
)


@dataclass
class _Output:
    text: str = ""
    total: int = 0

    def append(self, text: str) -> None:
        self.total += len(text)
        self.text = (self.text + text)[-MAX_BUFFER_CHARS:]

    def read(self, offset: int, limit: int) -> dict[str, Any]:
        if offset > self.total:
            raise ToolError("输出 offset 超过已有字符数，请使用上次返回的 next_offset")
        retained = self.total - len(self.text)
        start = max(offset, retained)
        content = self.text[start - retained : start - retained + limit]
        end = start + len(content)
        return {
            "content": content,
            "start_offset": start,
            "next_offset": end,
            "discarded": offset < retained,
            "has_more": end < self.total,
        }


@dataclass
class _Process:
    id: str
    session_id: uuid.UUID
    run_id: uuid.UUID
    process: asyncio.subprocess.Process
    cwd: str
    stdout: _Output = field(default_factory=_Output)
    stderr: _Output = field(default_factory=_Output)
    started: float = field(default_factory=time.monotonic)
    ended: float | None = None
    status: str = "running"
    done: asyncio.Event = field(default_factory=asyncio.Event)
    stop_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    monitor: asyncio.Task | None = None


class ProcessManager:
    def __init__(self) -> None:
        self._records: dict[str, _Process] = {}
        self._start_lock = asyncio.Lock()

    async def start(
        self, command: str, cwd: Path, session_id: uuid.UUID, run_id: uuid.UUID, timeout_s: float
    ) -> _Process:
        async with self._start_lock:
            return await self._start(command, cwd, session_id, run_id, timeout_s)

    async def _start(
        self, command: str, cwd: Path, session_id: uuid.UUID, run_id: uuid.UUID, timeout_s: float
    ) -> _Process:
        if os.name != "posix":
            raise ToolError("当前命令执行支持 macOS/Linux")
        running = [item for item in self._records.values() if not item.done.is_set()]
        if sum(item.session_id == session_id for item in running) >= 8:
            raise ToolError("当前会话已有 8 个运行中的进程，请先停止或等待现有任务")
        for key, item in list(self._records.items()):
            if len(self._records) < MAX_PROCESSES:
                break
            if item.done.is_set():
                del self._records[key]
        if len(self._records) >= MAX_PROCESSES:
            raise ToolError("运行中的进程过多，请稍后再试")
        env = {
            name: value
            for name, value in os.environ.items()
            if name in _ENV_NAMES or name.startswith("LC_")
        }
        env["PYTHONUNBUFFERED"] = "1"
        spawning = asyncio.create_task(
            asyncio.create_subprocess_exec(
                "/bin/sh",
                "-c",
                command,
                cwd=cwd,
                env=env,
                start_new_session=True,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        )
        cancelled = False
        try:
            try:
                process = await asyncio.shield(spawning)
            except asyncio.CancelledError:
                cancelled = True
                process = await spawning
        except OSError as error:
            raise ToolError(f"无法启动命令：{error.strerror}") from error
        item = _Process(uuid.uuid4().hex, session_id, run_id, process, str(cwd))
        self._records[item.id] = item
        item.monitor = asyncio.create_task(self._monitor(item, timeout_s))
        if cancelled:
            await self.stop(item)
            raise asyncio.CancelledError
        return item

    def get(self, process_id: str, session_id: uuid.UUID) -> _Process:
        item = self._records.get(process_id)
        if item is None or item.session_id != session_id:
            raise ToolError("进程不存在或不属于当前会话；后端重启后旧进程句柄失效")
        return item

    async def _monitor(self, item: _Process, timeout_s: float) -> None:
        async def drain(stream, output):
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            while data := await stream.read(8192):
                output.append(decoder.decode(data))
            output.append(decoder.decode(b"", final=True))

        readers = [
            asyncio.create_task(drain(item.process.stdout, item.stdout)),
            asyncio.create_task(drain(item.process.stderr, item.stderr)),
        ]
        try:
            try:
                await asyncio.wait_for(asyncio.shield(item.process.wait()), timeout_s)
            except TimeoutError:
                await self._signal_stop(item, "timed_out")
                await item.process.wait()
            await asyncio.gather(*readers)
            if item.status == "running":
                item.status = "completed"
        finally:
            if item.process.stdin:
                item.process.stdin.close()
            item.ended = time.monotonic()
            item.done.set()

    async def _signal_stop(self, item: _Process, status: str) -> None:
        async with item.stop_lock:
            if item.done.is_set():
                return
            if item.status == "running":
                item.status = status
            with contextlib.suppress(ProcessLookupError):
                os.killpg(item.process.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(asyncio.shield(item.process.wait()), 0.5)
            except TimeoutError:
                pass
            # shell 已退出时，同进程组里仍可能有忽略 SIGTERM 的后代。
            with contextlib.suppress(ProcessLookupError):
                os.killpg(item.process.pid, signal.SIGKILL)

    async def stop(self, item: _Process) -> None:
        if not item.done.is_set():
            await self._signal_stop(item, "terminated")
            await item.done.wait()

    async def stop_run(self, run_id: uuid.UUID) -> None:
        await asyncio.gather(
            *(self.stop(item) for item in self._records.values() if item.run_id == run_id)
        )

    async def stop_session(self, session_id: uuid.UUID) -> None:
        await asyncio.gather(
            *(self.stop(item) for item in self._records.values() if item.session_id == session_id)
        )
        self._records = {
            key: item for key, item in self._records.items() if item.session_id != session_id
        }

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(item) for item in self._records.values()))
        await asyncio.gather(
            *(item.monitor for item in self._records.values() if item.monitor is not None)
        )
        self._records.clear()

    async def result(
        self,
        item: _Process,
        yield_time_ms: int,
        stdout_offset: int,
        stderr_offset: int,
        max_output_chars: int,
    ) -> dict[str, Any]:
        if yield_time_ms and not item.done.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(item.done.wait(), yield_time_ms / 1000)
        out = item.stdout.read(stdout_offset, max_output_chars)
        err = item.stderr.read(stderr_offset, max_output_chars)
        return {
            "process_id": item.id,
            "status": item.status,
            "cwd": item.cwd,
            "exit_code": item.process.returncode if item.done.is_set() else None,
            "duration_ms": int(((item.ended or time.monotonic()) - item.started) * 1000),
            **{f"stdout_{key}": value for key, value in out.items() if key != "content"},
            **{f"stderr_{key}": value for key, value in err.items() if key != "content"},
            "stdout": out["content"],
            "stderr": err["content"],
        }


def _manager(ctx: ToolContext) -> ProcessManager:
    if not isinstance(ctx.processes, ProcessManager):
        raise ToolError("当前执行环境没有进程管理器")
    return ctx.processes


class ExecCommand(Tool):
    name = "exec_command"
    description = (
        "在后端主机上用 /bin/sh 执行命令，当前没有沙箱。cwd 默认为项目根。"
        "短任务返回退出码和输出，长任务返回 process_id，用 process 继续读取、输入或停止。"
        "timeout_s 到期会终止进程组。每路输出用 next_offset 续读；不支持终端 TTY。"
    )
    probes = "命令执行"
    permission = "command"
    timeout_s = 15.0

    class Args(BaseModel):
        command: str = Field(..., min_length=1, max_length=20000)
        cwd: str = Field("/", description="工作目录，项目相对路径或 /outputs 等虚拟目录")
        yield_time_ms: int = Field(1000, ge=0, le=10000)
        timeout_s: float = Field(300, ge=0.1, le=3600)
        max_output_chars: int = Field(12000, ge=1, le=50000, description="每路输出字符上限")

    async def run(self, args: Args, ctx: ToolContext) -> dict[str, Any]:
        manager = _manager(ctx)
        try:
            located = _workspace(ctx)._checked(args.cwd, write=False)
            if not located.path.is_dir():
                raise ToolError("cwd 必须是存在的目录")
        except WorkspaceError as error:
            raise ToolError(str(error)) from error
        item = await manager.start(
            args.command, located.path, ctx.session_id, ctx.run_id, args.timeout_s
        )
        try:
            return await manager.result(item, args.yield_time_ms, 0, 0, args.max_output_chars)
        except asyncio.CancelledError:
            await manager.stop(item)
            raise


class Process(Tool):
    name = "process"
    description = (
        "管理 exec_command 返回的本会话进程。read 读取输出，wait 等待，write 写入 stdin，"
        "terminate 停止进程组。stdout_offset/stderr_offset 传上次 next_offset 获取增量。"
        "close_stdin 可发送 EOF；后端重启后句柄失效。"
    )
    probes = "进程管理"
    permission = "command"
    timeout_s = 15.0

    class Args(BaseModel):
        process_id: str = Field(..., min_length=1, max_length=64)
        action: Literal["read", "wait", "write", "terminate"] = "read"
        input: str = Field(
            "", max_length=10000, description="write 时写入的完整文本，换行需显式传入"
        )
        close_stdin: bool = False
        stdout_offset: int = Field(0, ge=0)
        stderr_offset: int = Field(0, ge=0)
        yield_time_ms: int = Field(1000, ge=0, le=10000)
        max_output_chars: int = Field(12000, ge=1, le=50000)

        @model_validator(mode="after")
        def validate_input(self):
            if self.action != "write" and (self.input or self.close_stdin):
                raise ValueError("只有 write 操作可以传 input 或 close_stdin")
            return self

    async def run(self, args: Args, ctx: ToolContext) -> dict[str, Any]:
        manager = _manager(ctx)
        item = manager.get(args.process_id, ctx.session_id)
        if args.action == "terminate":
            await manager.stop(item)
        elif args.action == "write":
            stream = item.process.stdin
            if item.done.is_set() or stream is None or stream.is_closing():
                raise ToolError("进程已结束或 stdin 已关闭")
            try:
                stream.write(args.input.encode("utf-8"))
                await stream.drain()
                if args.close_stdin:
                    stream.close()
            except (BrokenPipeError, ConnectionResetError) as error:
                raise ToolError("进程 stdin 已关闭") from error
        delay = 0 if args.action in {"read", "terminate"} else args.yield_time_ms
        return await manager.result(
            item, delay, args.stdout_offset, args.stderr_offset, args.max_output_chars
        )


COMMAND_TOOLS: list[Tool] = [ExecCommand(), Process()]
