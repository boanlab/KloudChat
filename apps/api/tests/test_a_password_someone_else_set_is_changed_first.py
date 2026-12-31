"""Accounts an administrator makes or resets: the person's own password comes before the app."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.deps import current_user
from app.core.security import verify_password
from app.models.user import AuditEvent, PasswordReset, User, UserRole, UserStatus
from app.routers import admin, auth
from app.schemas.admin import CreateUserRequest, ResetPasswordRequest
from app.schemas.auth import PasswordChange
from app.schemas.auth import PasswordReset as ResetIn
from app.services import mail, settings_store

REQUEST = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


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

    async def credits():
        return 5000

    monkeypatch.setattr(admin, "provision_user", nothing)
    monkeypatch.setattr(admin.connector_defaults, "provide", nothing)
    monkeypatch.setattr(settings_store, "default_monthly_credits", credits)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all, tables=[metadata.tables[n] for n in (
                "users", "audit_events", "refresh_tokens", "credit_ledger", "password_resets",
                "legal_documents")])
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


@pytest.fixture
async def boss(db):
    user = User(email="boss@x.kr", name="관리자", password_hash="x", role=UserRole.admin,
                status=UserStatus.active)
    db.add(user)
    await db.commit()
    return user


def _mail(monkeypatch, *, works: bool = True) -> list[str]:
    sent: list[str] = []

    async def on():
        return True

    async def config():
        return {"baseUrl": "https://chat.example.org/"}

    async def send(*, to: str, subject: str, body: str):
        if not works:
            raise mail.MailError("거절")
        sent.append(body)

    monkeypatch.setattr(settings_store, "mail_enabled", on)
    monkeypatch.setattr(settings_store, "smtp_config", config)
    monkeypatch.setattr(mail, "send", send)
    return sent


async def _made(db, boss, **more):
    payload = CreateUserRequest(name="홍길동", email="Hong@Example.com", **more)
    made = await admin.create_user(payload, REQUEST, boss, db)
    return made, (await db.exec(select(User).where(User.email == "hong@example.com"))).one()


@pytest.mark.anyio
async def test_a_temporary_password_only_opens_the_change_screen(db, boss):
    made, user = await _made(db, boss)
    assert made.password and not made.mailed and user.status is UserStatus.active
    assert user.monthly_credits == 5000
    with pytest.raises(HTTPException) as shut:
        await current_user(user)
    assert shut.value.detail == "password_change_required"

    async def change(new: str):
        await auth.change_password(
            PasswordChange(current_password=made.password, new_password=new), REQUEST, Response(),
            user, db)

    with pytest.raises(HTTPException) as same:
        await change(made.password)
    assert same.value.detail == "same_password"
    await change("only-i-know-this")
    assert await current_user(user) is user

    with pytest.raises(HTTPException) as taken:
        await _made(db, boss)
    assert taken.value.status_code == 409
    trail = (await db.exec(select(AuditEvent))).all()
    assert "user.create" in {row.action for row in trail}
    assert not any(made.password in f"{row.target}{row.detail}" for row in trail)


@pytest.mark.anyio
async def test_an_invited_account_sets_its_password_from_the_mail(db, boss, monkeypatch):
    sent = _mail(monkeypatch)
    made, user = await _made(db, boss, invite=True)
    assert made.mailed and made.password is None
    token = sent[0].split("https://chat.example.org/reset?token=")[1].split()[0]
    ticket = (await db.exec(select(PasswordReset))).one()
    assert (ticket.expires_at - ticket.created_at).days >= 6

    # sqlite drops the zone the check compares with
    from datetime import UTC
    ticket.expires_at = ticket.expires_at.replace(tzinfo=UTC)
    await auth.reset_password(ResetIn(token=token, new_password="only-i-know-this"), REQUEST,
                              Response(), db)
    assert not user.must_change_password and verify_password("only-i-know-this",
                                                             user.password_hash)


@pytest.mark.anyio
async def test_a_failed_invitation_falls_back_to_a_temporary_password(db, boss, monkeypatch):
    _mail(monkeypatch, works=False)
    made, user = await _made(db, boss, invite=True)
    assert not made.mailed and verify_password(made.password, user.password_hash)
    assert user.must_change_password


@pytest.mark.anyio
async def test_a_reset_by_an_administrator_asks_for_a_new_one_but_not_from_themselves(db, boss):
    _, user = await _made(db, boss)
    user.must_change_password = False
    payload = ResetPasswordRequest(password="handed-over-pass")
    await admin.reset_password(user.id, payload, REQUEST, boss, db)
    assert user.must_change_password
    await admin.reset_password(boss.id, payload, REQUEST, boss, db)
    assert not boss.must_change_password
