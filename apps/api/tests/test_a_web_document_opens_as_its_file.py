"""A web report or deck made before documents became files opens as one: a 한글 file for the
report, a PowerPoint file for the deck, in the same conversation, which goes on with the file;
opened again, the same file comes back."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.models.chat import ChatSession, SessionKind
from app.models.user import User
from app.models.workspace import Artifact, ArtifactKind, ArtifactVersion
from app.routers import workspace


@compiles(JSONB, "sqlite")
def _jsonb_on_sqlite(type_, compiler, **kw) -> str:
    return "JSON"


def _user(user_id: str = "u1") -> User:
    return User(id=user_id, email=f"{user_id}@example.test", password_hash="unused", name="이름")


@pytest.fixture
async def maker(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "file_storage_dir", str(tmp_path))

    async def no_form(_artifact):
        return None

    monkeypatch.setattr(workspace, "_deck_form", no_form)
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: SQLModel.metadata.create_all(
            c, tables=[ChatSession.__table__, Artifact.__table__, ArtifactVersion.__table__]))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _web(db, kind: ArtifactKind, data: dict) -> tuple[ChatSession, Artifact]:
    session = ChatSession(user_id="u1", kind=SessionKind.slides if kind is ArtifactKind.deck
                          else SessionKind.report)
    db.add(session)
    await db.commit()
    web = Artifact(user_id="u1", session_id=session.id, kind=kind, title="분기 실적", data=data)
    db.add(web)
    await db.commit()
    session.artifact_id = web.id
    db.add(session)
    await db.commit()
    return session, web


async def test_a_web_report_becomes_a_hangul_file_and_the_conversation_follows(maker):
    async with maker() as db:
        session, web = await _web(db, ArtifactKind.report, {"sections": [
            {"id": "s1", "heading": "개요", "level": 1, "status": "done",
             "content": "매출이 12% 늘었다."}], "sources": []})
        made = await workspace.web_document_as_file(web.id, _user(), db)
        assert made.kind == "hwp" and made.title == "분기 실적"
        await db.refresh(session)
        await db.refresh(web)
        assert session.artifact_id == made.id
        assert web.data["convertedTo"] == made.id and web.data["sections"]
        file = await db.get(Artifact, made.id)
        assert "매출이 12% 늘었다." in file.data["text"]
        # opened again: the same file, no second copy
        again = await workspace.web_document_as_file(web.id, _user(), db)
        assert again.id == made.id


async def test_a_web_deck_becomes_a_powerpoint_file(maker):
    async with maker() as db:
        session, web = await _web(db, ArtifactKind.deck, {"slides": [
            {"layout": "title", "title": "분기 실적", "body": "3분기"},
            {"layout": "bullets", "title": "요점", "bullets": ["매출 12% 증가"]}]})
        made = await workspace.web_document_as_file(web.id, _user(), db)
        assert made.kind == "pptx"
        file = await db.get(Artifact, made.id)
        assert "매출 12% 증가" in file.data["text"]
        await db.refresh(session)
        assert session.artifact_id == made.id


async def test_only_the_owners_web_documents_are_turned(maker):
    async with maker() as db:
        _session, web = await _web(db, ArtifactKind.report, {"sections": []})
        with pytest.raises(HTTPException):
            await workspace.web_document_as_file(web.id, _user("someone-else"), db)
        image = Artifact(user_id="u1", kind=ArtifactKind.image, title="그림", data={})
        db.add(image)
        await db.commit()
        with pytest.raises(HTTPException) as refused:
            await workspace.web_document_as_file(image.id, _user(), db)
        assert refused.value.detail == "not_a_web_document"
