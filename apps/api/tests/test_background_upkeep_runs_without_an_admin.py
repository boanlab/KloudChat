"""Upkeep that runs on its own: hourly conversation retention, and the one-time push of every
key's model allowlist after the `local/` rename."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.governance import Governance
from app.models.security import AuditChain, AuditSeal
from app.models.settings import SystemSetting
from app.models.user import ApiKey, AuditEvent, User
from app.schemas.admin import GovernanceIn
from app.services import governance, settings_store
from app.services import litellm as litellm_service


async def test_retention_runs_every_interval_and_survives_a_failed_pass(monkeypatch):
    passes: list[int] = []

    async def sweep():
        passes.append(1)
        if len(passes) == 1:
            raise RuntimeError("db blip")
        return 0

    monkeypatch.setattr(governance, "sweep_once", sweep)
    task = asyncio.create_task(governance.watch_retention(interval=0))
    while len(passes) < 3:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(passes) >= 3


@pytest.fixture
async def local():
    metadata = MetaData()
    for table in SQLModel.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        copy.indexes.clear()  # sqlite: one name for the declared and the column index
        for column in copy.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
                column.server_default = None
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    tables = [metadata.tables[m.__tablename__] for m in (User, ApiKey, SystemSetting, AuditEvent,
                                                     AuditSeal, AuditChain)]
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all, tables=tables)

    def factory():
        return AsyncSession(engine, expire_on_commit=False)

    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.mark.parametrize(("years", "left"), [(0, {"new", "old"}), (1, {"new"})])
async def test_audit_events_past_their_retention_are_deleted(monkeypatch, local, years, left):
    async def policy(force: bool = False):
        return Governance(audit_retention_years=years)

    monkeypatch.setattr(governance, "current", policy)
    now = datetime.now(UTC)
    async with local() as db:
        db.add_all([AuditEvent(id="new", action="login", at=now - timedelta(days=360)),
                    AuditEvent(id="old", action="login", at=now - timedelta(days=370))])
        await db.commit()
        assert await governance.sweep_audit(db) == 2 - len(left)
        await db.commit()
        assert set((await db.exec(select(AuditEvent.id))).all()) == left


def test_a_year_before_leap_day_is_28_february():
    assert governance._years_before(datetime(2028, 2, 29), 1) == datetime(2027, 2, 28)


def test_audit_retention_is_whole_years():
    assert GovernanceIn(auditRetentionYears=1).audit_retention_years == 1
    with pytest.raises(ValidationError):
        GovernanceIn(auditRetentionYears=-1)


async def test_allowlists_are_pushed_once_and_retried_while_the_gateway_is_down(
        monkeypatch, local):
    async with local() as db:
        limited = User(id="u1", email="a@example.com", name="a", password_hash="x",
                       allowed_models=["local/qwen3.8-27b"],
                       litellm_key=settings_store.encrypt_secret("sk-own"))
        everything = User(id="u2", email="b@example.com", name="b", password_hash="x",
                          litellm_key=settings_store.encrypt_secret("sk-all"))
        db.add_all([limited, everything])
        db.add(ApiKey(user_id="u1", name="cli", secret=settings_store.encrypt_secret("sk-cli"),
                      preview="…cli"))
        await db.commit()
    pushed: list[tuple[str, list[str]]] = []
    up = {"value": False}

    async def configured():
        return True

    async def sync(user, secrets):
        if not up["value"]:
            return False
        pushed.append((user.id, list(secrets)))
        return True

    monkeypatch.setattr(litellm_service, "_configured", configured)
    monkeypatch.setattr(litellm_service, "sync_allowed_models", sync)

    # Gateway down: nothing marked done, so the next start tries again.
    assert await litellm_service.resync_allowlists_once(local) is False
    async with local() as db:
        assert settings_store.LITELLM_ALLOWLISTS_RESYNCED not in await settings_store.stored(db)
    up["value"] = True
    assert await litellm_service.resync_allowlists_once(local) is True
    # Only an account with an allowlist; its own key and its API keys alike.
    assert pushed == [("u1", ["sk-cli"])]
    assert await litellm_service.resync_allowlists_once(local) is True
    assert len(pushed) == 1


async def test_a_key_the_gateway_no_longer_knows_does_not_stop_the_others(monkeypatch) -> None:
    import httpx

    pushed: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        key = json.loads(request.content)["key"]
        pushed.append(key)
        return httpx.Response(404 if key == "sk-gone" else 200, json={})

    async def configured():
        return True

    async def client():
        return httpx.AsyncClient(transport=httpx.MockTransport(handle), base_url="http://gw")

    monkeypatch.setattr(litellm_service, "_configured", configured)
    monkeypatch.setattr(litellm_service, "_client", client)
    user = User(id="u1", email="a@example.com", name="a", password_hash="x",
                allowed_models=["local/qwen3.8-27b"],
                litellm_key=settings_store.encrypt_secret("sk-gone"))
    assert await litellm_service.sync_allowed_models(user, ["sk-cli"]) is True
    assert pushed == ["sk-gone", "sk-cli"]
