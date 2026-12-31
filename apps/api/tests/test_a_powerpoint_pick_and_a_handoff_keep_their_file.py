"""The file picked on the screen holds on the server: a slides conversation asked for a
PowerPoint file is written by the deck pipeline and stored as that file, a hand-off carries
the pick, and a retry after a reload makes the same file."""

from __future__ import annotations

import inspect

import pytest
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.models.chat import ChatSession, SessionKind
from app.models.workspace import Artifact, ArtifactKind, ArtifactVersion
from app.routers import sessions, user_pipelines
from app.schemas.chat import HandoffIn, SendMessage


@compiles(JSONB, "sqlite")
def _jsonb_on_sqlite(type_, compiler, **kw) -> str:
    return "JSON"


@pytest.fixture
async def maker(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "file_storage_dir", str(tmp_path))
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: SQLModel.metadata.create_all(
            c, tables=[ChatSession.__table__, Artifact.__table__,
                       ArtifactVersion.__table__]))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def test_a_new_deck_is_a_powerpoint_file_and_an_old_web_deck_stays_one(maker):
    async with maker() as db:
        session = ChatSession(user_id="u1", kind=SessionKind.slides)
        db.add(session)
        await db.commit()
        # a new conversation: a PowerPoint file, picked or not
        assert await sessions.documents._deck_office_target(db, session, {"office": "pptx"})
        assert await sessions.documents._deck_office_target(db, session, {})
        # an existing document keeps its kind, whatever the turn says
        web = Artifact(user_id="u1", session_id=session.id, kind=ArtifactKind.deck,
                       title="d", data={"slides": []})
        db.add(web)
        await db.commit()
        session.artifact_id = web.id
        assert not await sessions.documents._deck_office_target(db, session, {"office": "pptx"})


async def test_the_written_deck_is_stored_as_a_powerpoint_file_and_versioned(maker):
    slides = [{"layout": "title", "title": "발표", "body": "부제"},
              {"layout": "bullets", "title": "요점", "bullets": ["하나", "둘"]}]
    async with maker() as db:
        session = ChatSession(user_id="u1", kind=SessionKind.slides)
        db.add(session)
        await db.commit()
        first = await sessions.documents._store_office_deck(
            db, session, user_id="u1", project_id=None, title="발표", summary="처음",
            slides=slides, tokens=None, template=None)
        await db.commit()
        made = await db.get(Artifact, first)
        assert made.kind is ArtifactKind.pptx and made.version == 1
        session.artifact_id = first
        again = await sessions.documents._store_office_deck(
            db, session, user_id="u1", project_id=None, title="발표", summary="다시",
            slides=slides, tokens=None, template=None,
            base={"artifactId": first, "version": 1})
        await db.commit()
        assert again == first
        await db.refresh(made)
        assert made.version == 2


def test_the_pick_is_part_of_the_contract_and_kept_for_a_retry():
    assert SendMessage(content="x", outputFormat="pptx").output_format == "pptx"
    assert HandoffIn(kind="slides", outputFormat="pptx").output_format == "pptx"
    source = inspect.getsource(sessions.send._send_message)
    assert '"outputFormat": payload.output_format' in source
    assert 'turn_options.get("outputFormat")' in source
    # a report made by the person's own pipeline is made as the file picked too
    assert "office: str" in inspect.getsource(user_pipelines.turn_response)
    assert "office=(" in source


def test_a_new_document_cannot_be_asked_for_as_a_web_page():
    from pydantic import ValidationError

    from app.routers.shelf import SheetRequest

    for value in ("web", "deck"):
        with pytest.raises(ValidationError):
            SendMessage(content="x", outputFormat=value)
        with pytest.raises(ValidationError):
            HandoffIn(kind="slides", outputFormat=value)
    with pytest.raises(ValidationError):
        SheetRequest(format="web")
    assert SheetRequest().format == "hwp"
    # a stored retry option naming the web page falls back to the default
    source = inspect.getsource(sessions.send._send_message)
    assert 'in ("hwp", "docx", "pptx")' in source and '"web"' not in source


async def test_a_new_report_with_no_file_named_is_a_hangul_file_and_an_old_web_one_stays(maker):
    async with maker() as db:
        session = ChatSession(user_id="u1", kind=SessionKind.report)
        db.add(session)
        await db.commit()
        assert await sessions.documents._office_target(db, session, {}) is ArtifactKind.hwp
        assert (
            await sessions.documents._office_target(db, session, {"office": "docx"})
            is ArtifactKind.docx
        )
        web = Artifact(user_id="u1", session_id=session.id, kind=ArtifactKind.report,
                       title="r", data={"sections": []})
        db.add(web)
        await db.commit()
        session.artifact_id = web.id
        assert await sessions.documents._office_target(db, session, {"office": "hwp"}) is None
