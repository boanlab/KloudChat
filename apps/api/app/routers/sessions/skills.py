"""Knowledge shelf and skills a turn brings."""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, or_
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.deps import DbSession
from app.models.chat import ChatSession, SessionKind
from app.models.user import User
from app.models.workspace import Agent as WorkspaceAgent
from app.models.workspace import Project, Skill, StoredFile
from app.services import agent_material, form_files, sandbox, skill_specs, source_selection
from app.services import knowledge as knowledge_service
from app.services.workspace_context import surface_body


async def _knowledge_shelf(
    db: AsyncSession, user: User, session: ChatSession, agent: WorkspaceAgent | None
) -> tuple[list[tuple[str, str, str | None]], str]:
    """Documents `search_knowledge` may search this turn, and their index collection."""
    attached = await sandbox.attached_ids(db, session.id)
    sources = await agent_material.sources(db, user.id, agent)
    from_agents = {source.id for source in sources}
    rows = (
        await db.exec(
            select(StoredFile)
            .where(or_(
                and_(
                    StoredFile.user_id == user.id,
                    or_(
                        StoredFile.session_id == session.id,
                        col(StoredFile.id).in_(attached),
                        StoredFile.project_id == (session.project_id or ""),
                    ),
                ),
                agent_material.files_of(sources),
            ))
            .order_by(col(StoredFile.created_at))
        )
    ).all()
    # a form the conversation follows is not material
    forms = form_files.attached_ids(session)
    rows = [row for row in rows if row.id not in forms and row.role is None]
    # project sources the conversation switched off (지식 서가) are not searched
    if session.project_id:
        rows = source_selection.keep(rows, await source_selection.excluded(db, session.id))
    shelf = [
        (row.name, row.text, row.source_url
         # a lent file does not open for the person asking
         or (knowledge_service.video_link(row.id)
             if row.media_state == "done" and row.user_id == user.id else None))
        for row in rows
        if row.text
        and (
            row.agent_id in from_agents
            or ((row.session_id == session.id or row.id in attached)
                and row.project_id is None and row.agent_id is None)
            # project knowledge too: overflow still searchable by passage
            or (row.project_id and row.project_id == session.project_id and row.agent_id is None)
        )
    ]
    if session.agent_id:
        # each source's own collection; an agent whose files are not lent is not searched
        return shelf, ",".join(source.index_key for source in sources if source.index_key)
    if session.project_id:
        # pre-project uploads indexed under the conversation key, so both searched
        project = await db.get(Project, session.project_id)
        if project is not None and project.index_key:
            keys = [project.index_key] + ([session.index_key] if session.index_key else [])
            return shelf, ",".join(keys)
    return shelf, session.index_key or ""


async def _has_agent_material(
    db: AsyncSession, user: User, agent: WorkspaceAgent | None
) -> bool:
    """Whether the agent has shelf material, which nothing else puts in the prompt."""
    return await agent_material.present(
        db, await agent_material.sources(db, user.id, agent))


#: Skills offered per turn; description stays a paragraph, not a catalogue.
_SKILL_SHELF_LIMIT = 12


def _agent_allows_skill(agent: WorkspaceAgent | None, skill: Skill) -> bool:
    """The agent's skill allowlist, read the way `_resolve_skills` reads it."""
    if agent is None or agent.skill_ids is None:
        return True
    allowed = set(agent.skill_ids)
    # store install is a copy; allowlist naming the origin covers it
    return skill.id in allowed or bool(skill.origin_id and skill.origin_id in allowed)


async def _standing_skill_ids(
    db: AsyncSession, user: User, session: ChatSession, agent: WorkspaceAgent | None
) -> list[str]:
    """Conversation's standing skills still applicable; stale ones pruned quietly."""
    ids = [str(x) for x in (session.skill_ids or [])]
    if not ids:
        return []
    rows = (
        await db.exec(
            select(Skill).where(Skill.owner_id == user.id, col(Skill.id).in_(ids))
        )
    ).all()
    by_id = {skill.id: skill for skill in rows}
    kept = [
        skill_id
        for skill_id in ids
        if (skill := by_id.get(skill_id)) is not None
        and skill.enabled
        and (not skill.kinds or session.kind.value in skill.kinds)
        and _agent_allows_skill(agent, skill)
    ]
    if kept != ids:
        session.skill_ids = kept
        db.add(session)
    return kept


async def _skill_shelf(
    db: AsyncSession, user: User, *, agent: WorkspaceAgent | None = None, exclude: set[str]
) -> list[tuple[str, str, str]]:
    """Enabled chat skills not picked this turn, for `use_skill`; bounded by the allowlist."""
    rows = (
        await db.exec(
            select(Skill)
            .where(Skill.owner_id == user.id, Skill.enabled == True)  # noqa: E712
            .order_by(col(Skill.created_at).desc())
        )
    ).all()
    shelf: list[tuple[str, str, str]] = []
    for skill in rows:
        if skill.id in exclude or not (skill.body.strip() or skill.when_to_use.strip()):
            continue
        if skill.kinds and "chat" not in skill.kinds:
            continue
        if not _agent_allows_skill(agent, skill):
            continue
        shelf.append((skill.name, skill.when_to_use, surface_body(skill.body, SessionKind.chat)))
        if len(shelf) >= _SKILL_SHELF_LIMIT:
            break
    return shelf


async def _agent_catalog_key(db: DbSession, agent: WorkspaceAgent | None) -> str | None:
    """Shipped agent whose process `agent` runs: itself, its `base_key` base, or its copy origin."""
    if agent is None:
        return None
    if agent.catalog_key:
        return agent.catalog_key
    if agent.base_key:
        return agent.base_key
    if not agent.origin_id:
        return None
    origin = await db.get(WorkspaceAgent, agent.origin_id)
    if origin is None:
        return None
    return origin.catalog_key or origin.base_key


async def _skill_specs(
    db: DbSession, user: User, agent: WorkspaceAgent | None,
) -> tuple[dict[str, skill_specs.Spec], dict[str, dict[str, Any]]]:
    """Server-run specs for the turn's skills and own scripts (`skill_specs.for_turn`)."""
    return await skill_specs.for_turn(
        db, user.id, agent_checks=agent.check_skills if agent is not None else None,
        agent_owner=agent.owner_id if agent is not None else "")


def _skill_keys(applied, specs: dict[str, skill_specs.Spec]) -> tuple[str, ...]:
    """Turn's skills keyed for the checks: catalogue key, or `skill:<id>`."""
    out = []
    for skill in applied:
        if skill.catalog_key:
            out.append(skill.catalog_key)
        elif (key := f"{skill_specs.USER}{skill.id}") in specs:
            out.append(key)
    return tuple(out)
