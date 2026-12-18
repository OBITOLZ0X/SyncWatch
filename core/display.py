"""SyncWatch - Display helpers for public server addresses.

Server cards never show a raw hostname.  Hostname-based servers (such as
Cloudflare Workers) are reduced to a masked hostname label followed by the
port, using the distinctive part of the hostname after any leading generic
``syncwatch`` label, for example::

    Syncwatch.na.....:443
    Syncwatch.ap.....:443
    Syncwatch.an.....:443

Servers published directly as IP addresses fall back to one partially masked
IP (IPv4 preferred, IPv6 as fallback), for example::

    104.21.***.***:443
"""
import socket

_HOSTNAME_DOTS = "." * 5


def _is_ipv4(value: str) -> bool:
    parts = value.split(".")
    if len(parts) != 4:
        return False
    return all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)


def _is_ipv6(value: str) -> bool:
    if ":" not in value:
        return False
    try:
        socket.inet_pton(socket.AF_INET6, value.split("%", 1)[0])
        return True
    except OSError:
        return False


def mask_ipv4(ip: str) -> str:
    """Mask the last two octets of an IPv4 address."""
    parts = ip.split(".")
    return f"{parts[0]}.{parts[1]}.***.***"


def mask_ipv6(ip: str) -> str:
    """Keep the first two groups of an IPv6 address and mask the rest."""
    groups = [group for group in ip.split("%", 1)[0].split(":") if group]
    prefix = ":".join(groups[:2]) if groups else ip[:4]
    return f"{prefix}{'.' * 16}"


def mask_hostname(host: str) -> str:
    """Return a compact masked label for a hostname.

    For ``syncwatch.*`` hostnames the leading generic ``syncwatch`` label is
    kept as a brand prefix and two letters are shown from the first
    distinctive label.  This keeps the official workers distinguishable:

        syncwatch.anyalzbot.workers.dev      -> Syncwatch.an.....
        syncwatch.syncwatch-na.workers.dev   -> Syncwatch.na.....
        syncwatch.syncwatch-apac.workers.dev -> Syncwatch.ap.....
    """
    labels = [label for label in host.strip(".").lower().split(".") if label]
    if not labels:
        return f"?{_HOSTNAME_DOTS}"

    if labels[0] == "syncwatch" and len(labels) > 1:
        distinctive = next(
            (label for label in labels[1:] if label and label != "syncwatch"),
            "",
        )
        if distinctive.startswith("syncwatch-"):
            distinctive = distinctive[len("syncwatch-"):]
        if distinctive:
            return f"Syncwatch.{distinctive[:2]}{_HOSTNAME_DOTS}"

    if len(labels) >= 2 and labels[1]:
        return f"{labels[0]}.{labels[1][:2]}{_HOSTNAME_DOTS}"
    return f"{labels[0][:12]}{_HOSTNAME_DOTS}"


def _extract_url_host(url: str) -> str:
    """Extract the bare host (without scheme, port, path, or brackets)."""
    text = (url or "").strip()
    if not text:
        return ""
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0].split("?", 1)[0]
    if text.startswith("["):
        return text[1:].split("]", 1)[0]
    if text.count(":") == 1:
        host_part, port_part = text.rsplit(":", 1)
        if port_part.isdigit():
            text = host_part
    return text


def resolve_host_ips(host: str, port: int = 443) -> tuple:
    """Resolve a hostname to its first IPv4 and IPv6 addresses.

    Returns ``(ipv4, ipv6)``; either value is an empty string when the
    corresponding address family is unavailable.
    """
    if not host:
        return "", ""
    if _is_ipv4(host):
        return host, ""
    if _is_ipv6(host):
        return "", host.split("%", 1)[0]

    ipv4 = ""
    ipv6 = ""
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except OSError:
        return "", ""

    for family, _type, _proto, _canonname, sockaddr in infos:
        address = sockaddr[0]
        if family == socket.AF_INET and not ipv4:
            ipv4 = address
        elif family == socket.AF_INET6 and not ipv6:
            ipv6 = address.split("%", 1)[0]
        if ipv4 and ipv6:
            break

    return ipv4, ipv6


def server_display_addr(server_data: dict) -> str:
    """Return one masked address label followed by the server port.

    Hostname-based endpoints are shown as a masked hostname so servers behind
    a shared anycast/CDN provider (such as Cloudflare Workers) remain
    distinguishable.  IP-based endpoints keep the masked IPv4-first,
    IPv6-fallback format.
    """
    port = server_data.get("port", 8765)
    host = str(server_data.get("host") or "").strip()
    url_host = _extract_url_host(str(server_data.get("url") or ""))

    for candidate in (url_host, host):
        if candidate and not _is_ipv4(candidate) and not _is_ipv6(candidate):
            return f"{mask_hostname(candidate)}:{port}"

    ipv4 = str(server_data.get("ipv4") or "")
    ipv6 = str(server_data.get("ipv6") or "")
    if not ipv4 and _is_ipv4(host):
        ipv4 = host
    if not ipv6 and _is_ipv6(host):
        ipv6 = host.split("%", 1)[0]
    if not ipv4 and _is_ipv4(url_host):
        ipv4 = url_host
    if not ipv6 and _is_ipv6(url_host):
        ipv6 = url_host.split("%", 1)[0]

    if ipv4:
        return f"{mask_ipv4(ipv4)}:{port}"
    if ipv6:
        return f"{mask_ipv6(ipv6)}:{port}"
    return f"{mask_hostname(host or url_host or '?')}:{port}"
