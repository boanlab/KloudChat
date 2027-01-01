"""Every answer names its request, a 500 included, and so do the error lines it logs."""

from __future__ import annotations

import logging
import re

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core import logs, request_id

log = logging.getLogger("kchat.test")


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(request_id.RequestIdMiddleware)

    @app.get("/ok")
    async def ok():
        return {"ok": True}

    @app.get("/boom")
    async def boom():
        log.error("the store refused")
        raise RuntimeError("boom")

    return app


async def _get(path: str, **headers: str):
    transport = ASGITransport(_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path, headers=headers)


async def test_an_answer_gets_a_fresh_id():
    first, second = await _get("/ok"), await _get("/ok")
    assert len(first.headers["x-request-id"]) == 32
    assert first.headers["x-request-id"] != second.headers["x-request-id"]


async def test_a_plain_id_from_the_proxy_is_kept():
    response = await _get("/ok", **{"X-Request-ID": "edge-42.a_b"})
    assert response.headers["x-request-id"] == "edge-42.a_b"


@pytest.mark.parametrize("sent", ["a b", "x" * 65, "<script>", "aé"])
def test_an_odd_id_is_replaced_not_echoed(sent):
    scope = {"headers": [(b"x-request-id", sent.encode("utf-8"))]}
    assert request_id._incoming(scope) == ""


async def test_a_failure_answers_500_with_the_id_and_logs_it(caplog):
    caplog.handler.addFilter(request_id._Tagged())
    with caplog.at_level(logging.INFO):
        response = await _get("/boom", **{"X-Request-ID": "req-500"})
    assert response.status_code == 500
    assert response.headers["x-request-id"] == "req-500"
    lines = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("the store refused [request_id=req-500]" in line for line in lines)
    assert any("GET /boom failed [request_id=req-500]" in line for line in lines)


def test_lines_outside_a_request_and_below_warning_are_left_alone():
    tag = request_id._Tagged()
    info = logging.LogRecord("x", logging.INFO, __file__, 1, "fine %s", ("now",), None)
    tag.filter(info)
    assert info.getMessage() == "fine now"
    warning = logging.LogRecord("x", logging.WARNING, __file__, 1, "odd", (), None)
    tag.filter(warning)
    assert warning.getMessage() == "odd"


async def test_the_access_line_names_the_person_and_never_the_query(caplog):
    app = _app()

    @app.get("/files/{name}")
    async def file(name: str):
        request_id.name_user("u1")
        return {"name": name}

    with caplog.at_level(logging.INFO, logger="kchat.access"):
        async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
            await client.get("/files/a?t=secret-token", headers={"X-Forwarded-For": "203.0.113.7"})
            await client.get("/ok")
    first, second = [r.getMessage() for r in caplog.records if r.name == "kchat.access"]
    assert first.startswith('203.0.113.7 user=u1 "GET /files/a" 200 ')
    assert "user=- " in second and "secret" not in first


def test_outgoing_calls_do_not_log_their_urls(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [logging.StreamHandler()])
    names = ("httpx", "httpcore", "uvicorn.access", "uvicorn", "uvicorn.error")
    before = {n: (logging.getLogger(n).level, logging.getLogger(n).disabled) for n in names}
    try:
        logs.configure()
        assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
        assert logging.getLogger("uvicorn.access").disabled
        line = root.handlers[0].format(logging.LogRecord("a", 20, "", 0, "hi", (), None))
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ INFO a: hi", line)
    finally:
        for n, (level, disabled) in before.items():
            logging.getLogger(n).setLevel(level)
            logging.getLogger(n).disabled = disabled
