"""Google sign-in: whom it admits, how it joins an account that exists, and what turns it on."""

from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.security import hash_password
from app.models.user import User, UserStatus
from app.routers import admin, auth, google_auth
from app.schemas.admin import SystemSettingsIn
from app.schemas.auth import LoginRequest
from app.services import google_signin, settings_store
from app.services.google_signin import GoogleConfig, GoogleError

CFG = GoogleConfig(True, "client-1", "secret", "https://chat.example.ac.kr")
NONCE = "n" * 20


def _claims(**more):
    return {"iss": "https://accounts.google.com", "aud": "client-1", "nonce": NONCE, "sub": "g-1",
            "email": "Hong@example.ac.kr", "email_verified": True, "hd": "example.ac.kr",
            "name": "홍길동"} | more


def _request(**cookies):
    return SimpleNamespace(cookies=cookies, headers={}, client=SimpleNamespace(host="127.0.0.1"))


@pytest.fixture
async def db(monkeypatch):
    metadata = MetaData()
    for table in SQLModel.metadata.sorted_tables:
        for column in table.to_metadata(metadata).columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
                column.server_default = None
    engine = create_async_engine("sqlite+aiosqlite://")

    async def nothing(*_args, **_kwargs):
        return None

    async def activate(_db, user):
        user.status = UserStatus.active

    async def config():
        return CFG

    monkeypatch.setattr(auth.starter, "sync_catalog", nothing)
    monkeypatch.setattr(google_auth, "_activate", activate)
    monkeypatch.setattr(google_auth, "_check_ip", nothing_sync)
    monkeypatch.setattr(auth, "_check_ip", nothing_sync)
    monkeypatch.setattr(google_signin, "config", config)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all, tables=[metadata.tables[n] for n in (
                "users", "audit_events", "refresh_tokens", "legal_documents")])
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


def nothing_sync(*_args, **_kwargs):
    return None


def _world(monkeypatch, *, mode: str = "open", domains=("example.ac.kr",), **claims):
    async def policy():
        return settings_store.SignupPolicy(mode, "database", list(domains), False, False)

    async def finish(cfg, code, kept):
        return google_signin.identify(cfg, _claims(nonce=kept["nonce"], **claims), kept["nonce"])

    monkeypatch.setattr(settings_store, "signup_policy", policy)
    monkeypatch.setattr(google_signin, "finish", finish)


async def _round(db, *, next: str = "/s/abc", **query):
    """Out to Google and back; the outcome, the path landed on and the answer."""
    out = await google_auth.start(_request(), next=next)
    held = out.headers["set-cookie"].split("kchat_google=")[1].split(";")[0]
    asked = parse_qs(urlsplit(out.headers["location"]).query)
    back = await google_auth.callback(
        _request(kchat_google=held), db, **({"state": asked["state"][0], "code": "c"} | query))
    url = urlsplit(back.headers["location"])
    assert f"{url.scheme}://{url.netloc}" == CFG.base_url
    return parse_qs(url.query)["google"][0], url.path, back


def _cookies(response) -> dict[str, str]:
    lines = [v.decode() for k, v in response.raw_headers if k == b"set-cookie"]
    return dict(line.split(";")[0].split("=", 1) for line in lines)


@pytest.mark.parametrize("wrong", [
    {"aud": "someone-else"}, {"iss": "https://evil.example"}, {"nonce": "other"}, {"sub": ""},
])
def test_an_answer_not_meant_for_this_service_is_refused(wrong):
    with pytest.raises(GoogleError, match="failed"):
        google_signin.identify(CFG, _claims(**wrong), NONCE)


@pytest.mark.parametrize("wrong", [{"email_verified": False}, {"email_verified": "true"},
                                   {"hd": None}, {"email": ""}])
def test_an_address_google_does_not_vouch_for_is_refused(wrong):
    with pytest.raises(GoogleError, match="unverified"):
        google_signin.identify(CFG, _claims(**wrong), NONCE)


@pytest.mark.anyio
async def test_a_new_person_from_an_allowed_domain_gets_an_account(db, monkeypatch):
    _world(monkeypatch)
    outcome, path, back = await _round(db)
    assert (outcome, path) == ("ok", "/s/abc")
    assert _cookies(back)[auth.settings.refresh_cookie_name]
    user = (await db.exec(select(User))).one()
    assert (user.email, user.google_sub, user.status) == (
        "hong@example.ac.kr", "g-1", UserStatus.active)
    # no password opens it, the empty one included
    for guess in ("", "x"):
        with pytest.raises(HTTPException):
            await auth.login(LoginRequest(email=user.email, password=guess), _request(),
                             Response(), db)

    # known by Google's id from then on, whatever the address or the sign-up rule
    _world(monkeypatch, mode="closed", email="renamed@example.ac.kr")
    assert (await _round(db))[0] == "ok"
    assert len((await db.exec(select(User))).all()) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("world, outcome", [
    ({"domains": ("other.ac.kr",)}, "domain"),
    ({"domains": ()}, "domain"),
    ({"mode": "closed"}, "closed"),
    ({"email": "a@mail.example.ac.kr"}, "domain"),
])
async def test_nobody_else_gets_one(db, monkeypatch, world, outcome):
    _world(monkeypatch, **world)
    said, _, back = await _round(db)
    assert said == outcome and auth.settings.refresh_cookie_name not in _cookies(back)
    assert (await db.exec(select(User))).all() == []


@pytest.mark.anyio
async def test_approval_still_waits_for_an_administrator(db, monkeypatch):
    _world(monkeypatch, mode="approval")
    assert (await _round(db))[0] == "ok"
    assert (await db.exec(select(User))).one().status is UserStatus.pending


@pytest.mark.anyio
async def test_an_existing_account_is_joined_only_with_its_password(db, monkeypatch):
    _world(monkeypatch)
    user = User(email="hong@example.ac.kr", name="나", status=UserStatus.active,
                password_hash=hash_password("own-password-1"))
    db.add(user)
    await db.commit()
    outcome, _, back = await _round(db)
    await db.refresh(user)
    assert outcome == "link" and user.google_sub is None
    held = _cookies(back)
    assert auth.settings.refresh_cookie_name not in held

    ticket = {auth.GOOGLE_LINK_COOKIE: held[auth.GOOGLE_LINK_COOKIE]}
    await auth.login(LoginRequest(email=user.email, password="own-password-1"),
                     _request(**ticket), Response(), db)
    assert user.google_sub == "g-1"
    assert (await _round(db))[0] == "ok"


@pytest.mark.anyio
async def test_an_account_made_by_an_administrator_is_joined_at_once(db, monkeypatch):
    _world(monkeypatch, mode="closed")
    user = User(email="hong@example.ac.kr", name="나", password_hash=hash_password("temporary-1"),
                status=UserStatus.active, must_change_password=True)
    db.add(user)
    await db.commit()
    assert (await _round(db))[0] == "ok"
    assert user.google_sub == "g-1" and not user.must_change_password and not user.password_hash


@pytest.mark.anyio
@pytest.mark.parametrize("password", ["", "own-password-1"])
async def test_a_reissued_google_account_joins_once_the_old_one_is_unlinked(
        db, monkeypatch, password):
    user = User(email="hong@example.ac.kr", name="나", google_sub="g-old", status=UserStatus.active,
                password_hash=password and hash_password(password))
    boss = User(email="boss@example.ac.kr", name="관리자", password_hash="x",
                status=UserStatus.active)
    db.add_all([user, boss])
    await db.commit()
    _world(monkeypatch)
    assert (await _round(db))[0] == "other_account"

    await db.refresh(user)
    await db.refresh(boss)
    await admin.unlink_google(user.id, _request(), boss, db)
    assert user.google_sub is None and user.sessions_ended_at
    # an account with a password still asks for it
    assert (await _round(db))[0] == ("link" if password else "ok")
    await db.refresh(user)
    assert user.google_sub == (None if password else "g-1") and not user.must_change_password


@pytest.mark.anyio
async def test_a_forged_or_cancelled_return_signs_nobody_in(db, monkeypatch):
    _world(monkeypatch)
    assert (await _round(db, state="forged"))[0] == "expired"
    assert (await _round(db, error="access_denied"))[0] == "cancelled"
    assert (await _round(db, next="//evil.example/x"))[1] == "/"
    assert (await _round(db, next="/\\evil.example"))[1] == "/"
    bare = await google_auth.callback(_request(), db, state="s", code="c")
    assert "google=expired" in bare.headers["location"]


def test_it_stays_on_only_with_domains_a_client_and_an_address(monkeypatch):
    monkeypatch.setattr(admin.settings, "app_base_url", "")
    stored = {
        settings_store.GOOGLE_ENABLED: "on", settings_store.GOOGLE_CLIENT_ID: "c",
        settings_store.GOOGLE_CLIENT_SECRET: "s", settings_store.APP_BASE_URL: "https://x.kr",
        settings_store.SIGNUP_DOMAINS: "example.ac.kr",
    }
    admin._check_google(SystemSettingsIn(signup_mode="open"), stored)
    for taken in ({"signup_domains": " "}, {"google_client_id": ""},
                  {"google_client_secret": ""}, {"app_base_url": ""}):
        with pytest.raises(HTTPException) as refused:
            admin._check_google(SystemSettingsIn(**taken), stored)
        assert refused.value.status_code == 422
        admin._check_google(SystemSettingsIn(google_enabled="", **taken), stored)
