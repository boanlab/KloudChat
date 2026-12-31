"""The writer: outline, then slides."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.models.chat import SessionKind
from app.services import calc, design, figures, grounding, key_figures, research, source_digest
from app.services import outline as plan_rules
from app.services.context import build_document_messages, pasted_material, prompt_request
from app.services.deck.calls import _complete
from app.services.deck.charts import _named_dividers
from app.services.deck.common import log
from app.services.deck.counts import (
    _DEFAULT_MAX,
    _MIN_SLIDES,
    about_slides,
    fit_count,
    merge_to_count,
    requested_slides,
    slide_range,
    slides_for_minutes,
)
from app.services.deck.enumerated import ensure_agenda, keep_asked_quiz, keep_enumerated
from app.services.deck.layouts import (
    _OWN_WORK,
    _grounded_layouts,
    _offered_layouts,
    _rationed_quotes,
    has_numbers,
    pad_to_floor,
    structure_as_drawable,
    suggest_patterns,
    vary_layouts,
)
from app.services.deck.looks import (
    _STYLES,
    _THEME_RULE,
    _THEMES,
    _theme_accent,
    _theme_style,
    suggest_look,
)
from app.services.deck.outline import (
    _TITLE_LABELS,
    _given_line,
    _parse_outline,
    given_cover,
    sane_outline,
)
from app.services.deck.prompts import _OUTLINE_PROMPT, bilingual_terms_rule
from app.services.deck.slides import _write_slides


async def write(
    *,
    request: str,
    model: str,
    api_key: str,
    trusted_context: list[str] | None = None,
    untrusted_context: list[str] | None = None,
    tokens: dict[str, str] | None = None,
    #: Outline model; empty → writing model.
    outline_model: str = "",
    #: Absent: plan only (`proposal`/`needs`). Present: write exactly this.
    approved_plan: dict[str, Any] | None = None,
    #: False after "있는 자료로 진행" (no re-ask).
    may_ask: bool = True,
    #: `None` on planning pass, `[]` for 그림 없이.
    figures_plan: list[dict] | None = None,
    image_model: dict | None = None,
    #: Self-hosted image model: the deck draws its own pictures (`illustrations`), no card.
    auto_image_model: dict | None = None,
    #: Research before the outline.
    web_search: bool = True,
    #: a calculation skill is on: derived values by code even when the request names none
    code_calc: bool = False,
    #: reshapes the open deck (a shrink): an outline still over the count is merged to it
    reshape: bool = False,
    #: filled in as calls finish, for a caller that may stop the stream before its `usage` event
    spent: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Streams `step`, `title`, `slide`, `deck`, `usage`; planning pass emits `proposal` only."""
    # outline usage apart (may be another model)
    usage = spent if spent is not None else {}
    usage.update(inputTokens=0, outputTokens=0, outlineInputTokens=0, outlineOutputTokens=0)
    if rule := bilingual_terms_rule(request, untrusted_context or []):
        trusted_context = [*(trusted_context or []), rule]
    wanted = requested_slides(request)
    span = slide_range(request)
    fixed_accent = (tokens or {}).get("accent") or ""
    # default look; outline may override
    suggested_theme, suggested_style = suggest_look(request)
    suggested_accent = _THEMES[suggested_theme]

    # both passes research (outline names slides, not facts)
    findings = research.Findings()
    if web_search and await research.available():
        yield {"type": "step", "id": "sources", "label": "자료 찾는 중", "status": "running"}
        findings = await research.run(request, model=outline_model or model, api_key=api_key)
        usage["outlineInputTokens" if outline_model else "inputTokens"] += findings.usage[
            "inputTokens"
        ]
        usage["outlineOutputTokens" if outline_model else "outputTokens"] += findings.usage[
            "outputTokens"
        ]
        yield {
            "type": "step",
            "id": "sources",
            "label": f"자료 {len(findings.sources)}건" if findings.sources else "참고할 자료 없음",
            "status": "done",
            "detail": findings.detail,
        }
        if findings.sources:
            yield {"type": "sources", "sources": findings.sources}
        # counted as usage by the router
        yield {
            "type": "research",
            "research": {"searched": findings.searched, "queries": findings.queries},
        }
    # search off: no rule; unavailable vs empty told apart
    research_rule = ""
    if web_search and not findings.searched:
        research_rule = research.UNRESEARCHED_RULE
    elif web_search and not findings.sources:
        research_rule = research.EMPTY_RULE
    document_context = list(untrusted_context or [])
    # pasted material read whole as reference
    if pasted := pasted_material(request):
        document_context.append(pasted)
    if block := research.context_block(findings):
        document_context.append(block)

    if approved_plan is not None:
        title = str(approved_plan.get("title") or "")
        subtitle = str(approved_plan.get("subtitle") or "")
        accent = fixed_accent or str(approved_plan.get("accent") or "")
        plan = [
            {"title": str(item.get("title") or ""), "layout": str(item.get("layout") or "bullets")}
            for item in (approved_plan.get("slides") or [])
            if str(item.get("title") or "").strip()
        ]
        if not plan:
            yield {"type": "error", "message": "승인된 구성이 비어 있습니다."}
            yield {"type": "usage", **usage}
            return
        # re-checked: approved plan may be edited
        plan = suggest_patterns(
        _named_dividers(_rationed_quotes(_grounded_layouts(plan, request, document_context))),
        request,
        document_context,
    )
        if (wanted := requested_slides(request)) and len(plan) != wanted:
            log.warning(
                "approved deck plan has %d slides against a requested %d: %s",
                len(plan), wanted, " · ".join(item["title"] for item in plan),
            )

        log.info("deck approved plan: %d slides (asked %s)", len(plan),
                 requested_slides(request))
        # derived numbers from code
        computed = ""
        # unasked values only from the person's own words and files, never search pages
        asked = calc.needed(request, document_context)
        unasked = (not asked and code_calc
                   and calc.needed(request, list(untrusted_context or []), always=True))
        if asked or unasked:
            yield {
                "type": "step", "id": "calc", "label": "코드로 수치 계산 중", "status": "running"
            }
            # planner's reading of the material
            computed, spent, status = await calc.computed_values(
                request, document_context if asked else list(untrusted_context or []),
                complete=_complete, model=outline_model or model, api_key=api_key,
                always=bool(unasked),
            )
            plan_rules.count(usage, spent, planned_apart=bool(outline_model))
            if computed:
                trusted_context = [*(trusted_context or []), computed]
                yield {"type": "computed", "values": computed}
            yield {
                "type": "step", "id": "calc",
                "label": "코드로 수치 계산" if status == "done"
                else "코드로 수치 계산(검산은 시간 초과)" if status == "partial"
                else "코드 계산 실패 · 모델이 직접 계산",
                "status": "done" if status in ("done", "partial") else "error",
            }
        # settled figures: told to every slide, checked at the end
        settled: list[key_figures.Figure] = []
        try:
            settled, spent = await key_figures.settle(
                "\n\n".join([pasted_material(request) or "", *list(untrusted_context or [])]),
                _complete, outline_model or model, api_key,
            )
            plan_rules.count(usage, spent, planned_apart=bool(outline_model))
        except Exception as exc:  # noqa: BLE001 — written without them
            log.info("key figures not settled for the deck: %s", exc)
        settled = [*settled, *key_figures.derived(settled)]
        if settled:
            document_context = [key_figures.block(settled), *document_context]
            log.info("deck settled figures: %s", [(f.name, f.value) for f in settled])
        async for event in _write_slides(
            plan=plan,
            title=title,
            subtitle=subtitle,
            accent=accent,
            request=request,
            model=model,
            api_key=api_key,
            trusted_context=trusted_context,
            untrusted_context=document_context,
            settled=settled,
            computed=computed,
            usage=usage,
            research_rule=research_rule,
            figures_plan=figures_plan,
            image_model=image_model,
            auto_image_model=auto_image_model,
            density=str(approved_plan.get("density") or "speaker"),
            frame=bool(approved_plan.get("frame")),
            checker=outline_model,
        ):
            yield event
        return

    async def ask(nudge: str = "") -> tuple[str, dict[str, int]]:
        planner = outline_model or model
        return await _complete(
            planner,
            build_document_messages(
                SessionKind.slides,
                _OUTLINE_PROMPT.format(
                    ask_rule=grounding.ASK_RULE if may_ask else grounding.PROCEED_RULE,
                    lo=wanted or (span[0] if span else None) or slides_for_minutes(request)
                    or _MIN_SLIDES,
                    # 「5장 정도」 aims at 5: its range is only the tolerance
                    hi=wanted or about_slides(request) or (span[1] if span else _DEFAULT_MAX),
                    theme_rule=(
                        ""
                        if fixed_accent
                        else _THEME_RULE.format(
                            themes=" / ".join(_THEMES), theme=suggested_theme, style=suggested_style
                        )
                    ),
                    theme_example=(
                        ""
                        if fixed_accent
                        else f'"theme": "{suggested_theme}",\n  "style": "{suggested_style}",\n  '
                    ),
                    request=prompt_request(request, 2000),
                )
                + nudge,
                request=request,
                trusted_context=trusted_context,
                # the storyline needs what the sources are and hold, not every sentence
                untrusted_context=source_digest.digest(document_context),
                research_rule=research_rule,
                model=planner,
            ),
            api_key,
            # scaled with slide count (no JSON truncation)
            max(600, 70 * (wanted or _DEFAULT_MAX) + 300),
        )

    yield {"type": "step", "id": "outline", "label": "구성 작성 중", "status": "running"}
    try:
        text, spent = await ask()
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        log.warning("deck outline failed: %s", exc)
        yield {"type": "step", "id": "outline", "label": "구성 작성 중", "status": "error"}
        yield {"type": "error", "message": "슬라이드 구성을 만들지 못했습니다. 잠시 뒤 다시 "
                                           "시도하세요."}
        yield {"type": "usage", **usage}
        return

    plan_rules.count(usage, spent, planned_apart=bool(outline_model))
    # outline may answer with questions (`grounding.ASK_RULE`)
    if may_ask and (asked := grounding.parse_needs(text, request)):
        yield {"type": "step", "id": "outline", "label": "확인이 필요합니다", "status": "done"}
        yield {"type": "needs", "questions": [q.wire() for q in asked]}
        yield {"type": "usage", **usage}
        return
    unmaterial = grounding.subject_missing(text, request, "\n".join(untrusted_context or [])) or (
        _OWN_WORK.search(request)
        and not has_numbers(request, [])
        and len(request) < 300
        and not any(block.strip() for block in (untrusted_context or []))
    )
    if may_ask and unmaterial:
        # no subject: ask
        yield {"type": "step", "id": "outline", "label": "확인이 필요합니다", "status": "done"}
        yield {
            "type": "needs",
            "questions": [
                grounding.Question(
                    id="subject",
                    question=(
                        "어떤 연구입니까? 주제, 연구 질문, 방법과 지금까지의 결과를 "
                        "입력하거나 파일을 첨부하세요."
                        if _OWN_WORK.search(request)
                        else "무엇에 대한 발표입니까? 주제를 입력하고, 보여 줄 결과나 수치가 "
                        "있으면 함께 입력하세요."
                    ),
                    options=[],
                ).wire()
            ],
        }
        yield {"type": "usage", **usage}
        return
    title, subtitle, plan = _parse_outline(text)
    unsound = False
    if plan and not sane_outline(plan, request):
        log.info("deck outline rejected as unsound (%d items), asking once more", len(plan))
        plan, unsound = [], True
    accent = fixed_accent or _theme_accent(text, suggested_accent)
    # grounded before the variety check
    plan = suggest_patterns(
        _named_dividers(_rationed_quotes(_grounded_layouts(plan, request, document_context))),
        request,
        document_context,
    )
    plan = keep_enumerated(plan, request, requested_slides(request))
    offered = _offered_layouts(request, document_context)

    # flat outline: one retry naming skipped layouts
    missing = plan_rules.flat_layouts(plan, offered) if plan else []
    if missing:
        log.info("deck outline flat, unused: %s", ",".join(missing))
        try:
            retry_text, retry_spent = await ask(
                "\n\nThe previous structure leaned on one layout. Redo it. "
                "Use each of the following layouts at least once, and do not use the same "
                "layout on three slides in a row: "
                + " / ".join(missing),
            )
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("deck outline retry failed: %s", exc)
        else:
            plan_rules.count(usage, retry_spent, planned_apart=bool(outline_model))
            retry_title, retry_subtitle, retry_plan = _parse_outline(retry_text)
            retry_plan = _grounded_layouts(retry_plan, request, document_context)
            if retry_plan and not plan_rules.flat_layouts(retry_plan, offered):
                title = retry_title or title
                subtitle = retry_subtitle or subtitle
                plan = retry_plan
                accent = fixed_accent or _theme_accent(retry_text, suggested_accent) or accent
            else:
                log.info("deck outline still flat, keeping the first")
    # duration and range low end are minimums; exact count checked below
    floor = max(span[0] if span else 0, slides_for_minutes(request) or 0)
    needed = None if wanted else floor or None
    if plan and needed and len(plan) < needed:
        log.info("deck outline short: %d of %d slides, asking once more", len(plan), needed)
        try:
            retry_text, retry_spent = await ask(
                f"\n\nThe previous structure had {len(plan)} slides. This talk needs at least "
                f"{needed}. Redo it — do not split existing slides in two; give slides to the "
                "parts of the flow the request named that have none yet (cases, comparisons, "
                "remaining problems, a summary)."
            )
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("deck outline retry failed: %s", exc)
        else:
            plan_rules.count(usage, retry_spent, planned_apart=bool(outline_model))
            retry_title, retry_subtitle, retry_plan = _parse_outline(retry_text)
            retry_plan = _named_dividers(
                _rationed_quotes(_grounded_layouts(retry_plan, request, document_context))
            )
            if len(retry_plan) > len(plan):
                title = retry_title or title
                subtitle = retry_subtitle or subtitle
                plan = retry_plan
                accent = fixed_accent or _theme_accent(retry_text, suggested_accent) or accent
            else:
                log.info("deck outline still short, keeping the first")
        plan = pad_to_floor(plan, needed)
    # a range's top is a ceiling too: 「8장 안팎」 (6~10) is never a 15-slide deck
    ceiling = span[1] if span and not wanted else None
    if plan and ceiling and len(plan) > ceiling:
        log.info("deck outline long: %d slides for at most %d, asking once more", len(plan),
                 ceiling)
        try:
            retry_text, retry_spent = await ask(
                f"\n\nThe previous structure had {len(plan)} slides. The request asks for "
                f"{span[0]}–{span[1]} slides. Redo it within that range: put slides that share a "
                "topic together and leave out dividers; keep every part the request named."
            )
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("deck outline ceiling retry failed: %s", exc)
        else:
            plan_rules.count(usage, retry_spent, planned_apart=bool(outline_model))
            retry_title, retry_subtitle, retry_plan = _parse_outline(retry_text)
            retry_plan = _named_dividers(
                _rationed_quotes(_grounded_layouts(retry_plan, request, document_context))
            )
            if retry_plan and len(retry_plan) < len(plan) and len(retry_plan) >= (span[0] or 1):
                title = retry_title or title
                subtitle = retry_subtitle or subtitle
                plan = retry_plan
                accent = fixed_accent or _theme_accent(retry_text, suggested_accent) or accent
            else:
                log.info("deck outline still long, keeping the first")
        # still over: dividers, then the agenda, go first; content is never dropped
        plan = fit_count(plan, ceiling) if len(plan) > ceiling else plan
    # unreadable outline: one retry
    if not plan:
        # kept for later diagnosis
        head = " ".join((text or "").split())[:240]
        log.info("deck outline unreadable, asking once more; reply began: %r", head)
        try:
            retry_text, retry_spent = await ask(
                "\n\nThe previous structure was rejected: write every slide title in the "
                "language of the request (Korean for a Korean request; only proper nouns and "
                "system names stay as they are), each title different, with no planning notes "
                "in them. Output only one JSON object."
                if unsound else
                "\n\nThe previous answer could not be read. Output only one JSON object, with "
                "no explanation, preamble or code fence."
            )
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("deck outline retry failed: %s", exc)
        else:
            plan_rules.count(usage, retry_spent, planned_apart=bool(outline_model))
            retry_title, retry_subtitle, retry_plan = _parse_outline(retry_text)
            if retry_plan:
                title = retry_title or title
                subtitle = retry_subtitle or subtitle
                plan = retry_plan
                accent = fixed_accent or _theme_accent(retry_text, suggested_accent) or accent
    # agenda for long decks; break up bullet runs
    plan = vary_layouts(ensure_agenda(plan))
    plan = suggest_patterns(
        _named_dividers(_rationed_quotes(_grounded_layouts(plan, request, document_context))),
        request,
        document_context,
    )
    # after all retries: listed parts stay separate
    plan = keep_enumerated(plan, request, wanted)
    # a quiz the request asked for has a slide, whatever the planner left out
    plan = keep_asked_quiz(plan, request, wanted or (slide_range(request) or (0, 0))[1] or None)
    plan = structure_as_drawable(plan, request)

    # after structural changes: agenda must not exceed an exact total
    if wanted and plan and len(plan) != wanted:
        try:
            retry_text, retry_spent = await ask(
                f"\n\nThe previous structure had {len(plan)} slides. The whole deck, cover and "
                f"agenda included, must be exactly {wanted} slides. Restructure it to that count "
                "without leaving out anything the request asked for."
            )
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("deck outline size retry failed: %s", exc)
        else:
            plan_rules.count(usage, retry_spent, planned_apart=bool(outline_model))
            retry_title, retry_subtitle, retry_plan = _parse_outline(retry_text)
            retry_plan = _named_dividers(
                _rationed_quotes(_grounded_layouts(retry_plan, request, document_context))
            )
            retry_plan = vary_layouts(ensure_agenda(retry_plan))
            if len(retry_plan) == wanted:
                title = retry_title or title
                subtitle = retry_subtitle or subtitle
                plan = retry_plan
                accent = fixed_accent or _theme_accent(retry_text, suggested_accent) or accent
        plan = keep_enumerated(plan, request, wanted)
        if len(plan) != wanted:
            plan = fit_count(plan, wanted)
        if len(plan) > wanted and reshape:
            plan = merge_to_count(plan, wanted)
        if len(plan) != wanted:
            yield {"type": "step", "id": "outline", "label": "구성 작성 중", "status": "error"}
            yield {
                "type": "error",
                "message": (
                    f"요청한 {wanted}장에 맞는 구성을 만들지 못했습니다. 다시 시도하세요."
                ),
            }
            yield {"type": "usage", **usage}
            return

    if not plan:
        yield {"type": "step", "id": "outline", "label": "구성 작성 중", "status": "error"}
        yield {
            "type": "error",
            "message": "슬라이드 구성을 만들지 못했습니다. 요청을 더 구체적으로 입력하세요.",
        }
        yield {"type": "usage", **usage}
        return

    # request's title/authors verbatim on the cover
    title, subtitle = given_cover(request, title, subtitle)
    if plan and plan[0].get("layout") == "title" and _given_line(request, _TITLE_LABELS):
        plan[0]["title"] = title
    yield {
        "type": "step",
        "id": "outline",
        "label": f"구성 {len(plan)}장",
        "status": "done",
        "detail": " · ".join(item["title"] for item in plan),
    }
    # planning pass ends: caller stores and returns it approved
    proposal: dict[str, Any] = {
        "title": title[:200],
        "subtitle": subtitle[:200],
        "accent": accent,
        # request's style > outline's > venue's
        "visualStyle": (
            design.visual_style_for(request)
            if design.visual_style_for(request) != "editorial"
            else (_theme_style(text) or _STYLES[suggested_style])
        ),
        "density": (
            "reading"
            if any(
                word in request
                for word in (
                    "읽기용",
                    "배포용",
                    "공유용",
                    "회의 자료",
                    "검토 자료",
                    "보고 자료",
                )
            )
            else "speaker"
        ),
        "slides": [{"title": item["title"], "layout": item["layout"]} for item in plan],
    }
    # pictures proposed with the outline, approved on a second card; a self-hosted model
    # draws on its own after writing instead
    if image_model and not auto_image_model:
        drawn = await figures.propose(
            request=request,
            title=title,
            parts=[item["title"] for item in plan],
            model=outline_model or model,
            api_key=api_key,
            image_model=image_model,
        )
        usage["outlineInputTokens" if outline_model else "inputTokens"] += drawn.usage[
            "inputTokens"
        ]
        usage["outlineOutputTokens" if outline_model else "outputTokens"] += drawn.usage[
            "outputTokens"
        ]
        if drawn.figures:
            proposal["figures"] = drawn.wire()
    if unmaterial:
        # writing pass writes a form (`_FRAME_RULE`)
        proposal["frame"] = True
    yield {"type": "proposal", "plan": proposal}
    yield {"type": "usage", **usage}
