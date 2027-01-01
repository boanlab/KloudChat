"""Terms and privacy documents: private drafts, versions by date, agreement at sign-up."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.governance import Governance
from app.models.user import AuditEvent, User, UserRole
from app.routers import announcements as board
from app.routers import auth
from app.routers import legal as router
from app.routers.legal import PublishIn
from app.schemas.auth import AgreementsIn, SignupRequest
from app.services import announcements, governance, legal, settings_store

ADMIN = SimpleNamespace(id="admin")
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

    async def policy(force: bool = False):
        return Governance(retention_days=90, internal_data_strict_local=True)

    async def brand():
        return {"name": "우리AI", "logo": ""}

    async def nothing_set(force: bool = False):
        return {}

    monkeypatch.setattr(settings_store, "all_values", nothing_set)
    monkeypatch.setattr(governance, "current", policy)
    monkeypatch.setattr(settings_store, "brand", brand)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all, tables=[
                metadata.tables[n] for n in (
                    "users", "legal_documents", "audit_events", "refresh_tokens",
                    "announcements", "announcement_reads")])
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


def _text(days: int = 0, ko: str = "본문", ask: bool = True) -> PublishIn:
    return PublishIn(body_ko=ko, effective_on=legal.today() + timedelta(days=days),
                     ask_again=ask)


async def _publish(db, kind: str, **kwargs):
    return await router.publish(kind, _text(**kwargs), REQUEST, ADMIN, db)


@pytest.mark.anyio
@pytest.mark.parametrize("kind", legal.KINDS)
@pytest.mark.parametrize("lang", ["ko", "en"])
async def test_the_starter_text_carries_the_service_and_its_policy(db, monkeypatch, kind, lang):
    async def google():
        return SimpleNamespace(enabled=True)

    assert "Google" not in await legal.starter(kind, lang)
    monkeypatch.setattr(legal.google_signin, "config", google)
    text = await legal.starter(kind, lang)
    assert ("Google" in text) == (kind in ("privacy", "collection"))
    assert "우리AI" in text and "{{" not in text
    assert legal.blanks(text), "기관이 채울 항목"
    if kind in ("privacy", "collection"):
        assert "90" in text


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["privacy", "collection"])
async def test_the_starter_text_states_the_audit_retention_once_it_is_set(db, monkeypatch, kind):
    assert "【접속 기록 보유 기간】" in await legal.starter(kind, "ko")

    async def policy(force: bool = False):
        return Governance(audit_retention_years=3)

    monkeypatch.setattr(governance, "current", policy)
    ko, en = await legal.starter(kind, "ko"), await legal.starter(kind, "en")
    assert "| 3년 |" in ko and "접속 기록 보유 기간" not in ko
    assert "| 3 years |" in en and "Access record retention" not in en


@pytest.mark.anyio
async def test_a_draft_is_for_administrators_only(db):
    saved = await router.save_draft("terms", _text(ko="【기관명】 약관"), ADMIN, db)
    assert saved["source"] == "draft" and saved["bodyKo"] == "【기관명】 약관"
    assert await legal.summary(db) == []
    with pytest.raises(HTTPException) as gone:
        await router.read_document("terms", db)
    assert gone.value.status_code == 404


@pytest.mark.anyio
async def test_text_with_blanks_or_no_date_is_not_published(db):
    for payload in (_text(ko="【기관명】"), _text(ko=" "), PublishIn(body_ko="본문"),
                    PublishIn(body_ko="본문", body_en="【Name】", effective_on=legal.today())):
        with pytest.raises(HTTPException) as refused:
            await router.publish("terms", payload, REQUEST, ADMIN, db)
        assert refused.value.status_code == 422
    assert await legal.versions(db) == []


@pytest.mark.anyio
async def test_a_scheduled_version_waits_for_its_date(db):
    await _publish(db, "privacy", ko="첫 버전")
    editor = await _publish(db, "privacy", ko="다음 버전", days=30)
    assert [v["state"] for v in editor["versions"]] == ["scheduled", "current"]

    shown = await router.read_document("privacy", db)
    assert shown["version"] == 1 and shown["bodyKo"].strip() == "첫 버전"
    assert (await router.read_document("privacy", db, version=2))["state"] == "scheduled"
    rows = await legal.versions(db, "privacy")
    assert legal.standing(rows, legal.today() + timedelta(days=30)).version == 2

    with pytest.raises(HTTPException) as early:
        await _publish(db, "privacy", days=10)
    assert early.value.status_code == 422


@pytest.mark.anyio
async def test_an_unpublished_version_gives_way_to_the_one_before(db):
    await _publish(db, "terms", ko="하나")
    await _publish(db, "terms", ko="둘")
    editor = await router.withdraw("terms", 2, REQUEST, ADMIN, db)
    assert [v["state"] for v in editor["versions"]] == ["withdrawn", "current"]
    assert (await router.read_document("terms", db))["version"] == 1
    with pytest.raises(HTTPException):
        await router.read_document("terms", db, version=2)
    # its number is not used again: agreements name it
    assert (await _publish(db, "terms", ko="셋"))["versions"][0]["version"] == 3
    actions = (await db.exec(select(AuditEvent.action))).all()
    assert actions.count("legal.publish") == 3 and actions.count("legal.withdraw") == 1


@pytest.mark.anyio
async def test_sign_up_agrees_to_the_version_shown(db, monkeypatch):
    async def open_policy():
        return settings_store.SignupPolicy("approval", "database", [], False, False)

    monkeypatch.setattr(settings_store, "signup_policy", open_policy)
    monkeypatch.setattr(auth, "_check_ip", lambda *_: None)
    db.add(User(email="admin@x.kr", name="관리자", password_hash="x", role=UserRole.admin))
    await db.commit()
    await _publish(db, "terms")
    await _publish(db, "privacy")

    async def sign_up(email: str, **agreed: int):
        payload = SignupRequest(email=email, password="long-enough-pw", name="가", agreed=agreed)
        return await auth.signup(payload, REQUEST, Response(), db)

    for agreed in ({}, {"terms": 2}, {"privacy": 1}):
        with pytest.raises(HTTPException) as refused:
            await sign_up("new@example.com", **agreed)
        assert refused.value.detail == "agreement_required"

    made = await sign_up("new@example.com", terms=1)
    assert made.user.agreements["terms"]["version"] == 1
    assert "privacy" not in made.user.agreements


async def _due(db, user) -> list[tuple[str, int, bool]]:
    found = await legal.due(db, user.agreements, joined=user.created_at)
    return [(d["kind"], d["version"], d["revised"]) for d in found]


@pytest.mark.anyio
async def test_a_revision_is_agreed_to_again_at_the_next_sign_in(db):
    user = User(email="old@example.com", name="나", password_hash="x")
    db.add(user)
    await db.commit()

    async def agree(**agreed: int):
        return await auth.agree(AgreementsIn(agreed=agreed), REQUEST, user, db)

    # in before any document: asked once it is in force, not while it is only announced
    await _publish(db, "privacy")
    await _publish(db, "collection", days=7)
    assert await _due(db, user) == []
    await _publish(db, "terms")
    assert await _due(db, user) == [("terms", 1, False)]
    assert (await auth._issue_session(db, Response(), user)).agreements_due[0]["kind"] == "terms"

    assert (await agree(terms=9)).agreements_due and not user.agreements
    assert (await agree(terms=1)).agreements_due == []

    await _publish(db, "terms", ko="오타 수정", ask=False)
    assert await _due(db, user) == []
    await _publish(db, "terms", ko="개정")
    await _publish(db, "terms", ko="개정 뒤 오타 수정", ask=False)
    # asked for the text now shown, though the change came a version earlier
    assert await _due(db, user) == [("terms", 4, True)]
    await agree(terms=4)
    assert await _due(db, user) == [] and user.agreements["terms"]["version"] == 4

    rows = (await db.exec(select(AuditEvent).where(AuditEvent.action == "terms.agree"))).all()
    assert [row.detail for row in rows] == ["terms=1", "terms=4"]


@pytest.mark.anyio
async def test_a_coming_revision_is_announced_until_it_takes_effect(db):
    user = User(email="old@example.com", name="나", password_hash="x")
    db.add(user)
    await db.commit()
    await _publish(db, "terms")
    assert await announcements.for_user(db, user) == []
    await db.refresh(user)

    await _publish(db, "terms", days=7)
    db.expire_all()
    await db.refresh(user)
    (told,) = await announcements.for_user(db, user)
    assert told["bar"] and "이용약관 개정 안내" in told["titleKo"]
    assert "/legal/terms?version=2" in told["bodyKo"] and "동의" in told["bodyKo"]
    (row,) = (await board.list_all(ADMIN, db, limit=20, offset=0))["items"]
    assert row["endsOn"] == legal.today() + timedelta(days=6)

    await router.withdraw("terms", 2, REQUEST, ADMIN, db)
    assert await announcements.for_user(db, user) == []


def test_the_day_of_a_moment_is_the_day_where_the_service_is_used(monkeypatch):
    monkeypatch.setattr(legal.settings, "timezone", "Asia/Seoul")
    # half past midnight in Seoul is still the day before in UTC
    assert legal.local_date(datetime(2026, 12, 31, 15, 30, tzinfo=UTC)) == date(2027, 1, 1)
    assert legal.local_date(datetime(2026, 12, 31, 14, 30)) == date(2026, 12, 31)


@pytest.mark.anyio
async def test_an_announcement_shows_in_its_days_and_stays_closed(db):
    today = legal.today()
    user = User(email="old@example.com", name="나", password_hash="x")
    db.add(user)
    await db.commit()
    await db.refresh(user)

    async def post(title: str, **more):
        return await board.create(
            board.AnnouncementIn(title_ko=title, **more), REQUEST, ADMIN, db)

    await post("새 기능")
    outage = await post("점검", important=True, on_login=True, ends_on=today)
    await post("다음 주", important=True, on_login=True, starts_on=today + timedelta(days=7))
    await post("지난 점검", important=True, on_login=True, starts_on=today - timedelta(days=9),
               ends_on=today - timedelta(days=8))

    seen = {row["titleKo"]: (row["unread"], row["bar"])
            for row in await announcements.for_user(db, user)}
    assert seen == {"점검": (True, True), "새 기능": (True, False), "지난 점검": (True, False)}
    assert [row["titleKo"] for row in await announcements.on_login(db)] == ["점검"]

    # twice: a bar closed in two tabs
    for _ in range(2):
        await board.read_announcements(board.ReadIn(ids=[outage["id"], "gone"]), user, db)
    assert not any(row["bar"] for row in await announcements.for_user(db, user))

    newcomer = User(email="new@example.com", name="다", password_hash="x")
    db.add(newcomer)
    await db.commit()
    await db.refresh(newcomer)
    assert [row["titleKo"] for row in await announcements.for_user(db, newcomer)
            if row["unread"]] == ["점검"]

    await board.remove(outage["id"], REQUEST, ADMIN, db)
    assert await announcements.on_login(db) == []
    with pytest.raises(HTTPException) as backwards:
        await post("거꾸로", starts_on=today, ends_on=today - timedelta(days=1))
    assert backwards.value.status_code == 422
