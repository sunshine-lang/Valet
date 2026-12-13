from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx
from openai import (
    DEFAULT_MAX_RETRIES,
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    DefaultAsyncHttpxClient,
)

from agent_api.llm.base import LLMRequest, LLMResult, TextDelta, ThinkingDelta, ToolCall
from agent_api.llm.providers import reasoning_params


def model_client(
    *, api_key: str, base_url: str, timeout: float | httpx.Timeout,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> AsyncOpenAI:
    # 只向用户确认的地址发送本次解析出的凭证，不跟随服务端重定向。
    return AsyncOpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        max_retries=max_retries,
        # 防止进程的 OPENAI_CUSTOM_HEADERS 覆盖本次选定的认证头。
        default_headers={"Authorization": f"Bearer {api_key}"},
        http_client=DefaultAsyncHttpxClient(follow_redirects=False),
    )


def model_error(error: Exception) -> str:
    """供应商返回的错误可能回显密钥，不写入响应、聊天或追踪。"""
    if isinstance(error, APIStatusError):
        status = error.status_code
        if status in (401, 403):
            return "鉴权失败，请检查 API Key 和模型访问权限"
        if status == 429:
            return "请求受限，请检查额度或稍后重试"
        if 300 <= status < 400:
            return "接口返回重定向，请直接填写最终接口地址"
        return f"模型服务返回 HTTP {status}，请检查接口地址、模型和参数"
    if isinstance(error, APIConnectionError):
        return "无法连接模型服务，请检查接口地址和网络"
    return "模型请求失败，请检查接口地址及协议是否兼容"


@dataclass
class _PartialToolCall:
    id: str = ""
    name: str = ""
    arguments: list[str] = field(default_factory=list)


class OpenAICompatClient:
    """任意兼容 OpenAI Chat Completions 的服务（百炼、DeepSeek、vLLM 等）。"""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout_s: float = 300.0,
        extra_body: dict | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        # 读超时只兜住「一块数据都等不到」。真正的空闲判断在主循环里，有输出就会重置。
        self._timeout = httpx.Timeout(connect=30.0, read=timeout_s, write=30.0, pool=30.0)
        self._client = model_client(api_key=api_key, base_url=base_url, timeout=self._timeout)
        self._extra_body = extra_body or {}

    def _client_for(self, request: LLMRequest) -> AsyncOpenAI:
        base = self._base_url if request.base_url is None else request.base_url
        if request.api_key is None and base != self._base_url:
            raise ValueError("更换接口地址后请填写对应的 API Key")
        key = self._api_key if request.api_key is None else request.api_key
        if key == self._api_key and base == self._base_url:
            return self._client
        return model_client(api_key=key or "missing", base_url=base, timeout=self._timeout)

    async def stream(
        self, request: LLMRequest
    ) -> AsyncIterator[TextDelta | ThinkingDelta | LLMResult]:
        client = self._client_for(request)
        try:
            async for event in self._stream(client, request):
                yield event
        except Exception as error:
            raise RuntimeError(model_error(error)) from None
        finally:
            if client is not self._client:
                await client.close()

    async def _stream(
        self, client: AsyncOpenAI, request: LLMRequest
    ) -> AsyncIterator[TextDelta | ThinkingDelta | LLMResult]:
        kwargs: dict = {}
        if request.tools:
            kwargs["tools"] = request.tools
            if not request.custom_protocol:
                kwargs["parallel_tool_calls"] = True
        if request.max_tokens:
            kwargs["max_tokens"] = request.max_tokens
        extra_body: dict = {}
        if not request.custom_protocol:
            extra_body = {
                **self._extra_body,
                **reasoning_params(
                    request.model,
                    request.thinking_effort,
                    request.provider,
                    request.base_url or "",
                ),
            }
        if extra_body:
            kwargs["extra_body"] = extra_body

        stream = await client.chat.completions.create(
            model=request.model,
            messages=request.messages,
            temperature=request.temperature,
            stream=True,
            stream_options={"include_usage": True},
            **kwargs,
        )

        result = LLMResult()
        content: list[str] = []
        reasoning: list[str] = []
        partials: dict[int, _PartialToolCall] = {}

        async for chunk in stream:
            if chunk.model:
                result.response_model = chunk.model
            if chunk.usage:
                result.input_tokens = chunk.usage.prompt_tokens or 0
                result.output_tokens = chunk.usage.completion_tokens or 0
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            thought = getattr(delta, "reasoning_content", None)
            if thought:
                reasoning.append(thought)
                yield ThinkingDelta(thought)
            if delta.content:
                content.append(delta.content)
                yield TextDelta(delta.content)
            for tc in delta.tool_calls or []:
                partial = partials.setdefault(tc.index, _PartialToolCall())
                if tc.id:
                    partial.id = tc.id
                if tc.function and tc.function.name:
                    partial.name = tc.function.name
                if tc.function and tc.function.arguments:
                    partial.arguments.append(tc.function.arguments)
            if choice.finish_reason:
                result.finish_reason = choice.finish_reason

        result.content = "".join(content)
        result.reasoning = "".join(reasoning)
        result.tool_calls = [
            ToolCall(id=p.id or f"call_{i}", name=p.name, arguments="".join(p.arguments) or "{}")
            for i, p in sorted(partials.items())
        ]
        yield result
