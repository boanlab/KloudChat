"""Choices on a model the gateway dropped go back to the administrator's defaults."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.chat import ChatSession, SessionKind
from app.models.user import AuditEvent, User
from app.models.workspace import Agent
from app.routers import admin
from app.schemas.admin import ModelPicksReset
from app.services import models as model_service

LIVE = {
    "litellmAvailable": True,
    "defaultChatModel": "local/new",
    "models": [
        {"id": "local/new", "kinds": ["chat", "report"], "strictLocal": True},
        {"id": "vendor/pic", "kinds": ["image"], "strictLocal": False},
        {"id": "local/pic", "kinds": ["image"], "strictLocal": True},
    ],
}


class _Request:
    headers = {"User-Agent": "tests"}
    client = None


@pytest.fixture
async def db(monkeypatch):
    metadata = MetaData()
    for table in SQLModel.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        for column in copy.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
                column.server_default = None
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all, tables=[metadata.tables[m.__tablename__] for m in (
            User, AuditEvent, ChatSession, Agent)])
    monkeypatch.setattr(admin, "client_ip", lambda request: "127.0.0.1")
    _serve(monkeypatch, LIVE)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        session.add_all([
            User(id="adm", email="admin@example.com", name="관리자", password_hash="x"),
            User(id="old", email="old@example.com", name="가", password_hash="x", preferences={
                "about_me": "연구원", "strict_image_model": "local/gone-pic",
                "model_by_kind": {"chat": "local/gone", "image": "vendor/pic"}}),
            User(id="ok", email="ok@example.com", name="나", password_hash="x", preferences={
                "model_by_kind": {"chat": "local/new"}, "strict_image_model": "local/pic"}),
            User(id="shut", email="shut@example.com", name="다", password_hash="x",
                 allowed_models=["local/gone"]),
            ChatSession(id="s1", user_id="old", model="local/gone"),
            ChatSession(id="s2", user_id="ok", model="local/new"),
            # served, but not for this surface
            ChatSession(id="s3", user_id="ok", kind=SessionKind.image, model="local/new"),
            Agent(id="a1", owner_id="ok", name="요약", slug="a1", model="local/gone"),
        ])
        await session.commit()
        yield session
    await engine.dispose()


def _serve(monkeypatch, catalogue):
    async def list_models(force=False):
        assert force
        return catalogue

    monkeypatch.setattr(model_service, "list_models", list_models)


async def _admin(db) -> User:
    return await db.get(User, "adm")


async def _reset(db, scope):
    return await admin.reset_model_picks(
        ModelPicksReset(scope=scope), _Request(), await _admin(db), db)


async def _prefs(db, user_id):
    return (await db.exec(select(User.preferences).where(User.id == user_id))).one()


async def test_the_report_counts_who_is_left_on_a_dropped_model(db):
    out = await admin.model_picks_report(await _admin(db), db)
    rows = {row["id"]: row for row in out["models"]}
    assert rows["local/gone"] == {"id": "local/gone", "users": 1, "conversations": 1,
                                  "agents": 1}
    assert rows["local/gone-pic"]["users"] == 1
    assert rows["local/new"]["conversations"] == 1
    # one person with two dropped choices is one person
    assert (out["users"], out["choosing"], out["lockedOut"]) == (1, 2, 1)


async def test_only_dropped_choices_are_cleared(db):
    out = await _reset(db, "unavailable")
    assert out["changed"] == {"users": 1, "conversations": 2, "agents": 1}
    assert await _prefs(db, "old") == {
        "about_me": "연구원", "model_by_kind": {"image": "vendor/pic"}}
    assert await _prefs(db, "ok") == {
        "model_by_kind": {"chat": "local/new"}, "strict_image_model": "local/pic"}
    db.expunge_all()
    first = await db.get(ChatSession, "s1")
    assert first.model == ""
    assert (await db.get(ChatSession, "s2")).model == "local/new"
    assert (await db.get(Agent, "a1")).model == ""
    assert (out["users"], out["conversations"], out["agents"]) == (0, 0, 0)
    event = (await db.exec(select(AuditEvent))).one()
    assert event.action == "user.model_picks_reset"
    assert event.event_metadata["scope"] == "unavailable"
    assert "local/gone" in event.event_metadata["models"]


async def test_everyone_goes_back_to_the_defaults(db):
    out = await _reset(db, "all")
    assert out["changed"]["users"] == 2 and out["choosing"] == 0
    assert await _prefs(db, "old") == {"about_me": "연구원"}
    assert await _prefs(db, "ok") == {}
    # a conversation on a served model keeps it
    db.expunge_all()
    assert (await db.get(ChatSession, "s2")).model == "local/new"


@pytest.mark.parametrize("catalogue", [
    {**LIVE, "litellmAvailable": False, "models": []}, {**LIVE, "models": []}])
async def test_a_silent_gateway_clears_nothing(db, monkeypatch, catalogue):
    _serve(monkeypatch, catalogue)
    with pytest.raises(HTTPException) as refused:
        await _reset(db, "all")
    assert refused.value.status_code == 503
    assert (await _prefs(db, "old"))["model_by_kind"]["chat"] == "local/gone"


async def test_a_dropped_default_is_replaced_first(db, monkeypatch):
    _serve(monkeypatch, {**LIVE, "defaultChatModel": ""})
    with pytest.raises(HTTPException) as refused:
        await _reset(db, "unavailable")
    assert refused.value.detail == "default_model_unavailable"
