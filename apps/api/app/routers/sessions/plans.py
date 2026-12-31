"""Plan and questions before a document is written."""

from __future__ import annotations

import datetime as dt
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.deps import DbSession
from app.models.chat import ChatSession, Message, PipelineRun, Role, SessionKind
from app.models.user import User, utcnow
from app.pipeline import registry as pipeline_registry
from app.pipeline import runs as pipeline_runs
from app.pipeline.bundle import Bundle as PipelineBundle
from app.pipeline.bundle import Request as PipelineRequest
from app.pipeline.runner import Runner as PipelineRunner
from app.routers.sessions.common import log
from app.routers.sessions.model_choice import _allowed_models
from app.routers.sessions.runs import _persist_run, _run_summary
from app.schemas.chat import SendMessage
from app.services import deck as deck_service
from app.services import design as design_service
from app.services import freshness, grounding, revise, saturation
from app.services import models as model_service
from app.services.credits import charge_for_tokens, settle


async def _settle_plan_turn(
    *,
    session_id: str,
    user_id: str,
    request: str,
    attachments: list[str],
    answers: dict[str, str],
    model: dict,
    outline_model: dict | None,
    usage: dict[str, int],
    proposal: dict | None,
    questions: list[dict] | None,
    #: figure question, asked after outline approval
    figures: dict | None = None,
    #: restructure source whose untouched parts carry over (`revise.carry_parts`)
    carry_from: str | None = None,
    #: restructure instruction; parts it names written fresh
    carry_note: str = "",
    #: planning stage records (`_run_summary`)
    run: dict | None = None,
    #: run a card waited on, carried to the writing pass
    run_parent: str | None = None,
    #: a report's decided file (`web`, `hwp`, `docx`), kept for the writing pass
    output: str = "",
) -> int:
    """Stores a planning/asking turn and charges for it; no artifact. The credits charged."""
    credits = charge_for_tokens(model, usage.get("inputTokens", 0), usage.get("outputTokens", 0))
    credits += charge_for_tokens(
        outline_model or model,
        usage.get("outlineInputTokens", 0),
        usage.get("outlineOutputTokens", 0),
    )
    # calls a saturated model's twin answered, on ledger lines of their own
    twin_bill = await saturation.charges(usage, charge_for_tokens)
    total = credits + sum(paid for _, paid in twin_bill)
    async with SessionLocal() as db:
        session = await db.get(ChatSession, session_id)
        user = await db.get(User, user_id)
        if session is None or user is None:
            return 0
        stage = "clarify" if questions else "figures" if figures else "outline"
        session.pending = {
            "stage": stage,
            "request": request,
            "attachments": attachments,
            "answers": answers,
            **({"questions": questions} if questions else {}),
            **({"plan": proposal} if proposal else {}),
            **(figures or {}),
            **({"carryFrom": carry_from, "carryNote": carry_note} if carry_from else {}),
            **({"runId": run_parent} if run_parent and not questions else {}),
            **({"output": output} if output else {}),
        }
        db.add(
            Message(
                session_id=session_id,
                role=Role.assistant,
                content=(
                    "시작하기 전에 확인할 내용이 있습니다."
                    if questions
                    else "이미지를 추가할지 확인하세요."
                    if figures
                    else "다음과 같이 구성하려고 합니다. 확인하세요."
                ),
                usage={**usage, "credits": total},
                model=model["id"],
                **({"routing": {"run": run}} if run else {}),
            )
        )
        settle(
            db,
            user,
            credits,
            reason="document.plan",
            session_id=session_id,
            model=(outline_model or model)["id"],
            surface=session.kind.value,
        )
        for row, paid in twin_bill:
            settle(db, user, paid, reason="document.plan", session_id=session_id,
                   model=row["id"], surface=session.kind.value)
        session.updated_at = utcnow()
        db.add(session)
        await db.commit()
    return total


#: Above any real outline size; rejects bad payloads only.
_MAX_PLANNED = 60


def _edited_plan(sent: dict | None, stored: dict) -> dict:
    """Stored outline with the person's edits: titles/order from browser, rest from proposal."""
    if not isinstance(sent, dict):
        return stored
    out = dict(stored)
    for key in ("sections", "slides", "blocks"):
        items = sent.get(key)
        if key not in stored or not isinstance(items, list) or not items:
            continue
        if len(items) > _MAX_PLANNED:
            continue
        # layouts must come from the proposal
        if all(isinstance(row, str) for row in items):
            kept = [row.strip()[:200] for row in items if row.strip()]
        else:
            layouts = {
                str(row.get("layout") or "") for row in stored.get(key, []) if isinstance(row, dict)
            }
            kept = []
            for row in items:
                if not isinstance(row, dict):
                    continue
                title = str(row.get("title") or "").strip()[:200]
                layout = str(row.get("layout") or "")
                if not title or layout not in layouts:
                    continue
                kept.append({"title": title, "layout": layout})
        if kept:
            out[key] = kept
    if title := str(sent.get("title") or "").strip():
        out["title"] = title[:200]
    visual_style = str(sent.get("visualStyle") or "").strip()
    if visual_style in design_service.VISUAL_STYLES:
        out["visualStyle"] = visual_style
    density = str(sent.get("density") or "").strip()
    if density in ("speaker", "reading"):
        out["density"] = density
    return out


def _with_condition(request: str, line: str) -> str:
    """`request` with one more 「덧붙인 조건」 line, opening the block if needed."""
    if line in request:
        return request
    if "\n\n덧붙인 조건:\n" in request:
        return f"{request}\n- {line}"
    return grounding.merge_answers(request, {"_server": line})


def _gap_judge_model(user: User, catalogue_models: list[dict],
                     requested: dict | None) -> str:
    """Judge model for 빠진 정보 질문 (strict-local only); "" if none. The judge is called
    directly, so a `local/` model judges inside even where its turns may go to its twin."""
    if requested and model_service.local_only_view(requested).get("strictLocal"):
        return str(requested["id"])
    usable = model_service.strict_choices(_allowed_models(user, catalogue_models, kind="chat"))
    return next((str(m["id"]) for m in usable), "")


def _today() -> dt.date:
    return dt.datetime.now(ZoneInfo(settings.timezone)).date()


async def _ask_before_writing(
    db: DbSession,
    session: ChatSession,
    *,
    request: str,
    typed: str,
    attachments: list[str],
    questions: list[dict],
    pre: PipelineBundle | None = None,
) -> JSONResponse:
    """Persists a clarification card without generating; keeps the `pre` run."""
    run_id = uuid4().hex
    session.pending = {
        "stage": "clarify",
        "request": request,
        "attachments": attachments,
        "questions": questions,
        "answers": {},
        "runId": run_id,
    }
    session.updated_at = utcnow()
    db.add(session)
    db.add(
        Message(
            session_id=session.id,
            role=Role.user,
            content=typed,
            attachments=None,
        )
    )
    said = "시작하기 전에 확인할 내용이 있습니다."
    pipeline = str((pre.request.turn.get("pipeline") if pre is not None else "") or "")
    summary = (_run_summary(pre, pipeline, "pre", run_id=run_id)
               if pre is not None else None)
    for row in (summary or {}).get("stages") or []:
        row["runId"], row["id"] = run_id, f"{run_id}:{row['name']}:{row['attempt']}"
    assistant = Message(
        session_id=session.id,
        role=Role.assistant,
        content=said,
        # read by `_last_card`: no repeat card
        routing={
            "askedCard": {
                "ids": [q["id"] for q in questions],
                "attachments": sorted(attachments),
            },
            **({"run": summary} if summary else {}),
        },
    )
    db.add(assistant)
    await db.commit()
    waiting = next((r for r in (pre.steps if pre is not None else [])
                    if r.status == "waiting"), None)
    if pre is not None:
        await _persist_run(pre, _waiting_recorder(pre, run_id), session_id=session.id,
                           user_id=session.user_id, saved={"messageId": assistant.id},
                           pipeline=pipeline, flow="pre")
    # sentence keeps the in-flight bubble non-empty
    return JSONResponse({
        "pending": session.pending, "message": said, "runId": run_id,
        **({"stage": {**waiting.stage_wire(), "runId": run_id,
                      "id": f"{run_id}:{waiting.stage}:{waiting.attempt}"}}
           if waiting is not None else {}),
    })


def _waiting_recorder(pre: PipelineBundle, run_id: str) -> pipeline_runs.Recorder:
    """Recorder for a kept, never-rerun `pre` run: records, no snapshots."""
    recorder = pipeline_runs.Recorder(run_id=run_id)
    for record in pre.steps:
        record.run_id = run_id
    return recorder


async def _close_waiting_run(run_id: str, *, answers: dict[str, str], as_is: bool,
                             blanks: int) -> None:
    """Marks the card's `gap-card` record done (best effort)."""
    try:
        async with SessionLocal() as db:
            run = await db.get(PipelineRun, run_id)
            if run is None or run.status != "waiting":
                return
            given = sum(1 for v in answers.values() if str(v or "").strip())
            said = (f"있는 자료로 진행 · 빈칸 {blanks}개" if as_is else f"답변 {given}개")
            rows = []
            for row in run.stages or []:
                if row.get("status") == "waiting":
                    row = {**row, "status": "done", "summary": said, "reason": ""}
                rows.append(row)
            run.stages = rows
            run.status = "done"
            run.updated_at = utcnow()
            db.add(run)
            message = await db.get(Message, run.message_id) if run.message_id else None
            compact = (message.routing or {}).get("run") if message is not None else None
            if isinstance(compact, dict) and compact.get("id") == run_id:
                stages = [{**row, "status": "done", "summary": said, "reason": ""}
                          if row.get("status") == "waiting" else row
                          for row in compact.get("stages") or []]
                message.routing = {**message.routing,
                                   "run": {**compact, "status": "done", "stages": stages}}
                db.add(message)
            await db.commit()
    except Exception:  # noqa: BLE001
        log.exception("waiting run %s not closed", run_id)


async def _gaps(keys: tuple[str, ...], *, questions: list[dict], request: str, material: str,
                first_draft: bool, doc_format: str | None, agent_key: str | None,
                card: dict | None = None, specs: dict | None = None,
                judge: tuple[str, str] = ("", "")) -> PipelineBundle:
    """`pre` pipeline flow (`check:gaps`, `gap-card`); bundle with gaps and questions."""
    bundle = PipelineBundle(request=PipelineRequest(
        text=request, model=judge[0], api_key=judge[1], check_keys=tuple(keys),
        gap_questions=list(questions),
        check_material=material, today=_today(), first_draft=first_draft,
        turn={"card": card} if card is not None else {}, skill_specs=dict(specs or {})))
    pipe = (pipeline_registry.for_report(doc_format) if doc_format
            else pipeline_registry.for_chat(agent_key))
    runner = PipelineRunner(pipe.stages("pre"), name=f"{pipe.name}.pre", emit_records=False)
    async for _event in runner.run(bundle):
        pass
    bundle.request.turn["pipeline"] = pipe.name
    return bundle


def _last_card(history: list[Message], attachments) -> list[str]:
    """Question ids of the last answer's card, if over the same files."""
    last = next((m for m in reversed(history) if m.role is Role.assistant), None)
    card = ((last.routing or {}).get("askedCard") or {}) if last is not None else {}
    if sorted(card.get("attachments") or []) != sorted(attachments or []):
        return []
    return [str(x) for x in card.get("ids") or []]


def _freshness_routing(reason: str) -> dict[str, Any]:
    return {
        "answerOrigin": "server_policy",
        "actualModel": None,
        "freshness": {"status": "unverified", "reason": reason},
    }


def _freshness_followup_index(history: list[Message], session_id: str, content: str) -> int | None:
    """Keeps search consent for a short same-topic nudge, server-policy holds included."""
    if not freshness.is_same_fact_followup(content):
        return None
    for index in range(len(history) - 2, -1, -2):
        question, answer = history[index : index + 2]
        routing = answer.routing or {}
        verification = routing.get("freshness") or {}
        grounded = (routing.get("accuracy") or {}).get("policy") == freshness.ACCURACY_POLICY
        policy_hold = (
            answer.model is None
            and routing.get("answerOrigin") == "server_policy"
            and routing.get("actualModel") is None
            and verification.get("status") == "unverified"
        )
        if (
            question.session_id != session_id or answer.session_id != session_id
            or question.role is not Role.user or answer.role is not Role.assistant
            or not (grounded or policy_hold)
        ):
            return None
        if not freshness.is_same_fact_followup(question.content) and (
            grounded or freshness.fresh_fact_required(question.content)
        ):
            return index
        if not freshness.is_same_fact_followup(question.content):
            return None
    return None


def _sets_card_aside(session: ChatSession, payload: SendMessage,
                     kind: SessionKind | None = None) -> bool:
    """Whether a message typed while a card is open on a finished document is not the card's answer.

    A question about the document (「4장 수치는 어디서 나온 거야?」) or an edit naming its part
    by number (「4장을 번호 목록으로 바꿔줘」); on a proposed outline only one that keeps the
    structure."""
    pending = session.pending or {}
    if (not pending or not session.artifact_id or payload.approve
            or payload.answers is not None or not _plans_first(kind or session.kind)):
        return False
    text = payload.content or ""
    if revise.asks_question(text):
        # any card (questions, a proposed outline): a question is not its answer or a note
        return True
    #: one named part changed in place, the structure kept
    part_edit = bool(revise.numbered_parts(text, [""] * 50))
    if pending.get("stage") == "clarify":
        # a question card asks no shape: a named part put into one, the verb left out
        # (「3장을 번호 목록으로」, 「4장 항목을 하나로」), is an edit too
        shaped = bool(deck_service.layouts.requested_layout(text) or revise.joins_items(text))
        return (revise.asks_edit(text) or shaped) and (
            bool(revise.named_slides(text)) or part_edit)
    return revise.asks_edit(text) and part_edit


def _plans_first(kind: SessionKind) -> bool:
    """Whether this surface offers an outline first (report, slides)."""
    return kind in (SessionKind.report, SessionKind.slides)
