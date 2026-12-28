"""Only a search and the health check reach SearXNG, and a failure names no internals."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
httpx = pytest.importorskip("httpx")
pytest.importorskip("fastapi")

import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def searxng(monkeypatch):
    seen = []

    def answer(request):
        seen.append(request.url)
        if request.url.path == "/search":
            raise httpx.ConnectError("secret-host refused")
        return httpx.Response(200, text="OK")

    with TestClient(app.app) as client:
        for name in ("search_client", "probe_client"):
            monkeypatch.setattr(app, name, httpx.AsyncClient(
                base_url="http://searxng.test", transport=httpx.MockTransport(answer)))
        yield client, seen


@pytest.mark.parametrize("path", ["/healthz", "/", "/?q=x&safesearch=0"])
def test_the_health_check_reaches_searxng_without_the_callers_words(searxng, path):
    client, seen = searxng
    assert client.get(path).text == "OK"
    assert [str(u) for u in seen] == ["http://searxng.test/healthz"]


@pytest.mark.parametrize("path", ["/config", "/search/x", "//other.test/x", "/preferences"])
def test_other_paths_are_not_forwarded(searxng, path):
    client, seen = searxng
    assert client.get("http://testserver" + path, params={"q": "x", "safesearch": "0"},
                      follow_redirects=False).status_code == 404
    assert seen == []


def test_a_slash_after_search_still_forces_safe_search(searxng):
    client, seen = searxng
    client.get("/search/", params={"q": "x", "safesearch": "0"})
    assert [u.params["safesearch"] for u in seen] == [app.SAFESEARCH]


def test_a_failed_search_names_no_internals(searxng):
    client, _seen = searxng
    reply = client.get("/search", params={"q": "x"})
    assert reply.status_code == 502 and "secret-host" not in reply.text
