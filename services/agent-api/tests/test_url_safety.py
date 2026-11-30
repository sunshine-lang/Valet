import socket

import pytest

from agent_api.tools import url_safety
from agent_api.tools.url_safety import UrlSafetyError, blocked_reason, check_url

# 字面地址：本机、内网、保留网段、IPv4-mapped / 6to4 / NAT64、带 zone id 的链路本地。
_PRIVATE_ADDRESSES = [
    "127.0.0.1",
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "0.0.0.0",
    "100.64.0.1",
    "100.127.255.254",
    "224.0.0.1",
    "240.0.0.1",
    "198.18.0.1",
    "::1",
    "::",
    "fe80::1",
    "fe80::1%eth0",
    "fc00::1",
    "fec0::1",
    "ff02::1",
    "64:ff9b::7f00:1",
    "2001:2::1",
    "::ffff:127.0.0.1",
    "::ffff:10.0.0.1",
    "2002:7f00:1::",
]

_PUBLIC_ADDRESSES = [
    "8.8.8.8",
    "1.1.1.1",
    "93.184.216.34",
    "100.63.255.255",
    "100.128.0.1",
    "2606:2800:220:1:248:1893:25c8:1946",
    "2001:4860:4860::8888",
]

# 整个 169.254.0.0/16 链路本地段都住着元数据服务，所以和具体元数据地址一起永远拒绝。
_METADATA_ADDRESSES = [
    "169.254.1.1",
    "169.254.169.254",
    "169.254.170.2",
    "169.254.169.253",
    "100.100.100.200",
    "::ffff:169.254.169.254",
    "fd00:ec2::254",
]


@pytest.mark.parametrize("address", _PRIVATE_ADDRESSES)
def test_private_and_reserved_addresses_are_blocked(address):
    assert blocked_reason(address) == "本机、内网或保留网段"


@pytest.mark.parametrize("address", _PUBLIC_ADDRESSES)
def test_public_addresses_are_allowed(address):
    assert blocked_reason(address) is None


@pytest.mark.parametrize("address", _METADATA_ADDRESSES)
def test_metadata_addresses_stay_blocked_with_the_switch_on(address):
    assert blocked_reason(address, allow_private=True) == "云元数据地址"


def test_switch_only_relaxes_ordinary_private_addresses():
    assert blocked_reason("127.0.0.1", allow_private=True) is None
    assert blocked_reason("10.0.0.1", allow_private=True) is None


def test_unparseable_address_is_blocked():
    assert blocked_reason("not-an-ip") == "无法识别的地址"


def test_literal_addresses_skip_dns(monkeypatch):
    def unexpected(host):
        raise AssertionError("literal addresses must not hit DNS")

    monkeypatch.setattr(url_safety, "resolve_addresses", unexpected)
    check_url("http://8.8.8.8/")
    with pytest.raises(UrlSafetyError, match="已拒绝"):
        check_url("http://127.0.0.1/")


def test_hostname_is_normalised_before_resolution(monkeypatch):
    seen = []
    monkeypatch.setattr(
        url_safety, "resolve_addresses", lambda host: seen.append(host) or ["93.184.216.34"]
    )

    check_url("https://Example.COM.:8443/path?q=1")

    assert seen == ["example.com"]


@pytest.mark.parametrize("addresses", [["10.0.0.5"], ["93.184.216.34", "192.168.1.1"]])
def test_any_private_answer_blocks_the_host(monkeypatch, addresses):
    monkeypatch.setattr(url_safety, "resolve_addresses", lambda host: addresses)

    with pytest.raises(UrlSafetyError) as caught:
        check_url("https://internal.example.com/")

    assert "已拒绝" in str(caught.value)
    # 解析出的 IP 不回给模型。
    assert "192.168" not in str(caught.value) and "10.0.0.5" not in str(caught.value)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://localhost./",
        "http://api.localhost/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://metadata.goog/",
        "http://service.internal/",
        "http:///no-host",
    ],
)
def test_blocked_hostnames_never_hit_dns(monkeypatch, url):
    def unexpected(host):
        raise AssertionError(f"{url} should be rejected before DNS")

    monkeypatch.setattr(url_safety, "resolve_addresses", unexpected)

    with pytest.raises(UrlSafetyError):
        check_url(url)


def test_dns_failure_fails_closed(monkeypatch):
    def unresolved(host):
        raise socket.gaierror(-2, "Name or service not known")

    monkeypatch.setattr(url_safety, "resolve_addresses", unresolved)

    with pytest.raises(UrlSafetyError, match="无法解析"):
        check_url("https://does-not-resolve.example/")


def test_empty_answer_fails_closed(monkeypatch):
    monkeypatch.setattr(url_safety, "resolve_addresses", lambda host: [])

    with pytest.raises(UrlSafetyError, match="没有解析出"):
        check_url("https://empty.example/")


def test_hint_only_appears_when_the_switch_would_help(monkeypatch):
    monkeypatch.setattr(url_safety, "resolve_addresses", lambda host: ["10.0.0.5"])

    with pytest.raises(UrlSafetyError, match="WEB_FETCH_ALLOW_PRIVATE"):
        check_url("https://internal.example.com/")
    # 元数据地址开关也放不开，所以不给开关提示。
    with pytest.raises(UrlSafetyError, match="云元数据地址") as caught:
        check_url("http://169.254.169.254/", allow_private=True)
    assert "WEB_FETCH_ALLOW_PRIVATE" not in str(caught.value)
