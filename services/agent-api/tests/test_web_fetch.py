import httpx
import pytest
from pydantic import ValidationError

from agent_api.tools import ToolError
from agent_api.tools.web_fetch import MAX_RESPONSE_BYTES, WebFetch, _fetch


async def fetch(handler, **kwargs):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await _fetch(client, WebFetch.Args(url="https://example.com/start", **kwargs))


async def test_html_title_body_and_redirect():
    visited = []

    def handler(request):
        visited.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/article"})
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            text=(
                "<html><head><title>测试 &amp; 来源</title><style>hidden style</style></head>"
                "<body><h1>标题</h1><p>第一段 <b>事实</b>。</p>"
                "<script>hidden script</script><p>第二段。</p></body></html>"
            ),
        )

    result = await fetch(handler)
    assert result["url"] == "https://example.com/article"
    assert result["title"] == "测试 & 来源"
    assert result["content"] == "标题\n第一段 事实。\n第二段。"
    assert len(visited) == 2 and not result["truncated"]


async def test_text_character_pages():
    def handler(request):
        return httpx.Response(200, text="甲乙丙丁戊")

    first = await fetch(handler, max_chars=3)
    second = await fetch(handler, offset=first["next_offset"], max_chars=3)
    assert first["content"] + second["content"] == "甲乙丙丁戊"
    assert not second["truncated"] and second["next_offset"] is None


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://",
        "https://user:pass@example.com",
    ],
)
def test_invalid_urls_are_rejected(url):
    with pytest.raises(ValidationError):
        WebFetch.Args(url=url)


@pytest.mark.parametrize(
    "response, message",
    [
        (httpx.Response(404), "HTTP 404"),
        (
            httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF"),
            "不支持",
        ),
        (httpx.Response(200, text="x" * (MAX_RESPONSE_BYTES + 1)), "2 MB"),
        (httpx.Response(302, headers={"location": "file:///etc/passwd"}), "目标无效"),
    ],
)
async def test_fetch_failures_are_explicit(response, message):
    with pytest.raises(ToolError, match=message):
        await fetch(lambda request: response)


async def test_redirect_loop_is_bounded():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"location": "/loop"})

    with pytest.raises(ToolError, match="重定向超过"):
        await fetch(handler)
    assert len(requests) == 6
