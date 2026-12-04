"""Whether a model server counts as running on this machine or in its network.

With ``c.Whybook.way_to_use_models = "all-local"`` the server refuses every
model that runs anywhere else (``connection.py``, ``decision_models.py``). The
address of a server's URL decides:

- the host ``localhost``;
- an IP address in a loopback, private or link-local range: 127.0.0.0/8,
  10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16, ::1, fc00::/7 or
  fe80::/10;
- an IP address in a network that the administrator names with
  ``c.Whybook.inside_networks``: an organisation's own servers can have
  other addresses, such as global IPv6 ones or those of a VPN;
- a host name whose every address is in those ranges and networks, as this
  machine's resolver gives them, such as a name that a company's own DNS
  gives to 10.2.0.15. The answer for a name is kept for five minutes.

Any other address, a name that does not resolve, or a URL without a host is
outside.

A server at such an address can send the prompt on, as a proxy to a hosted
model does. When the administrator lists the model servers with
``c.Whybook.inside_servers``, a server is inside only when it is also one of
them: the scheme, the host and the port of its URL are those of an entry,
and its path starts with the entry's path. ``localhost``, ``127.0.0.1`` and
``[::1]`` are one host there.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from collections.abc import Iterable
from typing import NamedTuple
from urllib.parse import urlsplit

NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)

# The organisation's own networks, which the administrator names (register).
_own: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()


class Server(NamedTuple):
    """A model server that the administrator lists: the URL as written, and the parts that a URL must have."""

    text: str
    scheme: str
    host: str
    port: int
    path: tuple[str, ...]


# The model servers that the administrator lists (register). While it is empty, the address alone decides.
_servers: tuple[Server, ...] = ()

# The port of a URL that names none.
PORTS = {"http": 80, "https": 443}

# A segment of a path that the list compares. Any other mark, such as % or ;, can make a client or a proxy read another path.
SEGMENT = re.compile(r"[A-Za-z0-9._~+-]+")

# How long the answer for a host name holds, in seconds.
KEEP = 300.0

# The answers for host names: when each was looked up, and whether every address was inside.
_names: dict[str, tuple[float, bool]] = {}


def parse(value: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    """A network that an administrator named, such as 2001:db8:1::/48; ValueError for a text that names none, or every address."""
    network = ipaddress.ip_network(value.strip(), strict=False)
    if network.prefixlen == 0:
        raise ValueError(f"{value} holds every address")
    return network


def host_key(host: str) -> str:
    """A host as the list compares it: in lower case, an IP address in one spelling, and this machine's own address as localhost."""
    host = host.rstrip(".").lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return "localhost" if str(ip) in ("127.0.0.1", "::1") else str(ip)


def segments(path: str) -> tuple[str, ...] | None:
    """The segments of a URL's path, without the slash at its end; None when a segment is empty or dots alone, or holds another mark."""
    trimmed = path.rstrip("/")
    if not trimmed:
        return ()
    parts = trimmed.split("/")[1:]
    if all(SEGMENT.fullmatch(part) and part.strip(".") for part in parts):
        return tuple(parts)
    return None


def parse_server(value: str) -> Server:
    """A model server that an administrator lists, such as https://llm.corp.example/v1; ValueError for a text that names none."""
    text = value.strip()
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError as error:
        raise ValueError(str(error)) from None
    if parts.scheme not in PORTS or not parts.hostname:
        raise ValueError("a URL starts with http:// or https:// and a host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("it holds a user name or a password")
    if parts.query or parts.fragment:
        raise ValueError("it holds a query or a fragment")
    path = segments(parts.path)
    if path is None:
        raise ValueError("its path holds an empty segment, a segment of dots, or a mark such as %")
    return Server(text, parts.scheme, host_key(parts.hostname), PORTS[parts.scheme] if port is None else port, path)


def register(networks: Iterable[str], servers: Iterable[str] = ()) -> None:
    """Take the organisation's own networks and model servers from the server's settings, and forget the answers kept for host names."""
    global _own, _servers
    _own = tuple(parse(value) for value in networks)
    _servers = tuple(parse_server(value) for value in servers)
    _names.clear()


def listed_servers() -> tuple[str, ...]:
    """The model servers that the administrator lists, as written."""
    return tuple(named.text for named in _servers)


def listed(url: str | None) -> bool:
    """Whether the server at ``url`` is one that the administrator lists; True while the list is empty."""
    if not _servers:
        return True
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme not in PORTS or not parts.hostname:
        return False
    where = (parts.scheme, host_key(parts.hostname), PORTS[parts.scheme] if port is None else port)
    path = segments(parts.path)
    return any(
        (named.scheme, named.host, named.port) == where and (not named.path or (path is not None and path[: len(named.path)] == named.path))
        for named in _servers
    )


def inside_address(address: str) -> bool:
    """Whether an IP address is in a loopback, private or link-local range, or in a network that the administrator named."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in network for network in (*NETWORKS, *_own))


def addresses(host: str, port: int) -> list[str]:
    """The addresses of a host name that this machine's resolver gives; a test puts its own resolver here."""
    return [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def on_network(url: str | None) -> bool:
    """Whether the server at ``url`` counts as running on this machine or in its network: by the address of its host, and by the list of model servers when the administrator gives one."""
    if not isinstance(url, str) or not listed(url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    host = host.rstrip(".").lower()
    if host == "localhost":
        return True
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        pass
    else:
        return inside_address(host)
    kept = _names.get(host)
    if kept is not None and time.monotonic() - kept[0] < KEEP:
        return kept[1]
    try:
        found = addresses(host, port)
    except OSError:
        found = []
    inside = bool(found) and all(inside_address(address) for address in found)
    _names[host] = (time.monotonic(), inside)
    return inside
