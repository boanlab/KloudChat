"""Agent templates and drafts inside a conversation."""

from __future__ import annotations

import re

from fastapi import HTTPException, status
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.deps import CurrentUser, DbSession
from app.models.chat import ChatSession, Message, Role, SessionKind
from app.models.user import User, UserRole
from app.models.workspace import Agent as WorkspaceAgent
from app.models.workspace import AgentVisibility, Project, Skill, StoredFile
from app.models.workspace import Visibility as SkillVisibility
from app.routers.sessions.common import _owned, router
from app.routers.sessions.model_choice import _session_models, _strict_model
from app.routers.sessions.skills import _agent_catalog_key
from app.services import design_templates, governance, sandbox, starter, user_templates
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services.credits import charge_for_tokens, has_headroom, settle
from app.services.workspace_context import surface_body


async def _template_skills(
    db: AsyncSession,
    template: design_templates.DesignTemplate | None,
    kind: SessionKind,
    skills_event: dict | None,
) -> tuple[list[str], dict | None]:
    """`(context blocks, skills_applied event)` with the template's catalogue skills."""
    if template is None or not template.skills:
        return [], skills_event
    rows = (
        await db.exec(
            select(Skill)
            .where(
                col(Skill.catalog_key).in_(list(template.skills)),
                # the catalogue owner's rows, not a shared copy
                Skill.owner_id == starter.catalog_owner_query().scalar_subquery(),
                Skill.visibility == SkillVisibility.org,
            )
            .order_by(col(Skill.id))
        )
    ).all()
    by_key = {row.catalog_key: row for row in rows}
    blocks: list[str] = []
    applied: list[dict] = []
    for key in template.skills:
        skill = by_key.get(key)
        if skill is None or (skill.kinds and kind.value not in skill.kinds):
            continue
        # documents written tool-free: tool skills are pipeline checks (`report_checks`)
        if skill.required_tools and kind is not SessionKind.chat:
            continue
        head = f"# 서식 스킬 — {skill.name}"
        body = surface_body(skill.body.strip(), kind) or skill.description.strip()
        blocks.append(f"{head}\n{body}" if body else head)
        applied.append(
            {
                "id": skill.id,
                "name": skill.name,
                "catalogKey": skill.catalog_key,
                "estimatedTokens": skill.estimated_tokens,
                "fromTemplate": True,
            }
        )
    if not applied:
        return blocks, skills_event
    event = dict(skills_event or {"type": "skills_applied", "skills": []})
    event["skills"] = list(event.get("skills") or []) + applied
    # browser requires `estimatedTokens`
    event["estimatedTokens"] = sum(
        int(skill.get("estimatedTokens") or 0) for skill in event["skills"]
    )
    return blocks, event


def agent_template(agent: WorkspaceAgent | None, kind: SessionKind) -> str | None:
    """Agent's bound 서식 for this surface, else `None`; beats the project default."""
    if agent is None or not agent.render_template_id:
        return None
    chosen = design_templates.choosable(agent.render_template_id)
    if chosen is None or chosen.kind not in design_templates.HTML_KINDS:
        return None
    return chosen.id if chosen.surface is kind else None


def _resolved_template_id(requested: str | None, kind: SessionKind,
                          keep: str | None = None) -> str | None:
    """Usable rendering template id or `None`; unknown or retired ids refused (except `keep`)."""
    if not requested:
        return None
    chosen = (design_templates.get(requested) if requested == keep
              else design_templates.choosable(requested))
    if chosen is None or chosen.kind not in design_templates.HTML_KINDS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="design_template_not_found"
        )
    if chosen.surface is not kind:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="design_template_surface_mismatch",
        )
    return chosen.id


def _english(text: str) -> bool:
    """Whether a message is English (more Latin letters than Hangul)."""
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    return latin > 3 * len(re.findall(r"[가-힣]", text or ""))


async def _draft_decided(db: AsyncSession, user: User, session: ChatSession, *,
                         distill: bool = True) -> tuple[list[str], str, bool]:
    """`(lines, status, strict)`: what the conversation settled, and how it went."""
    from app.services import agent_draft as drafts

    rows = (await db.exec(select(Message).where(Message.session_id == session.id)
                          .order_by(col(Message.created_at)))).all()
    said = [m.content for m in rows if m.role is Role.user and (m.content or "").strip()]
    catalogue = _session_models(session, (await model_service.list_models_for_egress())["models"])
    used = [model_service.find(catalogue, m.model or "") for m in rows
            if m.role is Role.assistant and m.model]
    used = [m for m in used if m is not None]
    strict_rows = [m for m in used if _strict_model(m)]
    model = (strict_rows[-1] if strict_rows else used[-1] if used
             else model_service.find(catalogue, session.model or ""))
    strict = bool(strict_rows) or (model is not None and _strict_model(model))
    if not distill:
        return [], "pending", strict
    if not said:
        return [], "empty", strict
    if model is None or not has_headroom(user, model):
        return [], "failed", strict
    _, api_key = await litellm_service.credentials_for(user)
    # masked unless kept on the strict-local model
    try:
        lines, spent = await drafts.distill(
            model["id"], said, api_key, strict_local=strict,
            masker=None if strict else governance.mask)
    except drafts.DistillFailed:
        return [], "failed", strict
    if cost := charge_for_tokens(model, spent["inputTokens"], spent["outputTokens"]):
        settle(db, user, cost, reason="agent.draft", session_id=session.id,
               model=model["id"])
        await db.commit()
    lines = [line for line in lines if drafts.keep(line)]
    return lines, "ok" if lines else "empty", strict


@router.get("/{session_id}/agent-draft/decided")
async def agent_draft_decided(session_id: str, user: CurrentUser, db: DbSession):
    """「에이전트로 저장」's 지시 alone (after the rest, and on 「다시 시도」)."""
    from app.services import agent_draft as drafts

    session = await _owned(db, user, session_id)
    lines, state, _ = await _draft_decided(db, user, session)
    return {"decided": lines, "prompt": drafts.prompt_from(lines), "distilled": state}


@router.get("/{session_id}/agent-draft")
async def agent_draft(session_id: str, user: CurrentUser, db: DbSession, distill: bool = True):
    """「에이전트로 저장」: conversation as an unsaved draft agent; sealed prompts never copied."""
    from app.services import agent_draft as drafts
    from app.services import bases, doc_formats

    session = await _owned(db, user, session_id)
    lines, distilled, strict = await _draft_decided(db, user, session, distill=distill)
    agent = await db.get(WorkspaceAgent, session.agent_id) if session.agent_id else None
    readable = agent is not None and not agent.sealed and (
        agent.owner_id == user.id or (agent.visibility == AgentVisibility.org
                                      and agent.share_mode != "sealed"))
    is_admin = user.role is UserRole.admin
    key = await _agent_catalog_key(db, agent) if agent is not None else None
    # official agent: 지시 from this conversation only; own agent keeps its prompt
    prompt = "\n\n".join(x for x in (
        agent.system_prompt.strip()
        if readable and agent is not None and not agent.catalog_key else "",
        drafts.prompt_from(lines)) if x)
    base = bases.get(key, drafts=is_admin) if key else None
    if base is None and agent is None:
        fmt = doc_formats.TEMPLATE_FORMATS.get(session.render_template_id or "")
        guess = {"report": bases.BY_FORMAT.get(fmt or "", "document"),
                 "slides": "slides"}.get(session.kind.value)
        base = bases.get(guess, drafts=is_admin) if guess else None
    await user_templates.load(db, user.id, [session.render_template_id])
    template = design_templates.choosable(session.render_template_id)
    # the look travels as words: the agent's 디자인 지침, else the project's
    brief = (agent.design_brief or "").strip() if readable and agent is not None else ""
    if not brief and session.project_id:
        project = await db.get(Project, session.project_id)
        brief = (project.design_brief or "").strip() \
            if project is not None and project.user_id == user.id else ""
    doc_format = (agent.doc_format if agent is not None else None) or \
        doc_formats.TEMPLATE_FORMATS.get(session.render_template_id or "")
    own_skills = set((await db.exec(select(Skill.id).where(Skill.owner_id == user.id))).all())
    files = (await db.exec(select(StoredFile).where(
        await sandbox.in_conversation(db, session.id), StoredFile.user_id == user.id,
        col(StoredFile.agent_id).is_(None), col(StoredFile.text) != "")
        .order_by(col(StoredFile.created_at)))).all()
    title = (session.title or "").strip()
    shown_template = template if template is not None and template.surface is session.kind \
        else None
    return {
        "name": drafts.name_for(title, shown_template.name if shown_template else ""),
        "description": "",
        "systemPrompt": prompt,
        "decided": lines,
        "kinds": [session.kind.value],
        "surface": session.kind.value,
        "renderTemplateId": None,
        "designSystemId": None,
        "docFormat": doc_format if session.kind is SessionKind.report else None,
        "designBrief": brief,
        "skillIds": [s for s in (session.skill_ids or []) if s in own_skills],
        "mode": "base" if base is not None else "direct",
        "base": base.key if base is not None else None,
        "bundles": (list(agent.bundles) if agent is not None and agent.bundles is not None
                    else list(base.bundles) if base is not None else []),
        "files": [{"id": f.id, "name": f.name, "size": f.size} for f in files],
        "fromAgentId": agent.id if agent is not None else None,
        "strictLocal": strict,
        "distilled": distilled,
    }
