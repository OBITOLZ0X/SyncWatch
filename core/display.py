"""
SyncWatch - Display helpers for public server addresses.

Server cards never show a raw hostname.  Each address is reduced to a
partially masked IPv4/IPv6 pair followed by the port, for example::

    104.21.***.***:443  ·  2606:4700................:443
"""
import socket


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
    """Mask a hostname, keeping the first label and two letters of the next."""
    labels = host.split(".")
    if len(labels) >= 2 and labels[1]:
        return f"{labels[0]}.{labels[1][:2]}{'.' * 16}"
    return f"{host[:12]}{'.' * 16}"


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
    """Return the masked IPv4/IPv6 address pair with the server port.

    Stored ``ipv4``/``ipv6`` fields are preferred.  When they are missing the
    raw ``host`` is used if it already is an IP address; otherwise a masked
    hostname is shown as a last resort.
    """
    port = server_data.get("port", 8765)
    ipv4 = str(server_data.get("ipv4") or "")
    ipv6 = str(server_data.get("ipv6") or "")
    host = str(server_data.get("host") or "")

    if not host:
        url = str(server_data.get("url") or "")
        if "://" in url:
            host = url.split("://", 1)[1].split("/", 1)[0]
            if host.startswith("["):
                host = host[1:].split("]", 1)[0]
            elif host.count(":") == 1:
                host = host.split(":", 1)[0]

    if not ipv4 and _is_ipv4(host):
        ipv4 = host
    if not ipv6 and _is_ipv6(host):
        ipv6 = host.split("%", 1)[0]

    addresses = []
    if ipv4:
        addresses.append(f"{mask_ipv4(ipv4)}:{port}")
    if ipv6:
        addresses.append(f"{mask_ipv6(ipv6)}:{port}")

    if not addresses:
        addresses.append(f"{mask_hostname(host or '?')}:{port}")

    return "  ·  ".join(addresses)
