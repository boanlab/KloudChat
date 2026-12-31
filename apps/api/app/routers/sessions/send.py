"""Sending a message: everything settled before the first event."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.deps import CurrentUser, DbSession, client_ip
from app.models.chat import Message, Role, SessionKind
from app.models.user import AuditEvent, User, utcnow
from app.models.workspace import Agent as WorkspaceAgent
from app.models.workspace import Artifact, ArtifactKind, Project
from app.routers.sessions.agent_drafts import _english, _template_skills
from app.routers.sessions.answer import _run_turn
from app.routers.sessions.asks import (
    _GIVEN_LINKS_RULE,
    _MATERIAL_FIRST_RULE,
    _advice_checks,
    _agent_web_search,
    _answers_from_files,
    _ask_of,
    _asked_about,
    _carries_material,
    _deep_research_tool,
    _grounded_in_files,
    _material_only_turn,
    _pasted_in,
    _reads_pasted_material,
    _route_turn,
    _source_call,
    _traced,
    _with_system_rule,
    given_links_in,
    render_template_checks,
)
from app.routers.sessions.attachments import _owned_attachments
from app.routers.sessions.calculations import (
    _CALCULATION_INSTRUCTION,
    _blob_or_none,
    _calculation_followup_required,
    _calculation_preflight_tool,
    _table_analysis_instruction,
    _table_attachments,
)
from app.routers.sessions.claims import (
    _DETACHED,
    _STOPPING,
    _TURN_CLAIM,
    _answer_in_flight,
    _claim_turn,
    _release_turn,
)
from app.routers.sessions.common import (
    _history,
    _owned,
    _part_texts,
    _raise_workspace_error,
    router,
)
from app.routers.sessions.crud import _earlier_answer
from app.routers.sessions.decks import _run_deck
from app.routers.sessions.documents import _project_source, _report_output, _with_paper_fields
from app.routers.sessions.media import _refuse_blocked
from app.routers.sessions.model_choice import (
    _STANDING_KINDS,
    _allowed_models,
    _auto_image_model,
    _document_image_model,
    _local_planner,
    _rescue_model,
    _stored_reasoning,
    _strict_model,
    _substitution_routing,
    _turn_reasoning_fields,
)
from app.routers.sessions.office import (
    _ASKS_FIGURES,
    _FORM_HOPS,
    _OFFICE,
    _OFFICE_RULE,
    _PASTED_TABLE,
    _TABLE_HOPS,
    _WEB_RULE,
    _WRITES_DOCUMENT,
    _blank_write_first,
    _document_preset,
    _focus_pdf,
    _form_kinds_of,
    _hwpx_form_surface,
    _named_parts,
    _office_report,
    _opened_document,
    _turn_forms,
    _web_edit_target,
    _xlsx_form_surface,
)
from app.routers.sessions.plans import (
    _ask_before_writing,
    _close_waiting_run,
    _edited_plan,
    _freshness_followup_index,
    _gap_judge_model,
    _gaps,
    _last_card,
    _plans_first,
    _sets_card_aside,
    _today,
    _with_condition,
)
from app.routers.sessions.privacy import (
    _INTERNAL_SOURCES,
    _attached_texts,
    _audit_policy,
    _brings_material,
    _decision_audit_metadata,
    _document_route,
    _document_stays_inside,
    _document_words,
    _egress_record,
    _internal_data_present,
    _mask_list,
    _mask_text_tree,
    _opened_files,
    _personal_strict_routing,
    _planned_web_search,
    _privacy_sources,
    _PrivacyResolution,
    _protected_values,
    _require_egress_policy,
    _resolve_privacy,
    _safe_models,
    _strict_route_possible,
    _strings_in,
    _twin_affordable,
    _twin_writer,
    _without_egress,
)
from app.routers.sessions.reports import _run_report
from app.routers.sessions.revisions import (
    _hand_over_document,
    _original_request,
    _revise_document,
    _revision_plan,
    _undo_document,
)
from app.routers.sessions.skills import (
    _agent_catalog_key,
    _has_agent_material,
    _knowledge_shelf,
    _skill_keys,
    _skill_shelf,
    _skill_specs,
    _standing_skill_ids,
)
from app.routers.sessions.steps import (
    _context_steps,
    _search_card,
    _setup_step,
    _summary_context_step,
)
from app.routers.sessions.stream import _ROUTE, _stoppable, _survive_disconnect
from app.routers.sessions.summary import (
    _CARRIED_SHARE,
    _conversation_summary,
    _memory_text,
    _summary_anchor,
)
from app.routers.sessions.tools import (
    _drop_sensitive_tool_definitions,
    _strict_local_tools,
    _tool_definition_source,
)
from app.schemas.auth import Preferences
from app.schemas.chat import SendMessage
from app.services import (
    answer_plan,
    app_help,
    calculation_policy,
    check_skills,
    date_rules,
    design_templates,
    exact_facts,
    form_files,
    form_marks,
    freshness,
    gap_questions,
    governance,
    grounding,
    hwpx_form,
    model_tier,
    office_doc,
    office_look,
    output_language,
    patterns,
    red_flags,
    revise,
    sandbox,
    saturation,
    search_consent,
    server_notes,
    shelf_sources,
    skill_turn,
    stop_signal,
    table_pivots,
    thinking,
    user_templates,
)
from app.services import chat as chat_service
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services import reasoning as reasoning_service
from app.services import report as report_service
from app.services import research as research_service
from app.services.context import (
    build_messages,
    carried_pastes,
    conversation_language,
    declines_web_search,
    effective_window,
    envelope_tokens,
    estimate_tokens,
    fit_history,
    history_budget,
    is_small_talk,
    literature_request,
    requests_web_search,
    search_hints,
    search_needs_planning,
    search_plan,
    search_query,
    search_subject,
    standing_directives,
    summary_block,
    weather_location,
    with_pictures,
)
from app.services.credits import charge_for_tokens, has_headroom, settle
from app.services.tools import sandbox_tools
from app.services.tools.base import Tool, openai_snapshot
from app.services.tools.registry import build_tools
from app.services.workspace_context import (
    WorkspaceContextError,
    agent_settings,
    assemble,
    file_budget,
    reads_pictures,
    uses_memory,
)


@router.post("/{session_id}/messages")
async def send_message(
    session_id: str, payload: SendMessage, request: Request, user: CurrentUser, db: DbSession
):
    """One turn; a claim no turn stream took over (refused, failed early) is given back."""
    held = _TURN_CLAIM.set(None)
    try:
        return await _send_message(session_id, payload, request, user, db)
    finally:
        if (left := _TURN_CLAIM.get()) is not None:
            # after the request's own transaction ends: an uncommitted claim holds the row
            task = asyncio.create_task(_release_turn(*left))
            _DETACHED.add(task)
            task.add_done_callback(_DETACHED.discard)
        _TURN_CLAIM.reset(held)


async def _send_message(
    session_id: str, payload: SendMessage, request: Request, user: User, db: AsyncSession
):
    session = await _owned(db, user, session_id)
    #: the document open in the panel beside the chat: chat edits work on it
    opened = await _opened_document(db, user, session, payload.open_artifact)
    #: the forms (양식) this turn's attachments bring, kept on the conversation; a form is
    #: followed, never read as material (`form_files`)
    turn_forms = await _turn_forms(db, user, session, payload)
    if turn_forms.forms or turn_forms.notes:
        material = [i for i in payload.attachments or [] if i in turn_forms.material]
        payload = payload.model_copy(update={"attachments": material or None})
    if (session.kind is SessionKind.slides and payload.output_format is None
            and "pptx" in turn_forms.forms and turn_forms.forms["pptx"].source == "attached"):
        # a PowerPoint form makes the deck a PowerPoint file
        payload = payload.model_copy(update={"output_format": "pptx"})
    if (session.kind is SessionKind.report and payload.output_format is None
            and "docx" in turn_forms.forms and turn_forms.forms["docx"].source == "attached"):
        # a Word form makes the report a Word file
        payload = payload.model_copy(update={"output_format": "docx"})
    if (session.kind is SessionKind.report and payload.output_format is None
            and "hwpx" in turn_forms.forms and turn_forms.forms["hwpx"].source == "attached"):
        # a 한글 form makes the report the form itself, filled
        payload = payload.model_copy(update={"output_format": "hwp"})
    #: the whole answer to a request to fill an old `.hwp` as a form (`form_files.hwp_refusal`)
    hwp_refusal = form_files.hwp_refusal(turn_forms, payload.content)
    if (not session.pending
            and _report_output(payload.output_format or "", payload.content) == "hwp"):
        await _hwpx_form_surface(db, user, session)
    if not session.pending:
        await _xlsx_form_surface(db, user, session, payload.content)
    #: the surface this turn runs as: a report written as an HWP or Word file is worked on from
    #: here like a chat's office document, its tools and pre-read included
    kind = SessionKind.chat if await _office_report(db, session) else session.kind
    #: the sheet surface is a chat with the sheet tools, under its own system prompt (`context`)
    prompt_kind = kind
    if session.kind is SessionKind.sheet:
        kind, prompt_kind = SessionKind.chat, SessionKind.sheet
    if hwp_refusal:
        # nothing is written: the answer is the way to HWPX, said by the chat turn that
        # makes no model call (`_canned`), whatever the screen the person asked on
        kind = SessionKind.chat

    #: user message being rerun; stored words/attachments replace the client's
    retry_of: Message | None = None
    if payload.retry_of:
        retry_of = await db.get(Message, payload.retry_of)
        if retry_of is None or retry_of.session_id != session.id or retry_of.role is not Role.user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="retry_target_not_found"
            )
        # retry replays the stored turn, not just its sentence
        turn_options = (retry_of.routing or {}).get("turnOptions") or {}
        payload = payload.model_copy(
            update={
                "content": retry_of.content,
                "attachments": payload.attachments
                or [a["id"] for a in (retry_of.attachments or [])
                    if a.get("id") and not a.get("source")]
                or None,
                "attachment_roles": payload.attachment_roles or {
                    a["id"]: a["role"] for a in (retry_of.attachments or [])
                    if a.get("id") and a.get("role") in ("form", "material")} or None,
                "web_search": turn_options.get("webSearch", payload.web_search),
                "activated_skill_ids": turn_options.get(
                    "activatedSkillIds", payload.activated_skill_ids
                ),
                "output_format": payload.output_format or (
                    turn_options.get("outputFormat")
                    if turn_options.get("outputFormat") in ("hwp", "docx", "pptx")
                    else None),
                # reasoning choice in force when asked
                "reasoning": turn_options.get("reasoning")
                if turn_options.get("reasoning") in reasoning_service.REASONING_MODES
                else payload.reasoning,
            }
        )

    #: the web report or deck this turn edits in place with targeted ops, as the office files
    #: are (`tools/web_doc`): the turn runs as the conversation's chat with those tools
    web_edit = (await _web_edit_target(db, session, payload)
                if kind is not SessionKind.chat else None)
    if web_edit is not None:
        kind = SessionKind.chat
    #: a question about the document, or an edit of a named part, while a card waits: not
    #: its answer; the card stays for a question, goes for an edit
    card_aside = _sets_card_aside(session, payload, kind)
    if card_aside and not revise.asks_question(payload.content):
        session.pending = None
    # document surfaces plan first; a message while `session.pending` is a note on it
    pending = {} if card_aside else (
        dict(session.pending or {})
        if _plans_first(kind) or (session.pending or {}).get("stage") == "clarify"
        else {}
    )
    #: set only via approval
    approved_plan: dict | None = None
    #: set by the figure card; `None` until a button is pressed
    approved_figures: list[dict] | None = None
    #: message working on the finished document (`services.revise` decides the target)
    revising = bool(
        _plans_first(kind)
        and session.artifact_id
        and not pending
        and not payload.approve
        and payload.answers is None
        and not revise.obviously_new(payload.content)
    )
    focus = ""
    #: as typed, not the merged request
    typed_content = payload.content
    #: restructure of the on-screen document; untouched parts carried over
    carry_from: str | None = (str(pending.get("carryFrom") or "") or None) if pending else None
    carry_note: str = str(pending.get("carryNote") or "") if pending else ""
    #: "있는 자료로 진행" sends empty answers → don't ask again
    proceed_as_is = bool(
        pending and not payload.approve and payload.answers is not None and not payload.answers
    )
    #: a question card answered once — picked, typed, or 「알아서 진행」 — is not asked again
    #: in the same run
    asked_once = bool(pending and pending.get("stage") == "clarify" and not payload.approve)
    #: files new to this reply; only these rechecked
    reply_brings_files = bool(
        pending
        and payload.attachments
        and set(payload.attachments) != set(pending.get("attachments") or [])
    )
    if pending:
        answers = {**(pending.get("answers") or {}), **(payload.answers or {})}
        if pending.get("stage") == "clarify" and not payload.approve and payload.answers is None:
            # typed reply answers open questions (else the card returns)
            open_ids = [str(q.get("id") or "") for q in pending.get("questions") or []]
            facts_asked = [q for q in open_ids if q.startswith(check_skills.GAP_PREFIX)]
            for qid in open_ids:
                if not qid or str(answers.get(qid) or "").strip() or not typed_content.strip():
                    continue
                if qid.startswith(check_skills.GAP_PREFIX) and (
                        check_skills.goes_on(typed_content) or len(facts_asked) > 1):
                    continue
                answers[qid] = typed_content.strip()
        pending["answers"] = answers
        focus = grounding.focus_terms(answers)
        # approval: the one path that doesn't replan
        if payload.approve and pending.get("plan"):
            approved_plan = _edited_plan(payload.plan, dict(pending["plan"]))
        # pictures agreed, or `[]` when declined
        if pending.get("stage") == "figures" and payload.include_figures is not None:
            approved_figures = list(pending.get("figures") or []) if payload.include_figures else []
        # gap answer reads as the fact: 「회의 일시: 10월 7일」
        shown = check_skills.labelled(answers, list(pending.get("questions") or []))
        # card's own label for picked answers isn't a second note
        note = "" if payload.answers and typed_content.strip() == " · ".join(
            str(v).strip() for v in payload.answers.values()) else typed_content
        payload = payload.model_copy(
            update={
                "content": grounding.merge_answers(
                    str(pending.get("request") or ""),
                    # approval isn't a condition on the request
                    shown if payload.approve else {**shown, "_note": note},
                ),
                # reply carries the original attachments
                "attachments": payload.attachments or list(pending.get("attachments") or []),
            }
        )

    if kind not in (SessionKind.chat, SessionKind.report, SessionKind.slides):
        # image and a/v: own job endpoints
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="surface_not_implemented"
        )
    #: the composer's reasoning choice: this turn's, else the conversation's
    reasoning_mode = payload.reasoning or session.reasoning_mode or reasoning_service.AUTO
    if payload.reasoning is not None:
        # kept on the conversation like its model: the next turn and a reload start from it
        session.reasoning_mode = _stored_reasoning(payload.reasoning)
    # a template pick starts nothing; `""` still clears a stored one
    if payload.render_template_id == "":
        session.render_template_id = None
    await user_templates.load(db, user.id, [session.render_template_id])

    # one answer or document at a time per process (else Q,Q,A,A); a stopped turn lets the
    # next through
    if any(not signal.is_set() for signal in _STOPPING.get(session.id, set())):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_busy")

    # policy before any write, billing, key issue or model call
    policy = await _require_egress_policy()
    content = payload.content
    await _refuse_blocked(user, request, policy, content)
    catalogue = await model_service.list_models_for_egress()
    if session.local_only:
        # a local-only conversation: every `local/` model strict-local
        catalogue = {**catalogue,
                     "models": model_service.local_only_models(catalogue["models"])}
    catalogue_models = catalogue["models"]
    usable = _allowed_models(user, catalogue_models, kind=kind.value)
    # model precedence: turn override, session, agent
    try:
        agent_model, agent_tools, agent_temperature = await agent_settings(db, user, session)
        # 0.4 unless agent sets its own: consistent house style
        if agent_temperature is None:
            agent_temperature = 0.4
    except WorkspaceContextError as exc:
        _raise_workspace_error(exc)
    model_id = payload.model or session.model or agent_model
    model = model_service.find(catalogue_models, model_id) if model_id else None
    if payload.model and (model is None or kind.value not in model.get("kinds", [])):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="model_unavailable",
        )
    allowed_ids = set(user.allowed_models or [])
    if payload.model and allowed_ids and payload.model not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="model_not_allowed",
        )
    # kept so routing metadata and transcript can name the substitute
    revoked_model = model if model is not None and model not in usable else None
    if model not in usable:
        model = None
    if model is None:
        # the admin's default for the surface; fallback stays inside the allowlist
        model = model_service.pick_default(usable, catalogue, kind.value)
        if model is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="no_models_available"
            )
    requested_model = model

    history = await _history(db, session_id)
    # multi-replica: the shared transcript says if a fresh question is answered elsewhere
    if (
        kind is SessionKind.chat
        and retry_of is None
        and stop_signal.needed()
        and history
        and _answer_in_flight(history[-1])
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_busy")
    #: retry's superseded failed reply; neither it nor the question stays in history
    superseded: list[Message] = []
    if retry_of is not None:
        at = next((i for i, m in enumerate(history) if m.id == retry_of.id), None)
        if at is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="retry_target_not_found"
            )
        # only the latest question may be rerun
        if any(m.role is Role.user for m in history[at + 1 :]):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="retry_not_latest")
        superseded = history[at + 1 :]
        history = history[:at]
    #: the search card this turn answers: its paused answer, as stored (another tab or replica
    #: may have answered it first)
    consent_paused: Message | None = None
    if payload.search_consent is not None:
        consent_paused = next(
            (m for m in superseded
             if m.id == payload.search_consent.message_id and search_consent.paused(m)), None)
        if consent_paused is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="search_consent_stale"
            )

    #: what makes the turn internal: files sent, and files the conversation's documents came from
    internal_files = [*(payload.attachments or []),
                      *await _opened_files(db, session)]
    # ownership before privacy assembly
    rows, attachment_meta = await _owned_attachments(db, user, payload.attachments)
    for meta in attachment_meta or []:
        # the chip's role, kept with the turn so a retry reads the file the same way
        if (role := (payload.attachment_roles or {}).get(meta["id"])) is not None:
            meta["role"] = role
    if turn_forms is not None:
        # the forms followed and what the person is told about a file, on the question
        attachment_meta = form_files.turn_meta(turn_forms, attachment_meta)

    #: picked skills replace the standing set
    active_skill_ids = list(payload.activated_skill_ids)

    stored_content = content
    # the server's notes under a stored answer are not the model's words (`server_notes`)
    outbound_history = [
        chat_service.media_note(message) or server_notes.strip(message.content)
        if message.role is Role.assistant else message.content for message in history]
    privacy_resolution: _PrivacyResolution | None = None
    #: what this strict-local chat turn may do about the web (`search_consent`)
    turn_consent: search_consent.TurnConsent | None = None
    tools: list[Tool] = []
    tool_definitions: list[dict[str, Any]] = []
    candidate_tools: list[Tool] = []
    strict_tools: list[Tool] = []

    # tool definitions are outbound prompt data: built before the privacy decision
    agent_row: WorkspaceAgent | None = None
    shelf: list[tuple[str, str, str | None]] = []
    shelf_key = ""
    #: the agent's shelf material: searched before the model answers, internal like a project's
    has_material = False
    if session.agent_id:
        agent_row = await db.get(WorkspaceAgent, session.agent_id)
    if payload.web_search is None:
        # caller sent no toggle (API, MCP): the agent's default, else off
        payload = payload.model_copy(update={"web_search": _agent_web_search(agent_row)})
    specs, own_scripts = await _skill_specs(db, user, agent_row)
    if not active_skill_ids and kind in _STANDING_KINDS:
        # standing set, pruned of since-removed or barred skills (a plan's approval too)
        active_skill_ids = await _standing_skill_ids(db, user, session, agent_row)
    # what the turn's skills bring besides their words (template, checks, questions, settings)
    skills_bring = await skill_turn.brought(
        db, user, session, agent_row, active_skill_ids)
    if kind is SessionKind.chat and requested_model.get("supportsTools"):
        shelf, shelf_key = await _knowledge_shelf(db, user, session, agent_row)
        if shelf:
            has_material = await _has_agent_material(db, user, agent_row)

    requested_is_strict = _strict_model(requested_model)
    strict_candidate_available = _strict_route_possible(
        requested_model, catalogue_models, policy, user,
    )
    # web toggle + sentence → tools offered and forced first tool; before tool build
    if pending and payload.web_search is False:
        # approval/answer has no toggle: the plan's starting turn chose it
        payload = payload.model_copy(update={"web_search": _planned_web_search(history)})
    # text pasted under an editing ask is not a question
    effective_web_search, forced_tool = search_plan(
        payload.web_search,
        _ask_of(content) if report_service.genres.edits_given_text(content) else content)
    fresh_followup_index = (
        _freshness_followup_index(history, session.id, content)
        if kind is SessionKind.chat and not payload.attachments
        else None
    )
    if (
        fresh_followup_index is not None
        and declines_web_search(history[fresh_followup_index].content)
        and payload.web_search is not True
        and not requests_web_search(content)
    ):
        # Auto isn't renewed consent for an explicitly offline question
        effective_web_search, forced_tool = False, None
    #: a draft, edit, translation or code fix of the person's own facts on 「auto」: no
    #: search forced or offered, every model alike; a named lookup or world value still searches
    own_work = (
        kind is SessionKind.chat and payload.web_search == "auto"
        and fresh_followup_index is None
        and forced_tool != "weather" and not requests_web_search(content)
        and exact_facts.own_work(_ask_of(content))
    )
    if own_work:
        forced_tool = None
    # the ask, not the material pasted under it, decides
    fresh_fact = not own_work and (
        freshness.current_fact_required(_ask_of(content)) or (
            fresh_followup_index is not None
            and freshness.current_fact_required(history[fresh_followup_index].content)
        ))
    #: first search forced by the current-fact rule alone
    forced_by_freshness = False
    if fresh_fact and effective_web_search and forced_tool != "weather":
        # current fact asked: search forced; availability rechecked after privacy
        forced_by_freshness = forced_tool is None
        forced_tool = "web_search"
    earlier_asks = [m.content for m in history if m.role is Role.user]
    #: the ask without the material pasted under it: a 「재정 진단」 in a pasted press release
    #: makes no medical question
    asked = _ask_of(content)
    #: why the first search is forced though no current-fact wording asked for it
    #: (a hotline, a tax rule, a rate, advice): `exact_facts`, every model alike
    exact_reason = (
        exact_facts.search_reason(asked, earlier_asks)
        if kind is SessionKind.chat and not fresh_fact
        and not own_work and effective_web_search and forced_tool is None
        and not is_small_talk(content)
        else None
    )
    if exact_reason:
        forced_by_freshness = True
        forced_tool = "web_search"
    #: legal, tax, financial or medical advice: the answer's concrete claims are traced
    advice = (
        exact_facts.advice_domain(asked, earlier_asks)
        if kind is SessionKind.chat
        else None
    )
    #: stroke signs, chest pain, anaphylaxis, suicidal intent…: the answer opens with 119/109
    urgent = (
        red_flags.detect(content, earlier_asks) if kind is SessionKind.chat else None
    )
    web_search_auto = payload.web_search == "auto" and forced_tool is None
    # agent allowlist without web_search is deliberate: no 「웹 검색 없이」 noise
    if session.agent_id and agent_tools is not None and "web_search" not in agent_tools:
        effective_web_search = False
    #: this chat's HWP, Word and PowerPoint documents; their tools join the turn, as they do
    #: when one is asked for
    office_documents: dict[str, Artifact] = {}
    #: the one the pre-read and the chapter count read: open beside the chat, else the
    #: conversation's only one; several and none open, none (the tools ask which)
    office_target: Artifact | None = None
    #: the turn fills the person's 한글 form in place (`hwpx_form`)
    form_turn = False
    office_look_wire: dict | None = None
    if kind is SessionKind.chat and requested_model.get("supportsTools"):
        every: list[Artifact] = []
        for name, service, _ in _OFFICE:
            kept = await office_doc.session_documents(db, service.KIND, user.id, session.id)
            if kept:
                office_documents[name] = kept[0]
                every += kept
        office_target = (
            opened if opened is not None and opened in every
            else every[0] if len(every) == 1 else None
        )
        if every or any(asks.search(content) for *_, asks in _OFFICE):
            # what the office tools write takes the project's theme and report template
            # (the conversation's own template first)
            look = await office_look.for_project(
                db, user, await db.get(Project, session.project_id)
                if session.project_id else None, session.render_template_id or "")
            office_look_wire = (
                {"tokens": look.tokens, "templateId": look.template_id} if look else None)
        office_open = {
            name: bool(asks.search(content)) or name in office_documents
            for name, _, asks in _OFFICE
        }
        if session.kind is SessionKind.sheet:
            # the sheet surface always has the sheet tools: a new workbook is `xlsx_write`
            office_open["xlsx"] = True
        if web_edit is not None:
            # the conversation's web report or deck, edited in place
            office_open["deck" if web_edit.kind is ArtifactKind.deck else "report"] = True
            office_target = office_target or web_edit
        skill_shelf = await _skill_shelf(
            db, user, agent=agent_row,
            exclude={*active_skill_ids, *((agent_row.active_skill_ids or []) if agent_row else [])}
        )
        if not requested_is_strict:
            candidate_tools = sorted(
                await build_tools(
                    db,
                    user,
                    web_search=effective_web_search,
                    allowed=agent_tools,
                    knowledge=shelf,
                    knowledge_collection=shelf_key,
                    skills=skill_shelf,
                    **office_open,
                ),
                key=lambda tool: (tool.name, tool.source),
            )
        if strict_candidate_available:
            strict_tools = sorted(
                _strict_local_tools(
                    await build_tools(
                        db,
                        user,
                        web_search=False,
                        allowed=agent_tools,
                        knowledge=shelf,
                        knowledge_collection="",
                        include_connectors=False,
                        strict_local=True,
                        skills=skill_shelf,
                        **office_open,
                    )
                ),
                key=lambda tool: (tool.name, tool.source),
            )
        if own_scripts:
            # own scripts join shipped ones in `run_skill_script`
            candidate_tools = sandbox_tools.with_own_scripts(candidate_tools, own_scripts)
            strict_tools = sandbox_tools.with_own_scripts(strict_tools, own_scripts)
        if not uses_memory(agent_row):
            # an agent kept out of memory writes no shared note (a memory row) either
            candidate_tools = [t for t in candidate_tools if t.name != "share_note"]
            strict_tools = [t for t in strict_tools if t.name != "share_note"]

    requested_tools = strict_tools if requested_is_strict else candidate_tools
    # app how-to: guide only; memories and 개인 맞춤 설정 kept out
    how_to = kind is SessionKind.chat and app_help.about_app(content)
    try:
        workspace = await assemble(
            db,
            user,
            session,
            attachment_ids=payload.attachments,
            # chat re-assembles below against the privacy-settled model
            vision=reads_pictures(requested_model),
            file_budget=file_budget(requested_model),
            activated_skill_ids=active_skill_ids,
            # empty focus = head of file
            focus=focus or (content if kind is not SessionKind.chat else ""),
            question=_asked_about(content, history),
            how_to=how_to,
            kind=kind,
            # the index joins passage picking outside strict-local turns, as `search_knowledge`
            vector=not requested_is_strict,
            # report/deck writers: no chat tool loop
            available_tool_names=(
                {tool.name for tool in requested_tools}
                if kind is SessionKind.chat
                else set()
            ),
        )
    except WorkspaceContextError as exc:
        _raise_workspace_error(exc)

    if (
        (fresh_fact or exact_reason)
        and kind is SessionKind.chat
        and (
            (_grounded_in_files(workspace) and not freshness.names_the_present(content))
            or _reads_pasted_material(content)
        )
    ):
        # question about an attached/pasted document: read it, not search or withhold
        fresh_fact = False
        exact_reason = None
        if forced_by_freshness and forced_tool == "web_search":
            forced_tool = None
            web_search_auto = payload.web_search == "auto"

    if own_work or _material_only_turn(session, payload, forced_tool, content, workspace,
                                       kind=kind):
        # the person gave the material (pasted, attached or marked made up) and asked for
        # nothing to be looked up: no automatic search, every model alike
        effective_web_search = web_search_auto = False
        candidate_tools = [t for t in candidate_tools if t.name != "web_search"]
        strict_tools = [t for t in strict_tools if t.name != "web_search"]

    if (
        forced_tool == "web_search"
        and kind is SessionKind.chat
        and payload.web_search == "auto"
        and _answers_from_files(content, workspace)
    ):
        # question the files answer reads them (a year isn't news); tool still offered
        forced_tool = None
        web_search_auto = True

    if (
        has_material
        and forced_tool == "web_search"
        and payload.web_search == "auto"
        and not requests_web_search(content)
    ):
        # the agent's own files come first, as its screen says; the web stays offered
        fresh_fact = False
        exact_reason = None
        forced_tool = None
        web_search_auto = True

    requested_tools = strict_tools if requested_is_strict else candidate_tools
    if kind is SessionKind.chat and (
            deep := _deep_research_tool(content, requested_tools)):
        # 「심층 리서치로」 named: the deep mode runs, not a quick search the model picks
        forced_tool = deep

    # attachment shortfalls asked before planning; pending replies: new files only
    short = grounding.file_shortfalls(workspace.attachments) if _plans_first(kind) else []
    # gap check: same card, once, before the first draft; never on revisions or follow-ups
    agent_key = await _agent_catalog_key(db, agent_row)
    # a report's pattern: the format the request names, with its questions and checks
    pattern = patterns.report_format(
        content, session.render_template_id, workspace.doc_format) \
        if kind is SessionKind.report else None
    # a deck's: the purpose the request names, with its questions
    deck_purpose = patterns.deck_purpose(content) \
        if session.kind is SessionKind.slides and not session.render_template_id else None
    # agent's own checks and strictness from its row
    check_keys = check_skills.attached(
        agent_checks=skills_bring.checks_with(
            agent_row.check_skills if agent_row is not None else None),
        template_checks=(("gap-check",) if deck_purpose is not None and deck_purpose.questions
                         else render_template_checks(session, pattern)), specs=specs)
    if kind is not SessionKind.chat:
        # document writers run no tools: a turned-on check skill runs as the server's check
        check_keys = tuple(dict.fromkeys((*check_keys, *check_skills.attached(
            agent_checks=list(_skill_keys(workspace.applied_skills, specs)), specs=specs))))
    check_options = skills_bring.options_with(check_skills.clean_options(
        agent_row.check_options if agent_row is not None else None))
    # user-pipeline conversation asks through its own steps (`human:gaps`)
    from app.routers import user_pipelines

    user_pipe = await user_pipelines.bound(db, user, session, agent_row)
    if user_pipe is not None:
        check_keys = ()
    if agent_row is not None and agent_row.contact.strip():
        # 담당 부서·연락처, quoted verbatim by checks
        check_options = {**check_options, "contact": agent_row.contact.strip()}
    # 빠진 정보 질문: 서식's and agent's own, else its base's
    asking = skills_bring.questions_with(gap_questions.resolve(
        own=agent_row.gap_questions if agent_row is not None else None, base_key=agent_key,
        template_id=session.render_template_id if kind is SessionKind.report else None,
        doc_format=pattern or workspace.doc_format) + (
            [dict(q) for q in deck_purpose.questions] if deck_purpose is not None else [])) \
        if check_skills.of_stage(check_keys, "pre", specs) \
        else []
    asking = gap_questions.in_language(asking, content)
    judge_model, judge_key = "", ""
    if gap_questions.needs_judge(asking):
        # judge reads material before routing: in-boundary model only, else nothing asked
        judge_model = _gap_judge_model(user, catalogue_models, requested_model)
        judge_key = (await litellm_service.credentials_for(user))[1] if judge_model else ""
    first_draft = not revising and not approved_plan and (_plans_first(kind) or not any(
        m.role is Role.assistant and not (m.routing or {}).get("askedCard") for m in history))
    # card's file questions: missing files, or the attachment the request names
    file_questions = grounding.questions_for(short)
    if not file_questions and (
            gap := grounding.missing_attachment(content, workspace.attachments)):
        file_questions = [gap]
    pre = await _gaps(check_keys, questions=asking, judge=(judge_model, judge_key),
                      request=content,
                      # what the agent's 지시 already states is not asked again
                      material="\n".join([*workspace.untrusted, *workspace.standing]),
                      first_draft=first_draft,
                      doc_format=workspace.doc_format, agent_key=agent_key, specs=specs, card={
                          "plans_first": _plans_first(kind),
                          "may_ask": not pending or reply_brings_files,
                          "files": [q.wire() for q in file_questions],
                          # just-answered card not repeated
                          "asked": _last_card(history, payload.attachments),
                      })
    missing = pre.findings.gaps
    if pre.findings.questions:
        return await _ask_before_writing(
            db,
            session,
            request=content,
            typed=typed_content,
            attachments=list(payload.attachments or []),
            questions=pre.findings.questions,
            pre=pre,
        )
    if missing and (blanks := check_skills.rule(check_keys, missing, specs)):
        # proceeding without asked facts: each stays a bracket blank
        content = _with_condition(content, blanks)
    if skipped := [f.name for f in short if f.state == "unreadable"]:
        # proceeding past the card: writer told the missing file by name
        content = _with_condition(
            content,
            f"읽지 못한 첨부({', '.join(skipped)})는 빼고 읽은 자료로 진행한다. "
            "문서에 그 파일을 읽지 못해 반영하지 않았다고 이름을 들어 밝힌다.",
        )

    protected_values: frozenset[str] = frozenset()
    #: the turn stays on strict-local models: no masking of the person's words or material
    inside_boundary = False
    #: what an outside model is sent once masked (`_egress_record`), shown on the answer
    egress: dict[str, Any] | None = None
    egress_findings: list[governance.Finding] = []
    #: a report/deck's writer, settled before masking (`_document_route`)
    document_decided: tuple[dict, bool, dict[str, Any] | None] | None = None
    #: the masker a report/deck that may leave is sent through; None = sent as given
    document_masker: Callable[[str], tuple[str, int]] | None = None
    if kind in (SessionKind.report, SessionKind.slides):
        document_inside = _document_stays_inside(
            session, model, policy, workspace.blocks, internal_files, history)
        # personal data under the guard: nobody to ask mid-document, so the strict view of
        # the same writer, else masked
        document_personal = bool(
            policy.external_data_guard and not policy.pii_masking and not document_inside
            and governance.findings(_privacy_sources(
                content, history, workspace.blocks,
                document="\n".join([
                    await _document_words(await db.get(Artifact, session.artifact_id)
                                          if session.artifact_id else None),
                    *_strings_in(approved_plan)]))))
        route_request = (
            governance.mask_legacy(content)[0] if policy.pii_masking and not document_inside
            else governance.mask(content)[0] if document_personal else content)
        # document route settled here: internal → strict-local; Auto may move the writer
        decided = await _document_route(
            db=db, user=user, session=session, policy=policy, catalogue=catalogue_models,
            model=model, blocks=workspace.blocks, attachments=internal_files,
            history=history, request=route_request, personal_data=document_personal,
        )
        if isinstance(decided, JSONResponse):
            return decided
        document_decided = decided
        inside_boundary = decided[1] or document_inside
        if not inside_boundary and (policy.pii_masking or document_personal):
            document_masker = governance.mask_legacy if policy.pii_masking else governance.mask
            approved_plan = _mask_text_tree(approved_plan, document_masker)
            # a file hand-over and 「되돌려 줘」 call no model
            handed = revise.export_request(typed_content)
            rewrites = not (handed is not None and not handed[1]
                            or revise.asks_undo(typed_content)[0])
            if revising and rewrites and session.artifact_id and governance.findings(
                    {"document": await _document_words(
                        await db.get(Artifact, session.artifact_id)),
                     "conversation_history": [m.content for m in history],
                     # what `revise-load` puts before the writer
                     "attachments": await _attached_texts(db, user, session)},
                    legacy=policy.pii_masking):
                # the writer reads the stored document itself, and placeholders cannot be saved
                # into it: an internal model edits it, or the turn is refused
                inside = next((m for m in _safe_models(
                    policy, catalogue_models, set(user.allowed_models or []))
                    if kind.value in m.get("kinds", [])), None)
                if inside is None:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                        detail="document_personal_requires_internal")
                document_decided = decided = (
                    inside, True, _personal_strict_routing(decided[0], inside))
                inside_boundary, document_masker = True, None
    if kind is SessionKind.chat:
        privacy_sources = _privacy_sources(
            content, history, workspace.blocks,
            summary=_memory_text(session.summary),
            document=await _document_words(office_target),
        )
        if requested_tools:
            privacy_sources["tool_definitions"] = _tool_definition_source(requested_tools)
        resolved = await _resolve_privacy(
            user=user,
            session=session,
            policy=policy,
            catalogue=catalogue_models,
            requested=[model],
            sources=privacy_sources,
            explicit_action=payload.privacy_action,
            decision_token=payload.privacy_decision_token,
            chosen_model_id=payload.privacy_model_id,
            # a local-only conversation is kept inside whatever the policy
            internal_data=session.local_only or has_material
            or _internal_data_present(
                session, workspace.blocks, internal_files, history
            ),
            force_strict_local=session.local_only,
        )
        if isinstance(resolved, JSONResponse):
            await _audit_policy(
                user,
                request,
                "privacy.decision_required",
                governance.DETECTOR_VERSION,
                metadata=_decision_audit_metadata(resolved, session.id),
            )
            return resolved
        privacy_resolution = resolved
        if revoked_model is not None:
            # `actualModelChanged` compares against the requested model
            resolved.routing = {
                **resolved.routing,
                "requestedModels": [revoked_model["id"]],
            }
        model = resolved.models[0]
        strict_local = resolved.strict_local
        # privacy routing can't add tool support
        if requested_model.get("supportsTools") and model.get("supportsTools"):
            tools = strict_tools if strict_local else candidate_tools
        masker = governance.mask_legacy if policy.pii_masking else governance.mask
        inside_boundary = strict_local
        # egress-masked user-side values; the stored answer masks exactly these (and secrets).
        # A strict-local turn masked none of them: the answer keeps the values the person gave
        protected_values = (
            frozenset() if strict_local
            else _protected_values(privacy_sources, legacy=policy.pii_masking)
        )
        if resolved.findings and not strict_local:
            # findings stored masked regardless of action
            stored_content = masker(content)[0]
            if attachment_meta:
                # filenames and errors are user content
                attachment_meta = [
                    {
                        **item,
                        "name": masker(str(item.get("name") or ""))[0],
                        "error": (
                            masker(str(item["error"]))[0]
                            if item.get("error")
                            else item.get("error")
                        ),
                    }
                    for item in attachment_meta
                ]
        if resolved.mask_outbound:
            content = masker(content)[0]
            outbound_history = _mask_list(outbound_history, legacy=policy.pii_masking)
            # drop whole tools; schema keys can't be rewritten safely
            tools = _drop_sensitive_tool_definitions(
                tools,
                legacy=policy.pii_masking,
            )
        if strict_local and (
                effective_web_search or consent_paused is not None):
            # no web tool inside the boundary: the model may ask, the person decides
            turn_consent = await search_consent.for_turn(
                db, policy=policy, session=session, history=history, user_id=user.id,
                material=[b.text for b in workspace.blocks if b.source in _INTERNAL_SOURCES],
                needs_outside=(forced_tool == "web_search" or fresh_fact or bool(exact_reason)
                               or search_consent.needs_outside(content)),
                tools=bool(requested_model.get("supportsTools") and model.get("supportsTools")),
                paused=consent_paused, answer=payload.search_consent,
            )
            if turn_consent.offers:
                tools = [*tools, turn_consent.tool()]
        tool_definitions = openai_snapshot(tools)
    elif (document_masker is not None if document_decided is not None
          else policy.pii_masking and not (inside_boundary := _document_stays_inside(
              session, model, policy, workspace.blocks, internal_files, history))):
        # decision flow chat-only; report/slides always mask once they may leave
        masker = document_masker or governance.mask_legacy
        egress_findings = governance.findings({"current_input": content},
                                              legacy=masker is governance.mask_legacy)
        content, masked = masker(content)
        stored_content = content
        if attachment_meta:
            attachment_meta = _mask_text_tree(attachment_meta, masker)
        if masked:
            await _audit_policy(user, request, "pii.masked", f"{masked}건")

    # re-resolve skills against the final tool snapshot
    if kind is SessionKind.chat:
        try:
            workspace = await assemble(
                db,
                user,
                session,
                attachment_ids=payload.attachments,
                vision=reads_pictures(model),
                file_budget=file_budget(model),
                activated_skill_ids=active_skill_ids,
                question=_asked_about(content, history),
                available_tool_names={tool.name for tool in tools},
                how_to=how_to,
                kind=kind,
                vector=not _strict_model(model),
            )
        except WorkspaceContextError as exc:
            _raise_workspace_error(exc)

    trusted_context = workspace.trusted
    untrusted_context = workspace.untrusted
    #: this request's attachments (beside the question in chat; with the rest for documents)
    turn_context: list[str] = []
    if kind is SessionKind.chat:
        turn_context = [b.text for b in workspace.blocks if b.source == "attachment"]
        untrusted_context = [
            b.text for b in workspace.blocks if not b.trusted and b.source != "attachment"
        ]
        if office_target is not None and (
                located := _named_parts(office_target, _ask_of(content))):
            # 「3장」 counted by the server on the file's chapter headings, every model alike
            untrusted_context = [*untrusted_context, located]
    if privacy_resolution and privacy_resolution.mask_outbound:
        trusted_context = _mask_list(trusted_context, legacy=policy.pii_masking)
        untrusted_context = _mask_list(untrusted_context, legacy=policy.pii_masking)
        turn_context = _mask_list(turn_context, legacy=policy.pii_masking)
        egress = _egress_record(privacy_resolution.findings, [
            ("prompt", [content]), ("attachments", turn_context),
            ("material", untrusted_context), ("instructions", trusted_context),
            ("conversation_history", list(outbound_history)),
        ])
    elif (document_masker is not None if document_decided is not None
          else policy.pii_masking and not inside_boundary):
        # always-mask covers context blocks too
        context_masker = document_masker or governance.mask_legacy
        egress_findings = [*egress_findings, *governance.findings(
            {"attachments": turn_context, "material": untrusted_context,
             "instructions": trusted_context}, legacy=context_masker is governance.mask_legacy)]
        trusted_context = _mask_text_tree(trusted_context, context_masker)
        untrusted_context = _mask_text_tree(untrusted_context, context_masker)
        turn_context = _mask_text_tree(turn_context, context_masker)
        egress = _egress_record(egress_findings, [
            ("prompt", [content]), ("attachments", turn_context),
            ("material", untrusted_context), ("instructions", trusted_context),
        ])
    skills_event = workspace.skills_event()
    template_blocks, skills_event = await _template_skills(
        db, design_templates.get(session.render_template_id), kind, skills_event
    )
    if template_blocks:
        trusted_context = list(trusted_context) + template_blocks
    if how_to:
        # app question: reads its own user guide (in-process, local)
        if guide := app_help.block(content, lang="en" if _english(content) else "ko"):
            trusted_context = [*trusted_context, guide]
    context_steps = _context_steps(workspace)
    if document_masker is not None or (
            document_decided is None and policy.pii_masking and not inside_boundary):
        # skill names are user-controlled
        context_masker = document_masker or governance.mask_legacy
        if skills_event:
            skills_event = _mask_text_tree(skills_event, context_masker)
        # memory names too
        context_steps = _mask_text_tree(context_steps, context_masker)

    # report/slides: no privacy resolution to carry a substitution
    document_routing = (
        _substitution_routing(revoked_model, model)
        if privacy_resolution is None and revoked_model is not None
        else None
    )
    if (
        kind is not SessionKind.chat
        and any(block.source == "agent.language" for block in workspace.blocks)
        and agent_row is not None
    ):
        # the agent's language as a condition the document writers read with the request
        content = _with_condition(content, output_language.condition(agent_row.output_language))
    elif kind is not SessionKind.chat and not revising and not pending and (
            code := output_language.asked(typed_content)):
        # a new document in the language the person asked in, not the material's
        content = _with_condition(content, output_language.asked_condition(code))
    turn_options = {
        "webSearch": payload.web_search,
        "activatedSkillIds": active_skill_ids,
        # the file picked on the screen: a retry after a reload makes the same file
        **({"outputFormat": payload.output_format} if payload.output_format else {}),
        # the chip as sent: a retry or regeneration runs under it again
        **({"reasoning": payload.reasoning} if payload.reasoning else {}),
    }
    if egress is not None:
        # what left, as it left (「외부로 보낸 내용 보기」)
        if privacy_resolution is not None:
            privacy_resolution.routing = {**privacy_resolution.routing, "egress": egress}
        else:
            document_routing = {**(document_routing or {}), "egress": egress}
    # stored for retry replay; defaults store nothing
    if any(turn_options.values()):
        if privacy_resolution is not None:
            privacy_resolution.routing = {
                **privacy_resolution.routing,
                "turnOptions": turn_options,
            }
        else:
            document_routing = {**(document_routing or {}), "turnOptions": turn_options}

    strict_local = bool(privacy_resolution and privacy_resolution.strict_local)
    if document_decided is not None:
        model, document_strict, note = document_decided
        strict_local = strict_local or document_strict
        if document_strict:
            # the writer turned out strict-local: nothing left after all
            document_routing = _without_egress(document_routing)
        if note:
            document_routing = {**(document_routing or {}), **note}
    # missing verification qualifies the answer, doesn't block it
    if kind is not SessionKind.chat:
        # document planners/writers expose no full actual-model trace
        trusted_context = [
            *trusted_context,
            freshness.answer_instruction({**model, "knowledgeCutoff": None}, structured=True,
                                         light=model_tier.strong(model["id"])),
        ]
    # attached-table figures come from code on the file: first hop forced to run_code
    tables = (
        [(row.name, _blob_or_none(row.storage_key)) for row in _table_attachments(rows)]
        if kind is SessionKind.chat
        and forced_tool is None
        and any(tool.name == "run_code" for tool in tools)
        and calculation_policy.asks_table_analysis(content)
        else []
    )
    # a table pasted into the message is read by code too: kept as a file of this chat
    if (kind is SessionKind.chat and not tables and forced_tool is None
            and any(tool.name == "run_code" for tool in tools)
            and calculation_policy.asks_table_analysis(content)
            and (pasted := table_pivots.pasted_csv(content)) is not None):
        await sandbox.store_output(user.id, session.id, _PASTED_TABLE, pasted)
        tables = [(_PASTED_TABLE, pasted)]
    if tables:
        forced_tool = "run_code"
        brief = _table_analysis_instruction(tables)
        if privacy_resolution and privacy_resolution.mask_outbound:
            brief = _mask_list([brief], legacy=policy.pii_masking)[0]
        trusted_context = [*trusted_context, brief]
    # 「다음 주 월요일」 counted from today by code, not by the writer; 「그날까지」 leans on
    # the person's last turn
    asked_before = [body for message, body in zip(history, outbound_history, strict=False)
                    if message.role is Role.user][-1:]
    if kind is SessionKind.chat and (
            dated := date_rules.today_block(content, _today(), asked_before)):
        trusted_context = [*trusted_context, dated]
    # the weekdays of the days the person wrote, counted by code (「12월 22일」 → 화)
    if kind is SessionKind.chat and (stated := date_rules.stated_block(content, _today())):
        trusted_context = [*trusted_context, stated]
    calculation_required = (
        kind is SessionKind.chat and not tables and (
            calculation_policy.requires_calculation(content)
            or (
                not payload.attachments
                and _calculation_followup_required(history, outbound_history, session.id, content)
            )
        )
    )
    preflight_tool = None
    if calculation_required:
        preflight_tool = _calculation_preflight_tool(tools)
        trusted_context = [*trusted_context, _CALCULATION_INSTRUCTION]
    wire_history = [
        {"role": message.role.value, "content": body}
        for message, body in zip(history, outbound_history, strict=True)
    ]
    wire_history.append({"role": "user", "content": content})
    #: rules the person set anywhere in the conversation, also once their turn is cut
    standing_rules = (
        standing_directives(wire_history) if kind is SessionKind.chat else []
    )

    def envelope(wire: list[dict]) -> list[dict]:
        """Request for `wire`; reads `trusted_context` at call time."""
        built = build_messages(
            prompt_kind,
            wire,
            with_tools=bool(tools),
            web_search=effective_web_search,
            # whether a search tool survived, so the answer doesn't read as searched
            web_search_available=any(t.name == "web_search" for t in tools),
            web_search_auto=web_search_auto,
            extra=trusted_context,
            untrusted_context=untrusted_context,
            turn_context=turn_context,
            remind_standing=kind is SessionKind.chat,
            standing=standing_rules,
            light=model_tier.strong(model["id"]),
            cache_order=model_tier.cache_ordered(model["id"]),
        )
        # after `build_messages`, never inside — see `context.with_pictures`
        return with_pictures(built, [picture.uri for picture in workspace.pictures])

    messages = envelope(wire_history)
    # helpers that see only a model id keep a strict-local turn inside (`models.TURN_LOCAL_ONLY`)
    model_service.TURN_LOCAL_ONLY.set(bool(strict_local or session.local_only))
    #: attached pictures read by a `local/` writer that may hand over: the guard cannot read
    #: them, so neither its twin nor an outside helper is sent them (`reads_pictures`)
    pictures_inside = kind is SessionKind.chat and bool(workspace.pictures) and not strict_local
    model_service.TURN_MAY_LEAVE.set(
        not (strict_local or session.local_only or pictures_inside)
        # a twin is paid for, unlike the local model it stands in for
        and _twin_affordable(user, model, catalogue_models))
    # helper calls a twin answers during this turn: their tokens billed at the twin's price
    saturation.open_ledger()

    #: the writer's reasoning fields and the answer line's note
    turn_reasoning, reasoning_note = _turn_reasoning_fields(reasoning_mode, model)
    if reasoning_note != {"mode": reasoning_service.AUTO, "effort": "default"}:
        # 자동 with nothing sent: no note to show
        if privacy_resolution is not None:
            privacy_resolution.routing = {**privacy_resolution.routing,
                                          "reasoning": reasoning_note}
        else:
            document_routing = {**(document_routing or {}), "reasoning": reasoning_note}
    if kind is not SessionKind.chat:
        # the document writers' calls read it (`thinking.writer_switch`); the chat turn sets
        # it in the task that runs the answer (`_run_turn`)
        thinking.TURN_REASONING.set(turn_reasoning)

    if not has_headroom(user, model):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="insufficient_credits"
        )
    if model_tier.strong(model["id"]):
        # the step log says which setup the writer got (evaluation reads it)
        context_steps = [*context_steps, _setup_step(model["id"])]
    if not revising and not session.render_template_id and (
            shape := patterns.step(content, session.kind.value, pattern)):
        # the structure pattern the request named, said on the timeline
        context_steps = [*context_steps, shape]

    for stored in rows:
        # a file of another conversation stays that one's; this one reads it by its attachment
        if stored.session_id is None:
            stored.session_id = session.id
            db.add(stored)

    #: answers the rerun replaces, carried on the new answer
    earlier_answers: list[dict[str, Any]] = []
    #: their rows, deleted only with the new answer's commit
    superseded_ids: list[str] = []
    if retry_of is not None:
        # reuse question row; failed reply goes now, good one on commit as an earlier answer
        for row in superseded:
            # a search card is not an answer to keep: it goes with its decision
            if (row.role is Role.assistant and row.content and row.failure is None
                    and not search_consent.paused(row)):
                earlier_answers = [*(row.superseded or []), _earlier_answer(row)]
                superseded_ids.append(row.id)
            else:
                await db.delete(row)
        user_message = retry_of
        user_message.failure = None
        user_message.routing = (
            privacy_resolution.routing if privacy_resolution else document_routing
        )
    else:
        if turn_forms is not None and (
                kind in (SessionKind.slides, SessionKind.report)
                or session.kind is SessionKind.sheet):
            # the saved form the document follows, named on the question
            for form_kind in _form_kinds_of(
                    session.kind if session.kind is SessionKind.sheet else kind,
                    payload.output_format, content):
                saved = await form_files.for_session(db, session, form_kind, agent=agent_row)
                if saved is not None and saved.choice.source != "attached":
                    turn_forms.forms.setdefault(form_kind, saved.choice)
            attachment_meta = form_files.turn_meta(turn_forms, attachment_meta)
        user_message = Message(
            session_id=session.id,
            role=Role.user,
            # typed, not the merged request
            content=typed_content if pending else stored_content,
            attachments=attachment_meta,
            # the egress record lives on the answer only
            routing=_without_egress(
                privacy_resolution.routing if privacy_resolution else document_routing),
        )
    if not await _claim_turn(db, session):
        # another tab or replica holds the turn; claim shares the question's transaction
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_busy")
    db.add(user_message)
    if kind is SessionKind.chat and pending:
        # turn answers (or skips) the chat agent's gap card
        session.pending = None
    # request models are turn-only; lasting choices via session settings API
    if payload.model is None:
        # substitute is turn-only
        if revoked_model is None:
            session.model = requested_model["id"]
    if has_material or _internal_data_present(
            session, workspace.blocks, internal_files, history):
        session.internal_data = True
    session.updated_at = utcnow()
    if kind in _STANDING_KINDS and payload.activated_skill_ids:
        # picked for this turn, kept for later
        session.skill_ids = list(payload.activated_skill_ids)
    if not session.title:
        # provisional title until the first turn completes
        session.title = chat_service.provisional_title(stored_content)
    db.add(session)
    privacy_audit_id: str | None = None
    if privacy_resolution and privacy_resolution.findings:
        privacy_audit = AuditEvent(
            actor_id=user.id,
            action=f"privacy.{privacy_resolution.action}",
            target=session.id,
            detail=governance.DETECTOR_VERSION,
            event_metadata={
                **governance.finding_metadata(privacy_resolution.findings),
                **privacy_resolution.routing,
            },
            ip=client_ip(request),
            severity="warn",
        )
        privacy_audit_id = privacy_audit.id
        db.add(privacy_audit)
    if agent_row is not None:
        agent_row.runs += 1
        db.add(agent_row)
    await db.commit()
    if pending.get("stage") == "clarify" and pending.get("runId"):
        # card answered or skipped: close the waiting run
        await _close_waiting_run(str(pending["runId"]), answers=dict(pending.get("answers") or {}),
                                 as_is=proceed_as_is, blanks=len(missing))

    # also issues a key to accounts provisioned during a proxy outage
    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    _, api_key = await litellm_service.credentials_for(user)

    is_first_turn = len(history) == 0

    # the chosen model plans and judges as well as writes
    outline_model = None

    #: draws document figures; none = no figure card
    image_model = _document_image_model(user, catalogue, strict_local=strict_local)
    #: draws pictures on its own, like diagrams; only inside the data boundary
    auto_image_model = _auto_image_model(user, catalogue)

    render_template = design_templates.get(session.render_template_id)
    #: 「좋아, PDF로 줘」 = file hand-over, not an edit; 「견적 고치고 PDF로」 revises first
    asked_files = revise.export_request(typed_content) if revising else None
    # `route` stage: file hand-over, revision, report, deck or chat
    route, route_record = await _route_turn({
        "kind": kind.value,
        "revising": revising,
        "files_only": asked_files is not None and not asked_files[1],
    })
    _ROUTE.set(route_record)
    if route == "handover":
        return StreamingResponse(
            _survive_disconnect(
                _hand_over_document(
                    user_id=user.id,
                    session_id=session.id,
                    formats=asked_files[0],
                    routing=document_routing,
                )
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    if asked_files is not None:
        content = revise.without_export(content)
    if route == "revise" and (undo := revise.asks_undo(typed_content))[0]:
        # 「되돌려 줘」: an earlier version back as the newest, never the text rewritten
        return StreamingResponse(
            _survive_disconnect(_undo_document(
                user_id=user.id, session_id=session.id, version=undo[1],
                routing=document_routing)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                     "X-Accel-Buffering": "no"},
        )
    #: the stop button's signal for this report or deck (`_stoppable`)
    stopping = asyncio.Event()
    if route == "revise":
        # local planner judges the instruction, not the external writer
        planner = outline_model or _local_planner(
            user=user, catalogue=catalogue_models, kind=kind.value, writer=model,
            strict_local=strict_local,
        )
        revision, skeleton = await _revision_plan(
            db, session, instruction=content, model=planner or model, api_key=api_key
        )
        if revision is not None and revision.restructures:
            # skeleton change re-planned and written at once; absolute terms (「9장」)
            content = grounding.merge_answers(
                revise.without_counts(await _original_request(db, session) or content),
                {"_note": revision.note},
            )
            # planner reads skeleton; writer reads part text as this document's facts
            current = await db.get(Artifact, session.artifact_id) if session.artifact_id else None
            trusted_context = [*trusted_context, revise.outline_block(skeleton)]
            if current is not None and any(texts := _part_texts(current)):
                untrusted_context = [*untrusted_context, revise.document_block(skeleton, texts)]
            carry_from = session.artifact_id
            carry_note = f"{typed_content} {revision.note}"
            route_record.summary = "구조 변경 → 다시 계획"
        else:
            return StreamingResponse(
                _survive_disconnect(_stoppable(session.id, stopping,
                    _revise_document(
                        stopping=stopping,
                        user_id=user.id,
                        api_key=api_key,
                        session_id=session.id,
                        model=model,
                        instruction=content,
                        routing=document_routing,
                        plan=revision,
                        planner=planner,
                        export_after=asked_files[0] if asked_files else None,
                    )
                )),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

    # the person's files or pasted material: what the answer or document is traced to
    material_turn = _carries_material(workspace) or _pasted_in(wire_history)

    if user_pipe is not None and route in ("report", "chat"):
        # person's own pipeline runs or resumes the turn (`user_pipelines`)
        #: the masker of what this turn sends outside; None: it stays inside, or the person
        #: sent it as given
        sent_through: Callable[[str], tuple[str, int]] | None = None
        if policy.pii_masking and not inside_boundary:
            sent_through = governance.mask_legacy
        elif policy.external_data_guard and not inside_boundary and (
                privacy_resolution is None
                or privacy_resolution.routing.get("action") != "send_raw_external"):
            sent_through = governance.mask
        outbound = _mask_text_tree([content], sent_through)[0] if sent_through else content
        return await user_pipelines.turn_response(
            db, user, session, user_pipe, pending=pending,
            approved_plan=_mask_text_tree(approved_plan, sent_through) if sent_through
            else approved_plan,
            masker=sent_through, policy=policy,
            proceed_as_is=proceed_as_is, request=outbound, model=model,
            outline_model=outline_model, api_key=api_key,
            routing=(privacy_resolution.routing if privacy_resolution else document_routing),
            trusted=list(trusted_context), untrusted=[*turn_context, *untrusted_context],
            design_tokens=workspace.design_tokens, skills_event=skills_event,
            context_steps=context_steps, web_search=effective_web_search and not strict_local,
            attachments=list(payload.attachments or []), catalogue=catalogue_models,
            agent=agent_row,
            # the file picked on the screen, as the plain report path takes it
            office=("" if session.artifact_id or kind is not SessionKind.report
                    else _report_output(payload.output_format or str(pending.get("output") or ""),
                                        str(pending.get("request") or "") or typed_content)),
        )

    #: strict-local report or deck: whether its research may search, and only what was allowed
    document_web = False
    if kind in (SessionKind.report, SessionKind.slides) and strict_local:
        allowed: tuple[str, ...] = ()
        wanted = bool(effective_web_search) and (
            report_service.genres.asks_public_sources(content)
            or not (
                report_service.genres._own_material(content)
                or report_service.genres.material_complete(
                    content, workspace.doc_format, has_files=bool(untrusted_context or turn_context)
                )
            )
            if kind is SessionKind.report
            else not (
                payload.web_search == "auto"
                and report_service.genres.given_material_suffices(
                    content, has_files=_grounded_in_files(workspace)
                )
            )
        )
        if route in ("report", "deck") and approved_plan is None and (
                wanted or consent_paused is not None):
            planner = outline_model or model
            doc_consent, allowed, planned_spend = await search_consent.for_document(
                db,
                policy=policy,
                session=session,
                history=history,
                user_id=user.id,
                request=content,
                material=[b.text for b in workspace.blocks if b.source in _INTERNAL_SOURCES],
                needs_outside=search_consent.needs_outside(content),
                planner=planner["id"],
                api_key=api_key,
                scholarly=kind is SessionKind.report
                and report_service.genres.scholarly_document(content),
                paused=consent_paused,
                answer=payload.search_consent,
            )
            planned_credits = charge_for_tokens(
                planner, planned_spend["inputTokens"], planned_spend["outputTokens"])
            if doc_consent.card is not None:
                # research would search first: the queries are asked about before it runs
                return StreamingResponse(
                    _survive_disconnect(_search_card(
                        user_id=user.id, session_id=session.id, card=doc_consent.card,
                        routing=document_routing, model=planner["id"], usage=planned_spend,
                        credits=planned_credits,
                    )),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                             "X-Accel-Buffering": "no"},
                )
            if planned_credits:
                settle(db, user, planned_credits, reason="chat.completion",
                       session_id=session.id, model=planner["id"])
            if (record := doc_consent.record(by=user.id)) is not None:
                document_routing = {**(document_routing or {}), "searchConsent": record}
                if record.get("status") in search_consent.AUDIT_ACTIONS:
                    db.add(AuditEvent(
                        actor_id=user.id,
                        action=search_consent.AUDIT_ACTIONS[record["status"]],
                        target=session.id, detail=f"{len(record.get('queries') or [])}",
                        event_metadata=search_consent.audit_metadata(
                            record, session_id=session.id, message_id=None,
                            paused_id=consent_paused.id if consent_paused else None),
                        ip=client_ip(request),
                    ))
            await db.commit()
        # research sends only the queries the person allowed (none otherwise), wherever it runs
        research_service.ALLOWED.set(research_service.Allowed(allowed))
        document_web = bool(allowed)

    if kind is SessionKind.report:
        # screen pick, else the outline's decision, else 「한글 문서로」 in the request
        # (`report_office`); an existing document is kept
        office_file = "" if session.artifact_id else _report_output(
            payload.output_format or str(pending.get("output") or ""),
            str(pending.get("request") or "") or typed_content)
        report_sources = await _with_paper_fields(db, user.id, [
            _project_source(item) for item in workspace.knowledge
        ] + [
            # attached files are sources with their own number, like project files
            {"id": item.id, "name": item.name, "state": item.state, "attached": True}
            for item in (*workspace.attachments, *workspace.carried)
        ])
        return StreamingResponse(
            _survive_disconnect(_stoppable(
                session.id,
                stopping,
                _run_report(
                    stopping=stopping,
                    # run the card waited on, if any
                    parent_run_id=str(pending.get("runId") or "") or None,
                    may_ask=not (proceed_as_is or asked_once) and not _brings_material(content),
                    figures_plan=approved_figures,
                    image_model=image_model,
                    auto_image_model=auto_image_model,
                    template=render_template,
                    format_id=workspace.doc_format,
                    check_keys=_traced(check_keys, material_turn),
                    check_options=check_options,
                    skill_specs=specs,
                    process=skills_bring.process_with(
                        agent_row.process_settings if agent_row is not None else None),
                    user_id=user.id,
                    api_key=api_key,
                    session_id=session.id,
                    # `None` plans and offers again
                    approved_plan=approved_plan,
                    attachments=list(payload.attachments or []),
                    answers=dict(pending.get("answers") or {}),
                    model=model,
                    request=content,
                    project_id=session.project_id,
                    routing=document_routing,
                    trusted_context=trusted_context,
                    carry_from=carry_from,
                    carry_note=carry_note,
                    untrusted_context=untrusted_context,
                    design_tokens=workspace.design_tokens,
                    skills_event=skills_event,
                    context_steps=context_steps,
                    outline_model=outline_model,
                    project_sources=report_sources,
                    # strict-local: only the searches the person allowed
                    web_search=document_web if strict_local else effective_web_search,
                    office=office_file,
                ),
            )),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    if kind is SessionKind.slides:
        return StreamingResponse(
            _survive_disconnect(_stoppable(
                session.id,
                stopping,
                _run_deck(
                    stopping=stopping,
                    template=render_template,
                    traced=material_turn,
                    # turned-on check skills run as the server's checks, as on a report
                    check_keys=check_keys,
                    code_calc=bool((skills_bring.process_with(
                        agent_row.process_settings if agent_row is not None else None) or {}
                                    ).get("code_calc")),
                    may_ask=not (proceed_as_is or asked_once) and not _brings_material(content),
                    figures_plan=approved_figures,
                    image_model=image_model,
                    auto_image_model=auto_image_model,
                    user_id=user.id,
                    api_key=api_key,
                    session_id=session.id,
                    # `None` plans and offers again
                    approved_plan=approved_plan,
                    attachments=list(payload.attachments or []),
                    answers=dict(pending.get("answers") or {}),
                    model=model,
                    request=content,
                    project_id=session.project_id,
                    routing=document_routing,
                    trusted_context=trusted_context,
                    carry_from=carry_from,
                    carry_note=carry_note,
                    untrusted_context=untrusted_context,
                    design_tokens=workspace.design_tokens,
                    skills_event=skills_event,
                    context_steps=context_steps,
                    outline_model=outline_model,
                    # a PowerPoint file; an existing document is kept (`_deck_office_target`)
                    office="" if session.artifact_id else "pptx",
                    # strict-local: only the searches the person allowed; on 「auto」 a talk
                    # built from the person's own material looks nothing up
                    web_search=document_web if strict_local else effective_web_search and not (
                        payload.web_search == "auto"
                        and report_service.genres.given_material_suffices(
                            content, has_files=_grounded_in_files(workspace))),
                ),
            )),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # fit history to the final model's window (a stated one, else the default); overflow →
    # running memory. The cut stays where the cached summary ends while the rest still fits.
    summary_credits = 0
    window = effective_window(model)
    if window > 0 and len(wire_history) > 1:
        question = wire_history[-1]
        fixed = envelope_tokens(
            envelope([question]),
            tool_definitions,
        )
        budget = history_budget(window, fixed)
        anchor = _summary_anchor(session.summary, history)
        kept, dropped = fit_history(wire_history[:-1], budget, keep_from=anchor)
        # material pasted into the cut requests is carried, excerpted, like an earlier file
        carried = carried_pastes(
            dropped, str(question.get("content") or ""), int(budget * _CARRIED_SHARE * 1.4)
        ) if dropped else ""
        if carried:
            untrusted_context = [*untrusted_context, carried]
            kept, dropped = fit_history(
                wire_history[:-1], max(0, budget - estimate_tokens(carried)), keep_from=anchor
            )
        if dropped:
            summary_text, pinned_memory, summary_credits = await _conversation_summary(
                db,
                session,
                rows=history[: len(dropped)],
                turns=dropped,
                writer=model,
                api_key=api_key,
                strict_local=strict_local,
                disable_fallbacks=False,
                # a strict-local turn's summary reads and keeps the words as given; an
                # outside turn later masks the cached summary as it goes out
                masker=(
                    (governance.mask_legacy if policy.pii_masking else governance.mask)
                    if (policy.pii_masking or policy.external_data_guard)
                    and not inside_boundary
                    else None
                ),
                mask_at_rest=bool(
                    not inside_boundary and (
                        policy.pii_masking
                        or (privacy_resolution and privacy_resolution.findings))
                ),
                redact_logging=policy.pii_masking or policy.external_data_guard,
                language=conversation_language(wire_history),
            )
            trusted_context = [
                *trusted_context, summary_block(summary_text, len(dropped), pinned_memory)
            ]
            messages = envelope([*kept, question])
            context_steps = [
                *context_steps,
                _summary_context_step(len(dropped), summarised=summary_text is not None),
            ]

    tool_names = {t.name for t in tools}
    preset_call: tuple[str, dict[str, Any]] | None = None
    # links the person gave in this message are read before anything is said about them
    given_links = (
        given_links_in(content)
        if kind is SessionKind.chat and "fetch_url" in tool_names
        and not preflight_tool and not calculation_required
        and not has_material and not declines_web_search(content)
        else []
    )
    if not preflight_tool and forced_tool in (None, "web_search") and (
            first_write := _blank_write_first(office_target, tool_names, content, session)):
        # a blank document open beside the chat and content asked for: written into it first,
        # not researched into the chat (a search runs only when the person asked for one)
        forced_tool = first_write
    if (not preflight_tool and forced_tool in (None, "web_search") and office_target is None
            and session.kind is SessionKind.sheet and not session.artifact_id
            and "xlsx_write" in tool_names and not requests_web_search(content)
            and _WRITES_DOCUMENT.search(_ask_of(content))):
        # a sheet conversation with no workbook yet and a table asked for: written into a new one
        forced_tool = "xlsx_write"
    if forced_tool == "web_search" and "web_search" in tool_names and not given_links:
        # reuse only privacy-processed history; never re-send the earlier raw question
        lookup_content = (
            outbound_history[fresh_followup_index]
            if fresh_followup_index is not None else content
        )
        planned, entities = (
            await research_service.literature_plan(lookup_content, model["id"], api_key)
            if literature_request(lookup_content)
            else ([], [])
        )
        if planned:
            # literature question searched across its axes at once; named entities are
            # checked in the papers' own text
            preset_call = (
                "web_search", {
                    "query": planned[0],
                    "queries": planned,
                    "kind": "papers",
                    "scholarly": True,
                    **({"verify": entities} if entities else {}),
                    **search_hints(lookup_content),
                },
            )
        elif not search_needs_planning(search_subject(lookup_content)) \
                and not (exact_reason and history):
            # a follow-up forced by `exact_facts` leans on earlier turns: the model plans it
            preset_call = (
                "web_search", {
                    # the question, not a role-play setup around it
                    "query": search_query(search_subject(lookup_content),
                                          prefer_primary=fresh_fact),
                    **search_hints(lookup_content),
                },
            )
    elif forced_tool == "weather" and "weather" in tool_names:
        place = weather_location(content)
        if place:
            preset_call = ("weather", {"location": place})
    # a skill's declared connector given its link here: the server fetches it first, and the
    # answer is made of that result or says it could not get it
    source_fetch = (
        _source_call(workspace.applied_skills, tools, content)
        if kind is SessionKind.chat and not preflight_tool and not calculation_required
        else None
    )
    if source_fetch is not None and preset_call is None and (
            forced_tool is None or (forced_tool == "web_search" and exact_reason)):
        # the link's content is the turn's material: read first; a search forced by the topic
        # alone (「금리」 → financial) stays offered, not forced
        preset_call = source_fetch
        forced_tool = None
    elif given_links and source_fetch is None:
        preset_call = (
            "fetch_url",
            {"url": given_links[0]} if len(given_links) == 1 else {"urls": given_links},
        )
        messages = _with_system_rule(messages, _GIVEN_LINKS_RULE)
    if (
        has_material
        and preset_call is None
        and forced_tool is None
        and not preflight_tool
        and "search_knowledge" in tool_names
    ):
        # agent material only via `search_knowledge`, which models may skip: server searches first
        preset_call = ("search_knowledge", {"query": content})
        messages = _with_system_rule(messages, _MATERIAL_FIRST_RULE)
    if turn_consent is not None and search_consent.TOOL_NAME in tool_names:
        if turn_consent.decision is not None:
            # the queries the person allowed run first, whatever the model would ask
            if preset_call is None and not preflight_tool:
                preset_call = (search_consent.TOOL_NAME, {})
            else:
                forced_tool = search_consent.TOOL_NAME
        elif forced_tool == "web_search":
            # a question the server would search for: the card, not an answer from memory
            forced_tool = search_consent.TOOL_NAME
    if turn_consent is not None and (rule := turn_consent.instruction()):
        messages = _with_system_rule(messages, rule)
    if preset_call is None and forced_tool is None and not preflight_tool:
        # the one open beside the chat (or its only one), never the newest of several
        preset_call = _document_preset(office_target, tool_names)
        if (preset_call is None and office_target is not None
                and (_WRITES_DOCUMENT.search(_ask_of(content))
                     or (session.kind is not SessionKind.chat
                         and office_target.id == session.artifact_id))
                and f"{office_target.kind.value}_write" in tool_names):
            # a blank document open and a document asked for: written into it, not into the
            # chat and not after a round of searches
            forced_tool = f"{office_target.kind.value}_write"
    if (forced_tool == "pptx_write" and preset_call is None and not preflight_tool
            and "pdf_figures" in tool_names and _ASKS_FIGURES.search(_ask_of(content))
            and (paper := _focus_pdf(workspace.knowledge))):
        # a deck about a paper with its figures: the paper's figures are cut first, so the
        # write that follows can place them (and says nothing of figures it does not have)
        preset_call = ("pdf_figures", {"file": paper})
    if office_target is not None and kind is SessionKind.chat:
        rule = (_WEB_RULE if office_target.kind in (ArtifactKind.report, ArtifactKind.deck)
                else _OFFICE_RULE)
        messages = _with_system_rule(messages, rule.format(
            p=office_target.kind.value, title=office_target.title))
        if (office_target.kind is ArtifactKind.pptx and session.kind is SessionKind.slides
                and deck_purpose is not None):
            # a PowerPoint deck written here follows the deck pattern the request named
            messages = _with_system_rule(messages, deck_purpose.note())
        if office_target.kind is ArtifactKind.hwp and (office_target.data or {}).get("form"):
            # the HWP document is the person's 한글 form: filled in place, never replaced
            form_turn = True

            try:
                mark = form_marks.read(office_doc.read(office_target)) or {}
            except (OSError, ValueError):
                mark = {}
            messages = _with_system_rule(messages, hwpx_form.rule(mark))
    # substantial chat request: short plan beside it; not on economy/calculator turns
    if (
        kind is SessionKind.chat
        and not calculation_required
        and not tables
        # every tier, strong models included
        and answer_plan.wanted(content)
    ):
        plan_model, plan_key = model["id"], api_key

        async def plan_messages(current: list[dict]) -> list[dict]:
            outline = await answer_plan.plan(
                current, complete=report_service.calls._complete, model=plan_model, api_key=plan_key
            )
            return answer_plan.attach(current, outline)
    else:
        plan_messages = None
    return StreamingResponse(
        _survive_disconnect(
            _run_turn(
                reasoning=turn_reasoning,
                user_id=user.id,
                api_key=api_key,
                auto_memory=Preferences.of(user).auto_memory and uses_memory(agent_row),
                session_id=session.id,
                # shared note's reach and byline
                project_id=session.project_id or "",
                agent_name=(agent_row.name if agent_row else ""),
                model=model,
                messages=messages,
                tools=tools,
                tool_definitions=tool_definitions,
                # None = upstream default
                temperature=agent_temperature,
                plan_messages=plan_messages,
                first_user_message=stored_content,
                # no-answer failure recorded on this row
                user_message_id=user_message.id,
                is_first_turn=is_first_turn,
                skills_event=skills_event,
                context_steps=context_steps,
                routing=privacy_resolution.routing if privacy_resolution else document_routing,
                judge_model=(outline_model or model)["id"],
                # model output may add findings: masked at rest too
                mask_at_rest=policy.pii_masking or policy.external_data_guard,
                protected_values=protected_values,
                sanitize_tool_output=bool(
                    policy.pii_masking
                    or (
                        policy.external_data_guard
                        and privacy_resolution
                        and not privacy_resolution.strict_local
                    )
                ),
                legacy_masking=policy.pii_masking,
                protect_enrichment=policy.pii_masking or policy.external_data_guard,
                privacy_audit_id=privacy_audit_id,
                # short lookups: server presets; long ones: forced planning hop
                preset_call=preset_call,
                source_tools=(frozenset({source_fetch[0]}) if source_fetch is not None
                              else frozenset()),
                hop_bonus=_FORM_HOPS if form_turn else (_TABLE_HOPS if tables else 0),
                form_card=office_target.id if form_turn and office_target is not None else None,
                canned_answer=hwp_refusal,
                bare_deck=(session.kind is SessionKind.slides and office_target is not None
                           and office_target.kind is ArtifactKind.pptx
                           and (office_target.data or {}).get("slides", 2) <= 1),
                freshness_request=content if fresh_fact else None,
                caveat_request=(
                    content
                    if not fresh_fact
                    and freshness.ballpark_current_value(content)
                    and not _grounded_in_files(workspace)
                    and not _reads_pasted_material(content)
                    else None
                ),
                force_tool=(
                    forced_tool
                    if forced_tool and forced_tool in tool_names and (
                        preset_call is None or preset_call[0] == "pdf_figures")
                    else None
                ),
                preflight_tool=preflight_tool,
                check_keys=_advice_checks(
                    tuple(check_skills.of_stage(check_keys, "post", specs)), advice),
                advice=advice or "",
                urgent=urgent.kind if urgent else "",
                project_sources=[_project_source(item) for item in workspace.knowledge],
                skill_keys=_skill_keys(workspace.applied_skills, specs),
                skill_specs=specs,
                own_scripts=own_scripts,
                # the office tools work on the document open beside the chat
                open_artifact=(
                    {"id": opened.id, "version": opened.version} if opened is not None else None
                ),
                standing=list(standing_rules),
                look=office_look_wire,
                check_options=check_options,
                # agent's 담당 부서·연락처 may be repeated verbatim
                check_material="\n".join([*workspace.untrusted, *(
                    [agent_row.contact] if agent_row is not None and agent_row.contact.strip()
                    else [])]),
                carries_material=material_turn,
                # project files read this turn, numbered for citation (지식 서가 jumps to them)
                cited_material=await shelf_sources.given_texts(db, workspace.knowledge),
                agent_key=agent_key or "",
                calculation_required=calculation_required,
                # calculator-skipping writer hands off to the outline model
                calculation_handoff=(
                    outline_model
                    if calculation_required and preflight_tool == "calculate" else None
                ),
                # an answer the writer left empty or only announced: the other local model
                # writes it once more
                rescue=await _rescue_model(
                    user=user, catalogue=catalogue_models, writer=model,
                    strict_local=strict_local or pictures_inside, outline=outline_model),
                # a saturated `local/` writer of a turn that may leave: its OpenRouter twin
                twin_writer=None if pictures_inside else _twin_writer(
                    user, model, catalogue_models),
                calculation_expression=(
                    calculation_policy.direct_calculation_expression(content)
                    if calculation_required and preflight_tool == "calculate" else None
                ),
                side_credits=summary_credits,
                earlier_answers=earlier_answers or None,
                superseded_ids=superseded_ids or None,
                consent=turn_consent,
            )
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # stops nginx buffering SSE
            "X-Accel-Buffering": "no",
        },
    )
