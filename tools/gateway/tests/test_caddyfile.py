"""Static checks on the tools gateway's access control.

The behaviour itself (401 without the key, header stripped upstream) is
checked against a running Caddy; these keep the file from drifting.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CADDYFILE = (ROOT / "tools/gateway/Caddyfile").read_text()
COMPOSE = (ROOT / "docker-compose.tools.yml").read_text()


def _block(text: str, opener: str) -> str:
    """The brace-balanced block that starts at `opener`."""
    start = text.index(opener)
    depth = 0
    for i in range(text.index("{", start), len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start : i + 1]
    raise AssertionError(f"unbalanced block: {opener}")


def test_every_route_sits_behind_the_key():
    authorized = _block(_block(CADDYFILE, "handle /tools* {"), "handle @authorized {")
    # No upstream outside the authorized block: models live in KloudLLM, not here.
    outside = CADDYFILE.replace(authorized, "")
    assert re.findall(r"reverse_proxy (\S+)", outside) == []
    routes = re.findall(r"handle_path (/tools/\w+)\*", CADDYFILE)
    assert set(routes) == {
        "/tools/search",
        "/tools/fetch",
        "/tools/exec",
        "/tools/research",
        "/tools/index",
        "/tools/ocr",
    }
    for route in routes:
        assert f"handle_path {route}*" in authorized


def test_the_matcher_compares_the_header_and_requires_a_long_key():
    matcher = re.search(r"@authorized expression `(.+)`", CADDYFILE)
    assert matcher
    expr = matcher.group(1)
    assert '{http.request.header.X-Tools-Key} == "{$TOOLS_GATEWAY_KEY}"' in expr
    assert 'size("{$TOOLS_GATEWAY_KEY}") >= 32' in expr


def test_the_key_is_stripped_before_every_upstream():
    authorized = _block(_block(CADDYFILE, "handle /tools* {"), "handle @authorized {")
    proxies = re.findall(r"reverse_proxy [^\n{]+\{[^}]*\}", authorized)
    assert len(proxies) == 6
    for proxy in proxies:
        assert "header_up -X-Tools-Key" in proxy, proxy


def test_no_model_or_metrics_route_is_left():
    for gone in ("/litellm", "/v1/", "/metrics", "/tools/stt", "litellm:", "metrics-shim"):
        assert gone not in CADDYFILE, gone


def test_compose_refuses_to_start_the_gateway_without_a_key():
    gateway = COMPOSE.split("\n  tools-gateway:\n", 1)[1].split("\n  # ──", 1)[0]
    assert re.search(r"TOOLS_GATEWAY_KEY: \$\{TOOLS_GATEWAY_KEY:\?", gateway)


def test_every_tools_service_is_in_the_tools_profile():
    yaml = pytest.importorskip("yaml")
    services = yaml.safe_load(COMPOSE)["services"]
    assert "tools-gateway" in services
    for name, service in services.items():
        assert service.get("profiles") == ["tools"], name


def test_tools_reach_models_only_with_the_kloudllm_service_key():
    assert "LITELLM_MASTER_KEY" not in COMPOSE
    assert "litellm:8000" not in COMPOSE
    assert "strict-local/" not in COMPOSE
