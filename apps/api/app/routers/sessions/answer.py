"""The chat answer: streaming, settlement and storage."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from app.core.db import SessionLocal
from app.models.chat import ChatSession, Message, Role, TurnFailure
from app.models.user import AuditEvent, User, utcnow
from app.pipeline import chat_stages
from app.pipeline import registry as pipeline_registry
from app.pipeline.runner import Runner as PipelineRunner
from app.pipeline.stage import Context as PipelineContext
from app.routers.sessions.after import _enrich_memory, _push_answer, _store_artifacts
from app.routers.sessions.agent_drafts import _english
from app.routers.sessions.asks import _deep_search
from app.routers.sessions.calculations import _material_text
from app.routers.sessions.claims import (
    _SHUTDOWN,
    _STOPPING,
    _unwatch_stop,
    _watch_stop,
    fire_stop_locally,
)
from app.routers.sessions.common import log
from app.routers.sessions.documents import _store_notes
from app.routers.sessions.model_choice import _enrichment_model, _strict_model, _with_actual_model
from app.routers.sessions.office import _canned_or, _drop_unwritten_blank
from app.routers.sessions.plans import _freshness_routing, _today
from app.routers.sessions.privacy import _mask_text_tree
from app.routers.sessions.runs import _run_summary
from app.routers.sessions.steps import _prelude_steps, _step_event
from app.routers.sessions.stream import _context_overflow, _error_event, _until_stopped
from app.services import agent as agent_service
from app.services import chat as chat_service
from app.services import (
    code_file_save,
    fallback_watch,
    freshness,
    governance,
    hwpx_form,
    model_tier,
    office_claims,
    run_info,
    saturation,
    search_consent,
    stop_signal,
)
from app.services import files as file_service
from app.services import models as model_service
from app.services.credits import charge_for_tokens, record_searches, settle
from app.services.tools.base import Tool, ToolContext


async def _run_turn(*, reasoning: tuple[str, dict[str, Any]] | None = None,
                    **kwargs: Any) -> AsyncIterator[str]:
    """Drives one assistant turn.
    `reasoning`: the routed writer's effort fields (`agent.TURN_REASONING`), set for the task
    that runs the turn."""
    if reasoning is not None:
        agent_service.TURN_REASONING.set(reasoning)
    async for event in _answer_turn(**kwargs):
        yield event


async def _answer_turn(
    *,
    user_id: str,
    api_key: str,
    auto_memory: bool,
    session_id: str,
    project_id: str = "",
    agent_name: str = "",
    model: dict,
    messages: list[dict],
    tools: list[Tool],
    tool_definitions: list[dict[str, Any]] | None = None,
    temperature: float | None = None,
    #: in-stream planning so the response opens at once (see answer_plan)
    plan_messages: Callable[[list[dict]], Awaitable[list[dict]]] | None = None,
    first_user_message: str,
    user_message_id: str | None = None,
    is_first_turn: bool,
    skills_event: dict | None = None,
    context_steps: list[dict] | None = None,
    routing: dict | None = None,
    disable_fallbacks: bool = False,
    mask_at_rest: bool = False,
    sanitize_tool_output: bool = False,
    legacy_masking: bool = False,
    protect_enrichment: bool = False,
    privacy_audit_id: str | None = None,
    #: judge of the finished answer (planner when set)
    judge_model: str = "",
    #: tool the first hop must call (`agent.run_turn`)
    force_tool: str | None = None,
    preflight_tool: str | None = None,
    calculation_required: bool = False,
    #: model for a calculation the writer skipped (`agent.run_turn`)
    calculation_handoff: dict | None = None,
    #: model that writes an empty or announced-only answer once more (`agent.run_turn`)
    rescue: dict | None = None,
    #: OpenRouter twin of a `local/` writer, answering when KloudLLM refuses it as saturated
    twin_writer: dict | None = None,
    calculation_expression: str | None = None,
    #: server's own first call (`agent.run_turn`)
    preset_call: tuple[str, dict[str, Any]] | None = None,
    #: tools the answer is made of (`agent.run_turn`)
    source_tools: frozenset[str] = frozenset(),
    hop_bonus: int = 0,
    #: the turn fills the person's 한글 form in place: that document's id (`hwpx_form`)
    form_card: str | None = None,
    #: the whole answer, no model call (`form_files.hwp_refusal`)
    canned_answer: str = "",
    #: a slides turn whose deck is still only the blank cover when it starts
    bare_deck: bool = False,
    #: whole answer when that material search finds nothing
    freshness_request: str | None = None,
    caveat_request: str | None = None,
    #: values masked from the user's words; answer at rest masks these and secrets
    protected_values: frozenset[str] = frozenset(),
    #: pre-turn spend (summary), settled on the answer's row
    side_credits: int = 0,
    #: answers this rerun replaces, oldest first
    earlier_answers: list[dict[str, Any]] | None = None,
    #: their rows; deleted with the new answer, kept if the rerun produced nothing
    superseded_ids: list[str] | None = None,
    #: agent's `post` check skills (`check_skills`)
    check_keys: tuple[str, ...] = (),
    #: catalogue keys of the turn's skills
    skill_keys: tuple[str, ...] = (),
    #: server specs for those keys (`_skill_specs`)
    skill_specs: dict | None = None,
    #: own scripts by skill key, for `run_skill_script`
    own_scripts: dict | None = None,
    #: the document open beside the chat (`SendMessage.open_artifact`, checked)
    open_artifact: dict | None = None,
    #: rules the person set for the whole conversation (`standing_directives`)
    standing: list[str] | None = None,
    #: the theme and report template office documents are written in (`office_look`)
    look: dict | None = None,
    #: agent's `check_options`: trace strictness
    check_options: dict | None = None,
    #: attached/carried file text: also a valid value source
    check_material: str = "",
    #: turn reads files, project knowledge or pasted material: the answer is traced to them
    carries_material: bool = False,
    #: project files given this turn, name → text; numbered so the answer can cite them
    cited_material: dict[str, str] | None = None,
    #: catalogue agent key: which pipeline finishes the answer
    agent_key: str = "",
    #: `exact_facts.advice_domain` of the turn: writer rule and grounding check
    advice: str = "",
    #: `red_flags.detect` kind of the turn: the answer opens with the emergency action
    urgent: str = "",
    #: strict-local turn's web search: the card it may raise, or the decision it carries out
    consent: search_consent.TurnConsent | None = None,
    #: project files of the turn (`_project_source`): an each-item answer names those it
    #: left out (`answer-coverage`)
    project_sources: list[dict] | None = None,
) -> AsyncIterator[str]:
    """Drives one assistant turn to completion; own DB session (request one closes)."""
    turn_started = time.monotonic()
    text_parts: list[str] = []
    steps: list[dict] = _prelude_steps(skills_event, context_steps)
    usage = {"inputTokens": 0, "outputTokens": 0}
    failed: str | None = None
    answer_id: str | None = None
    tool_output_masked = 0
    tool_output_findings: dict[tuple[str, str], int] = {}
    actual_model = model["id"]
    #: the asked model failed over and LiteLLM's fallback answered (`fallback_watch.record`)
    fallback: dict | None = None
    #: the writer that failed mid-turn before its twin carried the turn on
    failed_writer: dict | None = None
    server_abstention = False
    tool_result_answer = False
    length_check: dict | None = None

    # set by the stop button, not a closed socket
    stopping = asyncio.Event()
    # concurrent sends: only regenerate or post-중단 supersedes; late one withdraws
    live = any(not event.is_set() for event in _STOPPING.get(session_id, set()))
    if live and not superseded_ids and not earlier_answers:
        async with SessionLocal() as db:
            if user_message_id and (row := await db.get(Message, user_message_id)):
                await db.delete(row)
                await db.commit()
        yield chat_service.sse(
            {
                "type": "error",
                "code": "session_busy",
                "message": "아직 이전 답변을 작성하고 있습니다. 답변이 끝난 뒤 다시 보내세요.",
            }
        )
        yield chat_service.sse({"type": "done"})
        return
    # supersede any earlier turn, wherever it runs
    fire_stop_locally(session_id)
    await stop_signal.broadcast(session_id)
    _watch_stop(session_id, stopping)

    ctx = ToolContext(
        user_id=user_id,
        session_id=session_id,
        api_key=api_key,
        project_id=project_id,
        agent_name=agent_name,
        own_scripts=dict(own_scripts or {}),
        open_artifact=dict(open_artifact or {}),
        standing=list(standing or []),
        look=dict(look or {}),
        # the person's message as typed this turn
        asked=first_user_message,
        # latest user message, not the opening line
        request=next(
            (
                str(one.get("content") or "")
                for one in reversed(messages)
                if one.get("role") == "user"
            ),
            "",
        ),
    )
    masker = governance.mask_legacy if legacy_masking else governance.mask
    strict_local = _strict_model(model)
    ctx.strict_local = strict_local
    if strict_local or disable_fallbacks:
        twin_writer = None

    def classify_tool_output(value: str, tool: str = "") -> list[dict[str, Any]]:
        return [
            row.wire()
            for row in governance.findings(
                {"tool_output": value},
                legacy=legacy_masking,
                scope=governance.tool_scope(tool),
            )
        ]

    def mask_tool_output(value: str, tool: str = "") -> tuple[str, int]:
        return governance.mask_tool_output(value, tool, legacy=legacy_masking)

    if routing:
        # first event: model badge updates before any token
        yield chat_service.sse({"type": "privacy_route", **routing})
    if skills_event:
        yield chat_service.sse(skills_event)
    for step in context_steps or ():
        yield chat_service.sse(_step_event(step))
    if plan_messages is not None:
        # slow model server shows as a running step, not an unstarted request
        yield chat_service.sse(
            {"type": "step", "category": "thinking", "id": "answer_plan", "label": "답변 구성 중",
             "status": "running"}
        )
        messages = await plan_messages(messages)
        yield chat_service.sse(
            {"type": "step", "category": "thinking", "id": "answer_plan", "label": "답변 구성",
             "status": "done"}
        )
    try:
        async for event in _until_stopped(
            _canned_or(canned_answer, agent_service.run_turn(
                model["id"],
                freshness.with_answer_policy(
                    messages, model, current_fact=bool(freshness_request), advice=advice,
                    urgent=urgent, light=model_tier.strong(model["id"]),
                ),
                tools,
                ctx,
                tool_definitions=tool_definitions,
                temperature=temperature,
                sanitize_tool_output=(mask_tool_output if sanitize_tool_output else None),
                sanitize_step_detail=mask_tool_output if protect_enrichment else None,
                classify_tool_output=classify_tool_output if protect_enrichment else None,
                strict_local=strict_local,
                disable_fallbacks=disable_fallbacks,
                redact_logging=mask_at_rest,
                force_tool=force_tool,
                **({"preflight_tool": preflight_tool} if preflight_tool else {}),
                **({"calculation_required": True} if calculation_required else {}),
                **(
                    {"calculation_handoff_model": calculation_handoff["id"]}
                    if calculation_handoff is not None else {}
                ),
                **({"rescue_model": rescue["id"]} if rescue is not None else {}),
                **({"twin_model": twin_writer["id"]} if twin_writer is not None else {}),
                **(
                    {"calculation_expression": calculation_expression}
                    if calculation_expression is not None else {}
                ),
                preset_call=preset_call,
                **({"source_tools": source_tools} if source_tools else {}),
                **({"hop_bonus": hop_bonus} if hop_bonus else {}),
                **({"freshness_request": freshness_request} if freshness_request else {}),
                **({"caveat_request": caveat_request} if caveat_request else {}),
                **({"material_given": True} if carries_material else {}),
                **({"cited_material": cited_material} if cited_material else {}),
                **({"deep_search": True} if _deep_search(skill_keys, skill_specs) else {}),
            )),
            stopping,
        ):
            if event["type"] == "freshness_abstention":
                server_abstention = True
                actual_model = None
                routing = _freshness_routing(str(event["reason"]))
                yield chat_service.sse({"type": "freshness_abstention", **routing})
                continue
            if event == agent_service.TOOL_RESULT_ANSWER_EVENT:
                tool_result_answer = True
                actual_model = None
                routing = {**(routing or {}), **{k: v for k, v in event.items() if k != "type"}}
                yield chat_service.sse(event)
                continue
            if event["type"] == "delta":
                text_parts.append(event["text"])
            elif event["type"] == "retract":
                # narration the agent retracted; see `agent.run_turn`
                joined = "".join(text_parts).replace(event["text"], "", 1)
                text_parts[:] = [joined]
            elif event["type"] == "step":
                # one row per step id, stored without `type`
                row = {k: v for k, v in event.items() if k != "type"}
                at = next((i for i, s in enumerate(steps) if s.get("id") == row.get("id")), None)
                if at is None:
                    steps.append(row)
                else:
                    steps[at] = row
            elif event["type"] == "usage":
                usage = {k: v for k, v in event.items() if k != "type"}
                continue  # re-emitted below with the credit figure
            elif event["type"] == "calculation_handoff":
                # handed-off calculation: tokens as `model:<id>:` counters, name on routing
                routing = {**(routing or {}), "calculationModel": str(event["actualModel"])}
                yield chat_service.sse({"type": "privacy_route", **routing})
                continue
            elif event["type"] == "model_route":
                actual_model = str(event["actualModel"])
                routing = _with_actual_model(
                    routing or {},
                    str(event["routedModel"]),
                    actual_model,
                )
                yield chat_service.sse({"type": "privacy_route", **routing})
                continue
            elif event["type"] == "writer_fallback" and twin_writer is not None \
                    and event.get("to") == twin_writer["id"]:
                # KloudLLM refused the `local/` writer (saturated) or it failed: its OpenRouter
                # twin writes the rest at its own price, recorded as an answer from outside
                failed_writer, model = model, twin_writer
                actual_model = model["id"]
                try:
                    listed = (await model_service.list_models())["models"]
                except Exception:  # noqa: BLE001 — unlisted answering model reads as unknown
                    listed = []
                fallback = fallback_watch.record(failed_writer, model["id"], listed, 1)
                routing = {**(routing or {}), "fallback": fallback}
                yield chat_service.sse({"type": "privacy_route", **routing})
                continue
            elif event["type"] == "fallback_route":
                try:
                    listed = (await model_service.list_models())["models"]
                except Exception:  # noqa: BLE001 — unlisted answering model reads as unknown
                    listed = []
                fallback = fallback_watch.record(model, str(event["servedBy"]), listed,
                                                 int(event.get("attempts") or 1))
                routing = {**(routing or {}), "fallback": fallback}
                yield chat_service.sse({"type": "privacy_route", **routing})
                continue
            elif event["type"] == "run_info":
                try:
                    listed = (await model_service.list_models())["models"]
                except Exception:  # noqa: BLE001 — without the catalogue only the call is shown
                    listed = []
                routing = {**(routing or {}), "runInfo": run_info.record(
                    model, event, listed, str((fallback or {}).get("servedBy") or ""))}
                yield chat_service.sse({"type": "privacy_route", **routing})
                continue
            elif event["type"] == "privacy_route" and event.get("source") == "tool_output":
                count = int(event.get("count") or 0)
                if event.get("action") == "mask_external":
                    tool_output_masked += count
                for finding in event.get("findings") or []:
                    key = (
                        str(finding.get("category") or "unknown"),
                        str(finding.get("source") or "tool_output"),
                    )
                    tool_output_findings[key] = tool_output_findings.get(key, 0) + int(
                        finding.get("count") or 0
                    )
                routing = {
                    **(routing or {}),
                    **(
                        {"initialAction": routing.get("action")}
                        if routing and "initialAction" not in routing
                        else {}
                    ),
                    "action": event.get("action") or "mask_external",
                    "toolOutputMasked": tool_output_masked,
                    "toolOutputFindings": [
                        {"category": category, "source": source, "count": total}
                        for (category, source), total in sorted(tool_output_findings.items())
                    ],
                }
                yield chat_service.sse({"type": "privacy_route", **routing})
                continue
            yield chat_service.sse(event)
        # stopped turn still settles; only the label differs (a restart's stop: interrupted)
        if stopping.is_set():
            failed = "interrupted" if _SHUTDOWN["stopping"] else "stopped"
    except chat_service.ChatStreamError as exc:
        log.warning("chat stream failed for session %s: %s", session_id, exc)
        failed = str(exc)
        if failed.startswith(f"upstream_429: {saturation.SATURATED}"):
            yield chat_service.sse(
                _error_event("이용량이 많아 답변하지 못했습니다. 잠시 뒤 다시 시도하세요.", exc)
            )
        elif failed.startswith("upstream_429"):
            yield chat_service.sse(
                _error_event("모델 사용량 한도에 도달했습니다. 잠시 뒤 다시 시도하세요.", exc)
            )
        elif _context_overflow(failed):
            yield chat_service.sse(
                _error_event(
                    "대화가 모델이 처리할 수 있는 길이를 넘었습니다. 첨부 파일을 줄이거나, 더 긴 "
                    "대화를 지원하는 모델을 선택하거나, 새 대화를 시작하세요.",
                    exc,
                    code="context_length_exceeded",
                )
            )
        else:
            yield chat_service.sse(
                _error_event("모델 응답을 받지 못했습니다. 잠시 뒤 다시 시도하세요.", exc)
            )
    except Exception as exc:  # noqa: BLE001 — turn still has to settle and close
        log.exception("chat stream crashed for session %s", session_id)
        failed = "internal_error"
        yield chat_service.sse(
            _error_event("요청을 처리하지 못했습니다. 잠시 뒤 다시 시도하세요.", exc)
        )

    # answer-generation scope; earlier classifier/search work keeps its audit
    skip_completion_work = server_abstention or tool_result_answer
    #: the turn stopped at the search card: its words are the card's, not an answer to finish
    paused_turn = consent is not None and consent.card is not None
    content = "".join(text_parts)
    if content.strip() and not failed and not skip_completion_work and not paused_turn:
        # agent finish pipeline (`app/pipelines/*.toml` `finish`); streamed text replaced if changed
        finish = chat_stages.bundle_for(
            answer=content, request=ctx.request, model=model, actual_model=actual_model,
            api_key=api_key, session_id=session_id, today=_today(),
            first_message=first_user_message, messages=messages,
            material=_material_text(messages), check_keys=check_keys,
            check_material=check_material, tool_outputs=list(ctx.outputs), judge=judge_model,
            evidence=list(ctx.searched),
            kept_steps=steps, usage=usage, skill_keys=skill_keys, check_options=check_options,
            skill_specs=skill_specs, traced=carries_material, advice=advice,
            urgent=urgent, project_sources=project_sources,
        )
        pipe = pipeline_registry.for_chat(agent_key)
        runner = PipelineRunner(pipe.stages("finish"), name=f"{pipe.name}.finish")
        async for event in runner.run(finish, PipelineContext(options=dict(pipe.options))):
            yield chat_service.sse(event)
        steps, content = finish.document.kept_steps, finish.document.answer
        length_check = finish.document.length_check
        routing = {
            **(routing or {}),
            "accuracy": freshness.accuracy_metadata(model, actual_model),
            **({"lengthCheck": length_check} if length_check else {}),
        }
        yield chat_service.sse({"type": "privacy_route", **routing})
        # finish records kept on `routing.run` for reloaded transcripts
        if summary := _run_summary(finish, pipe.name, "finish"):
            routing = {**routing, "run": summary}
    offered = {name.split("_")[0] for name in (t.name for t in tools)
               if name.split("_")[0] in ("hwp", "docx", "pptx", "xlsx", "report", "deck")
               and name.endswith(("_edit", "_write"))}
    if content.strip() and not failed and (said := office_claims.note(content, ctx, offered)):
        # what the reply says it did to the document, held to the versions actually saved
        content += said
        yield chat_service.sse({"type": "delta", "text": said})
    if form_card and content.strip() and not failed and not office_claims.saved_by(ctx):
        # a 한글 form turn that saved nothing says so, in so many words, and asks for what is
        # missing; the form's own card stays beside it
        said = hwpx_form.nothing_saved(content, (ctx.hwp or {}).get("refused") or "")
        if said:
            yield chat_service.sse({"type": "retract", "text": content})
            content = said
            yield chat_service.sse({"type": "delta", "text": said})
    if bare_deck and content.strip() and not failed and not office_claims.saved_by(ctx):
        # a deck that is still only its cover: said plainly, not left to a promise to retry
        said = ("\n\n(확인: 작성된 슬라이드가 없어 문서에 표지만 있습니다. "
                "같은 요청을 다시 보내면 처음부터 다시 작성합니다.)")
        content += said
        yield chat_service.sse({"type": "delta", "text": said})
    if consent is not None:
        if content.strip() and not failed and (note := consent.note(korean=not _english(
                ctx.request))) and note.strip() not in content:
            # written without the outside search the question wanted: said under it
            content += note
            yield chat_service.sse({"type": "delta", "text": note})
        if (consent_record := consent.record(by=user_id)) is not None:
            # what left the boundary, if anything, and on whose decision
            routing = {**(routing or {}), "searchConsent": consent_record}
            yield chat_service.sse({"type": "privacy_route", **routing})
    if not content.strip() and not failed and not skip_completion_work and not superseded_ids:
        # no answer, from the agent or once the finish stages cleaned it: said, not silent
        log.warning("chat turn in session %s ended without an answer", session_id)
        yield chat_service.sse(_error_event(
            "답변을 완성하지 못했습니다. 다시 시도하거나 다른 모델을 선택하세요.",
            code="no_answer"))
    stopped_here = failed in ("stopped", "interrupted")
    if stopped_here and not any(usage.values()) and not skip_completion_work:
        # stopped stream has no usage chunk: estimate, marked
        usage = {
            "inputTokens": file_service.estimate_tokens(
                "".join(str(m.get("content") or "") for m in messages)
            ),
            "outputTokens": file_service.estimate_tokens(content),
            "estimated": True,
        }
    stored_content = (
        masker(content, scope="answer", protected=set(protected_values))[0]
        if mask_at_rest or tool_output_findings
        else content
    )
    protect_persistence = mask_at_rest or bool(tool_output_findings)
    # the browser holds the streamed original, so tell it what was masked
    answer_findings = (
        governance.findings(
            {"assistant_output": content},
            legacy=legacy_masking,
            scope="answer",
            protected=set(protected_values),
        )
        if stored_content != content
        else []
    )
    if answer_findings:
        routing = {
            **(routing or {}),
            "findingCounts": [
                *((routing or {}).get("findingCounts") or []),
                *(row.wire() for row in answer_findings),
            ],
        }
        yield chat_service.sse({"type": "privacy_route", **routing})

    # persisted turn data masked like the answer: user details and secrets out, public contacts in
    def at_rest(value: str) -> tuple[str, int]:
        return masker(value, scope="answer", protected=set(protected_values))

    # printed output may hold NULs, which Postgres refuses for the whole row
    stored_content = file_service.storable(stored_content)
    stored_steps = file_service.storable_tree(
        _mask_text_tree(steps, at_rest) if protect_persistence else steps)
    stored_actual_model = (
        at_rest(actual_model)[0] if protect_persistence and actual_model else actual_model
    )
    credits = (
        0 if not content or skip_completion_work
        else charge_for_tokens(model, usage["inputTokens"], usage["outputTokens"])
    )
    # calculation hand-off and a rewrite by the rescue model: each model's price, own ledger
    # line (one line when they are the same model, its tokens counted once)
    partners = [(row, "chat.calculation" if row is calculation_handoff else "chat.completion")
                for row in (calculation_handoff, rescue, failed_writer) if row is not None]
    partners = [p for k, p in enumerate(partners)
                if all(p[0]["id"] != q[0]["id"] for q in partners[:k])]
    partner_credits: list[tuple[dict, str, int]] = []
    #: helper calls a twin answered (`saturation` ledger), each at the twin's price
    twin_bill = await saturation.charges(usage, charge_for_tokens)
    if content and not skip_completion_work:
        partner_credits.extend(
            (row, "chat.completion", spent) for row, spent in twin_bill if spent)
        # a twin's `model:<id>:` counters are billed once, above
        billed = {row["id"] for row, _ in twin_bill}
        for row, reason in partners:
            if row["id"] in billed:
                continue
            prefix = f"model:{row['id']}:"
            if row is rescue and not any(key.startswith(prefix) for key in usage):
                # a standby that was never called: priced calls cost at least one credit
                continue
            spent = charge_for_tokens(
                row,
                int(usage.get(prefix + "inputTokens") or 0),
                int(usage.get(prefix + "outputTokens") or 0),
            )
            if spent:
                partner_credits.append((row, reason, spent))
    partner_total = sum(spent for _, _, spent in partner_credits)
    stored_routing = _mask_text_tree(routing, at_rest) if protect_persistence else routing

    # stored and announced before title call and message commit, so the panel catches up
    new_artifact: str | None = None
    if stored_content and not failed and not skip_completion_work \
            and not paused_turn:
        if (not ctx.pending_artifacts and not form_card and not canned_answer
                and not any(saved.get("changed")
                            for saved in (ctx.hwp, ctx.docx, ctx.pptx, ctx.xlsx))
                and (owed := code_file_save.file_owed(ctx.asked, content, ctx.code_runs))):
            # a program or page the person asked for that the model wrote but never saved:
            # kept as the artifact it should have been
            ctx.pending_artifacts.append(owed.request())
        new_artifact = await _store_artifacts(
            user_id=user_id,
            session_id=session_id,
            project_id=project_id,
            content=stored_content,
            requested_artifacts=ctx.pending_artifacts,
            protect_privacy=protect_enrichment,
            legacy_masking=legacy_masking,
            protected_values=protected_values,
        )
        if new_artifact:
            yield chat_service.sse(
                {
                    "type": "artifact",
                    "artifactId": new_artifact,
                    # open the panel only for a requested artifact
                    "deliberate": bool(ctx.pending_artifacts),
                }
            )
    # the HWP, Word or PowerPoint documents the tools saved this turn: the editor opens on
    # them, the answer carries their card and the chat reopens on the last
    office_made: list[str] = []
    for saved in (ctx.hwp, ctx.docx, ctx.pptx, ctx.xlsx):
        if saved.get("changed") and saved.get("id") and saved["id"] != new_artifact:
            office_made.append(saved["id"])
            yield chat_service.sse(
                {"type": "artifact", "artifactId": saved["id"], "deliberate": True}
            )
    if form_card and not office_made and not failed:
        # nothing saved: the form's own card still opens beside the answer
        office_made.append(form_card)
        yield chat_service.sse({"type": "artifact", "artifactId": form_card, "deliberate": True})
    made_ids = [*([new_artifact] if new_artifact else []), *office_made]

    title: str | None = None
    title_credits = 0
    title_model: str | None = None
    if is_first_turn and stored_content and not failed and not skip_completion_work \
            and not paused_turn:
        enrichment = await _enrichment_model(
            model, strict_local=strict_local, disable_fallbacks=disable_fallbacks
        )
        title, title_usage = await chat_service.generate_title(
            enrichment["id"],
            first_user_message,
            stored_content,
            api_key,
            masker=masker if protect_enrichment else None,
            strict_local=strict_local,
            disable_fallbacks=disable_fallbacks,
            redact_logging=mask_at_rest or bool(tool_output_findings),
        )
        title_credits = charge_for_tokens(
            enrichment, title_usage["inputTokens"], title_usage["outputTokens"]
        ) if title or any(title_usage.values()) else 0  # unreachable: nothing ran
        title_model = enrichment["id"]
        # the title a twin wrote, after the turn's own bill
        late_usage: dict[str, int] = {}
        late = [(row, "chat.completion", spent)
                for row, spent in await saturation.charges(late_usage, charge_for_tokens) if spent]
        for counter, value in late_usage.items():
            usage[counter] = int(usage.get(counter) or 0) + value
        partner_credits.extend(late)
        partner_total += sum(spent for *_, spent in late)

    # one transaction: assistant message, deduction, title
    async with SessionLocal() as db:
        session = await db.get(ChatSession, session_id)
        user = await db.get(User, user_id)
        if session is not None:
            # every write failed: no blank deck stands in for the one not made
            await _drop_unwritten_blank(db, session, ctx)
        if session is None and user is not None and content and not skip_completion_work:
            # the conversation was deleted while it was being answered: still used, still billed
            for spent, reason, row_id in [
                    (credits, "chat.completion", stored_actual_model),
                    *((paid, why, row["id"]) for row, why, paid in partner_credits)]:
                settle(db, user, spent, reason=reason, session_id=session_id, model=row_id)
            await db.commit()
        if session is not None and user is not None:
            if content:
                answer = Message(
                    session_id=session_id,
                    role=Role.assistant,
                    content=stored_content,
                    steps=stored_steps or None,
                    usage={**usage, "credits": credits + partner_total},
                    model=stored_actual_model,
                    routing=stored_routing,
                    artifact_ids=made_ids or None,
                    superseded=earlier_answers or None,
                    # partial answer kept, labelled by who ended it
                    failure=(
                        TurnFailure.stopped
                        if failed == "stopped"
                        else TurnFailure.interrupted
                        if failed
                        else None
                    ),
                )
                db.add(answer)
                answer_id = answer.id
                # replaced answers leave in the successor's transaction
                for old_id in superseded_ids or []:
                    old_row = await db.get(Message, old_id)
                    if old_row is not None:
                        await db.delete(old_row)
                if not skip_completion_work:
                    settle(
                        db,
                        user,
                        credits,
                        reason="chat.completion",
                        session_id=session_id,
                        model=stored_actual_model,
                    )
                    for row, reason, spent in partner_credits:
                        settle(
                            db,
                            user,
                            spent,
                            reason=reason,
                            session_id=session_id,
                            model=row["id"],
                        )
            elif superseded_ids:
                # empty rerun: replaced answer untouched, question not marked unanswered
                answer_id = superseded_ids[-1]
            else:
                # no answer: question row carries outcome and retry
                question = await db.get(Message, user_message_id) if user_message_id else None
                if question is not None:
                    # stopped before first token = stopped, not unanswered
                    question.failure = (
                        TurnFailure.stopped
                        if failed == "stopped"
                        else TurnFailure.interrupted
                        if failed == "interrupted"
                        else TurnFailure.no_answer
                    )
                    db.add(question)
            # searches spent quota regardless of outcome
            record_searches(
                db,
                user,
                ctx.tool_calls.get("web_search", 0),
                session_id=session_id,
                surface=session.kind.value,
            )
            # notes kept from empty completions, not failed turns
            if ctx.pending_notes and not failed and not skip_completion_work:
                await _store_notes(db, user_id, session_id, project_id, ctx.pending_notes)
            if title and not session.title_set_by_user:
                session.title = title
            # own ledger line: maybe a different model
            if not skip_completion_work:
                settle(
                    db,
                    user,
                    title_credits,
                    reason="chat.title",
                    session_id=session_id,
                    model=title_model,
                )
            if side_credits:
                # spent before the model call, regardless of outcome
                settle(db, user, side_credits, reason="chat.summary", session_id=session_id)
            if privacy_audit_id:
                privacy_audit = await db.get(AuditEvent, privacy_audit_id)
                if privacy_audit is not None:
                    privacy_audit.event_metadata = {
                        **(privacy_audit.event_metadata or {}),
                        **(stored_routing or {}),
                    }
                    db.add(privacy_audit)
            session.updated_at = utcnow()
            if made_ids:
                session.artifact_id = made_ids[-1]
            db.add(session)
            consent_record = (stored_routing or {}).get("searchConsent")
            if consent_record and consent_record.get("status") in search_consent.AUDIT_ACTIONS:
                # who let which queries out, and when; or that none went
                paused_id = consent.decision.message_id if consent and consent.decision else None
                db.add(AuditEvent(
                    actor_id=user_id,
                    action=search_consent.AUDIT_ACTIONS[consent_record["status"]],
                    target=session_id,
                    detail=f"{len(consent_record.get('queries') or [])}",
                    event_metadata=search_consent.audit_metadata(
                        consent_record, session_id=session_id, message_id=answer_id,
                        paused_id=paused_id),
                    severity="info",
                ))
            if fallback is not None:
                # ops record: a self-hosted answer that LiteLLM's fallback served instead
                db.add(AuditEvent(
                    actor_id=user_id,
                    action="model.fallback",
                    target=session_id,
                    detail=f"{fallback['requestedModel']} → {fallback['servedBy']}",
                    event_metadata={**fallback, "surface": "chat"},
                    severity="warn" if fallback["external"] else "info",
                ))
            if tool_output_findings:
                db.add(
                    AuditEvent(
                        actor_id=user_id,
                        action=(
                            "privacy.mask_tool_output"
                            if tool_output_masked
                            else "privacy.strict_tool_output"
                        ),
                        target=session_id,
                        detail=governance.DETECTOR_VERSION,
                        event_metadata={
                            "detectorVersion": governance.DETECTOR_VERSION,
                            "policyVersion": governance.POLICY_VERSION,
                            "findings": [
                                {
                                    "category": category,
                                    "source": source,
                                    "count": count,
                                }
                                for (category, source), count in sorted(
                                    tool_output_findings.items()
                                )
                            ],
                            **(stored_routing or {}),
                        },
                        severity="warn",
                    )
                )
            await db.commit()

    # own transaction after durability: auto-memory needs `answer_id`
    memory_step: dict | None = None
    if stored_content and not failed and not skip_completion_work \
            and not paused_turn:
        memory_step = await _enrich_memory(
            user_id=user_id,
            session_id=session_id,
            content=stored_content,
            first_user_message=first_user_message,
            api_key=api_key,
            model=model,
            auto_memory=auto_memory,
            protect_privacy=protect_enrichment,
            strict_local=strict_local,
            disable_fallbacks=disable_fallbacks,
            redact_logging=mask_at_rest or bool(tool_output_findings),
            legacy_masking=legacy_masking,
            message_id=answer_id,
            protected_values=protected_values,
        )

    if memory_step:
        yield chat_service.sse(_step_event(memory_step))
    yield chat_service.sse({"type": "usage", **usage, "credits": credits + partner_total})
    if title:
        yield chat_service.sse({"type": "title", "title": title})
    await _push_answer(session_id, force_tool=force_tool, office_made=office_made,
                       office_target=any(saved.get("id") for saved in (
                           ctx.hwp, ctx.docx, ctx.pptx, ctx.xlsx)),
                       failed=failed, elapsed=time.monotonic() - turn_started)
    # stored id with `done`; browser's streaming id provisional
    yield chat_service.sse({"type": "done", **({"messageId": answer_id} if answer_id else {})})

    # the claim is `_detached`'s to release, by its own token
    _unwatch_stop(session_id, stopping)
