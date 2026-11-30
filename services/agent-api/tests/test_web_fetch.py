import socket

import httpx
import pytest
from pydantic import ValidationError

from agent_api.tools import ToolError, url_safety
from agent_api.tools.web_fetch import MAX_RESPONSE_BYTES, WebFetch, _fetch

_PUBLIC_IP = "93.184.216.34"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """测试里的域名固定解析到公网地址，不依赖真实 DNS。"""
    monkeypatch.setattr(url_safety, "resolve_addresses", lambda host: [_PUBLIC_IP])


async def fetch(handler, url="https://example.com/start", *, allow_private=False, **kwargs):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await _fetch(client, WebFetch.Args(url=url, **kwargs), allow_private=allow_private)


def recording(requests, response=None):
    def handler(request):
        requests.append(str(request.url))
        return response or httpx.Response(200, text="reached")

    return handler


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


_BLOCKED_TARGETS = [
    "http://127.0.0.1:8000/docs",
    "http://[::1]/",
    "http://0.0.0.0/",
    "http://10.0.0.1/",
    "http://172.16.0.1/",
    "http://192.168.1.1/",
    "http://100.64.0.1/",
    "http://100.100.100.200/latest/meta-data",
    "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
    "http://[::ffff:127.0.0.1]/",
    "http://[fd00:ec2::254]/",
    "http://localhost:5173/",
    "http://localhost:8000/docs",
    "http://metadata.google.internal/computeMetadata/v1/",
]


@pytest.mark.parametrize("url", _BLOCKED_TARGETS)
async def test_private_and_metadata_targets_never_connect(url):
    requests = []

    with pytest.raises(ToolError, match="已拒绝"):
        await fetch(recording(requests), url=url)

    assert requests == []


@pytest.mark.parametrize(
    "addresses, reason",
    [
        (["10.1.2.3"], "内网"),
        ([_PUBLIC_IP, "192.168.1.1"], "内网"),
        (["127.0.0.1"], "内网"),
    ],
)
async def test_hostname_resolving_to_a_private_address_is_blocked(monkeypatch, addresses, reason):
    monkeypatch.setattr(url_safety, "resolve_addresses", lambda host: addresses)
    requests = []

    with pytest.raises(ToolError, match=reason):
        await fetch(recording(requests), url="https://internal.example.com/")

    assert requests == []


async def test_redirect_to_loopback_is_blocked():
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://127.0.0.1:8000/api/sessions"})

    with pytest.raises(ToolError, match="已拒绝"):
        await fetch(handler)

    assert requests == ["https://example.com/start"]


async def test_redirect_to_a_private_hostname_is_blocked(monkeypatch):
    monkeypatch.setattr(
        url_safety,
        "resolve_addresses",
        lambda host: ["10.0.0.5"] if host == "inside.example.com" else [_PUBLIC_IP],
    )
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://inside.example.com/admin"})

    with pytest.raises(ToolError, match="已拒绝"):
        await fetch(handler)

    assert requests == ["https://example.com/start"]


async def test_unresolvable_host_is_blocked(monkeypatch):
    def unresolved(host):
        raise socket.gaierror(-2, "Name or service not known")

    monkeypatch.setattr(url_safety, "resolve_addresses", unresolved)
    requests = []

    with pytest.raises(ToolError, match="无法解析"):
        await fetch(recording(requests), url="https://does-not-resolve.example/")

    assert requests == []


async def test_allow_private_reads_loopback_but_never_metadata():
    requests = []

    result = await fetch(recording(requests), url="http://127.0.0.1:8000/docs", allow_private=True)

    assert result["content"] == "reached"
    for url in ("http://169.254.169.254/latest/meta-data/", "http://100.100.100.200/"):
        with pytest.raises(ToolError, match="云元数据地址"):
            await fetch(recording(requests), url=url, allow_private=True)
    assert requests == ["http://127.0.0.1:8000/docs"]


async def test_blocked_message_tells_how_to_opt_in():
    with pytest.raises(ToolError, match="WEB_FETCH_ALLOW_PRIVATE"):
        await fetch(recording([]), url="http://10.0.0.1/")
