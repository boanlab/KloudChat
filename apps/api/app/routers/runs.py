"""Session pipeline runs: read, and rerun from a stage (「이 단계부터 다시」)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlmodel import col, select

from app.core.deps import CurrentUser, DbSession
from app.models.chat import PipelineRun, SessionKind
from app.pipeline import registry as pipeline_registry
from app.pipeline import runs as pipeline_runs
from app.pipeline.bundle import Part
from app.pipeline.runner import Runner
from app.pipeline.stage import Context, StepRecord
from app.routers import sessions
from app.schemas.auth import Wire
from app.services import chat as chat_service
from app.services import check_skills, governance, research, saturation, user_templates
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services.credits import has_headroom

log = logging.getLogger(__name__)

router = APIRouter(prefix="/sessions", tags=["runs"])

#: flows whose runs keep snapshots and save their own result
RERUNNABLE = ("write", "revise", "make", "compose")
_MAX_ANSWER = 2000


class RerunIn(Wire):
    from_stage: str = Field(min_length=1, max_length=80)
    #: gap-card answers by question id (`gap:<fact>`)
    answers: dict[str, str] | None = None


def _out(run: PipelineRun, *, evidence: bool) -> dict[str, Any]:
    stages = [StepRecord.from_dict(row) for row in run.stages or []]
    for record in stages:
        record.run_id = record.run_id or run.id
    can = set(pipeline_runs.rerunnable_from(run.snapshots)) if run.flow in RERUNNABLE else set()
    for record in stages:
        record.rerunnable = record.stage in can
    return {
        "id": run.id, "sessionId": run.session_id, "messageId": run.message_id,
        "artifactId": run.artifact_id, "artifactVersion": run.artifact_version,
        "pipeline": run.pipeline, "flow": run.flow, "status": run.status,
        "parentId": run.parent_id, "fromStage": run.from_stage,
        "createdAt": run.created_at.isoformat() if run.created_at else None,
        "updatedAt": run.updated_at.isoformat() if run.updated_at else None,
        "stages": [r.stage_wire(evidence=evidence) for r in stages],
    }


async def _owned_run(db: DbSession, user: Any, session_id: str, run_id: str):
    session = await sessions.common._owned(db, user, session_id)
    run = await db.get(PipelineRun, run_id)
    # same answer for missing and foreign
    if run is None or run.session_id != session.id or run.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run_not_found")
    return session, run


@router.get("/{session_id}/runs")
async def list_runs(session_id: str, user: CurrentUser, db: DbSession, limit: int = 20):
    session = await sessions.common._owned(db, user, session_id)
    rows = (await db.exec(
        select(PipelineRun)
        .where(PipelineRun.session_id == session.id, PipelineRun.user_id == user.id)
        .order_by(col(PipelineRun.created_at).desc())
        .limit(max(1, min(limit, 50)))
    )).all()
    return [_out(row, evidence=False) for row in rows]


@router.get("/{session_id}/runs/{run_id}")
async def get_run(session_id: str, run_id: str, user: CurrentUser, db: DbSession):
    _, run = await _owned_run(db, user, session_id, run_id)
    return _out(run, evidence=True)


def answers_part(answers: dict[str, str], gaps: list[dict]) -> Part | None:
    """Rerun answers as material, by gap-card labels."""
    asked = [{"id": f"{check_skills.GAP_PREFIX}{g.get('fact')}"} for g in gaps or []
             if isinstance(g, dict)]
    labels = {f"{check_skills.GAP_PREFIX}{g.get('fact')}": str(g.get("label") or "")
              for g in gaps or [] if isinstance(g, dict)}
    shown = check_skills.labelled(answers, asked)
    lines = []
    for qid, text in shown.items():
        text = str(text or "").strip()
        if not text:
            continue
        if labels.get(qid) and not text.startswith(f"{labels[qid]}:"):
            text = f"{labels[qid]}: {text}"
        lines.append(f"- {text}")
    if not lines:
        return None
    return Part("# 확인 질문에 대한 답\n" + "\n".join(lines), "answer", "answers")


_STRICT_ACTIONS = frozenset({"internal_strict_local", "strict_local"})


def _rerun_strict(stored_turn: dict, session, policy) -> bool:
    """Whether the run being rerun stayed on strict-local models: a strict model, a route that
    kept it inside, or a conversation the policy keeps inside now."""
    stored_model = stored_turn.get("model") or {}
    routing = stored_turn.get("routing") or {}
    return bool(
        (isinstance(stored_model, dict) and sessions.model_choice._strict_model(stored_model))
        or (isinstance(routing, dict) and routing.get("action") in _STRICT_ACTIONS)
        or sessions.privacy._kept_inside(policy, session, None, None, []))


@router.post("/{session_id}/runs/{run_id}/rerun")
async def rerun(session_id: str, run_id: str, payload: RerunIn, user: CurrentUser,
                db: DbSession):
    session, run = await _owned_run(db, user, session_id, run_id)
    if run.flow not in RERUNNABLE or not run.snapshots or not (run.params or {}).get("request"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="run_not_rerunnable")
    start = payload.from_stage
    if start not in pipeline_runs.rerunnable_from(run.snapshots):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="stage_not_rerunnable")
    composed = run.flow == "compose"
    try:
        pipe = None if composed else pipeline_registry.pipeline(run.pipeline)
    except KeyError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="run_not_rerunnable") from None
    if session.kind not in ((SessionKind.report, SessionKind.chat) if composed
                            else (SessionKind.report, SessionKind.slides)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="run_not_rerunnable")
    if run.artifact_id and session.artifact_id and run.artifact_id != session.artifact_id:
        # on-screen document changed; rerun would land on it
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="run_not_current")
    if sessions.claims.turn_running_here(session.id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_busy")

    stored_turn = pipeline_runs.decode((run.params["request"].get("f") or {}).get("turn")) or {}
    model_id = str((stored_turn.get("model") or {}).get("id") or "")
    catalogue = sessions.model_choice._session_models(
        session, (await model_service.list_models_for_egress())["models"])
    usable = sessions.model_choice._allowed_models(user, catalogue, kind=session.kind.value)
    model = next((m for m in usable if m["id"] == model_id), None)
    if model is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="model_unavailable")
    policy = await sessions.privacy._require_egress_policy()
    strict = _rerun_strict(stored_turn, session, policy)
    if strict:
        model = model_service.local_only_view(model)
        if not sessions.model_choice._strict_model(model):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="model_unavailable")
    # helpers that see only a model id follow the original turn's boundary
    model_service.TURN_LOCAL_ONLY.set(strict)
    # nobody is asked again on a rerun: a strict one searches nothing outside
    research.ALLOWED.set(research.Allowed() if strict else None)
    model_service.TURN_MAY_LEAVE.set(
        not strict and sessions.privacy._twin_affordable(user, model, catalogue))
    # a twin's tokens on this pass are billed at the twin's price
    saturation.open_ledger()
    if not has_headroom(user, model):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="insufficient_credits")

    answers = {str(k)[:120]: str(v or "")[:_MAX_ANSWER]
               for k, v in (payload.answers or {}).items()}
    said = "\n".join(answers.values())
    if said and policy.intent_filter and (
            hit := governance.blocked_by(said, policy.blocked_categories)):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"blocked_category:{hit}")
    if said and (policy.pii_masking or policy.external_data_guard) and not (
            strict or sessions.model_choice._strict_model(model)):
        # masked unless the model is strict-local
        masker = governance.mask_legacy if policy.pii_masking else governance.mask
        answers = {k: masker(v)[0] for k, v in answers.items()}

    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    _, api_key = await litellm_service.credentials_for(user)
    #: the stop button's signal (`sessions.stream._stoppable`)
    stopping = asyncio.Event()
    if composed:
        from app.routers import user_pipelines

        stream = await user_pipelines.rerun(
            session, run, start=start, answers=answers, user=user, db=db, model=model,
            api_key=api_key, stopping=stopping)
        await _claim(db, session)
        return StreamingResponse(
            sessions.stream._survive_disconnect(
                sessions.stream._stoppable(session.id, stopping, stream)
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    try:
        work = pipeline_runs.restore(run.params["request"], run.snapshots, before=start,
                                     api_key=api_key)
    except KeyError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="stage_not_rerunnable") from None

    await user_templates.load(db, user.id, [work.request.template_id])
    recorder = pipeline_runs.Recorder(run_id=uuid4().hex)
    recorder.pipeline, recorder.flow = run.pipeline, run.flow
    # bill this pass only
    work.usage = {k: 0 for k in work.usage} or {"inputTokens": 0, "outputTokens": 0}
    work.usage.setdefault("inputTokens", 0)
    work.usage.setdefault("outputTokens", 0)
    work.request.turn = {**stored_turn, "user_id": user.id, "model": model,
                         "run_id": recorder.run_id, "rerun_from": start}
    work.request.model = model["id"]
    work.request.session_id = session.id
    if answers:
        work.answers = {**work.answers, **answers}
        if part := answers_part(answers, work.findings.gaps):
            work.material.parts = [*work.material.parts, part]
    carried = pipeline_runs.carried(run.snapshots, before=start)
    names = [s.name for s in (sessions.revisions._revise_stages(pipe) if run.flow == "revise"
                              else pipe.stages(run.flow))]
    earlier = {str(r.get("stage")): int(r.get("attempt") or 1) for r in run.stages or []}
    after = names[names.index(start):] if start in names else []
    attempts = {n: earlier.get(n, 1) + (1 if n in after else 0) for n in names}

    if run.flow == "make":
        crashed = "문서를 만들지 못했습니다. 잠시 뒤 다시 시도하세요."
        stream = sessions.decks._make_pass(work, pipe, crashed=crashed, start=start,
                                     recorder=recorder, carried=carried, attempts=attempts,
                                     parent=run, stopping=stopping)
    elif run.flow == "revise":
        stream = sessions.revisions._revise_pass(work, pipe, recorder, session_id=session.id,
                                       user_id=user.id, start=start, carried=carried,
                                       attempts=attempts, parent=run, stopping=stopping)
    else:
        stream = _write_pass(work, pipe, recorder, session_id=session.id, user_id=user.id,
                             start=start, carried=carried, attempts=attempts, parent=run,
                             stopping=stopping)
    await _claim(db, session)
    return StreamingResponse(
        sessions.stream._survive_disconnect(sessions.stream._stoppable(
            session.id, stopping, _announced(stream, recorder, run, start))),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                 "X-Accel-Buffering": "no"},
    )


async def _claim(db: DbSession, session) -> None:
    """The conversation's one turn at a time holds for a rerun too (a double click)."""
    if not await sessions.claims._claim_turn(db, session):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_busy")
    await db.commit()


async def _announced(stream, recorder: pipeline_runs.Recorder, parent: PipelineRun, start: str):
    if event := sessions.runs._run_event(recorder.run_id, recorder.pipeline, recorder.flow,
                                    parent_id=parent.id, from_stage=start):
        yield chat_service.sse(event)
    routing = (recorder.request.get("f") or {}).get("turn", {}).get("routing")
    if isinstance(routing, dict) and routing:
        yield chat_service.sse({"type": "privacy_route", **routing})
    async for chunk in stream:
        yield chunk


async def _write_pass(work, pipe, recorder: pipeline_runs.Recorder, *, session_id: str,
                      user_id: str, start: str, carried: dict, attempts: dict,
                      parent: PipelineRun, stopping: asyncio.Event | None = None):
    """Report `write` flow from `start`."""
    runner = Runner(pipe.stages("write"), name=f"{pipe.name}.write", recorder=recorder)
    runner.attempts = attempts
    recorder.begin(work, carried=carried)
    usage = work.usage
    events = runner.run(work, Context(options=dict(pipe.options), run_id=recorder.run_id),
                        start=start)
    if stopping is not None:
        events = sessions.stream._until_stopped(events, stopping)
    try:
        async for event in events:
            if event.get("type") == "report":
                continue
            if event.get("type") == "usage":
                usage = {k: v for k, v in event.items() if k != "type"}
                continue
            yield chat_service.sse(event)
    except Exception as exc:  # noqa: BLE001 — turn must still settle
        log.exception("report rerun crashed for session %s", session_id)
        yield chat_service.sse(
            sessions.stream._error_event(
                "보고서를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.", exc))
    finally:
        sessions.revisions._carry_records(work, parent, start)
    if stopping is not None and stopping.is_set() and not (work.document.saved or {}).get(
            "artifactId"):
        async for chunk in sessions.stream._settle_stopped_document(
                session_id=session_id, user_id=user_id, model=work.request.turn["model"],
                outline_model=work.request.turn.get("outline_model"), usage=usage,
                reason="report.generate"):
            yield chunk
        return
    async for chunk in sessions.reports._report_tail(work, recorder=recorder, session_id=session_id,
                                             user_id=user_id, usage=usage, parent=parent,
                                             from_stage=start):
        yield chunk


__all__ = ["RERUNNABLE", "answers_part", "router"]
