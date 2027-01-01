"""Sealed audit events cannot be changed, removed or slipped in unnoticed, and the events that
look like a break-in reach the administrators once."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import JSON, BigInteger, Integer, MetaData, delete, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.security import AuditChain, AuditSeal, SecurityAlert
from app.models.user import AuditEvent, User, UserRole, UserStatus
from app.services import audit_chain, mail, security_alerts, settings_store


@pytest.fixture
async def factory(monkeypatch):
    metadata = MetaData()
    for table in SQLModel.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        copy.indexes.clear()
        for column in copy.columns:
            if isinstance(column.type, JSONB):
                column.type, column.server_default = JSON(), None
            elif isinstance(column.type, BigInteger):
                column.type = Integer()
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all, tables=[
            metadata.tables[m.__tablename__]
            for m in (User, AuditEvent, AuditSeal, AuditChain, SecurityAlert)])

    def make():
        return AsyncSession(engine, expire_on_commit=False)

    async def no_mail():
        return False

    monkeypatch.setattr(security_alerts, "SessionLocal", make)
    monkeypatch.setattr(settings_store, "mail_enabled", no_mail)
    monkeypatch.setattr(security_alerts, "_mail_after", 0.0)
    try:
        yield make
    finally:
        await engine.dispose()


def _event(n: int, *, ago: timedelta = timedelta(minutes=1), **kw) -> AuditEvent:
    row = {"id": f"e{n}", "action": "settings.update", "target": "t", "ip": "203.0.113.1",
           "event_metadata": {"b": 1, "a": [n]}, "at": datetime.now(UTC) - ago} | kw
    return AuditEvent(**row)


async def _add(factory, *rows) -> None:
    async with factory() as db:
        db.add_all(rows)
        await db.commit()


async def _do(factory, *statements) -> None:
    async with factory() as db:
        for statement in statements:
            await db.exec(statement)
        await db.commit()


async def _check(factory) -> dict:
    async with factory() as db:
        return await security_alerts.verify(db)


async def _alerts(factory) -> list[SecurityAlert]:
    async with factory() as db:
        return list((await db.exec(select(SecurityAlert).order_by(SecurityAlert.kind))).all())


async def test_an_untouched_trail_passes_and_grows(factory):
    await _add(factory, *(_event(n) for n in range(5)))
    await security_alerts.run_once()
    await _add(factory, _event(5))
    await security_alerts.run_once()
    result = await _check(factory)
    assert (result["ok"], result["checked"]) == (True, 6)
    assert await _alerts(factory) == []


@pytest.mark.parametrize(("harm", "found"), [
    ([update(AuditEvent).where(col(AuditEvent.id) == "e2").values(target="other")],
     {"changed": 1}),
    ([delete(AuditEvent).where(col(AuditEvent.id) == "e2")], {"missing": 1}),
    ([delete(AuditEvent).where(col(AuditEvent.id) == "e2"),
      delete(AuditSeal).where(col(AuditSeal.event_id) == "e2")], {"missing": 1}),
    # the newest ones cut off, the chain's end moved to match
    ([delete(AuditEvent).where(col(AuditEvent.id) == "e4"),
      delete(AuditSeal).where(col(AuditSeal.seq) == 5),
      update(AuditChain).values(head_seq=4)], {"ends": False}),
])
async def test_harm_is_found_and_reported_once(factory, harm, found):
    await _add(factory, *(_event(n, ago=timedelta(minutes=9 - n)) for n in range(5)))
    await security_alerts.run_once()
    await _do(factory, *harm)
    # later passes do not sign it over
    await _add(factory, _event(9))
    await security_alerts.run_once()
    result = await _check(factory)
    assert not result["ok"]
    assert {k: result[k] for k in found} == found
    await _check(factory)
    assert [(a.kind, a.count) for a in await _alerts(factory)] == [("audit_tampered", 1)]


async def test_an_event_slipped_into_the_past_is_found(factory):
    await _add(factory, _event(1))
    await security_alerts.run_once()
    await _add(factory, _event(2, ago=timedelta(days=5)))
    await security_alerts.run_once()
    assert (await _check(factory))["unsealed"] == 1


async def test_a_removed_chain_or_another_key_is_reported(factory, monkeypatch):
    await _add(factory, _event(1, ago=timedelta(hours=3)))
    await security_alerts.run_once()
    await _do(factory, update(SecurityAlert).values(acknowledged_at=datetime.now(UTC)))
    await _do(factory, delete(AuditSeal), delete(AuditChain))
    await security_alerts.run_once()
    monkeypatch.setattr(audit_chain.settings, "secret_key", "k" * 40)
    await security_alerts.run_once()
    rows = await _alerts(factory)
    assert [(a.kind, a.count) for a in rows] == [("audit_restarted", 1), ("audit_restarted", 2)]
    assert (await _check(factory))["ok"]


async def test_retention_cuts_the_old_end_and_the_rest_still_passes(factory):
    await _add(factory, *(_event(n, ago=timedelta(days=400 - n)) for n in range(3)),
               *(_event(n, ago=timedelta(days=9 - n)) for n in range(3, 6)))
    async with factory() as db:
        assert await audit_chain.purge(db, datetime.now(UTC) - timedelta(days=365)) == 3
        await db.commit()
        assert set((await db.exec(select(AuditEvent.id))).all()) == {"e3", "e4", "e5"}
    result = await _check(factory)
    assert (result["ok"], result["checked"]) == (True, 3)


async def test_a_privacy_event_waits_for_its_answer(factory):
    await _add(factory, _event(1, action="privacy.mask_external"),
               _event(2, action="privacy.mask_external", ago=timedelta(hours=7)))
    await security_alerts.run_once()
    async with factory() as db:
        assert (await db.exec(select(AuditSeal.event_id))).all() == ["e2"]


async def test_committed_events_are_copied_to_the_log_and_rolled_back_ones_are_not(
        factory, caplog):
    with caplog.at_level(logging.INFO, logger="kchat.audit"):
        await _add(factory, _event(1, target="줄\n바꿈"))
        async with factory() as db:
            db.add(_event(2))
            await db.flush()
            await db.rollback()
    lines = [r.getMessage() for r in caplog.records if r.name == "kchat.audit"]
    assert len(lines) == 1 and "\n" not in lines[0]
    assert json.loads(lines[0]) | {"at": ""} == {
        "id": "e1", "at": "", "actor": None, "action": "settings.update", "target": "줄\n바꿈",
        "detail": "", "metadata": {"b": 1, "a": [1]}, "ip": "203.0.113.1", "severity": "info"}


async def test_break_in_signs_raise_alerts_and_repeats_are_counted(factory):
    def failed(n, who, ip):
        return _event(n, action="login", detail="failed", target=who, ip=ip)

    await _add(factory, User(id="a1", email="boss@example.com", name="b", password_hash="x"),
               *(failed(n, "lock@example.com", "198.51.100.1") for n in range(5)),
               *(failed(100 + n, f"u{n}@example.com", "198.51.100.2") for n in range(20)),
               _event(200, action="login", detail="refresh_reuse", actor_id="a1", target=""),
               _event(201, action="user.role", detail="role=admin", target="new@example.com",
                      actor_id="a1"),
               _event(202, action="user.role", detail="role=user", target="old@example.com"),
               # history
               _event(203, action="login", detail="locked", target="past@example.com",
                      ago=timedelta(days=3)))
    await security_alerts.run_once()
    await _add(factory, failed(300, "lock@example.com", "198.51.100.1"))
    await security_alerts.run_once()
    rows = {(a.kind, a.subject): a for a in await _alerts(factory)}
    assert set(rows) == {
        ("login_locked", "lock@example.com"), ("login_spray", "198.51.100.2"),
        ("token_reuse", "boss@example.com"), ("admin_granted", "new@example.com"),
        ("audit_restarted", "")}
    assert rows["login_locked", "lock@example.com"].count == 2
    assert rows["admin_granted", "new@example.com"].detail["by"] == "boss@example.com"


async def test_new_alerts_are_mailed_once_to_active_administrators(factory, monkeypatch):
    sent: list[tuple[str, str, str]] = []

    async def on():
        return True

    async def config():
        return {"baseUrl": "https://chat.example.com/"}

    async def send(*, to, subject, body):
        sent.append((to, subject, body))

    monkeypatch.setattr(settings_store, "mail_enabled", on)
    monkeypatch.setattr(settings_store, "smtp_config", config)
    monkeypatch.setattr(mail, "send", send)
    await _add(factory,
               User(id="a1", email="boss@example.com", name="b", password_hash="x",
                    role=UserRole.admin, status=UserStatus.active),
               User(id="a2", email="off@example.com", name="o", password_hash="x",
                    role=UserRole.admin, status=UserStatus.suspended),
               User(id="u1", email="user@example.com", name="u", password_hash="x",
                    status=UserStatus.active),
               _event(1, action="user.role", detail="role=admin", target="new@example.com"))
    await security_alerts.run_once()
    await security_alerts.run_once()
    assert [to for to, _, _ in sent] == ["boss@example.com"]
    assert "1건" in sent[0][1] and "new@example.com" in sent[0][2]
    assert "https://chat.example.com/admin/governance" in sent[0][2]
