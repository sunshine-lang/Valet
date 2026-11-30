"""访问外部地址之前的判定：拒绝本机、内网和云元数据地址，防止 SSRF。

做法参照 Hermes Agent 的 tools/url_safety.py：
- 先解析域名，只要任何一个解析结果落在受限网段就拒绝；
- 云元数据地址无论开关如何都拒绝；
- 解析失败按拒绝处理（fail-closed）。

已知限制：这里是"先解析再请求"，攻击者控制 DNS 且 TTL=0 时，可以在两次解析之间
切换到内网地址（DNS rebinding）。彻底修复需要在连接层固定已校验的 IP，当前没有做。
"""

import ipaddress
import socket
from urllib.parse import urlsplit

# 这些主机名不看解析结果，直接拒绝。
_BLOCKED_HOSTNAMES = frozenset({"localhost", "metadata.google.internal", "metadata.goog"})
_BLOCKED_HOSTNAME_SUFFIXES = (".localhost", ".internal")

# 云厂商的实例元数据服务。拿到的是临时凭证，所以永远拒绝，开关也放不开。
# 依次是 AWS/GCP/Azure/Oracle、AWS ECS、Azure IMDS、阿里云，以及 AWS 的 IPv6 地址。
_METADATA_IPV4 = ("169.254.169.254", "169.254.170.2", "169.254.169.253", "100.100.100.200")
_ALWAYS_BLOCKED_ADDRESSES = frozenset(
    [ipaddress.ip_address(address) for address in _METADATA_IPV4]
    + [ipaddress.IPv6Address("::ffff:" + address) for address in _METADATA_IPV4]
    + [ipaddress.IPv6Address("fd00:ec2::254")]
)
_ALWAYS_BLOCKED_NETWORKS = tuple(
    map(ipaddress.ip_network, ("169.254.0.0/16", "::ffff:169.254.0.0/112"))
)

# ipaddress 的 is_private 不覆盖的网段，需要单独列出来。
_EXTRA_BLOCKED_NETWORKS = tuple(
    map(
        ipaddress.ip_network,
        (
            "100.64.0.0/10",  # 运营商级 NAT，Tailscale / WireGuard 也用
            "64:ff9b::/96",  # NAT64
            "64:ff9b:1::/48",  # NAT64 本地用途
            "fec0::/10",  # 已弃用的站点本地地址
        ),
    )
)


class UrlSafetyError(Exception):
    """地址不允许访问。信息会回给模型，不要包含解析出的 IP。"""


# 普通内网地址被拒绝时告诉用户怎么放开；元数据地址不放开，所以不给提示。
_ALLOW_PRIVATE_HINT = "。确实要读取时，在 .env 设置 WEB_FETCH_ALLOW_PRIVATE=true"


def _parse_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return None


def _embedded_ipv4(ip):
    """把 IPv4-mapped / 6to4 形式的 IPv6 还原成里面的 IPv4，再按 IPv4 规则判断。"""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip.sixtofour is not None:
            return ip.sixtofour
    return ip


def blocked_reason(address: str, *, allow_private: bool = False) -> str | None:
    """返回地址被拒绝的原因；允许访问时返回 None。"""
    ip = _embedded_ipv4(_parse_ip(address))
    if ip is None:
        return "无法识别的地址"
    if ip in _ALWAYS_BLOCKED_ADDRESSES or any(ip in net for net in _ALWAYS_BLOCKED_NETWORKS):
        return "云元数据地址"
    if allow_private:
        return None
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or any(ip in net for net in _EXTRA_BLOCKED_NETWORKS)
    ):
        return "本机、内网或保留网段"
    return None


def resolve_addresses(host: str) -> list[str]:
    """把主机名交给系统解析器，返回解析出的全部 IP。只做 DNS，不处理字面 IP。"""
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def check_url(url: str, *, allow_private: bool = False) -> None:
    """访问前调用。地址不允许时抛出 UrlSafetyError。会做 DNS 查询，是阻塞调用。"""
    host = (urlsplit(url).hostname or "").rstrip(".")
    if not host:
        raise UrlSafetyError("网页地址缺少主机名，已拒绝读取")
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_HOSTNAME_SUFFIXES):
        raise UrlSafetyError("网页地址指向本机或云元数据服务，已拒绝读取")
    if _parse_ip(host) is not None:
        addresses = [host]
    else:
        try:
            addresses = resolve_addresses(host)
        except (OSError, ValueError) as error:
            raise UrlSafetyError(f"无法解析网页域名 {host}，已拒绝读取") from error
    if not addresses:
        raise UrlSafetyError(f"网页域名 {host} 没有解析出任何地址，已拒绝读取")
    for address in addresses:
        try:
            reason = blocked_reason(address, allow_private=allow_private)
        except ValueError as error:
            raise UrlSafetyError(f"网页域名 {host} 解析出了无法识别的地址，已拒绝读取") from error
        if reason:
            hint = "" if allow_private or reason == "云元数据地址" else _ALLOW_PRIVATE_HINT
            raise UrlSafetyError(f"网页地址指向{reason}，已拒绝读取{hint}")
