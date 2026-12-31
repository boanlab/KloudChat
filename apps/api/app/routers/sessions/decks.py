"""Writing and saving slide decks."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import uuid4

from app.core.db import SessionLocal
from app.models.chat import ChatSession, Message, Role, TurnFailure
from app.models.user import User, utcnow
from app.models.workspace import Artifact, ArtifactKind
from app.pipeline import registry as pipeline_registry
from app.pipeline import runs as pipeline_runs
from app.pipeline.bundle import Bundle as PipelineBundle
from app.pipeline.bundle import Request as PipelineRequest
from app.pipeline.runner import Runner as PipelineRunner
from app.pipeline.stage import Context as PipelineContext
from app.pipeline.stage import Stop as PipelineStop
from app.routers.sessions.common import log
from app.routers.sessions.documents import (
    _deck_office_target,
    _document_base,
    _regeneration_summary,
    _store_document,
    _store_office_deck,
)
from app.routers.sessions.office import _ASKS_SEARCH
from app.routers.sessions.plans import _settle_plan_turn
from app.routers.sessions.revisions import _carry_records, _reshaped_plan
from app.routers.sessions.runs import _persist_run, _run_event, _run_summary
from app.routers.sessions.steps import _prelude_steps, _searches_in, _step_event
from app.routers.sessions.stream import (
    _error_event,
    _settle_plan_tokens,
    _settle_stopped_document,
    _until_stopped,
)
from app.services import chat as chat_service
from app.services import deck as deck_service
from app.services import design as design_service
from app.services import (
    design_templates,
    lint,
    model_tier,
    output_language,
    patterns,
    revise,
    saturation,
)
from app.services import outline as outline_rules
from app.services import push as push_service
from app.services.credits import charge_for_tokens, record_searches, settle


async def _run_deck(
    *,
    #: deck template: planner rules, `look` face, id for export
    template: design_templates.DesignTemplate | None = None,
    #: the person's files or pasted material: slide values are traced to them
    traced: bool = False,
    #: attached check skills (`check_skills.attached`); the grounding one traces slides too
    check_keys: tuple[str, ...] = (),
    #: derived values computed by code even when the request names none (a calculation skill)
    code_calc: bool = False,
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
    #: restructure source; untouched parts carried over
    carry_from: str | None = None,
    carry_note: str = "",
    #: set by the stop button (`_stoppable`): the writer is closed, nothing stored as finished
    stopping: asyncio.Event | None = None,
    #: `pptx`: the deck is stored as a PowerPoint file; `` for the web deck
    office: str = "",
) -> AsyncIterator[str]:
    """Drives one deck to completion (`deck` pipeline `make`); deck is an artifact."""
    #: this call's arguments, for writing a plan with nothing to decide straight away
    given = dict(locals())
    if routing:
        # first: model badge updates
        yield chat_service.sse({"type": "privacy_route", **routing})
    if skills_event:
        yield chat_service.sse(skills_event)
    for step in context_steps or ():
        yield chat_service.sse(_step_event(step))
    if template is not None and template.instructions.strip():
        # template genre rules reach the planner; typesetting rules don't
        trusted_context = [f"[서식: {template.name}]\n{template.instructions.strip()}"] + list(
            trusted_context or []
        )
    #: the deck pattern the request names (회의, 실적, 논문 발표…), and any other it also named
    purposes = patterns.deck_purposes(request) if template is None else ()
    if purposes:
        # no template: the pattern's rules and usual flow reach the planner
        trusted_context = [purposes[0].note(), *(trusted_context or [])]
        if purposes[0].process.get("search") is False and not _ASKS_SEARCH.search(request):
            # a deck made from the person's own numbers or meeting: no web search unless asked
            web_search = False
    turn = {
        "user_id": user_id, "model": model, "outline_model": outline_model,
        "project_id": project_id, "routing": routing, "skills_event": skills_event,
        "context_steps": list(context_steps or []), "carry_from": carry_from,
        "carry_note": carry_note, "traced": traced, "check_keys": list(check_keys),
        # the document as this turn found it (`_store_document`)
        "base": await _document_base(session_id),
        "pattern": purposes[0].wire(purposes[1:]) if purposes else None,
        **({"office": office} if office else {}),
        "writer": {
            "web_search": web_search, "figures_plan": figures_plan, "image_model": image_model,
            "auto_image_model": auto_image_model,
            "code_calc": code_calc,
            "request": request, "approved_plan": approved_plan,
            # a reshape of the open deck has its material: no questions
            "may_ask": may_ask and not carry_from,
            "reshape": bool(carry_from),
            "model": model["id"], "outline_model": (outline_model or {}).get("id", ""),
            "trusted_context": list(trusted_context or []),
            "untrusted_context": list(untrusted_context or []), "tokens": design_tokens,
        },
    }
    work = PipelineBundle(request=PipelineRequest(
        text=request, model=model["id"], api_key=api_key, approved_plan=approved_plan,
        template_id=template.id if template else None, design_tokens=design_tokens,
        session_id=session_id, turn=turn))
    work.usage = {"inputTokens": 0, "outputTokens": 0}
    # a reshape of the open deck is written as re-planned, with no outline card
    straight = approved_plan is None and (
        lambda plan: _reshaped_plan(plan, carry_from) or outline_rules.nothing_to_approve(
            plan, request,
            has_material=traced or any(t.strip() for t in untrusted_context or ())))
    async for chunk in _make_pass(work, pipeline_registry.pipeline("deck"),
                                  crashed="슬라이드를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.",
                                  attachments=attachments, answers=answers,
                                  straight=straight or None, stopping=stopping):
        yield chunk
    if stopping is not None and stopping.is_set():
        return
    if straight and work.plan.proposal is not None and not work.findings.questions \
            and straight(work.plan.proposal):
        # nothing to decide in the outline: written as planned (pictures declined: none offered)
        planned = {k: v for k, v in work.plan.proposal.items() if k != "figures"}
        await _settle_plan_tokens(session_id, user_id, model, outline_model, work.usage,
                                  surface="slides")
        async for chunk in _run_deck(**{**given, "approved_plan": planned, "figures_plan": [],
                                        "routing": None, "skills_event": None,
                                        "context_steps": None}):
            yield chunk


async def _make_pass(work: PipelineBundle, pipe: Any, *, crashed: str,
                     attachments: list[str] | None = None, answers: dict | None = None,
                     start: str | None = None, recorder: pipeline_runs.Recorder | None = None,
                     carried: dict | None = None, attempts: dict | None = None,
                     parent: Any = None,
                     straight: Callable[[dict], bool] | None = None,
                     stopping: asyncio.Event | None = None) -> AsyncIterator[str]:
    """One-pass writer's `make` flow (deck, page): plan turn, or write the approved outline and
    save; a plan `straight` accepts is neither shown nor stored."""
    turn, user_id, session_id = work.request.turn, work.request.turn["user_id"], \
        work.request.session_id
    model, outline_model = turn["model"], turn.get("outline_model")
    if recorder is None and work.request.approved_plan is not None:
        recorder = pipeline_runs.Recorder(run_id=uuid4().hex)
    runner = PipelineRunner(pipe.stages("make"), name=f"{pipe.name}.make", recorder=recorder)
    runner.attempts = dict(attempts or {})
    if recorder is not None:
        recorder.pipeline, recorder.flow = pipe.name, "make"
        turn["run_id"] = recorder.run_id
        recorder.begin(work, carried=carried)
        if start is None and (event := _run_event(recorder.run_id, pipe.name, "make")):
            yield chat_service.sse(event)
    events = runner.run(work, PipelineContext(
        options=dict(pipe.options), run_id=recorder.run_id if recorder else ""), start=start)
    if stopping is not None:
        events = _until_stopped(events, stopping)
    try:
        async for event in events:
            if straight is not None and event.get("type") == "proposal" and straight(
                    event.get("plan") or {}):
                continue
            yield chat_service.sse(event)
    except Exception as exc:  # noqa: BLE001 — the turn must still settle
        log.exception("%s generation crashed for session %s", pipe.name, session_id)
        yield chat_service.sse(_error_event(crashed, exc))
    finally:
        if parent is not None:
            _carry_records(work, parent, start)
    if stopping is not None and stopping.is_set() and not (work.document.saved or {}).get(
            "artifactId"):
        # stopped before the save: the slides so far are no finished deck
        async for chunk in _settle_stopped_document(
                session_id=session_id, user_id=user_id, model=model,
                outline_model=outline_model, usage=work.usage, reason=f"{pipe.name}.generate"):
            yield chunk
        return
    proposal, questions = work.plan.proposal, work.findings.questions or None
    if straight is not None and proposal is not None and questions is None \
            and straight(proposal):
        return
    usage = work.usage
    # planned or asked: stored on session, no artifact
    if proposal is not None or questions is not None:
        drawn = (proposal or {}).pop("figures", None)
        charged = await _settle_plan_turn(
            session_id=session_id,
            user_id=user_id,
            request=work.request.text,
            attachments=list(attachments or []),
            answers=dict(answers or {}),
            model=model,
            outline_model=outline_model,
            usage=usage,
            proposal=proposal,
            questions=questions,
            figures={"plan": proposal, **drawn} if drawn and proposal else None,
            carry_from=turn.get("carry_from"),
            carry_note=str(turn.get("carry_note") or ""),
            run=_run_summary(work, pipe.name, "make"),
        )
        yield chat_service.sse({"type": "usage", **usage, "credits": charged or 0})
        yield chat_service.sse({"type": "done"})
        return
    if work.document.saved is None and turn.get("user_id"):
        # writer died: flow's save stage stores what exists (deck records the failure)
        save = pipeline_registry.stage(pipe.flow("make")[-1])
        async for event in PipelineRunner([save], name=f"{pipe.name}.save",
                                          emit_records=False).run(work):
            yield chat_service.sse(event)
    saved = work.document.saved or {}
    if recorder is not None:
        await _persist_run(work, recorder, session_id=session_id, user_id=user_id, saved=saved,
                           parent=parent, from_stage=start)
    if saved.get("artifactId"):
        yield chat_service.sse({"type": "artifact", "artifactId": saved["artifactId"]})
    await push_service.notify_session_job(
        session_id, "deck",
        ok=bool(saved.get("artifactId")), artifact_id=saved.get("artifactId"))
    yield chat_service.sse({"type": "usage", **usage, "credits": int(saved.get("credits") or 0)})
    yield chat_service.sse({"type": "done"})


async def _document_write(work: PipelineBundle, service: Any, payload: str
                          ) -> AsyncIterator[dict]:
    """One-pass writer stream: proposal/question kept, document onto the bundle."""
    # a stop bills the calls made so far
    work.usage = {"inputTokens": 0, "outputTokens": 0}
    stream = service.write(**work.request.turn["writer"], api_key=work.request.api_key,
                           spent=work.usage)
    async for event in stream:
        if event["type"] in ("proposal", "needs"):
            # stopped on purpose: settled by the caller, no artifact
            if event["type"] == "proposal":
                work.plan.proposal = event["plan"]
            else:
                work.findings.questions = list(event["questions"] or [])
            yield event
            continue
        if event["type"] == payload:
            if payload == "deck":
                work.document.sections = list(event["slides"])
            else:
                work.document.data = {"html": event["html"], "blocks": event["blocks"]}
            continue
        if event["type"] == "usage":
            work.usage = {k: v for k, v in event.items() if k != "type"}
            continue
        if event["type"] == "computed":
            # code-computed values, shown in the stage record
            work.computed.values = str(event.get("values") or "")
            continue
        if event["type"] == "sources":
            # what the slides may cite, for the grounding check after writing
            work.material.sources = list(event.get("sources") or [])
        yield event
    if work.plan.proposal is not None or work.findings.questions:
        raise PipelineStop("proposal offered" if work.plan.proposal is not None else "needs")


def _deck_write(work: PipelineBundle) -> AsyncIterator[dict]:
    return _document_write(work, deck_service.writing, "deck")


async def _deck_carry(work: PipelineBundle) -> AsyncIterator[dict]:
    """Restructure: carries over slides the instruction didn't touch."""
    turn, request = work.request.turn, work.request.text
    carry_from, carry_note = turn.get("carry_from"), str(turn.get("carry_note") or "")
    slides = work.document.sections
    if not deck_service.fields.filled(slides):
        return
    async with SessionLocal() as db:
        previous = await db.get(Artifact, carry_from)
    if previous is None or not previous.data:
        return
    old_slides = list(previous.data.get("slides") or [])
    slides, carried = revise.carry_parts(
        slides, old_slides, is_deck=True, mentioned=carry_note
    )
    # merged slides lend their rows; carried agenda reflects the current deck
    slides = revise.absorb_rows(slides, old_slides, mentioned=carry_note)
    slides = revise.unmix_rows(slides, old_slides, mentioned=carry_note)
    # one old item's parts spread over the columns: one value for every column
    slides = revise.spread_rows(slides, old_slides)
    slides = revise.carry_by_content(slides, old_slides, mentioned=carry_note)
    slides = revise.keep_timeline_layout(
        slides, old_slides, mentioned=carry_note, request=request
    )
    # the old deck's wording of a figure pair (never over a strong writer's), its ask and order
    if not model_tier.strong(work.request.model):
        slides = revise.keep_phrasing(slides, old_slides)
    slides = revise.keep_ask(slides, old_slides, mentioned=carry_note)
    slides = revise.keep_order(slides, old_slides, mentioned=carry_note)
    slides = revise.refresh_agenda(slides)
    # carried slides may drop restated numbers: recheck the person's figures
    deck_service.facts.restate_missing_facts(slides, request)
    # a figure the old deck marked keeps its mark; no guard blank or dangling unit carried
    slides = revise.carry_marks(slides, old_slides)
    deck_service.losses.settle_blanks(slides)
    work.document.sections = slides
    # what the old deck showed that the new one shows nowhere: read at save, said in the reply
    work.document.before = old_slides
    if carried:
        yield {"type": "step", "id": "carry", "label": f"그대로 유지한 장 {carried}개",
               "status": "done"}
        for slide in slides:
            yield {"type": "slide", "slide": slide, "done": True}


def _restructured_said(before: list[dict], slides: list[dict], *, english: bool) -> str:
    """Reply naming the deck made and what of the old deck its slides no longer show (notes
    excluded), in the deck's or request's language."""
    count = len(deck_service.fields.filled(slides))
    plotted = deck_service.losses.charted_only(before, slides)
    lost = [f for f in deck_service.losses.lost_across(before, slides, plotted) if f not in plotted]
    blocks = deck_service.losses.lost_blocks(before, slides, english=english) if before else []
    if english:
        made = f"Created a {count}-slide deck."
        if not lost and not blocks:
            return made
        what = "; ".join(x for x in (", ".join(lost), ", ".join(blocks)) if x)
        return (f"{made} These no longer appear on any slide: {what}. If you need them, "
                "ask to add them back.")
    made = f"{count}장짜리 슬라이드를 만들었습니다."
    if not lost and not blocks:
        return made
    what = ", ".join(lost)
    if blocks:
        what = f"{what}{revise._particle(what, '과', '와')} " if what else ""
        what += ", ".join(blocks)
    return (f"{made} 수정하면서 {what}{revise._particle(what, '이', '가')} 슬라이드에서 "
            "빠졌습니다. 필요하면 다시 추가하도록 요청하세요.")


async def _deck_save(work: PipelineBundle) -> AsyncIterator[dict]:
    """Stores the deck (version if one exists), message and bill; empty deck records the failure."""
    from app.pipeline.save_stages import rerun_note

    turn, request, usage = work.request.turn, work.request.text, work.usage
    model, outline_model = turn["model"], turn.get("outline_model")
    user_id, session_id = turn["user_id"], work.request.session_id
    carry_from, carry_note = turn.get("carry_from"), str(turn.get("carry_note") or "")
    skills_event, context_steps = turn.get("skills_event"), turn.get("context_steps")
    routing, approved_plan = turn.get("routing"), work.request.approved_plan
    design_tokens = work.request.design_tokens
    template = design_templates.get(work.request.template_id) if work.request.template_id \
        else None
    slides = work.document.sections
    doc_title = str((work.wire.get("title") or {}).get("title") or "").strip()
    research_log = (work.wire.get("research") or {}).get("research")
    research_log = dict(research_log) if research_log is not None else None
    written = deck_service.fields.filled(slides)
    #: helper calls a twin answered (`saturation` ledger), each at the twin's price
    twin_bill = [(row, spent) for row, spent in await saturation.charges(usage, charge_for_tokens)
                 if spent] if written else []
    twin_credits = sum(spent for _, spent in twin_bill)
    credits = twin_credits + (
        0
        if not written
        else charge_for_tokens(model, usage["inputTokens"], usage["outputTokens"])
        # planner tokens at planner price, if one ran
        + charge_for_tokens(
            outline_model or model,
            usage.get("outlineInputTokens", 0),
            usage.get("outlineOutputTokens", 0),
        )
    )
    saved: dict[str, Any] = {"artifactId": None, "credits": credits, "messageId": None}
    async with SessionLocal() as db:
        session = await db.get(ChatSession, session_id)
        user = await db.get(User, user_id)
        if session is not None and user is not None:
            title = (doc_title or session.title or request.strip()[:60] or "슬라이드")[:200]
            if carry_from and not revise.requested_title(carry_note):
                # restructure keeps the deck name unless rename asked
                kept = await db.get(Artifact, carry_from)
                if kept is not None and kept.title:
                    title = kept.title
            if written:
                artifact_design = design_tokens
                if template is not None and template.look:
                    # template look beats project default and request
                    artifact_design = design_service.normalise_tokens(
                        {**(design_tokens or {}), "visualStyle": template.look}
                    )
                elif not artifact_design:
                    requested_style = str(
                        (approved_plan or {}).get("visualStyle")
                        or design_service.visual_style_for(request)
                    )
                    # deck's own accent travels with it (not product purple)
                    deck_accent = str(
                        next((sl.get("accent") for sl in slides if sl.get("accent")), "")
                        or deck_service.looks.topic_accent(request)
                    )
                    artifact_design = design_service.normalise_tokens(
                        {
                            "visualStyle": requested_style,
                            "accent": deck_accent,
                            "font": design_service.font_for(request, requested_style),
                        }
                    )
                drafted: list[str] = []
                if await _deck_office_target(db, session, turn):
                    # the deck is a PowerPoint file: the slides are its content, not a web deck
                    artifact_id = await _store_office_deck(
                        db, session, user_id=user_id, project_id=turn.get("project_id"),
                        title=title, summary=(rerun_note(turn)
                                              or _regeneration_summary(request))[:80],
                        slides=slides, tokens=artifact_design, template=template,
                        base=turn.get("base"), drafted=drafted)
                else:
                    artifact_id = await _store_document(
                        db,
                        session,
                        user_id=user_id,
                        project_id=turn.get("project_id"),
                        kind=ArtifactKind.deck,
                        title=title,
                        base=turn.get("base"),
                        drafted=drafted,
                        summary=(rerun_note(turn) or _regeneration_summary(request))[:80],
                        data={
                            "kind": "deck",
                            "theme": "기본",
                            # export uses the template's PowerPoint half
                            **({"templateId": template.id} if template else {}),
                            # snapshot: later project changes mustn't repaint
                            **({"design": artifact_design} if artifact_design else {}),
                            # the structure pattern the request named (`patterns.deck_purposes`)
                            **({"pattern": turn["pattern"]} if turn.get("pattern") else {}),
                            "lint": lint.wire(lint.check(lint.from_slides(slides), slides=True)),
                            # every slide, unwritten included: gaps stay visible
                            "slides": slides,
                        },
                    )
                if not drafted:
                    session.artifact_id = artifact_id
                # proposal became the document
                session.pending = None
                message = Message(
                    session_id=session_id,
                    role=Role.assistant,
                    content=" ".join(x for x in [
                        *drafted, rerun_note(turn) or _restructured_said(
                            work.document.before if carry_from else [], slides,
                            # deck's language, or the reshape request's
                            english=deck_service.notes.deck_language(slides) == "en" or bool(
                                carry_from) and output_language.typed_in_english(carry_note)),
                        # the count asked, held to the count written
                        deck_service.counts.count_note(
                            carry_note or request, len(deck_service.fields.filled(slides)),
                            english=deck_service.notes.deck_language(slides) == "en")] if x),
                    usage={**usage, "credits": credits},
                    model=model["id"],
                    steps=_prelude_steps(skills_event, context_steps) or None,
                    routing=routing,
                )
                db.add(message)
                settle(
                    db,
                    user,
                    credits - twin_credits,
                    reason="deck.generate",
                    session_id=session_id,
                    model=model["id"],
                )
                for row, spent in twin_bill:
                    settle(db, user, spent, reason="deck.generate", session_id=session_id,
                           model=row["id"])
                record_searches(
                    db,
                    user,
                    _searches_in(research_log),
                    session_id=session_id,
                    surface=session.kind.value,
                )
                saved.update(artifactId=artifact_id, messageId=message.id)
            else:
                # nothing written: record failure for reloads
                db.add(
                    Message(
                        session_id=session_id,
                        role=Role.assistant,
                        content="",
                        failure=TurnFailure.no_answer,
                        model=model["id"],
                        steps=_prelude_steps(skills_event, context_steps) or None,
                        routing=routing,
                    )
                )
            session.updated_at = utcnow()
            db.add(session)
            await db.commit()
    work.document.saved = saved
    return
    yield  # an async generator
