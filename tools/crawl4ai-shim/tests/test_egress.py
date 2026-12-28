"""The browser's proxy connects only to addresses it has judged public."""
import asyncio
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import egress  # noqa: E402
import netguard  # noqa: E402


def test_the_judged_address_is_the_one_returned():
    asked = []

    def resolve(host):
        asked.append(host)
        return ["93.184.216.34", "93.184.216.34"]

    assert egress.public_addresses("example.com", resolve) == ["93.184.216.34"]
    assert asked == ["example.com"]
    assert egress.public_addresses("[2606:4700::1111]", resolve) == ["2606:4700::1111"]


@pytest.mark.parametrize("host", [
    "10.0.0.7", "[::1]", "169.254.169.254", "169.254.169.254\\x.evil.example", "code-interpreter",
    "host.docker.internal", "rebound.example",
])
def test_anything_else_is_refused(host):
    with pytest.raises(egress.Refused):
        egress.public_addresses(host, lambda name: ["93.184.216.34", "10.0.0.7"])


@pytest.mark.parametrize("url", [
    "http://169.254.169.254\\x.evil.example/latest", "http://a b.example/", "http://[::1/",
])
def test_a_host_the_browser_would_read_differently_is_refused(url):
    assert netguard.subrequest_refusal(url, None, lambda name: ["93.184.216.34"]) == netguard.SCHEME


async def _ask(proxy: str, head: bytes) -> bytes:
    host, port = proxy.removeprefix("http://").split(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    writer.write(head)
    answer = await asyncio.wait_for(reader.read(65536), 5)
    writer.close()
    return answer


def test_the_proxy_tunnels_public_hosts_and_refuses_private_ones(monkeypatch):
    async def go():
        async def serve(reader, writer):
            head = await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + head)
            await writer.drain()
            writer.close()

        site = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = site.sockets[0].getsockname()[1]
        real = egress.public_addresses
        monkeypatch.setattr(
            egress, "public_addresses",
            lambda host: ["127.0.0.1"] if host == "site.example" else real(host))
        server, proxy = await egress.start()
        try:
            plain = await _ask(proxy, (
                f"GET http://site.example:{port}/a?b=1 HTTP/1.1\r\nHost: site.example\r\n"
                "Proxy-Connection: keep-alive\r\n\r\n").encode())
            assert b"GET /a?b=1 HTTP/1.1" in plain and b"proxy-connection" not in plain.lower()
            tunnel = await _ask(proxy, f"CONNECT site.example:{port} HTTP/1.1\r\n\r\n".encode())
            assert tunnel.startswith(b"HTTP/1.1 200")
            for target in (f"127.0.0.1:{port}", "10.0.0.7:80", "[::1]:80"):
                refused = await _ask(proxy, f"CONNECT {target} HTTP/1.1\r\n\r\n".encode())
                assert refused.startswith(b"HTTP/1.1 403"), target
        finally:
            server.close()
            site.close()

    asyncio.run(go())
