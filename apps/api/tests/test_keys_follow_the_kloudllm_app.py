"""Keys KloudChat mints with its KloudLLM application key: they join the application's team, and
the transcription key follows the gateway and application key in force."""

from __future__ import annotations

import json

import httpx
import pytest

from app.models.user import User
from app.services import litellm as litellm_service
from app.services import settings_store


class _Gateway:
    def __init__(self) -> None:
        self.generated: list[dict] = []
        self.known: set[str] = set()
        self.team = "team-app-kloudchat"
        self.values: dict[str, str] = {}
        self.base = "http://gw/litellm"
        self.key = "sk-app"

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/key/info":
            asked = request.url.params.get("key")
            if asked is None:
                return httpx.Response(200, json={"info": {"team_id": self.team}})
            return httpx.Response(200 if asked in self.known else 404, json={})
        if request.url.path == "/key/generate":
            body = json.loads(request.content)
            self.generated.append(body)
            key = f"sk-{len(self.generated)}"
            self.known.add(key)
            return httpx.Response(200, json={"key": key})
        if request.url.path == "/key/delete":
            for key in json.loads(request.content)["keys"]:
                self.known.discard(key)
            return httpx.Response(200, json={})
        return httpx.Response(200, json={})


@pytest.fixture
def gw(monkeypatch):
    world = _Gateway()

    async def config():
        return world.base, world.key

    async def client():
        return httpx.AsyncClient(base_url="http://gw", transport=httpx.MockTransport(world.handle))

    async def values(force: bool = False):
        return dict(world.values)

    async def base():
        return ""

    async def put(_db, key, value, _actor):
        world.values[key] = value

    class _Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return None

        async def commit(self):
            return None

    monkeypatch.setattr(settings_store, "litellm_config", config)
    monkeypatch.setattr(settings_store, "all_values", values)
    monkeypatch.setattr(settings_store, "kloudllm_base", base)
    monkeypatch.setattr(settings_store, "put", put)
    monkeypatch.setattr("app.core.db.SessionLocal", _Db)
    monkeypatch.setattr(litellm_service, "_client", client)
    litellm_service._teams.clear()
    litellm_service._stt_checked.clear()
    return world


async def test_a_persons_key_joins_the_application_team(gw, monkeypatch):
    async def budget(_user):
        return True

    monkeypatch.setattr(litellm_service, "sync_budget", budget)
    user = User(id="u1", email="a@example.com", name="a", password_hash="x")
    assert await litellm_service.issue_key(user)
    assert await litellm_service.issue_named_key(user, "cli")
    assert [g["team_id"] for g in gw.generated] == ["team-app-kloudchat"] * 2
    # A team set by the admin wins over the application key's own.
    gw.values[settings_store.LITELLM_TEAM_ID] = "team-other"
    assert await litellm_service.issue_named_key(user, "cli")
    assert gw.generated[-1]["team_id"] == "team-other"


async def test_an_application_key_without_a_team_mints_keys_without_one(gw, monkeypatch):
    gw.team = ""
    user = User(id="u1", email="a@example.com", name="a", password_hash="x")
    assert await litellm_service.issue_named_key(user, "cli")
    assert "team_id" not in gw.generated[0]


async def test_the_transcription_key_follows_the_gateway_and_the_application_key(gw):
    first = await litellm_service.stt_key()
    assert first and await litellm_service.stt_key() == first
    assert len(gw.generated) == 1
    # Another application key: the old transcription key belongs to it no more.
    gw.key = "sk-app-rotated"
    second = await litellm_service.stt_key()
    assert second and second != first
    # Deleted on the gateway: minted again at the next check.
    gw.known.discard(second)
    litellm_service._stt_checked.clear()
    third = await litellm_service.stt_key()
    assert third not in (first, second)
    # A caller that saw it refused (401) gets a fresh one.
    fourth = await litellm_service.stt_key(refused=True)
    assert fourth not in (first, second, third) and third not in gw.known
    assert len(gw.generated) == 4


@pytest.mark.parametrize(("status", "expected"), [(200, True), (401, False), (403, False),
                                                  (500, None)])
async def test_a_plain_application_key_is_told_apart_from_an_admin_one(gw, monkeypatch, status,
                                                                       expected):
    async def client():
        return httpx.AsyncClient(base_url="http://gw", transport=httpx.MockTransport(
            lambda r: httpx.Response(status if r.url.path == "/user/list" else 404, json={})))

    monkeypatch.setattr(litellm_service, "_client", client)
    assert await litellm_service.manages_users() is expected
