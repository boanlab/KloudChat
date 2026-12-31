"""User pipelines (`app.pipeline.compose`) and agent 진행 과정: edit, gated sharing, runs."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from fastapi import Request as HttpRequest
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlmodel import col, func, select

from app.core.deps import AdminUser, CurrentUser, DbSession, client_ip
from app.models.chat import ChatSession, Message, PipelineRun, Role, SessionKind
from app.models.user import AuditEvent, User, utcnow
from app.models.workspace import Agent, Skill, UserPipeline, Visibility
from app.pipeline import compose, report_stages
from app.pipeline import runs as pipeline_runs
from app.pipeline.bundle import Bundle, Request
from app.pipeline.runner import Runner
from app.pipeline.stage import Context
from app.schemas.auth import Wire
from app.services import (
    bases,
    check_skills,
    design_templates,
    gap_questions,
    skill_specs,
)
from app.services import bundles as bundle_service
from app.services import chat as chat_service
from app.services import models as model_service
from app.services import push as push_service

log = logging.getLogger(__name__)

router = APIRouter(tags=["user-pipelines"])

_REVIEWS = ("", "pending", "approved", "rejected")


class ValidateIn(Wire):
    stages: list[dict[str, Any]] = Field(default_factory=list)
    #: `[{from, to, branch?}]`; None = in order
    edges: list[dict[str, Any]] | None = None
    id: str | None = Field(default=None, max_length=64)
    #: owning agent of this 진행 과정 (`@self`)
    agent_id: str | None = Field(default=None, max_length=64)
    #: unsaved new agent's `@self` surface/name, so order is judged as it will run
    self_surface: str | None = Field(default=None, max_length=10)
    self_name: str = Field(default="", max_length=120)
    #: unsaved form questions for judging a 확인 질문 step (None: saved agent's)
    questions: list[dict[str, Any]] | None = Field(default=None, max_length=12)


class RejectIn(Wire):
    note: str = Field(default="", max_length=400)


class ProcessIn(Wire):
    """Agent 진행 과정 form payload."""

    mode: str = Field(default="direct", max_length=10)
    base: str | None = Field(default=None, max_length=60)
    #: ticked 묶음 `[{bundle, items}]`; None with base = base's own
    bundles: list[dict[str, Any]] | None = Field(default=None, max_length=12)
    #: 직접 구성 steps and their edges (None = in order), or `import_id` source
    stages: list[dict[str, Any]] | None = None
    edges: list[dict[str, Any]] | None = None
    import_id: str | None = Field(default=None, max_length=64)


def _output(agent: Agent) -> str:
    surface = agent.surface or next(iter(agent.kinds or []), None) or "chat"
    return {"report": "document", "chat": "answer"}.get(surface, "")


async def agents_for(db: DbSession, user: User) -> dict[str, compose.AgentInfo]:
    """Agents `user` may run as a step: own and organisation's."""
    from app.models.chat import SessionKind
    from app.services.workspace_context import agent_skill_rows, surface_body

    rows = list((await db.exec(
        select(Agent).where((Agent.owner_id == user.id) | (Agent.visibility == Visibility.org))
    )).all())
    by_id = {a.id: a for a in rows}
    origins = {a.origin_id for a in rows if a.origin_id and a.origin_id not in by_id}
    if origins:
        for row in (await db.exec(select(Agent).where(col(Agent.id).in_(origins)))).all():
            by_id.setdefault(row.id, row)
    # attached personal check skills (`skill:<id>`) from owners' rows
    wanted: dict[str, set[str]] = {}
    for agent in rows:
        origin = by_id.get(agent.origin_id or "")
        own = origin if agent.sealed and origin is not None else agent
        for key in own.check_skills or []:
            if str(key).startswith(skill_specs.USER):
                wanted.setdefault(own.owner_id, set()).add(str(key).removeprefix(skill_specs.USER))
    specs: dict[str, skill_specs.Spec] = {}
    for owner_id, ids in wanted.items():
        for row in (await db.exec(select(Skill).where(
                col(Skill.id).in_(sorted(ids)), Skill.owner_id == owner_id))).all():
            spec = skill_specs.of_row(row)
            if spec.stage:
                specs[spec.key] = spec
    # skills an agent is built from join its prompt as a step (no skill loop there)
    built: dict[str, list[Skill]] = {}
    for agent in rows:
        own = by_id.get(agent.origin_id or "") if agent.sealed else None
        source = own if own is not None else agent
        if source.active_skill_ids:
            built[agent.id] = await agent_skill_rows(db, user.id, source)
    out: dict[str, compose.AgentInfo] = {}
    for agent in rows:
        origin = by_id.get(agent.origin_id or "")
        # process key: catalogue key, base, or original's
        key = (agent.catalog_key or agent.base_key
               or (origin.catalog_key or origin.base_key if origin is not None else None) or "")
        # sealed copy: original's prompt
        prompt = (origin.system_prompt if agent.sealed and origin is not None
                  else agent.system_prompt)
        surface = agent.surface or next(iter(agent.kinds or []), None) or "chat"
        kind = next((k for k in SessionKind if k.value == surface), SessionKind.chat)
        for skill in built.get(agent.id, []):
            # this step's surface reading: a part for another would swallow what follows it
            if body := surface_body(skill.body or "", kind):
                prompt = f"{prompt or ''}\n\n# 스킬 — {skill.name}\n{body}".strip()
        template = design_templates.get(agent.render_template_id) \
            if agent.render_template_id else None
        # sealed copy: original's tools
        own = origin if agent.sealed and origin is not None else agent
        out[agent.id] = compose.AgentInfo(
            id=agent.id, name=agent.name, output=_output(agent),
            doc_format=agent.doc_format or "", template_id=agent.render_template_id or "",
            catalog_key=key, system_prompt=prompt or "", pipeline_id=agent.pipeline_id or "",
            enabled=agent.enabled,
            tools=tuple(own.tools) if isinstance(own.tools, list) else None,
            temperature=own.temperature if isinstance(own.temperature, (int, float)) else None,
            checks=(checks := check_skills.attached(
                agent_checks=own.check_skills or [],
                template_checks=template.check_skills if template is not None else (),
                specs=specs)),
            # plus its 서식's strictness
            check_options={**{k: True for k in (template.check_options if template else ())},
                           **check_skills.clean_options(own.check_options)},
            process=dict(own.process_settings or {}),
            specs={k: skill_specs.wire(specs[k]) for k in checks if k in specs},
            questions=tuple(gap_questions.resolve(
                own=own.gap_questions, base_key=key or None,
                template_id=agent.render_template_id if _output(agent) == "document" else None,
                doc_format=agent.doc_format)),
            shared=bool(key) or agent.visibility is Visibility.org,
            mine=agent.owner_id == user.id)
    return out


def with_self(agents: dict[str, compose.AgentInfo],
              agent_id: str | None) -> dict[str, compose.AgentInfo]:
    """`agents` with `@self` = `agent_id`'s shipped flow, never its bound pipeline."""
    info = agents.get(agent_id or "")
    if info is None:
        return agents
    me = dataclasses.replace(info, pipeline_id="", self_of=info.id, shared=True)
    return {**agents, compose.SELF: me}


def _self_of(row: UserPipeline | None, agent: Agent | None) -> str | None:
    """`@self` agent: pipeline's own, else the running one."""
    if row is not None and row.agent_id:
        return row.agent_id
    return agent.id if agent is not None else None


async def review_models(user: User) -> list[dict]:
    """Review-step models: the person's allowed chat/document models."""
    from app.routers import sessions

    catalogue = (await model_service.list_models_for_egress())["models"]
    seen: dict[str, dict] = {}
    for kind in ("chat", "report"):
        for model in sessions.model_choice._allowed_models(user, catalogue, kind=kind):
            seen.setdefault(model["id"], model)
    return list(seen.values())


async def _graph(db: DbSession, user: User,
                 agents: dict[str, compose.AgentInfo]) -> dict[str, set[str]]:
    """Pipeline → the pipelines its agent steps' agents are bound to."""
    rows = (await db.exec(select(UserPipeline).where(UserPipeline.owner_id == user.id))).all()
    out: dict[str, set[str]] = {}
    for row in rows:
        out[row.id] = {agents[s["ref"]].pipeline_id for s in compose.normalize(row.stages)
                       if s["kind"] == "agent" and s["ref"] in agents
                       and agents[s["ref"]].pipeline_id}
    return out


async def _verdict(db: DbSession, user: User, steps: list[dict], *, self_id: str | None,
                   agents: dict[str, compose.AgentInfo] | None = None,
                   sharing: bool = False, edges: list[dict] | None = None) -> compose.Verdict:
    agents = agents if agents is not None else await agents_for(db, user)
    allowed = {m["id"] for m in await review_models(user)}
    return compose.validate(steps, agents=agents, allowed_models=allowed, self_id=self_id,
                            graph=await _graph(db, user, agents), sharing=sharing, edges=edges)


def edges_of(row: UserPipeline) -> list[dict] | None:
    """Stored edges over the stored steps (None: in order)."""
    return compose.normalize_edges(row.edges, compose.normalize(row.stages))


def _remap(steps: list[dict], agents: dict[str, compose.AgentInfo]) -> list[dict]:
    """Agent steps remapped to the person's own catalogue-agent copies."""
    by_key: dict[str, str] = {}
    # own copy first, then org original
    for info in sorted(agents.values(), key=lambda a: not a.mine):
        if info.catalog_key:
            by_key.setdefault(info.catalog_key, info.id)
    out = []
    for step in steps:
        key = str((step.get("settings") or {}).get("catalogKey") or "")
        if step["kind"] == "agent" and step["ref"] not in agents and key in by_key:
            step = {**step, "ref": by_key[key]}
        out.append(step)
    return out


def _steps_for(row: UserPipeline, user: User,
               agents: dict[str, compose.AgentInfo]) -> list[dict]:
    """Steps as `user` runs them (author's catalogue copies swapped for user's)."""
    steps = compose.normalize(row.stages)
    return steps if row.owner_id == user.id else _remap(steps, agents)


def _with_keys(steps: list[dict], agents: dict[str, compose.AgentInfo]) -> list[dict]:
    """Agent steps tagged with catalogue key for copy lookup."""
    out = []
    for step in steps:
        info = agents.get(step["ref"]) if step["kind"] == "agent" else None
        if info is not None and info.catalog_key:
            step = {**step, "settings": {**step["settings"], "catalogKey": info.catalog_key}}
        out.append(step)
    return out


def _out(row: UserPipeline, agents: dict[str, compose.AgentInfo], *,
         verdict: compose.Verdict | None = None, owner_name: str = "",
         bound: list[dict] | None = None, steps: list[dict] | None = None) -> dict[str, Any]:
    steps = steps if steps is not None else compose.normalize(row.stages)
    return {
        "id": row.id, "name": row.name, "description": row.description, "base": row.base,
        "kind": row.kind or "pipeline", "agentId": row.agent_id,
        "originId": row.origin_id,
        "stages": [{**s, "title": compose.step_title(s, agents),
                    **({"output": agents[s["ref"]].output}
                       if s["kind"] == "agent" and s["ref"] in agents else {})} for s in steps],
        "edges": compose.normalize_edges(row.edges, steps),
        "visibility": row.visibility, "review": row.review, "reviewNote": row.review_note,
        "reviewedAt": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "version": row.version, "installs": row.installs, "ownerId": row.owner_id,
        "ownerName": owner_name,
        **({"surface": verdict.surface, "problems": [p.wire() for p in verdict.problems],
            "warnings": [p.wire() for p in verdict.warnings]} if verdict is not None else {}),
        "boundAgents": bound or [],
        "createdAt": row.created_at.isoformat() if row.created_at else None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
    }


def _visible(row: UserPipeline | None, user: User) -> bool:
    return row is not None and (row.owner_id == user.id or (
        row.visibility == "org" and row.review == "approved"))


async def _bound(db: DbSession, user: User, pipeline_id: str) -> list[dict]:
    rows = (await db.exec(select(Agent).where(Agent.owner_id == user.id,
                                              Agent.pipeline_id == pipeline_id))).all()
    return [{"id": a.id, "name": a.name} for a in rows]


def _invalid(verdict: compose.Verdict) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                         detail={"code": "invalid_pipeline", **verdict.wire()})


@router.get("/user-pipelines")
async def list_mine(user: CurrentUser, db: DbSession):
    """Unbound pipelines (직접 구성 starting points)."""
    bound_ids = set((await db.exec(select(Agent.pipeline_id).where(
        Agent.owner_id == user.id, col(Agent.pipeline_id).is_not(None)))).all())
    rows = [r for r in (await db.exec(select(UserPipeline).where(
        UserPipeline.owner_id == user.id, col(UserPipeline.agent_id).is_(None),
        UserPipeline.kind != "bundle")
        .order_by(col(UserPipeline.updated_at).desc()))).all() if r.id not in bound_ids]
    agents = await agents_for(db, user)
    out = []
    for row in rows:
        verdict = await _verdict(db, user, compose.normalize(row.stages), self_id=row.id,
                                 agents=agents, edges=edges_of(row))
        out.append(_out(row, agents, verdict=verdict, bound=await _bound(db, user, row.id)))
    return out


@router.get("/user-pipelines/catalogue")
async def get_catalogue(user: CurrentUser):
    return {**compose.catalogue(),
            "reviewModels": [{"id": m["id"], "label": m.get("label") or m["id"]}
                             for m in await review_models(user)]}


@router.post("/user-pipelines/validate")
async def validate_draft(payload: ValidateIn, user: CurrentUser, db: DbSession):
    steps = compose.normalize(payload.stages)
    agents = await agents_for(db, user)
    if payload.agent_id and (mine := agents.get(payload.agent_id)) is not None and mine.mine:
        agents = with_self(agents, payload.agent_id)
    elif not payload.agent_id and payload.self_surface in ("report", "chat"):
        # new agent: `@self` = the form's agent
        agents = {**agents, compose.SELF: compose.AgentInfo(
            id=compose.SELF, name=payload.self_name.strip() or "이 에이전트",
            output="document" if payload.self_surface == "report" else "answer",
            self_of="new", shared=True, mine=True)}
    if payload.questions is not None and (me := agents.get(compose.SELF)) is not None:
        # form questions over template/base ones
        drafted = [dict(q) for q in payload.questions
                   if isinstance(q, dict) and str(q.get("question") or "").strip()]
        asked = gap_questions.resolve(
            own=drafted, base_key=me.catalog_key or None,
            template_id=me.template_id if me.output == "document" else None,
            doc_format=me.doc_format or None) if me.self_of != "new" else drafted
        agents = {**agents, compose.SELF: dataclasses.replace(me, questions=tuple(asked))}
    verdict = await _verdict(db, user, steps, self_id=payload.id, agents=agents,
                             edges=compose.normalize_edges(payload.edges, steps))
    return {**verdict.wire(), "titles": [compose.step_title(s, agents) for s in steps]}


#: run record status → step status on the wire
_STEP_STATUS = {"done": "done", "waiting": "waiting", "skipped": "skipped", "running": "running",
                "failed": "failed", "cancelled": "failed", "stopped": "failed"}
_MAX_RUNS = 30


def _clip(text: Any, limit: int = 200) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def run_out(run: PipelineRun, number: int = 0) -> dict[str, Any]:
    """Per-step run view: status, input/output labels, branch taken. Built from stored records
    only (never step text); `number` is the run's place among the owner's runs."""
    request = (run.params or {}).get("request") or {}
    turn = pipeline_runs.decode((request.get("f") or {}).get("turn")) or {}
    asked = pipeline_runs.decode((request.get("f") or {}).get("text"))
    steps = compose.normalize((turn.get("compose") or {}).get("stages"))
    records = [r for r in run.stages or [] if isinstance(r, dict)]
    open_run = run.status in ("running", "waiting")

    def step_of(name: str) -> dict | None:
        number, _, kind = name.partition(":")
        if not number.isdigit() or not 0 < int(number) <= len(steps):
            return None
        step = steps[int(number) - 1]
        return step if step["kind"] == kind else None

    attached = len(turn.get("attachments") or [])
    handed = "요청" + (f"과 첨부 {attached}개" if attached else "")
    out: list[dict[str, Any]] = []
    shown: set[str] = set()
    for record in records:
        step = step_of(str(record.get("stage") or ""))
        if step is None or step["id"] in shown:
            continue
        shown.add(step["id"])
        reason = str(record.get("reason") or "")
        status = _STEP_STATUS.get(str(record.get("status") or ""), "failed")
        if status == "skipped" and reason.startswith("stopped at"):
            status = "waiting" if open_run else "skipped"
        branch = (record.get("evidence") or {}).get("branch") or {}
        summary = _clip(record.get("summary"))
        title = str(record.get("label") or "") or compose.step_title(step, {})
        if status == "skipped":
            other = reason in (compose.OTHER_BRANCH, compose.OTHER_BRANCH_STORED)
            note = compose.OTHER_BRANCH if other else "해당 없음"
        elif status == "failed":
            note = "이 단계에서 중단되었습니다"
        elif status == "waiting":
            note = summary or "이전 단계 대기 중"
        else:
            note = _clip(branch.get("reason")) if branch else ""
        ran = status in ("done", "waiting") and record.get("startedAt")
        out.append({
            "step_id": step["id"], "kind": step["kind"], "title": title, "status": status,
            "started_at": record.get("startedAt") or None,
            "ended_at": record.get("finishedAt") or None,
            "input_summary": handed if ran or status == "failed" else "",
            "output_summary": summary if status == "done" else "",
            "note": note,
            "branch_taken": branch.get("key") or None,
            **({"branch_label": branch.get("label") or ""} if branch else {}),
        })
        if status == "done":
            handed = _clip(f"「{title}」 {summary}".strip())
    for step in steps:
        if step["id"] not in shown:
            out.append({"step_id": step["id"], "kind": step["kind"],
                        "title": compose.step_title(step, {}),
                        "status": "waiting" if open_run else "skipped",
                        "started_at": None, "ended_at": None, "input_summary": "",
                        "output_summary": "", "note": "", "branch_taken": None})
    return {"id": run.id, "number": number, "status": run.status,
            "pipeline_id": run.pipeline[len(compose.PREFIX):],
            "request_text": _clip(asked if isinstance(asked, str) else "", 60),
            "attachments": attached,
            "session_id": run.session_id, "parent_id": run.parent_id,
            "from_stage": run.from_stage,
            "started_at": run.created_at.isoformat() if run.created_at else None,
            "ended_at": (run.updated_at.isoformat()
                         if run.updated_at and not open_run else None),
            "steps": out}


@router.get("/user-pipelines/runs/{run_id}")
async def get_run(run_id: str, user: CurrentUser, db: DbSession):
    """One run of the person's user pipeline, per step."""
    run = await db.get(PipelineRun, run_id)
    if run is None or run.user_id != user.id or not run.pipeline.startswith(compose.PREFIX):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run_not_found")
    number = (await db.exec(select(func.count()).select_from(PipelineRun).where(
        PipelineRun.user_id == user.id, PipelineRun.pipeline == run.pipeline,
        col(PipelineRun.created_at) <= run.created_at))).one()
    return run_out(run, int(number))


@router.get("/user-pipelines/{pipeline_id}/runs")
async def list_runs(pipeline_id: str, user: CurrentUser, db: DbSession):
    """The owner's own runs of a pipeline, newest first."""
    row = await db.get(UserPipeline, pipeline_id)
    if row is None or row.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="pipeline_not_found")
    mine = (PipelineRun.user_id == user.id, PipelineRun.pipeline == f"{compose.PREFIX}{row.id}")
    runs = (await db.exec(select(PipelineRun).where(*mine)
                          .order_by(col(PipelineRun.created_at).desc()).limit(_MAX_RUNS))).all()
    total = int((await db.exec(select(func.count()).select_from(PipelineRun).where(*mine))).one())
    return [run_out(r, total - i) for i, r in enumerate(runs)]


def _usable(row: UserPipeline, user: User) -> bool:
    """Tickable bundle: own, or shared (approved if it exports/reviews/runs an agent)."""
    if row.owner_id == user.id:
        return True
    if row.visibility != "org":
        return False
    return row.review == "approved" or not bundle_service.of_row(row).risky


async def bundle_catalogue(db: DbSession, user: User) -> dict[str, bundle_service.Bundle]:
    """All tickable bundles: shipped, own, shared."""
    rows = (await db.exec(select(UserPipeline).where(
        UserPipeline.kind == "bundle",
        (UserPipeline.owner_id == user.id) | (UserPipeline.visibility == "org"))
        .order_by(col(UserPipeline.name)))).all()
    out = dict(bundle_service.shipped())
    for row in rows:
        if _usable(row, user):
            bundle = bundle_service.of_row(row)
            out[bundle.ref] = bundle
    if mine := await _own_checks(db, user.id):
        out[mine.ref] = mine
    return out


async def _own_checks(db: DbSession, owner_id: str) -> bundle_service.Bundle | None:
    """Own check skills as one bundle."""
    rows = (await db.exec(select(Skill).where(
        Skill.owner_id == owner_id, col(Skill.server_fields).is_not(None))
        .order_by(col(Skill.name)))).all()
    return bundle_service.own_checks(list(rows))


async def bundles_named(db: DbSession, selections: list | None, owner_id: str = ""
                        ) -> dict[str, bundle_service.Bundle]:
    """Shipped and personal bundles named by selections; 「내 검사 스킬」 = agent owner's."""
    cleaned = bundle_service.clean(selections)
    ids = [str(r["bundle"])[len(bundle_service.USER):] for r in cleaned
           if str(r["bundle"]).startswith(bundle_service.USER)]
    out = dict(bundle_service.shipped())
    if ids:
        for row in (await db.exec(select(UserPipeline).where(
                col(UserPipeline.id).in_(ids), UserPipeline.kind == "bundle"))).all():
            bundle = bundle_service.of_row(row)
            out[bundle.ref] = bundle
    if owner_id and any(r["bundle"] == bundle_service.MINE for r in cleaned) \
            and (mine := await _own_checks(db, owner_id)):
        out[mine.ref] = mine
    return out


@router.get("/agent-bases")
async def list_bases(user: CurrentUser, db: DbSession):
    """Official bases and tickable 묶음."""
    from app.models.user import UserRole

    known = await bundle_catalogue(db, user)
    return {"bases": [b.wire() for b in bases.bases(drafts=user.role is UserRole.admin)],
            "bundles": [b.wire() for b in known.values()],
            "exportFormats": list(compose.EXPORT_FORMATS),
            "gapDetectors": gap_questions.detector_catalogue()}


def titles_of(steps: list[dict], agents: dict[str, compose.AgentInfo]) -> dict[str, str]:
    return {s["id"]: compose.step_title(s, agents) for s in steps}


async def process_out(db: DbSession, user: User, agent: Agent) -> dict[str, Any]:
    """`bases.process_of` with pipeline read and steps titled."""
    row = await db.get(UserPipeline, agent.pipeline_id) if agent.pipeline_id else None
    owner = agent.owner_id == user.id
    if row is not None and row.owner_id != agent.owner_id:
        row = None
    titles = None
    if row is not None:
        agents = with_self(await agents_for(db, user), agent.id)
        titles = titles_of(compose.normalize(row.stages), agents)
    out = bases.process_of(agent, row, owner=owner, titles=titles,
                           known=await bundles_named(db, agent.bundles, agent.owner_id))
    if owner and out.get("steps"):
        out["steps"] = [{**s, "title": (titles or {}).get(s["id"], "")} for s in out["steps"]]
    return out


def _apply_base(agent: Agent, base: bases.Base) -> None:
    """Base bindings: opening surface, format, 서식 if none fitting."""
    from app.services import design_templates

    agent.surface = base.surface
    kinds = [str(k) for k in agent.kinds or []]
    if kinds and base.surface not in kinds:
        kinds.append(base.surface)
    agent.kinds = kinds or [base.surface]
    chosen = design_templates.choosable(agent.render_template_id)
    if chosen is None or chosen.surface.value != base.surface:
        agent.render_template_id = base.template
        chosen = design_templates.choosable(base.template)
    # format follows the chosen template; base's if template fixes none
    fixed = chosen.doc_format if chosen is not None else ""
    from app.services import doc_formats

    agent.doc_format = fixed if fixed in doc_formats.BY_ID else (
        None if fixed else base.doc_format)
    # official agent's 세부 설정 unless agent has own
    if agent.process_settings is None and base.process:
        agent.process_settings = dict(base.process)


def _process_refused(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
        "code": "invalid_pipeline", "ok": False, "surface": "",
        "problems": [{"step": 0, "code": code, "message": message}], "warnings": []})


async def _drop(db: DbSession, row: UserPipeline) -> None:
    for session in (await db.exec(select(ChatSession).where(
            ChatSession.pipeline_id == row.id))).all():
        session.pipeline_id = None
        db.add(session)
    await db.delete(row)


@router.put("/agents/{agent_id}/process")
async def put_process(agent_id: str, payload: ProcessIn, user: CurrentUser, db: DbSession):
    """Agent 진행 과정 in one transaction: base, compiled 묶음, or 직접 구성."""
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    if agent.retired:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="agent_retired")
    warnings = await apply_process(db, user, agent, payload)
    await db.commit()
    await db.refresh(agent)
    return {**await process_out(db, user, agent), "warnings": warnings,
            "agent": {"surface": agent.surface, "kinds": list(agent.kinds or []),
                      "docFormat": agent.doc_format, "renderTemplateId": agent.render_template_id,
                      "baseKey": agent.base_key, "pipelineId": agent.pipeline_id,
                      "checkSkills": list(agent.check_skills or []),
                      "checkOptions": dict(agent.check_options or {}),
                      "bundles": agent.bundles}}


async def apply_process(db: DbSession, user: User, agent: Agent,
                        payload: ProcessIn) -> list[dict]:
    """Agent 진행 과정 onto `agent`, uncommitted (a new agent's save commits both); warnings."""
    from app.models.user import UserRole

    if payload.mode not in bases.MODES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="process_mode_unknown")
    drafts = user.role is UserRole.admin
    current = await db.get(UserPipeline, agent.pipeline_id) if agent.pipeline_id else None
    own = current if current is not None and current.agent_id == agent.id else None
    # catalogue agents and copies: entry's process; only 묶음 change
    fixed = agent.catalog_key
    base: bases.Base | None = None
    steps: list[dict] | None = None
    edges: list[dict] | None = None
    custom = payload.mode == "custom"
    if payload.mode == "direct":
        if fixed:
            raise _process_refused("base_fixed",
                                   "기본 제공 에이전트의 기본 과정은 바꿀 수 없습니다.")
        agent.base_key = None
    else:
        key = fixed or payload.base or (agent.base_key if custom else None)
        base = bases.get(key, drafts=drafts) if key else None
        if key and base is None:
            raise _process_refused("base_unknown", "선택할 수 없는 기본 과정입니다.")
        if base is None and not custom:
            raise _process_refused("base_required", "기본 과정을 선택하세요.")
        if base is not None and custom and not base.custom:
            raise _process_refused(
                "custom_not_offered",
                f"직접 구성할 수 없는 기본 과정입니다(「{base.name}」). 그대로 사용하세요.")
        if not fixed:
            agent.base_key = base.key if base else None
        if base is not None:
            _apply_base(agent, base)
    surface = agent.surface or next(iter(agent.kinds or []), None) or "chat"
    if not custom:
        known = await bundle_catalogue(db, user)
        if payload.bundles is not None:
            selections = [r for r in bundle_service.clean(payload.bundles)
                          if r["bundle"] in known]
        else:
            # base without ticks → official agent's own
            selections = list(base.bundles) if base is not None else []
        # 마무리하기: 공문-family → HWPX unless format picked
        made = bundle_service.compile(surface, selections, known, doc_format=agent.doc_format)
        # surface-incompatible items stored off
        agent.bundles = bundle_service.settled(surface, selections, known,
                                               doc_format=agent.doc_format)
        agent.check_skills = list(made.check_skills)
        agent.check_options = dict(made.check_options) or None
        steps = made.steps
    agents = with_self(await agents_for(db, user), agent.id)
    if compose.SELF in agents:
        # `@self` with fresh bindings/checks
        agents[compose.SELF] = dataclasses.replace(
            agents[compose.SELF], output=_output(agent), doc_format=agent.doc_format or "",
            template_id=agent.render_template_id or "",
            catalog_key=fixed or agent.base_key or agents[compose.SELF].catalog_key,
            checks=check_skills.attached(agent_checks=agent.check_skills or []),
            check_options=check_skills.clean_options(agent.check_options))
    if custom:
        agent.bundles = None
        if payload.import_id:
            source = await db.get(UserPipeline, payload.import_id)
            if not _visible(source, user):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                    detail="pipeline_not_found")
            steps = _remap(compose.normalize(source.stages), agents)
            edges = edges_of(source)
        else:
            steps = compose.normalize(payload.stages or [])
            edges = compose.normalize_edges(payload.edges, steps)
    warnings: list[dict] = []
    if steps is not None:
        verdict = await _verdict(db, user, steps, self_id=own.id if own else None,
                                 agents=agents, edges=edges)
        if not verdict.ok:
            raise _invalid(verdict)
        want = {"report": "document", "chat": "answer"}.get(verdict.surface, "")
        if want and _output(agent) != want:
            raise _process_refused("bound_surface", (
                "마지막 단계에서 문서를 작성하므로 보고서 에이전트에서만 사용할 수 있습니다."
                if want == "document" else
                "마지막 단계에서 답변을 작성하므로 대화 에이전트에서만 사용할 수 있습니다."))
    if steps is None:
        if own is not None:
            await _drop(db, own)
        agent.pipeline_id = None
    else:
        stored = _with_keys(steps, agents)
        if own is None:
            own = UserPipeline(owner_id=user.id, name=f"{agent.name} 진행 과정"[:80],
                               agent_id=agent.id, base=base.key if base else None,
                               stages=stored, edges=edges)
        else:
            if compose.normalize(own.stages) != compose.normalize(stored) or \
                    edges_of(own) != edges:
                own.version += 1
                # approval void after edit
                own.review, own.visibility, own.review_note = "", "private", ""
            own.stages, own.base, own.edges = stored, base.key if base else None, edges
            own.updated_at = utcnow()
        if custom and bases.needs_review(steps):
            if agent.visibility is Visibility.org and own.review in ("", "rejected"):
                verdict = await _verdict(db, user, steps, self_id=own.id, agents=agents,
                                         sharing=True, edges=edges)
                if verdict.ok:
                    own.review, own.review_note = "pending", ""
                else:
                    warnings = [p.wire() for p in verdict.problems]
        elif not custom:
            # 묶음-made: approval is the bundle's
            own.review, own.visibility, own.review_note = "", "private", ""
        db.add(own)
        await db.flush()
        agent.pipeline_id = own.id
    agent.updated_at = utcnow()
    db.add(agent)
    return warnings


async def runs_for_others(db: DbSession, agent: Agent, row: UserPipeline) -> bool:
    """Own pipeline runs for share recipients: no pending 묶음, or approved 직접 구성."""
    if row.agent_id != agent.id:
        return False
    if agent.bundles is not None:
        surface = agent.surface or next(iter(agent.kinds or []), None) or "chat"
        known = await bundles_named(db, agent.bundles, agent.owner_id)
        return not bundle_service.compile(surface, agent.bundles, known).unapproved
    return row.review == "approved" or not bases.needs_review(compose.normalize(row.stages))


async def submit_shared_process(db: DbSession, user: User, agent: Agent) -> None:
    """Newly shared agent's 직접 구성 sent to admin review. Uncommitted."""
    if not agent.pipeline_id or agent.bundles is not None:
        return
    row = await db.get(UserPipeline, agent.pipeline_id)
    if row is None or row.agent_id != agent.id or row.review not in ("", "rejected"):
        return
    steps = compose.normalize(row.stages)
    if not bases.needs_review(steps):
        return
    agents = with_self(await agents_for(db, user), agent.id)
    if (await _verdict(db, user, steps, self_id=row.id, agents=agents, sharing=True,
                       edges=edges_of(row))).ok:
        row.review, row.review_note, row.updated_at = "pending", "", utcnow()
        db.add(row)
        await push_service.notify_admins(db, push_service.Notice(
            event="review", title="에이전트 공유 승인 요청이 있습니다", label=agent.name,
            url="/customize?tab=agents", tag=f"review:{row.id}"), but=user.id)


async def clone_process(db: DbSession, origin: Agent, copy: Agent, user: User) -> None:
    """Copy inherits base, 묶음, runnable pipeline; unapproved stays author's. Uncommitted."""
    copy.base_key = origin.base_key
    copy.bundles = list(origin.bundles) if origin.bundles is not None else None
    if not origin.pipeline_id:
        return
    row = await db.get(UserPipeline, origin.pipeline_id)
    if row is None or not await runs_for_others(db, origin, row):
        return
    steps = compose.normalize(row.stages)
    agents = with_self(await agents_for(db, user), copy.id)
    clone = UserPipeline(owner_id=user.id, name=f"{copy.name} 진행 과정"[:80],
                         agent_id=copy.id, base=row.base, origin_id=row.id,
                         stages=_with_keys(_remap(steps, agents), agents), edges=edges_of(row))
    db.add(clone)
    await db.flush()
    copy.pipeline_id = clone.id
    row.installs += 1
    db.add(row)


async def drop_processes(db: DbSession, agent_ids: list[str]) -> None:
    """Agents' own pipelines deleted with them. Uncommitted."""
    if not agent_ids:
        return
    for row in (await db.exec(select(UserPipeline).where(
            col(UserPipeline.agent_id).in_(agent_ids)))).all():
        await _drop(db, row)


class BundleIn(Wire):
    name: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=400)
    stages: list[dict[str, Any]] | None = None


class ShareIn(Wire):
    visibility: str = Field(default="org", max_length=10)


def _bundle_problems(steps: list[dict], agents: dict[str, compose.AgentInfo],
                     allowed: set[str]) -> list[dict]:
    """Bundle problems: each item a known standalone step."""
    from app.services import skill_packages

    problems: list[dict] = []

    def say(n: int, message: str) -> None:
        problems.append({"step": n, "code": "bundle_item", "message": message})

    if not steps:
        say(0, "묶음에 추가할 작업을 하나 이상 선택하세요.")
    if len(steps) > compose.MAX_STEPS:
        say(0, f"묶음에는 {compose.MAX_STEPS}개까지 추가할 수 있습니다.")
    for n, step in enumerate(steps, 1):
        kind, ref = step["kind"], step["ref"]
        package = skill_packages.package_for(ref) if kind == "check" else None
        if kind == "check" and not (ref in compose.CHECKS or (package and package.stage)):
            say(n, f"{n}번: 추가할 수 없는 검사입니다.")
        elif kind == "skill" and ref not in compose.SKILLS:
            say(n, f"{n}번: 추가할 수 없는 계산입니다.")
        elif kind == "human" and ref not in compose.HUMAN:
            say(n, f"{n}번: 알 수 없는 확인입니다.")
        elif kind == "export" and not step["settings"].get("formats"):
            say(n, f"{n}번: 파일 형식을 하나 이상 선택하세요.")
        elif kind == "agent" and ref != compose.SELF and ref not in agents:
            say(n, f"{n}번: 사용할 수 없는 에이전트입니다.")
        elif kind == "review" and (m := step["settings"].get("model")) and m not in allowed:
            say(n, f"{n}번: 사용할 수 없는 검토 모델입니다.")
        elif kind == "condition":
            say(n, f"{n}번: 묶음에는 조건 단계를 추가할 수 없습니다.")
        elif kind not in compose.STEP_KINDS:
            say(n, f"{n}번: 묶음에 추가할 수 없는 종류입니다.")
    return problems


def _bundle_out(row: UserPipeline, user: User) -> dict[str, Any]:
    bundle = bundle_service.of_row(row)
    return {**bundle.wire(), "id": row.id, "mine": row.owner_id == user.id,
            "stages": compose.normalize(row.stages), "reviewNote": row.review_note,
            "updatedAt": row.updated_at.isoformat() if row.updated_at else None}


async def _own_bundle(db: DbSession, user: User, bundle_id: str) -> UserPipeline:
    row = await db.get(UserPipeline, bundle_id)
    if row is None or row.kind != "bundle" or row.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="bundle_not_found")
    return row


async def _checked_bundle(db: DbSession, user: User, payload: BundleIn) -> list[dict]:
    steps = compose.normalize(payload.stages or [])
    agents = await agents_for(db, user)
    allowed = {m["id"] for m in await review_models(user)}
    if problems := _bundle_problems(steps, agents, allowed):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
            "code": "invalid_bundle", "ok": False, "problems": problems, "warnings": []})
    return _with_keys(steps, agents)


@router.get("/bundles")
async def list_bundles(user: CurrentUser, db: DbSession):
    """Shipped, own, and tickable shared 묶음."""
    rows = (await db.exec(select(UserPipeline).where(
        UserPipeline.kind == "bundle",
        (UserPipeline.owner_id == user.id) | (UserPipeline.visibility == "org"))
        .order_by(col(UserPipeline.updated_at).desc()))).all()
    return {"shipped": [b.wire() for b in bundle_service.shipped().values()],
            "mine": [_bundle_out(r, user) for r in rows if r.owner_id == user.id],
            "shared": [_bundle_out(r, user) for r in rows
                       if r.owner_id != user.id and _usable(r, user)]}


@router.post("/bundles", status_code=status.HTTP_201_CREATED)
async def create_bundle(payload: BundleIn, user: CurrentUser, db: DbSession):
    """Own 묶음 from editor or 「이 순서를 묶음으로 저장」."""
    if not payload.name.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="name_required")
    stages = await _checked_bundle(db, user, payload)
    row = UserPipeline(owner_id=user.id, kind="bundle", name=payload.name.strip()[:80],
                       description=payload.description.strip(), stages=stages)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _bundle_out(row, user)


@router.put("/bundles/{bundle_id}")
async def update_bundle(bundle_id: str, payload: BundleIn, user: CurrentUser, db: DbSession):
    row = await _own_bundle(db, user, bundle_id)
    stages = await _checked_bundle(db, user, payload)
    if payload.name.strip():
        row.name = payload.name.strip()[:80]
    row.description = payload.description.strip()
    changed = compose.normalize(row.stages) != compose.normalize(stages)
    row.stages = stages
    if changed:
        row.version += 1
        shared = row.visibility == "org" or row.review in ("pending", "approved")
        row.review, row.review_note = "", ""
        if shared and bundle_service.of_row(row).risky:
            # approval void: back to review
            row.visibility, row.review = "private", "pending"
    row.updated_at = utcnow()
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _bundle_out(row, user)


@router.post("/bundles/{bundle_id}/share")
async def share_bundle(bundle_id: str, payload: ShareIn, user: CurrentUser, db: DbSession):
    """Share toggle; exporting/reviewing/agent-running bundles need admin review first."""
    row = await _own_bundle(db, user, bundle_id)
    if payload.visibility == "org":
        if bundle_service.of_row(row).risky:
            if row.review != "approved":
                row.review, row.review_note = "pending", ""
        else:
            row.visibility = "org"
    else:
        row.visibility, row.review, row.review_note = "private", "", ""
    row.updated_at = utcnow()
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _bundle_out(row, user)


@router.delete("/bundles/{bundle_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bundle(bundle_id: str, user: CurrentUser, db: DbSession):
    """Ticking agents keep compiled result until 진행 과정 resave."""
    row = await _own_bundle(db, user, bundle_id)
    await db.delete(row)
    await db.commit()


@router.get("/admin/user-pipelines")
async def admin_list(admin: AdminUser, db: DbSession, review: str = "pending"):
    query = select(UserPipeline).order_by(col(UserPipeline.updated_at).desc())
    if review in _REVIEWS and review:
        query = query.where(UserPipeline.review == review)
    rows = (await db.exec(query)).all()
    owners = {r.owner_id for r in rows}
    names = dict((await db.exec(select(User.id, User.name).where(col(User.id).in_(owners))))
                 .all()) if owners else {}
    agents = {a.id: compose.AgentInfo(id=a.id, name=a.name, output=_output(a))
              for a in (await db.exec(select(Agent).where(col(Agent.owner_id).in_(owners))))
              .all()} if owners else {}
    return [_out(r, agents, owner_name=names.get(r.owner_id, "")) for r in rows]


async def _reviewed(db: DbSession, admin: User, pipeline_id: str, *, approve: bool,
                    request: HttpRequest | None, note: str = "",
                    version: int | None = None) -> dict[str, Any]:
    row = await db.get(UserPipeline, pipeline_id, with_for_update=True)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="pipeline_not_found")
    if row.review != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="not_pending")
    if version is not None and version != row.version:
        # the owner edited it after the review was opened
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="review_version_changed")
    row.review = "approved" if approve else "rejected"
    row.visibility = "org" if approve else "private"
    row.review_note = note.strip()[:400]
    row.reviewed_by, row.reviewed_at = admin.id, utcnow()
    db.add(row)
    db.add(AuditEvent(
        actor_id=admin.id, action="pipeline.approve" if approve else "pipeline.reject",
        target=row.name[:200], detail=row.review_note,
        event_metadata={"pipelineId": row.id,
                        "changes": {"review": ["pending", row.review]}},
        ip=client_ip(request) if request else "",
        user_agent=request.headers.get("User-Agent", "")[:400] if request else ""))
    await db.commit()
    await db.refresh(row)
    push_service.notify(row.owner_id, push_service.Notice(
        event="decided",
        title=("에이전트 공유가 승인되었습니다" if approve
               else "에이전트 공유 요청이 반려되었습니다"),
        label=row.name, url=f"/customize/agents/{row.agent_id}" if row.agent_id else "/customize",
        tag=f"decided:{row.id}"))
    return _out(row, {})


@router.post("/admin/user-pipelines/{pipeline_id}/approve")
async def approve(pipeline_id: str, admin: AdminUser, db: DbSession,
                  request: HttpRequest = None,  # type: ignore[assignment]
                  version: int | None = None):
    """`version`: the one the administrator read."""
    return await _reviewed(db, admin, pipeline_id, approve=True, request=request,
                           version=version)


@router.post("/admin/user-pipelines/{pipeline_id}/reject")
async def reject(pipeline_id: str, payload: RejectIn, admin: AdminUser, db: DbSession,
                 request: HttpRequest = None):  # type: ignore[assignment]
    if not payload.note.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="reason_required")
    return await _reviewed(db, admin, pipeline_id, approve=False, request=request,
                           note=payload.note)


async def bound(db: DbSession, user: User, session: ChatSession,
                agent: Agent | None) -> UserPipeline | None:
    """Bound user pipeline: conversation's own, else agent's."""
    pid = getattr(session, "pipeline_id", None) or (agent.pipeline_id if agent else None)
    if not pid:
        return None
    row = await db.get(UserPipeline, pid)
    if _visible(row, user):
        return row
    # agent's own process runs for share recipients once nothing awaits admin
    if row is not None and agent is not None and agent.visibility is Visibility.org and \
            await runs_for_others(db, agent, row):
        return row
    return None


def _sse(event: dict) -> str:
    return chat_service.sse(event)


def _stream(events) -> StreamingResponse:
    from app.routers import sessions

    return StreamingResponse(
        sessions.stream._survive_disconnect(events), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                 "X-Accel-Buffering": "no"})


async def _refused(message: str, code: str):
    yield _sse({"type": "error", "code": code, "message": message})
    yield _sse({"type": "done"})


def _definition(row: UserPipeline, steps: list[dict]) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "version": row.version, "stages": steps,
            "edges": compose.normalize_edges(row.edges, steps)}


async def turn_response(
    db: DbSession, user: User, session: ChatSession, row: UserPipeline, *, pending: dict,
    approved_plan: dict | None, proceed_as_is: bool, request: str, model: dict,
    outline_model: dict | None, api_key: str, routing: dict | None, trusted: list[str],
    untrusted: list[str], design_tokens: dict | None, skills_event: dict | None,
    context_steps: list[dict] | None, web_search: bool, attachments: list[str],
    catalogue: list[dict], agent: Agent | None = None, office: str = "",
    masker: Callable[[str], tuple[str, int]] | None = None, policy: Any = None,
) -> StreamingResponse:
    """Bound-conversation turn: fresh run, or waiting run resumed. `office`: report file
    (`hwp`, `docx`; `` for HTML), as in the plain report path. `masker`: what an outside model
    is sent goes through it, the card's answers and a resumed run's material included."""
    from app.routers import runs as runs_router
    from app.routers import sessions

    chat = session.kind is SessionKind.chat
    agents = with_self(await agents_for(db, user), _self_of(row, agent))
    resume = pending.get("compose") if isinstance(pending.get("compose"), dict) else None
    parent: PipelineRun | None = None
    if resume:
        parent = await db.get(PipelineRun, str(resume.get("runId") or ""))
        if parent is None or parent.user_id != user.id or not parent.snapshots:
            resume, parent = None, None
    if parent is not None:
        stored = pipeline_runs.decode((parent.params["request"].get("f") or {}).get("turn")) or {}
        definition = dict(stored.get("compose") or {})
        steps = compose.normalize(definition.get("stages"))
        if masker is not None and policy is not None and runs_router._rerun_strict(
                stored, session, policy):
            # what the first part wrote inside is unmasked: the rest stays inside with it
            inside = model_service.find(
                catalogue, str((stored.get("model") or {}).get("id") or ""))
            view = model_service.local_only_view(inside) if inside else None
            if view is None or not sessions.model_choice._strict_model(view):
                return _stream(_refused(
                    "앞 단계를 내부 모델이 처리해 외부 모델로 이어서 진행할 수 없습니다. "
                    "내부 모델을 선택한 뒤 다시 요청하세요.",
                    "internal_data_requires_strict_local"))
            model, masker, outline_model = view, None, None
            web_search = False
            model_service.TURN_LOCAL_ONLY.set(True)
            model_service.TURN_MAY_LEAVE.set(False)
    else:
        definition = _definition(row, _steps_for(row, user, agents))
        steps = definition["stages"]
    edges = compose.normalize_edges(definition.get("edges"), steps)
    verdict = compose.validate(steps, agents=agents, self_id=row.id, edges=edges)
    if not verdict.ok:
        said = f"「{row.name}」 진행 과정을 실행할 수 없습니다: {verdict.problems[0].message}"
        return _stream(_refused(said,
                                "pipeline_invalid"))
    if verdict.surface != session.kind.value:
        said = f"「{row.name}」 진행 과정의 결과는 이 화면에 표시할 수 없습니다."
        return _stream(_refused(said,
                                "pipeline_surface"))
    used = {s["ref"] for s in steps if s["kind"] == "agent"}
    models = {m["id"]: m for m in catalogue}
    review_ids = {str((s.get("settings") or {}).get("model") or "")
                  for s in steps if s["kind"] == "review"} - {""}
    turn = {
        **sessions.reports._report_turn(user_id=user.id, model=model, outline_model=outline_model,
                                project_id=session.project_id, routing=routing,
                                skills_event=skills_event, context_steps=context_steps,
                                carry_from=None, carry_note="", office=office),
        "session_template": session.render_template_id or "",
        "compose": definition, "agents": {a: agents[a].wire() for a in used},
        "models": {i: models[i] for i in review_ids if i in models}, "web_search": web_search,
        "attachments": list(attachments),
    }
    recorder = pipeline_runs.Recorder(run_id=uuid4().hex)
    start = carried = attempts = None
    if parent is not None:
        start = str(resume.get("stage") or "")
        try:
            work = pipeline_runs.restore(parent.params["request"], parent.snapshots,
                                         before=start, api_key=api_key)
        except KeyError:
            return _stream(_refused("중단된 단계부터 이어서 실행하지 못했습니다. 다시 요청하세요.",
                                    "run_not_resumable"))
        work.usage = {"inputTokens": 0, "outputTokens": 0}
        work.request.api_key = api_key
        work.request.model = model["id"]
        work.request.turn = {**work.request.turn, **turn, "compose": definition,
                             "resume": start, "run_id": recorder.run_id,
                             "approved_plan": approved_plan}
        if not approved_plan and resume.get("kind") == "outline":
            # outline note: re-plan with it
            work.request.text = request
        work.answers = {} if proceed_as_is else {
            str(k): str(v) for k, v in (pending.get("answers") or {}).items()}
        if masker is not None:
            _mask_work(work, masker)
        carried = pipeline_runs.carried(parent.snapshots, before=start)
        names = [s.name for s in compose.compile_steps(steps, agents, edges)]
        earlier = {str(r.get("stage")): int(r.get("attempt") or 1) for r in parent.stages or []}
        attempts = {n: earlier.get(n, 1) for n in names}
        await _close_wait(parent.id, approved=bool(approved_plan))
    else:
        work = Bundle(request=Request(
            text=request, model=model["id"], api_key=api_key,
            outline_model=(outline_model or {}).get("id", ""), trusted=list(trusted),
            untrusted=list(untrusted), design_tokens=design_tokens, session_id=session.id,
            today=sessions.plans._today(), web_search=web_search, user_id=user.id,
            turn={**turn, "run_id": recorder.run_id}))
        work.material.given = "\n".join([request, *untrusted])
    stopping = asyncio.Event()
    return _stream(sessions.stream._stoppable(session.id, stopping, compose_pass(
        work, steps, agents, recorder, edges=edges, session_id=session.id, user_id=user.id,
        pipeline=f"{compose.PREFIX}{row.id}", chat=chat, start=start, carried=carried,
        attempts=attempts, parent=parent, opening=None if parent is not None else {
            "routing": routing, "skills_event": skills_event, "context_steps": context_steps},
        stopping=stopping)))


def _mask_work(work: Bundle, masker: Callable[[str], tuple[str, int]]) -> None:
    """A resumed run's request, material and answers as an outside model may read them (its
    first pass may have run inside, unmasked)."""
    def hide(text: str) -> str:
        return masker(text)[0] if text else text

    work.answers = {k: hide(v) for k, v in work.answers.items()}
    work.request.text = hide(work.request.text)
    work.request.trusted = [hide(t) for t in work.request.trusted or []]
    work.request.untrusted = [hide(t) for t in work.request.untrusted or []]
    work.material.given = hide(work.material.given)
    work.material.parts = [dataclasses.replace(p, text=hide(p.text)) for p in work.material.parts]


async def _close_wait(run_id: str, *, approved: bool) -> None:
    """Waiting run's record closed."""
    from app.routers import sessions

    if not approved:
        return  # a card is closed by `sessions.plans._close_waiting_run`; a note re-plans
    try:
        async with sessions.answer.SessionLocal() as db:
            run = await db.get(PipelineRun, run_id)
            if run is None or run.status != "waiting":
                return
            run.stages = [{**r, "status": "done", "summary": "개요 승인", "reason": ""}
                          if r.get("status") == "waiting" else r for r in run.stages or []]
            run.status, run.updated_at = "done", utcnow()
            db.add(run)
            await db.commit()
    except Exception:  # noqa: BLE001
        log.exception("waiting run %s not closed", run_id)


async def compose_pass(work: Bundle, steps: list[dict], agents: dict[str, compose.AgentInfo],
                       recorder: pipeline_runs.Recorder, *, session_id: str, user_id: str,
                       edges: list[dict] | None = None,
                       pipeline: str, chat: bool, start: str | None = None,
                       carried: dict | None = None, attempts: dict | None = None,
                       parent: PipelineRun | None = None, opening: dict | None = None,
                       stopping: asyncio.Event | None = None):
    """One user-pipeline pass from `start`: records, stored result or wait, usage, `done`."""
    from app.routers import sessions

    runner = Runner(compose.compile_steps(steps, agents, edges),
                    name=f"{pipeline}.{compose.FLOW}", recorder=recorder)
    if attempts is not None:
        names = [s.name for s in runner.stages]
        again = names[names.index(start):] if start in names else []
        runner.attempts = {n: attempts.get(n, 1) + (n in again) for n in names}
    recorder.pipeline, recorder.flow = pipeline, compose.FLOW
    recorder.begin(work, carried=carried)
    if event := sessions.runs._run_event(recorder.run_id, pipeline, compose.FLOW,
                                    parent_id=parent.id if parent else None,
                                    from_stage=start):
        yield _sse(event)
    if opening:
        if opening.get("routing"):
            yield _sse({"type": "privacy_route", **opening["routing"]})
        if opening.get("skills_event"):
            yield _sse(opening["skills_event"])
        for step in opening.get("context_steps") or ():
            yield _sse(sessions.steps._step_event(step))
    events = runner.run(work, Context(run_id=recorder.run_id), start=start)
    if stopping is not None:
        events = sessions.stream._until_stopped(events, stopping)
    try:
        async for event in events:
            if event.get("type") in ("usage", "report"):
                continue
            yield _sse(event)
    except Exception as exc:  # noqa: BLE001 — turn must still settle
        log.exception("pipeline %s crashed for session %s", pipeline, session_id)
        yield _sse(sessions.stream._error_event(
            "진행 과정을 끝까지 실행하지 못했습니다. 잠시 뒤 다시 시도하세요.", exc))
    finally:
        if parent is not None:
            sessions.revisions._carry_records(work, parent, start)
    waiting = next((r for r in work.steps if r.status == "waiting"), None)
    if waiting is not None:
        async for chunk in _settle_wait(work, recorder, waiting, session_id=session_id,
                                        user_id=user_id, parent=parent, start=start):
            yield chunk
        return
    saved = work.document.saved or {}
    if stopping is not None and stopping.is_set() and not (
            saved.get("artifactId") or saved.get("messageId")):
        await compose._bill_other_models(work, {})
        async for chunk in sessions.stream._settle_stopped_document(
                session_id=session_id, user_id=user_id, model=work.request.turn["model"],
                outline_model=work.request.turn.get("outline_model"), usage=work.usage,
                reason="chat.completion" if chat else "report.generate"):
            yield chunk
        return
    await sessions.runs._persist_run(work, recorder, session_id=session_id, user_id=user_id,
                                saved=saved, parent=parent, from_stage=start)
    if saved.get("artifactId"):
        yield _sse({"type": "artifact", "artifactId": saved["artifactId"]})
    elif not saved.get("messageId"):
        yield _sse(sessions.stream._error_event("진행 과정이 끝났지만 "
                                         "문서나 답변이 만들어지지 않았습니다.",
                                         code="empty_pipeline"))
    if sessions.runs._run_status(work.steps) not in ("stopped", "cancelled"):
        await push_service.notify_session_job(
            session_id, "chain",
            ok=bool(saved.get("artifactId") or saved.get("messageId")),
        )
    # all counters incl. planner/reviewer (`web/src/lib/usage.ts` sums them)
    yield _sse({"type": "usage", **compose.usage_counts(work.usage),
                "credits": int(saved.get("credits") or 0)})
    yield _sse({"type": "done", **({"messageId": saved["messageId"]}
                                   if saved.get("messageId") and chat else {})})


async def _settle_wait(work: Bundle, recorder: pipeline_runs.Recorder, waiting, *,
                       session_id: str, user_id: str, parent: PipelineRun | None,
                       start: str | None):
    """Human-step wait: bill so far, card/outline as pending turn, run kept."""
    from app.routers import sessions

    turn = work.request.turn
    model, outline = turn["model"], turn.get("outline_model")
    usage = work.usage
    credits = sessions.answer.charge_for_tokens(model, usage.get("inputTokens", 0),
                                         usage.get("outputTokens", 0))
    credits += sessions.answer.charge_for_tokens(
        outline or model, usage.get("outlineInputTokens", 0), usage.get("outlineOutputTokens", 0)
    )
    questions = list(waiting.evidence.get("questions") or [])
    plan = waiting.evidence.get("plan")
    kind = "outline" if plan else "clarify"
    said = ("다음과 같이 구성하려고 합니다. 확인하세요." if kind == "outline"
            else "시작하기 전에 확인할 내용이 있습니다.")
    saved: dict[str, Any] = {"messageId": None, "credits": credits}
    async with sessions.answer.SessionLocal() as db:
        session = await db.get(ChatSession, session_id)
        user = await db.get(User, user_id)
        if session is not None and user is not None:
            session.pending = {
                "stage": kind, "request": work.request.text,
                "attachments": list(turn.get("attachments") or []), "answers": {},
                **({"questions": questions} if kind == "clarify" else {"plan": plan}),
                "runId": recorder.run_id,
                "compose": {"runId": recorder.run_id, "stage": waiting.stage, "kind": kind},
            }
            session.updated_at = utcnow()
            db.add(session)
            message = Message(session_id=session_id, role=Role.assistant, content=said,
                              usage={**compose.usage_counts(usage), "credits": credits},
                              model=model["id"],
                              routing={"askedCard": {"ids": [q.get("id") for q in questions],
                                                     "attachments": sorted(
                                                         turn.get("attachments") or [])}}
                              if kind == "clarify" else None)
            db.add(message)
            if credits:
                sessions.answer.settle(
                    db,
                    user,
                    credits,
                    reason="document.plan",
                    session_id=session_id,
                    model=model["id"],
                    surface=session.kind.value,
                )
            await db.commit()
            saved["messageId"] = message.id
    await compose._bill_other_models(work, saved)
    await sessions.runs._persist_run(work, recorder, session_id=session_id, user_id=user_id,
                                saved=saved, parent=parent, from_stage=start)
    if kind == "outline":
        yield _sse({"type": "proposal", "plan": report_stages.public_plan(plan or {})})
    else:
        yield _sse({"type": "needs", "questions": questions})
    yield _sse({"type": "usage", **compose.usage_counts(usage),
                "credits": int(saved.get("credits") or 0)})
    yield _sse({"type": "done"})


async def rerun(session: ChatSession, run: PipelineRun, *, start: str,
                answers: dict[str, str], user: User, db: DbSession, model: dict,
                api_key: str, stopping: asyncio.Event | None = None):
    """「이 단계부터 다시」 on a user-pipeline run from `start`."""
    stored = pipeline_runs.decode((run.params["request"].get("f") or {}).get("turn")) or {}
    definition = dict(stored.get("compose") or {})
    steps = compose.normalize(definition.get("stages"))
    edges = compose.normalize_edges(definition.get("edges"), steps)
    me = (stored.get("agents") or {}).get(compose.SELF) or {}
    agents = with_self(await agents_for(db, user), str(me.get("selfOf") or "") or None)
    if any(s["kind"] == "agent" and s["ref"] not in agents for s in steps) or \
            not compose.validate(steps, agents=agents, edges=edges).ok:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="run_not_rerunnable")
    names = [s.name for s in compose.compile_steps(steps, agents, edges)]
    if start not in names:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="stage_not_rerunnable")
    try:
        work = pipeline_runs.restore(run.params["request"], run.snapshots, before=start,
                                     api_key=api_key)
    except KeyError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="stage_not_rerunnable") from None
    recorder = pipeline_runs.Recorder(run_id=uuid4().hex)
    work.usage = {"inputTokens": 0, "outputTokens": 0}
    titles = {s.name: getattr(s, "title", "")
              for s in compose.compile_steps(steps, agents, edges)}
    work.request.turn = {**stored, "user_id": user.id, "model": model,
                         "run_id": recorder.run_id, "rerun_from": start,
                         "rerun_label": titles.get(start, ""),
                         **({"resume": start} if answers else {})}
    work.request.model = model["id"]
    work.request.session_id = session.id
    if answers:
        work.answers = {**work.answers, **answers}
    earlier = {str(r.get("stage")): int(r.get("attempt") or 1) for r in run.stages or []}
    return compose_pass(work, steps, agents, recorder, edges=edges, session_id=session.id,
                        user_id=user.id, pipeline=run.pipeline, chat=False, start=start,
                        carried=pipeline_runs.carried(run.snapshots, before=start),
                        attempts={n: earlier.get(n, 1) for n in names}, parent=run,
                        stopping=stopping)


__all__ = ["agents_for", "bound", "clone_process", "compose_pass", "drop_processes",
           "process_out", "rerun", "review_models", "router", "submit_shared_process",
           "turn_response", "with_self"]

