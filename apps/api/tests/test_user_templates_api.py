"""A person's template, left from the retired editor, becomes an agent of theirs once."""

from __future__ import annotations

import pytest
from sqlalchemy import JSON, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.chat import ChatSession, Message
from app.models.user import AuditEvent, User
from app.models.workspace import (
    Agent,
    DesignSystem,
    Project,
    Skill,
    StoredFile,
    UserPipeline,
    UserTemplate,
)
from app.services import design_templates, doc_formats, process_settings, user_templates


@pytest.fixture
async def db():
    metadata = MetaData()
    for table in SQLModel.metadata.sorted_tables:
        copy = table.to_metadata(metadata)
        for column in copy.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
                column.server_default = None
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all, tables=[
            metadata.tables[m.__tablename__] for m in (
                User, UserTemplate, Agent, DesignSystem, Project, ChatSession, Message,
                StoredFile, Skill, UserPipeline, AuditEvent)])
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
    await engine.dispose()


async def _people(db):
    me = User(email="me@example.com", name="나", password_hash="x")
    other = User(email="o@example.com", name="남", password_hash="x")
    db.add_all([me, other])
    await db.commit()
    return me, other


async def _stored(db, owner, **over) -> UserTemplate:
    """A template with the shipped 회의록's fields, as the editor stored them."""
    shipped = design_templates.get("doc-minutes")
    fmt = doc_formats.BY_ID[shipped.doc_format]
    row = UserTemplate(owner_id=owner.id, **{
        "name": "우리 회의록", "description": shipped.description,
        "instructions": shipped.instructions, "checklist": shipped.checklist,
        "genre": shipped.genre, "example_prompt": "회의 메모를 정리해 줘.",
        "doc_format": {"label": fmt.label, "fields": list(fmt.fields),
                       "numbering": fmt.numbering},
        "check_skills": list(shipped.check_skills),
        "questions": [dict(q) for q in shipped.questions],
        "process": process_settings.stored_form(dict(shipped.process)), "body_face": "serif",
        **over})
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def _local(db):
    return lambda: AsyncSession(db.bind, expire_on_commit=False)


async def _agents(db) -> list[Agent]:
    async with _local(db)() as fresh:
        return list((await fresh.exec(select(Agent).order_by(Agent.slug))).all())


async def test_a_template_becomes_an_agent_with_its_format_questions_checks_and_process(db):
    me, _ = await _people(db)
    row = await _stored(db, me)
    process = row.process
    assert await user_templates.move_to_agents(_local(db)) == 1
    (agent,) = await _agents(db)
    shipped = design_templates.get("doc-minutes")
    assert (agent.owner_id, agent.kinds, agent.surface) == (me.id, ["report"], "report")
    assert agent.name == "우리 회의록" and agent.doc_format == "minutes"
    assert [q["id"] for q in agent.gap_questions] == [q["id"] for q in shipped.questions]
    assert agent.check_skills == list(shipped.check_skills)
    assert agent.process_settings == process
    assert agent.design_brief == "본문은 명조."
    assert agent.starters == ["회의 메모를 정리해 줘."]
    assert shipped.instructions.strip()[:40] in agent.system_prompt
    # the row stays for what was made with it, and is moved once
    async with _local(db)() as fresh:
        assert (await fresh.get(UserTemplate, row.id)).agent_id == agent.id
    assert await user_templates.move_to_agents(_local(db)) == 0
    assert len(await _agents(db)) == 1


async def test_one_its_owner_already_made_into_an_agent_is_not_doubled(db):
    me, other = await _people(db)
    row = await _stored(db, me)
    db.add(Agent(owner_id=me.id, slug="우리-회의록", **user_templates.agent_fields(row)))
    # another person's agent of the same handle is no obstacle, nor is it theirs
    await _stored(db, other)
    await db.commit()
    assert await user_templates.move_to_agents(_local(db)) == 1
    assert sorted(a.owner_id for a in await _agents(db)) == sorted([me.id, other.id])


async def test_a_template_of_its_own_format_carries_it_in_the_instructions(db):
    me, _ = await _people(db)
    await _stored(db, me, doc_format={"label": "현장 점검표", "fields": ["점검일", "점검자"],
                                      "numbering": "korean"})
    await user_templates.move_to_agents(_local(db))
    (agent,) = await _agents(db)
    assert agent.doc_format is None
    assert "문서 이름: 현장 점검표" in agent.system_prompt
    assert "점검일, 점검자" in agent.system_prompt
