"""Minimal stdlib HTTP helpers (no extra dependencies)."""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import urllib.error
import urllib.request
from typing import Any

USER_AGENT = "mishmish/0.1"


class HTTPError(RuntimeError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


def http_json(method: str, url: str, payload: Any = None, headers: dict | None = None, timeout: float = 30) -> Any:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", USER_AGENT)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raise HTTPError(e.code, e.read().decode("utf-8", errors="replace")) from None
    return json.loads(body) if body.strip() else None


def http_download(url: str, timeout: float = 60, max_bytes: int = 50_000_000) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes)


# ----------------------------------------------------------------------------- only the public internet
def is_public(address: str) -> bool:
    """Not this computer, its network, or a cloud machine's own settings page. An IPv4 address inside an IPv6 one counts too."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        inside = ip.ipv4_mapped or ip.sixtofour
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            inside = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inside:
            return is_public(str(inside))
    return ip.is_global and not ip.is_multicast


def connect_public(address: tuple, timeout: Any = 30, source_address: Any = None) -> socket.socket:
    """Connect to an address that was checked, never to the name again: it could answer differently the second time."""
    found = [entry[4][0] for entry in socket.getaddrinfo(address[0], address[1], type=socket.SOCK_STREAM)]
    if not found or not all(map(is_public, found)):
        raise OSError("that address is on the owner's own network, so it can't be opened from a conversation others can write in")
    for number, ip in enumerate(found, 1):
        try:
            return socket.create_connection((ip, address[1]), timeout, source_address)
        except OSError:
            if number == len(found):
                raise


class _PublicHTTP(http.client.HTTPConnection):
    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._create_connection = connect_public


class _PublicHTTPS(http.client.HTTPSConnection):  # the certificate is still checked against the name
    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._create_connection = connect_public


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: Any) -> Any:
        return self.do_open(_PublicHTTP, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: Any) -> Any:
        return self.do_open(_PublicHTTPS, req)


def open_public(req: urllib.request.Request, timeout: float = 30) -> Any:
    """Like urlopen, for the public internet only. Every redirect is a new connection, so it is checked as well. Only http and
    https are known here, and no proxy is used, since a proxy would do the looking up."""
    opener = urllib.request.OpenerDirector()
    for handler in (_HTTPHandler, _HTTPSHandler, urllib.request.HTTPRedirectHandler, urllib.request.HTTPDefaultErrorHandler,
                    urllib.request.HTTPErrorProcessor, urllib.request.UnknownHandler):
        opener.add_handler(handler())
    return opener.open(req, timeout=timeout)
