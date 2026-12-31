"""Writing reports."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from app.core.db import SessionLocal
from app.models.chat import ChatSession
from app.pipeline import registry as pipeline_registry
from app.pipeline import report_stages
from app.pipeline import runs as pipeline_runs
from app.pipeline.bundle import Bundle as PipelineBundle
from app.pipeline.runner import Runner as PipelineRunner
from app.routers.sessions.after import _mark_unanswered
from app.routers.sessions.common import log
from app.routers.sessions.documents import _document_base
from app.routers.sessions.plans import _settle_plan_turn
from app.routers.sessions.revisions import _reshaped_plan
from app.routers.sessions.runs import _persist_run, _run_event, _run_summary, _told_bundle
from app.routers.sessions.steps import _step_event
from app.routers.sessions.stream import (
    _error_event,
    _settle_plan_tokens,
    _settle_stopped_document,
    _until_stopped,
)
from app.services import chat as chat_service
from app.services import design_templates, form_files
from app.services import outline as outline_rules
from app.services import push as push_service
from app.services import report as report_service


async def _run_report(
    *,
    template: design_templates.DesignTemplate | None = None,
    #: agent's bound `doc_formats` id; 서식's own format wins
    format_id: str | None = None,
    outline_model: dict | None = None,
    #: `None` plans and offers; otherwise written as approved
    approved_plan: dict | None = None,
    #: False after "있는 자료로 진행": writer won't ask again
    may_ask: bool = True,
    #: so a stored proposal is written against the same files
    attachments: list[str] | None = None,
    answers: dict[str, str] | None = None,
    user_id: str,
    api_key: str,
    session_id: str,
    model: dict,
    request: str,
    project_id: str | None,
    routing: dict[str, Any] | None = None,
    trusted_context: list[str] | None = None,
    untrusted_context: list[str] | None = None,
    design_tokens: dict[str, str] | None = None,
    skills_event: dict | None = None,
    context_steps: list[dict] | None = None,
    #: composer search toggle; off on strict-local
    web_search: bool = True,
    #: figure-card pictures: `None` when planning, `[]` declined; report only
    figures_plan: list[dict] | None = None,
    #: draws figures (image default, not the writer)
    image_model: dict | None = None,
    #: self-hosted image model: the document draws its own pictures
    auto_image_model: dict | None = None,
    project_sources: list[dict[str, Any]] | None = None,
    #: restructure source; untouched parts carried over
    carry_from: str | None = None,
    carry_note: str = "",
    #: check skills from agent and 서식; None = 서식's
    check_keys: tuple[str, ...] | None = None,
    #: agent's `check_options`: trace strictness
    check_options: dict | None = None,
    #: server specs for a person's check skill in `check_keys`
    skill_specs: dict | None = None,
    #: agent's 진행 과정 설정 (`Agent.process_settings`), over its 서식's
    process: dict | None = None,
    #: run this pass follows (the waiting card)
    parent_run_id: str | None = None,
    #: set by the stop button (`_stoppable`): the writer is closed, nothing stored as finished
    stopping: asyncio.Event | None = None,
    #: the office file the report is stored as (`hwp`, `docx`); `` for the HTML report
    office: str = "",
) -> AsyncIterator[str]:
    """Drives one report to completion (`write` → `report-save`); run kept for reruns."""
    #: this call's arguments, for writing a one-part plan straight away
    given = dict(locals())
    proposal: dict | None = None
    questions: list[dict] | None = None
    #: a planning pass whose outline is written straight away
    plan_usage: dict[str, Any] = {}
    usage = {"inputTokens": 0, "outputTokens": 0}
    writing = approved_plan is not None
    #: a one-part plan (공문 「본문」) with nothing to choose is written, not offered
    straight = False
    recorder = pipeline_runs.Recorder(run_id=uuid4().hex) if writing else None
    built: list = []
    announced = False
    turn = _report_turn(
        user_id=user_id, model=model, outline_model=outline_model, project_id=project_id,
        routing=routing, skills_event=skills_event, context_steps=context_steps,
        carry_from=carry_from, carry_note=carry_note,
        run_id=recorder.run_id if recorder else "", office=office,
    )
    # the document as this turn found it: what it writes is saved only onto that version
    turn["base"] = await _document_base(session_id) if writing else {}
    #: a Word report on a Word form: the form's chapters are its 목차
    form_outline: list[str] = []
    if office == "docx":
        async with SessionLocal() as form_db:
            form_session = await form_db.get(ChatSession, session_id)
            form = await form_files.for_session(form_db, form_session, "docx") \
                if form_session is not None else None
        if form is not None:
            form_outline = form_files.outline(form)
            trusted_context = [*(trusted_context or []), form_files.writer_note(form)]
    #: stream output, for writers that don't store their own result
    told: dict[str, Any] = {}

    if routing:
        # first: model badge updates
        yield chat_service.sse({"type": "privacy_route", **routing})
    if skills_event:
        yield chat_service.sse(skills_event)
    for step in context_steps or ():
        yield chat_service.sse(_step_event(step))
    try:
        stream = report_service.writing.write(
            web_search=web_search,
            figures_plan=figures_plan,
            image_model=image_model,
            auto_image_model=auto_image_model,
            request=request,
            approved_plan=approved_plan,
            # a restructure of the open report has its material: no questions
            may_ask=may_ask and not carry_from,
            model=model["id"],
            outline_model=(outline_model or {}).get("id", ""),
            api_key=api_key,
            trusted_context=trusted_context,
            untrusted_context=untrusted_context,
            project_sources=project_sources,
            template_id=template.id if template else None,
            format_id=format_id,
            form_outline=form_outline,
            design_tokens=design_tokens,
            check_keys=check_keys,
            check_options=check_options,
            skill_specs=skill_specs,
            process=process,
            session_id=session_id,
            turn=turn,
            recorder=recorder,
            bundle_out=built,
        )
        if stopping is not None:
            stream = _until_stopped(stream, stopping)
        async for event in stream:
            if not announced and built and recorder is not None:
                announced = True
                if run_event := _run_event(recorder.run_id, built[0][1], built[0][2]):
                    yield chat_service.sse(run_event)
            if event["type"] in ("proposal", "needs"):
                # stopped on purpose: stored below, no artifact
                if event["type"] == "proposal":
                    proposal = event["plan"]
                    # a restructure of the open report is written as re-planned, as a deck's
                    straight = writing is False and (
                        _reshaped_plan(proposal, carry_from) or outline_rules.nothing_to_approve(
                            proposal, request,
                            has_material=any(t.strip() for t in untrusted_context or ()),
                        ))
                    if straight:
                        continue
                    # the carried findings stay with the stored plan
                    event = {**event, "plan": report_stages.public_plan(proposal)}
                else:
                    questions = event["questions"]
                yield chat_service.sse(event)
                continue
            if straight and event["type"] == "usage":
                plan_usage = {k: v for k, v in event.items() if k != "type"}
                continue
            if event["type"] in ("report", "titleBlock", "sources", "research", "title"):
                told[event["type"]] = event
            if event["type"] == "report":
                continue
            if event["type"] == "usage":
                usage = {k: v for k, v in event.items() if k != "type"}
                continue
            yield chat_service.sse(event)
    except Exception as exc:  # noqa: BLE001 — the turn must still settle
        log.exception("report generation crashed for session %s", session_id)
        yield chat_service.sse(
            _error_event(
                "보고서를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.", exc))

    work = built[0][0] if built else None
    if stopping is not None and stopping.is_set() and not (
            work is not None and (work.document.saved or {}).get("artifactId")):
        # stopped before the save: what streamed is no finished report
        async for chunk in _settle_stopped_document(
                session_id=session_id, user_id=user_id, model=model,
                outline_model=outline_model, usage=work.usage if work is not None else usage,
                reason="report.generate"):
            yield chunk
        return
    if straight and proposal is not None and questions is None:
        # nothing to decide in the outline (one part, or a specific request): written as planned
        planned = {k: v for k, v in proposal.items() if k != "figures"}
        await _settle_plan_tokens(session_id, user_id, model, outline_model, plan_usage,
                                  surface="report")
        async for chunk in _run_report(**{**given, "approved_plan": planned, "figures_plan": [],
                                          "routing": None, "skills_event": None,
                                          "context_steps": None}):
            yield chunk
        return
    # planned or asked: stored on session, no artifact
    if proposal is not None or questions is not None:
        # figure question held until outline approval
        drawn = (proposal or {}).pop("figures", None)
        charged = await _settle_plan_turn(
            session_id=session_id,
            user_id=user_id,
            request=request,
            attachments=list(attachments or []),
            answers=dict(answers or {}),
            model=model,
            outline_model=outline_model,
            usage=usage,
            proposal=proposal,
            questions=questions,
            figures={"plan": proposal, **drawn} if drawn and proposal else None,
            carry_from=carry_from,
            carry_note=carry_note,
            run=_run_summary(work, built[0][1], built[0][2]) if work is not None else None,
            run_parent=parent_run_id,
            output=office,
        )
        yield chat_service.sse({"type": "usage", **usage, "credits": charged or 0})
        yield chat_service.sse({"type": "done"})
        return

    if (work is None or work.document.saved is None) and "report" in told:
        # writer didn't store (stopped early, replaced): `report-save` on what it sent
        work = _told_bundle(told, usage=usage, turn=turn, request=request,
                            session_id=session_id, approved_plan=approved_plan,
                            template=template, design_tokens=design_tokens, model=model)
        try:
            async for event in PipelineRunner([pipeline_registry.stage("report-save")],
                                              name="report.save", emit_records=False).run(work):
                yield chat_service.sse(event)
        except Exception as exc:  # noqa: BLE001 — the turn must still settle
            log.exception("report store failed for session %s", session_id)
            yield chat_service.sse(
                _error_event(
                    "보고서를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.", exc))
        recorder = None
    async for chunk in _report_tail(work, recorder=recorder, session_id=session_id,
                                    user_id=user_id, usage=usage, parent=parent_run_id):
        yield chunk


def _report_turn(*, user_id: str, model: dict, outline_model: dict | None,
                 project_id: str | None, routing: dict | None, skills_event: dict | None,
                 context_steps: list[dict] | None, carry_from: str | None, carry_note: str,
                 run_id: str = "", rerun_from: str = "", office: str = "") -> dict[str, Any]:
    """`Request.turn` of a report's writing pass, for `report-save`; `office` is the file
    kind (`hwp`, `docx`) the request asked the report to be."""
    return {
        "user_id": user_id, "model": model, "outline_model": outline_model,
        "project_id": project_id, "routing": routing, "skills_event": skills_event,
        "context_steps": list(context_steps or []), "carry_from": carry_from,
        "carry_note": carry_note, "run_id": run_id,
        **({"rerun_from": rerun_from} if rerun_from else {}),
        **({"office": office} if office else {}),
    }


async def _report_tail(work: PipelineBundle | None, *, recorder: pipeline_runs.Recorder | None,
                       session_id: str, user_id: str, usage: dict, parent: Any = None,
                       from_stage: str | None = None) -> AsyncIterator[str]:
    """After a report's writing pass: run kept, artifact named, usage, done."""
    saved = (work.document.saved if work is not None else None) or {}
    written = [s for s in (work.document.sections if work is not None else [])
               if (s.get("content") or "").strip()]
    if work is not None and recorder is not None:
        await _persist_run(work, recorder, session_id=session_id, user_id=user_id,
                           saved=saved, parent=parent, from_stage=from_stage)
    if saved.get("artifactId"):
        yield chat_service.sse({"type": "artifact", "artifactId": saved["artifactId"]})
        await push_service.notify_session_job(session_id, "report", ok=True,
                                              artifact_id=saved["artifactId"])
    elif not written:
        # empty body (thinking-only, empty answer): said, never a blank page that looks finished
        log.warning("report for session %s came back with no section text", session_id)
        yield chat_service.sse(_error_event(
            "보고서 본문을 작성하지 못했습니다. 다시 시도하거나 다른 모델을 선택하세요.",
            code="empty_report",
        ))
        await _mark_unanswered(session_id)
        await push_service.notify_session_job(session_id, "report", ok=False)
    credits = int(saved.get("credits") or 0)
    yield chat_service.sse({"type": "usage", **usage, "credits": credits})
    yield chat_service.sse({"type": "done"})
