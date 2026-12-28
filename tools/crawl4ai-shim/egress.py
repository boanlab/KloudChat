"""Loopback proxy the browser reaches the internet through, pinned to checked addresses.

The route guard judges a name, then the browser would resolve it again and could get another
answer (DNS rebinding); WebSockets never pass the guard. Here one lookup is both judged and
connected to, for every connection the browser opens."""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
from urllib.parse import urlsplit

import netguard

LOG = logging.getLogger("crawl4ai-shim.egress")

HEAD_LIMIT = 64 * 1024
HEAD_TIMEOUT_S = 15.0
CONNECT_TIMEOUT_S = 15.0
_CHUNK = 64 * 1024


class Refused(Exception):
    """The destination is not on the public internet."""


def public_addresses(host: str, resolve=netguard._resolve) -> list[str]:
    """Every address of `host`, all public; `Refused` otherwise. Blocking."""
    host = host.strip("[]").rstrip(".").lower()
    if not netguard.is_hostname(host):
        raise Refused(netguard.SCHEME)
    literal = f"[{host}]" if ":" in host else host
    found: list[str] = []

    def once(name: str) -> list[str]:
        found.extend(resolve(name))
        return found

    if refused := netguard.refusal(f"http://{literal}/", resolve=once):
        raise Refused(refused)
    return list(dict.fromkeys(found)) or [host]


async def _connect(host: str, port: int):
    last: Exception = Refused(netguard.UNRESOLVED)
    for address in await asyncio.to_thread(public_addresses, host):
        ipaddress.ip_address(address.split("%", 1)[0])  # never a name: nothing resolves again
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(address, port), CONNECT_TIMEOUT_S)
        except (OSError, asyncio.TimeoutError) as e:
            last = e
    raise last


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(_CHUNK):
            writer.write(data)
            await writer.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        with contextlib.suppress(Exception):
            if writer.can_write_eof():
                writer.write_eof()


def _target(method: str, target: str) -> tuple[str, int, str]:
    """`(host, port, path)` of a proxy request line; path empty for CONNECT."""
    if method == "CONNECT":
        parts = urlsplit(f"//{target}")
        return parts.hostname or "", parts.port or 443, ""
    parts = urlsplit(target)
    if parts.scheme != "http":
        raise ValueError(target)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.hostname or "", parts.port or 80, path


async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    upstream = None
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT_S)
        first, _, rest = head.partition(b"\r\n")
        method, target, version = first.decode("latin-1").split(" ", 2)
        host, port, path = _target(method, target)
        try:
            far, upstream = await _connect(host, port)
        except Refused as e:
            LOG.warning("connection refused to %s: %s", host, e)
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        if method == "CONNECT":
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            # one request per connection: the next one may name another host
            kept = [line for line in rest.split(b"\r\n")
                    if line and not line.lower().startswith((b"proxy-", b"connection:"))]
            upgrade = any(line.lower().startswith(b"upgrade:") for line in kept)
            kept.append(b"Connection: Upgrade" if upgrade else b"Connection: close")
            upstream.write(f"{method} {path} {version}\r\n".encode("latin-1")
                           + b"\r\n".join(kept) + b"\r\n\r\n")
        await writer.drain()
        await asyncio.gather(_pipe(reader, upstream), _pipe(far, writer))
    except (ValueError, OSError, asyncio.TimeoutError, asyncio.IncompleteReadError,
            asyncio.LimitOverrunError) as e:
        LOG.debug("proxy connection failed: %r", e)
        with contextlib.suppress(Exception):
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    finally:
        for stream in (upstream, writer):
            if stream is not None:
                with contextlib.suppress(Exception):
                    stream.close()


async def start() -> tuple[asyncio.Server, str]:
    """The running proxy and its address, on loopback."""
    server = await asyncio.start_server(_serve, "127.0.0.1", 0, limit=HEAD_LIMIT)
    port = server.sockets[0].getsockname()[1]
    return server, f"http://127.0.0.1:{port}"
