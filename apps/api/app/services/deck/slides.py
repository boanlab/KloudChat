"""Writing the slides of an approved outline."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.models.chat import SessionKind
from app.services import (
    calc_check,
    hangul,
    illustrations,
    imagegen,
    key_figures,
    model_tier,
    pictures,
    placeholders,
    quality_gate,
    settings_store,
    slide_patterns,
    usage_fields,
    word_fix,
)
from app.services import outline as plan_rules
from app.services.context import build_document_messages, prompt_request
from app.services.deck.bullets import (
    _clean_bullets,
    _cut_at_word,
    _salvaged_bullets,
    fit_long_bullets,
    long_bullets,
)
from app.services.deck.calls import _complete, _json_object
from app.services.deck.charts import (
    _clean_chart,
    chart_from_material,
    code_chart,
    place_code_charts,
)
from app.services.deck.cleanup import (
    TEMPLATE_BLANKS,
    _agenda_lines,
    _bullets_from_notes,
    _mend_operands,
    _rows_any,
    dedupe_rows,
    end_without_next,
    foreign_slides,
    mend_mixed_script,
    mend_scaled_numbers,
    refresh_agenda,
    repeats_table,
    strip_internal_text,
    strip_json_residue,
    template_blanks,
    unshippable,
    unwrap_known_values,
)
from app.services.deck.code_built import gantt_room, place_gantt_charts
from app.services.deck.common import log
from app.services.deck.counts import requested_slides
from app.services.deck.facts import (
    UNWRITTEN,
    _facts_line,
    _facts_set,
    _retold,
    fill_closing,
    fill_csv_categories,
    ground_cells,
    keep_listed_items,
    restate_missing_facts,
)
from app.services.deck.fields import (
    _PAIRED,
    _clean_metrics,
    _clean_pairs,
    blank_numbers,
    has_content,
    table_values,
)
from app.services.deck.fit import _fill_pattern, auto_fit, harmonize
from app.services.deck.layouts import _STRUCTURAL, shape_patterns
from app.services.deck.notes import (
    _NOTE_SENTENCES,
    _NOTES_PROMPT,
    _ONLY_GIVEN,
    _drafted_text,
    _join_notes,
    _korean_sentences,
    _notes_in_json,
    _numbers_come_from,
    _plain_notes,
    _sentence_count,
    _slide_lines_text,
    ask_lines,
    deck_language,
    fill_missing_notes,
    keep_listed_dates,
    notes_grounded,
    notes_neighbours,
    notes_only_given,
    notes_without_echo,
    notes_without_prompt,
    unnumbered,
)
from app.services.deck.outline import _split_deck_draft
from app.services.deck.pictures import _draw_figures, _draw_pictures
from app.services.deck.prompts import (
    _BULLETS_PROMPT,
    _DRAFT_PROMPT,
    _FRAME_RULE,
    _FRAME_TAIL,
    _PROMPTS,
)
from app.services.deck.requested import requested_contents
from app.services.deck.rewrite import rewrite_slide


async def _draw(figure: dict, image_model: dict | None, api_key: str) -> dict | None:
    """Slide picture as a `data:` URI (JSONB), or `None`; never raises."""
    if not image_model:
        return None
    base, _ = await settings_store.litellm_config()
    try:
        made = await imagegen.generate(
            base_url=base,
            api_key=api_key,
            model=str(image_model.get("id") or ""),
            prompt=imagegen.compose_prompt(
                str(figure.get("prompt") or ""), aspect="16:9", style=""
            ),
            aspect="16:9",
        )
    except Exception as exc:  # noqa: BLE001 — a missing figure is not a failed deck
        log.warning("slide figure could not be drawn: %s", exc)
        return None
    return {
        "src": pictures.encode(made.mime, made.data),
        "caption": str(figure.get("caption") or ""),
        "_in": made.input_tokens,
        "_out": made.output_tokens,
    }


async def _write_slides(
    *,
    plan: list[dict[str, Any]],
    title: str,
    subtitle: str,
    accent: str,
    request: str,
    model: str,
    api_key: str,
    trusted_context: list[str] | None,
    untrusted_context: list[str] | None,
    usage: dict[str, int],
    research_rule: str = "",
    figures_plan: list[dict] | None = None,
    image_model: dict | None = None,
    auto_image_model: dict | None = None,
    density: str = "speaker",
    frame: bool = False,
    settled: list | None = None,
    computed: str = "",
    checker: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """Writes slide bodies: one draft call, then per-slide gaps; numbers checked vs `computed`.
    `checker` proofreads a self-hosted writer's draft for odd words (`word_fix`)."""
    #: Approved pictures by slide index.
    wanted_figures = {int(f.get("section", -1)): f for f in (figures_plan or []) if f.get("prompt")}
    yield {
        "type": "step",
        "id": "outline",
        "label": f"구성 {len(plan)}장",
        "status": "done",
        "detail": " · ".join(item["title"] for item in plan),
    }
    if title:
        yield {"type": "title", "title": hangul.tidy_spacing(title)[:200]}

    slides: list[dict[str, Any]] = [
        {
            "id": f"sl{i}_{uuid.uuid4().hex[:6]}",
            "layout": item["layout"],
            "title": item["title"],
            "accent": accent,
        }
        for i, item in enumerate(plan)
    ]
    # announced up front: panel shows unwritten slides
    for slide in slides:
        yield {"type": "slide", "slide": slide, "done": False}

    # computed values count as given (not stripped)
    given_extra = [computed] if computed else []
    outline_text = "\n".join(f"{i + 1}. {s['title']}" for i, s in enumerate(slides))
    written: list[str] = []
    #: Divider count (divider numbers count dividers).
    divider = 0

    # one-call draft keeps the thread; per-slide pass fills gaps
    drafted: dict[int, dict[str, Any]] = {}
    #: Rest-of-deck view for a retold slide's rewrite.
    elsewhere: dict[int, str] = {}
    yield {"type": "step", "id": "draft", "label": "초안 작성 중", "status": "running"}
    try:
        draft_text, spent = await _complete(
            model,
            build_document_messages(
                SessionKind.slides,
                _DRAFT_PROMPT.format(
                    outline="\n".join(
                        f"{i + 1}. {slide['title']}  (layout: {slide['layout']})"
                        for i, slide in enumerate(slides)
                    ),
                    facts=_FRAME_RULE if frame else _facts_line(
                        request, [*(trusted_context or []), *(untrusted_context or [])]),
                    count="4~6" if density == "reading" else "3~4",
                    count_two="6~8" if density == "reading" else "4~6",
                    request=prompt_request(request, 1500),
                    tail=_FRAME_TAIL if frame else "",
                ),
                request=request,
                trusted_context=trusted_context,
                untrusted_context=untrusted_context,
                research_rule=research_rule,
                model=model,
            ),
            api_key,
            min(9000, 500 * len(slides) + 600),
        )
        usage["inputTokens"] += spent["inputTokens"]
        usage["outputTokens"] += spent["outputTokens"]
        usage_fields.add_cached(usage, spent)
        if word_fix.wanted(model_tier.group(model), draft_text):
            # a self-hosted writer's odd words: the judge names them, code swaps the safe ones
            draft_text, more = await word_fix.fix(
                draft_text, model=word_fix.checker(model, checker or model), complete=_complete,
                api_key=api_key, given="\n".join(
                    [request, *(trusted_context or []), *(untrusted_context or [])]))
            plan_rules.count(usage, more, planned_apart=bool(checker))
        # numbers a slide may use
        given = "\n".join([request, *(untrusted_context or []), *given_extra])
        # matched among the slides the draft was asked for (position, then title)
        drafted = _split_deck_draft(draft_text, slides, _facts_set(given), given)
        retold = _retold(slides, drafted)
        # approved slides all ship: retold ones rewritten, not dropped
        if retold:
            log.info("deck retold slides rewritten: %s", ",".join(str(i) for i in sorted(retold)))
            elsewhere = {
                i: "\n".join(
                    f"{slides[j]['title']}: {' / '.join(_drafted_text(row).splitlines())}"
                    for j, row in sorted(drafted.items()) if j != i and j not in retold
                )
                for i in retold
            }
            drafted = {i: row for i, row in drafted.items() if i not in retold}
        yield {"type": "step", "id": "draft", "label": "초안 작성 중", "status": "done"}
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        log.warning("deck draft failed, writing slide by slide: %s", exc)
        yield {"type": "step", "id": "draft", "label": "초안 작성 중", "status": "error"}

    density_rule = (
        "\n\nThis material is handed out and read without a presenter. Write so the "
        "tables, evidence and context can be understood within one slide, and do not hide "
        "the key explanation in notes only. Do not cram by shrinking the text; keep within "
        "the readable limits of the current layout."
        if density == "reading"
        else "\n\nThis material is explained by a presenter. Keep one key point per slide, "
        "prefer short phrases and wide margins, and put detailed explanation in notes."
    )

    def slide_prompt_for(index: int, slide: dict, said: str) -> str:
        template = _PROMPTS.get(slide["layout"], _BULLETS_PROMPT)
        return template.format(
            heading=slide["title"],
            outline=outline_text,
            written=said or "(none yet)",
            # prompts without `{count}` ignore it
            count=(
                ("6~8" if slide["layout"] == "two-column" else "4~6")
                if density == "reading"
                else ("4~6" if slide["layout"] == "two-column" else "2~4")
            ),
            request=prompt_request(request, 1500),
        ) + density_rule

    def slide_messages_for(index: int, slide: dict, said: str) -> list[dict]:
        return build_document_messages(
            SessionKind.slides,
            slide_prompt_for(index, slide, said),
            request=request,
            trusted_context=trusted_context,
            untrusted_context=untrusted_context,
            research_rule=research_rule,
            model=model,
        )

    echo_reasks = 0
    for index, slide in enumerate(slides):
        # position in `progress`, not label
        label = str(slide["title"])
        progress = {"current": index + 1, "total": len(slides)}

        if slide["layout"] in _STRUCTURAL:
            # from the outline, no model call
            if slide["layout"] == "section":
                divider += 1
                slide["number"] = f"{divider:02d}."
                # divider prints its own 「01」
                slide["title"] = unnumbered(str(slide.get("title") or ""))
                slide["body"] = ""
            elif slide["layout"] == "agenda":
                slide["bullets"] = _agenda_lines(slides)
                slide["body"] = ""
            else:
                slide["body"] = subtitle[:80]
            slide["notes"] = ""
            yield {
                "type": "step",
                "id": slide["id"],
                "label": label,
                "status": "done",
                "progress": progress,
            }
            yield {"type": "slide", "slide": auto_fit(slide), "done": True}
            continue

        yield {
            "type": "step",
            "id": slide["id"],
            "label": label,
            "status": "running",
            "progress": progress,
        }
        try:
            slide_messages: list[dict] | None = None
            if index in drafted:
                body, spent = (
                    json.dumps(drafted[index], ensure_ascii=False),
                    {"inputTokens": 0, "outputTokens": 0},
                )
            else:
                said = (
                    elsewhere[index][-3000:] if index in elsewhere
                    else "\n".join(written)[-3000:]
                )
                slide_messages = slide_messages_for(index, slide, said)
                body, spent = await _complete(model, slide_messages, api_key, 600)
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("deck slide %r failed: %s", slide["title"], exc)
            yield {
                "type": "step",
                "id": slide["id"],
                "label": label,
                "status": "error",
                "progress": progress,
            }
            # reset: no empty layout drawn
            if slide.get("layout") not in _STRUCTURAL:
                slide["layout"] = "bullets"
            slide["body"] = UNWRITTEN
            yield {"type": "slide", "slide": slide, "done": True}
            continue

        usage["inputTokens"] += spent["inputTokens"]
        usage["outputTokens"] += spent["outputTokens"]
        usage_fields.add_cached(usage, spent)

        # drawn after text: failed drawing keeps the slide
        if (drawing := wanted_figures.get(index)) is not None:
            yield {
                "type": "step",
                "id": f"fig{index}",
                "label": drawing.get("caption") or "이미지 생성 중",
                "status": "running",
                "progress": progress,
            }
            picture = await _draw(drawing, image_model, api_key)
            if picture is None:
                yield {
                    "type": "step",
                    "id": f"fig{index}",
                    "label": drawing.get("caption") or "그림",
                    "status": "error",
                    "progress": progress,
                }
            else:
                usage["inputTokens"] += picture.pop("_in", 0)
                usage["outputTokens"] += picture.pop("_out", 0)
                slide["image"] = picture
                yield {
                    "type": "step",
                    "id": f"fig{index}",
                    "label": drawing.get("caption") or "그림",
                    "status": "done",
                    "progress": progress,
                }
        data = _json_object(body)
        # same number check as draft path
        if index not in drafted:
            facts = _facts_set("\n".join([request, *(untrusted_context or []), *given_extra]))
            if data.get("metrics") and not _numbers_come_from(
                [str(m[0]) for m in data["metrics"] if isinstance(m, list) and m], facts
            ):
                data.pop("metrics", None)
                slide["layout"] = "bullets"
            if isinstance(data.get("chart"), dict) and not _numbers_come_from(
                [
                    str(v)
                    for series in (data["chart"].get("series") or [])
                    if isinstance(series, dict)
                    for v in (series.get("values") or [])
                ],
                facts,
            ):
                data.pop("chart", None)
                slide["layout"] = "bullets"
        raw_notes = data.get("notes")
        if isinstance(raw_notes, list):
            raw_notes = " ".join(str(n).strip() for n in raw_notes if str(n).strip())
        elif isinstance(raw_notes, dict):
            # object-shaped notes → their text
            raw_notes = _notes_in_json(json.dumps(raw_notes, ensure_ascii=False)) or ""
        notes = str(raw_notes or "").strip()
        if notes.startswith("{") and (inner := _notes_in_json(notes)):
            notes = inner

        if slide["layout"] in ("quote", "statement"):
            line = str(data.get("body") or "").strip().strip('"“”')
            if slide["layout"] == "statement" and (word := str(data.get("title") or "").strip()):
                # a few letters over stays whole; longer stops at a word
                slide["title"] = word if len(word) <= 28 else _cut_at_word(word, 24)
            if not line:
                slide["layout"] = "bullets"
                slide["bullets"] = _clean_bullets(data.get("bullets"))
            else:
                slide["body"] = line[:120]
        elif slide["layout"] == "chart":
            tables = [request, *(untrusted_context or []), *given_extra]
            # the figures come from the table, read by code; the model's chart is the fallback
            chart = code_chart(str(slide.get("title") or ""), tables) or _clean_chart(
                data.get("chart")) or chart_from_material(str(slide.get("title") or ""), tables)
            if chart:
                slide["chart"] = chart
            else:
                slide["layout"] = "bullets"
                slide["bullets"] = _clean_bullets(data.get("bullets")) or _bullets_from_notes(
                    data.get("notes")
                )
        elif slide["layout"] in ("metrics", "big-number"):
            if metrics := _clean_metrics(data.get("metrics")):
                slide["metrics"] = metrics[:1] if slide["layout"] == "big-number" else metrics
                if slide["layout"] == "big-number":
                    slide["body"] = " ".join(str(data.get("body") or "").split())[:90]
            else:
                slide["layout"] = "bullets"
                slide["bullets"] = _clean_bullets(data.get("bullets"))
        elif slide["layout"] == "closing":
            fill_closing(slide, data)
        elif slide["layout"] in _PAIRED:
            if pairs := _clean_pairs(data.get(slide["layout"]), slide["layout"]):
                slide[slide["layout"]] = pairs
            else:
                slide["layout"] = "bullets"
                slide["bullets"] = _clean_bullets(data.get("bullets"))
        elif slide["layout"] in slide_patterns.BY_NAME:
            _fill_pattern(slide, data)
        elif slide["layout"] == "table":
            rows = _rows_any(data, str(data.get("body") or ""))
            if rows and repeats_table(rows, [s.get("rows") for s in slides[:index]]):
                # the table an earlier slide shows: this slide says its own points instead
                log.info("deck slide %r repeated an earlier table", slide["title"])
                rows = []
            if rows:
                given = "\n".join([request, *(untrusted_context or []), *given_extra])
                slide["rows"] = dedupe_rows(ground_cells(rows, _facts_set(given), given))
            else:
                slide["layout"] = "bullets"
                slide["bullets"] = _clean_bullets(data.get("bullets"))
        else:
            slide["bullets"] = _clean_bullets(data.get("bullets"))

        if not has_content(slide):
            slide["bullets"] = _salvaged_bullets(data)
        if not has_content(slide) and slide_messages is not None:
            # one more ask when the answer had no usable content
            try:
                again, more = await _complete(
                    model,
                    [
                        *slide_messages,
                        {"role": "assistant", "content": body[:400]},
                        {
                            "role": "user",
                            "content": "The previous answer had no usable content. Write again "
                            "only one JSON object filling this slide's bullets (3~4) and notes.",
                        },
                    ],
                    api_key,
                    600,
                )
                usage["inputTokens"] += more["inputTokens"]
                usage["outputTokens"] += more["outputTokens"]
                usage_fields.add_cached(usage, more)
                parsed_again = _json_object(again)
                bullets = _clean_bullets(parsed_again.get("bullets")) or _salvaged_bullets(
                    parsed_again
                )
                if bullets:
                    slide["layout"] = "bullets"
                    slide["bullets"] = bullets
                    notes = notes or str(parsed_again.get("notes") or "").strip()
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
                log.warning("deck slide %r second ask failed: %s", slide["title"], exc)
        if not has_content(slide):
            # UNWRITTEN (shown, not exported), reset to bullets
            if slide.get("layout") not in _STRUCTURAL:
                slide["layout"] = "bullets"
            slide["body"] = UNWRITTEN

        if notes:
            notes = notes_only_given(notes_without_echo(
                notes_without_prompt(notes, ask_lines(request)), slide), slide, request)
        if slide.get("layout") not in _STRUCTURAL:
            # notes under two sentences: re-ask once (per-deck budget)
            if _sentence_count(notes) < _NOTE_SENTENCES and echo_reasks < 4:
                echo_reasks += 1
                # what a re-asked note must not read back: the prompt's own lines and the
                # request's ask lines (not its data lines, whose facts a note may say)
                asked_for = _NOTES_PROMPT.format(
                    heading="", shown="", neighbours="", language="",
                    request=ask_lines(request))
                try:
                    said, more = await _complete(
                        model,
                        build_document_messages(
                            SessionKind.slides,
                            _NOTES_PROMPT.format(
                                heading=slide["title"], shown=_slide_lines_text(slide),
                                neighbours=notes_neighbours(slides, index),
                                request=request[:1200],
                                language=(
                                    "English" if deck_language(slides) == "en" else "Korean"),
                            )
                            + (
                                "\n\nThe request made 「적어 준 것만」 a condition. Say it only "
                                "in words found on the screen and in the request, and add "
                                "nothing new such as facts, advice or sanctions."
                                if _ONLY_GIVEN.search(request or "")
                                else ""
                            ),
                            request=request,
                            trusted_context=trusted_context,
                            untrusted_context=untrusted_context,
                            research_rule=research_rule,
                            model=model,
                        ),
                        api_key,
                        400,
                    )
                except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
                    log.info("notes re-ask for %r failed: %s", slide["title"], exc)
                else:
                    usage["inputTokens"] += more["inputTokens"]
                    usage["outputTokens"] += more["outputTokens"]
                    usage_fields.add_cached(usage, more)
                    plain = notes_without_prompt(_plain_notes(said), asked_for)
                    if deck_language(slides) != "en":
                        plain = _korean_sentences(plain)
                    added = notes_only_given(notes_without_echo(plain, slide), slide, request)
                    if not added and not notes and _ONLY_GIVEN.search(request or ""):
                        added = notes_only_given(plain, slide, request)
                    notes = _join_notes(notes, added)
        if notes:
            given_text = "\n".join([request, *(untrusted_context or []), *given_extra])
            notes = notes_grounded(notes, _facts_set(given_text), given_text)
            slide["notes"] = notes[:800]

        summary = (
            " / ".join(slide.get("bullets") or [])
            or " / ".join(f"{v} {n}" for v, n in (slide.get("metrics") or []))
            or " / ".join((slide.get("chart") or {}).get("categories") or [])
            or " / ".join(" ".join(row) for row in (slide.get("rows") or []))
            or slide.get("body")
            or ""
        )
        written.append(f"{slide['title']}: {summary}")
        yield {
            "type": "step",
            "id": slide["id"],
            "label": label,
            "status": "done",
            "progress": progress,
        }
        yield {"type": "slide", "slide": auto_fit(slide), "done": True}

    # deck's own figures, planned on written slides; approved pictures kept
    async for event in _draw_figures(
        slides,
        accent=accent,
        request=request,
        model=model,
        api_key=api_key,
        usage=usage,
        wrap=lambda prompt: build_document_messages(
            SessionKind.slides,
            prompt,
            request=request,
            trusted_context=trusted_context,
            untrusted_context=untrusted_context,
            research_rule=research_rule,
        ),
    ):
        yield event
    # its own pictures too, when asked and an image model is served inside the data boundary
    if auto_image_model and illustrations.wanted(request):
        async for event in _draw_pictures(
            slides,
            image_model=auto_image_model,
            request=request,
            model=model,
            api_key=api_key,
            usage=usage,
            wrap=lambda prompt: build_document_messages(
                SessionKind.slides,
                prompt,
                request=request,
                trusted_context=trusted_context,
                untrusted_context=untrusted_context,
                research_rule=research_rule,
            ),
        ):
            yield event

    if (wanted := requested_slides(request)) and len(slides) != wanted:
        log.warning(
            "deck written with %d slides against a requested %d: %s",
            len(slides), wanted, " · ".join(str(s.get("title") or "") for s in slides),
        )
    # the writer's internal text off first, so emptied notes are filled below
    internal = set(strip_internal_text(slides))
    # charts read from the material's tables by code (never the model's figures)
    placed_charts = place_code_charts(
        slides, request, [request, *(untrusted_context or []), *given_extra])
    if placed_charts:
        log.info("deck charts set from the material's tables: %s", placed_charts)
    internal |= set(placed_charts)
    # dropped request numbers restored onto a related slide
    touched = internal | (
        set(restate_missing_facts(slides, request))
        | set(keep_listed_items(slides, request))
        | set(fill_csv_categories(slides, list(untrusted_context or []), request))
        | set(shape_patterns(slides, request))
        | set(fill_missing_notes(slides, request, title=title, subtitle=subtitle))
    )
    given_text = "\n".join([request, *(untrusted_context or []), *given_extra])
    touched |= set(mend_mixed_script(slides, given_text))
    touched |= set(strip_json_residue(slides))
    touched |= set(mend_scaled_numbers(slides, given_text))
    touched |= set(end_without_next(slides))
    touched |= set(unwrap_known_values(slides, given_text))
    # a timeline asked for the whole schedule keeps every dated item listed (request or material)
    from app.services.context import instruction_part as _instruction
    for index, slide in enumerate(slides):
        kept = keep_listed_dates(
            slide, _instruction(request or ""), "\n".join(untrusted_context or []))
        if kept is not slide:
            slides[index] = kept
            touched.add(index)
    # placeholders or name-only parts rewritten once
    needs = requested_contents(slides, request)
    for index, slide in enumerate(slides):
        if len(blanks := template_blanks(slide)) >= TEMPLATE_BLANKS:
            # a comparison left as its template (「[장점]」 「[단점]」 cells)
            needs.setdefault(index, (
                "This slide still holds template blanks: "
                + ", ".join(dict.fromkeys(blanks))
                + ". Fill each from this slide's own words, the other slides and the material "
                "(an abstract's method, results and limits answer 구조·장점·단점). Leave a "
                "bracket only for a name, date or amount the material does not have."))
    # given-up or empty slides retried once
    for index, slide in enumerate(slides):
        if unshippable(slide):
            needs[index] = (
                f"This slide (「{slide.get('title') or ''}」) has not been written yet. Find what "
                "its title speaks of in the material and fill the screen text and the speaker "
                "notes. If the material lacks it, list the items to confirm."
            )
    for index, slide in enumerate(slides):
        words = "\n".join(quality_gate._strings({k: v for k, v in slide.items() if k != "image"}))
        if clash := key_figures.conflicts(words, settled or []):
            piece, figure, _ = clash[0]
            needs.setdefault(index, (
                f"「{figure.name}」 has the settled value {figure.value}, but this slide wrote "
                f"it differently as 「{piece[:80]}」. Correct it to the settled value and align "
                "the figures computed from it."
            ))
    # material runs (1~3차시, M1~M6) kept whole
    material = "\n".join([request, *(untrusted_context or []), *given_extra])
    written = "\n".join("\n".join(quality_gate._strings({k: v for k, v in sl.items()
                                                          if k != "image"})) for sl in slides)
    for kind, missing in quality_gate.missing_sequence(material, written):
        where = next((i for i in range(len(slides) - 1, -1, -1)
                      if re.search(r"로드맵|일정|단계|계획|차시|흐름|순서",
                                   str(slides[i].get("title") or ""))), None)
        if where is not None:
            needs.setdefault(where, (
                f"Of the {kind} sequence in the material, {', '.join(missing)} is missing from "
                "the deck. Put the material's sequence on this slide in full — if space runs "
                "short, shorten the items."))
    deck_words = ["\n".join(quality_gate._strings({k: v for k, v in sl.items() if k != "image"}))
                  for sl in slides]
    for sentence, name, written, usual in quality_gate.scaled_metric_slips(
            "\n".join([material, *deck_words])):
        where = next((i for i, w in enumerate(deck_words) if sentence in w), None)
        if where is not None:
            needs.setdefault(where, (
                f"「{name}」 is written as {usual:,.0f} in the material and on other slides, but "
                f"this slide wrote {written:,.0f}, a different order of magnitude. If the basis "
                f"is the same, correct it to {usual:,.0f}."))
    for index, slide in enumerate(slides):
        title = str(slide.get("title") or "")
        rest = "".join(quality_gate._strings({k: v for k, v in slide.items()
                                              if k not in ("image", "id", "title", "notes",
                                                           "layout", "accent")}))
        if (str(slide.get("layout") or "") not in ("section", "title", "agenda", "divider")
                and re.search(r"시사점|요약|결론|제언|마무리|핵심\s?(?:정리|메시지)", title)
                and len(re.sub(r"\s|감사합니다|질문|Q\s?&\s?A|[.!]", "", rest)) < 6):
            needs.setdefault(index, (
                f"This slide (「{title}」) has no content on the screen. Pick the key points its "
                "title names from the earlier slides and fill the screen with about 3 short "
                "items."))
    for index in foreign_slides(slides, request):
        needs.setdefault(index, (
            "This slide was written in another language. Rewrite the same content in Korean — "
            "the title, the screen text and the speaker notes alike. Keep only proper nouns, "
            "abbreviations and units as they were."))
    for index, lines in long_bullets(slides).items():
        needs.setdefault(index, (
            "Some items on this slide run past two rows on screen: "
            + " / ".join(f"「{line}」" for line in lines[:3])
            + ". Rewrite every item as a short phrase within 40 characters — one point per item, "
            "no sentence endings — and move the explanation into the speaker notes. Keep every "
            "fact, term and number."))
    for index, slide in enumerate(slides):
        if any(f["code"] == "placeholder" for f in quality_gate.deck_findings([slide])):
            needs[index] = ("Remove the placeholder text (「(여기에 …)」 and the like) and fill "
                            "its place with real content — for a quiz, the questions and options, "
                            "and the answers and explanations too. Do not invent names, dates "
                            "or amounts the material does not have: write the item so it holds "
                            "without them.")
    # a slide planned as a comparison table that came out without value rows (a header
    # alone, or its names as bullets) is written once more as a table
    as_table: set[str] = set()
    for index, slide in enumerate(slides):
        planned = plan[index] if index < len(plan) else {}
        was_table = (planned.get("layout") == "table"
                     and planned.get("title") == slide.get("title")
                     and slide.get("layout") == "bullets")
        if ((was_table or slide.get("layout") == "table") and not table_values(slide)
                and not unshippable(slide)):
            as_table.add(str(slide.get("id")))
            needs.setdefault(index, (
                "This slide is a comparison table, but it came out without value rows — only "
                "the names of what it compares. Write it as one table: the first row is the "
                "header, every other row gives one item's values, taken from the earlier "
                "slides and the computed values. Copy the numbers; never make one up."))
    # a number slide whose every value is a blank (「[금액]」) shows a bracket large and little
    # else: written once more as bullets
    as_bullets: set[str] = set()
    for index, slide in enumerate(slides):
        if blank_numbers(slide):
            as_bullets.add(str(slide.get("id")))
            needs.setdefault(index, (
                "This slide shows a blank (「[금액]」 and the like) as its big number or key "
                "phrase; a blank is not a figure. Write the slide as bullets instead, with a "
                "title that names its subject (「예산과 일정」): 3~4 short items taken from the "
                "material and the earlier slides, the blank kept as it is in one item (「총 "
                "예산: [금액]」). Do not invent an amount."))
    # the slides to rewrite, put in the shape their rewrite asks first
    table_asks: set[int] = set()
    as_found = {i: slides[i] for i in needs}
    for index in sorted(needs):
        slide = slides[index]
        if str(slide.get("id")) in as_table:
            slides[index] = {**slide, "layout": "table"}
            table_asks.add(index)
        if str(slide.get("id")) in as_bullets:
            slide = {k: v for k, v in slide.items() if k not in ("metrics", "body")}
            slides[index] = {**slide, "layout": "bullets"}
    for index in sorted(needs):
        table_ask = index in table_asks
        # a table that comes back without values leaves the slide as it was found
        slide = as_found[index] if table_ask else slides[index]
        try:
            fixed, spent = await rewrite_slide(
                request=request, slides=slides, target_id=str(slide.get("id")),
                model=model, api_key=api_key, material=[*(untrusted_context or []), *given_extra],
                note=needs[index],
            )
        except Exception as exc:  # noqa: BLE001 — the slide stands, the gate reports it
            log.info("slide %s not rewritten for %r: %s", index + 1, needs[index][:30], exc)
            spent = getattr(exc, "usage", None) or {}
            usage["inputTokens"] += spent.get("inputTokens", 0)
            usage["outputTokens"] += spent.get("outputTokens", 0)
            usage_fields.add_cached(usage, spent)
            slides[index] = slide
            continue
        usage["inputTokens"] += spent.get("inputTokens", 0)
        usage["outputTokens"] += spent.get("outputTokens", 0)
        usage_fields.add_cached(usage, spent)
        if table_ask:
            # the table or nothing: the slide as it was when no value row came back
            slides[index] = ({**fixed, "id": slide.get("id")} if table_values(fixed) else slide)
            touched.add(index)
            continue
        slides[index] = {**slide, **fixed, "id": slide.get("id")}
        touched.add(index)
    # settled figure restored in a formula, product redone
    for index, slide in enumerate(slides):
        mended = {
            k: (v if k in ("image", "id") or not settled else _mend_operands(v, settled))
            for k, v in slide.items()
        }
        if mended != slide:
            slides[index] = mended
            touched.add(index)
    if needs or settled:
        # rewritten slides get the same mends
        vocabulary = "\n".join([request, *(untrusted_context or []), *given_extra])
        touched |= set(mend_mixed_script(slides, vocabulary))
        touched |= set(strip_json_residue(slides))
        touched |= set(mend_scaled_numbers(slides, vocabulary))
    # still-long lines cut, full text in notes
    touched |= set(fit_long_bullets(slides))
    # rewritten slides and late fills (a bullet added under the stand-in) cleaned again
    touched |= set(strip_internal_text(slides))
    # notes a broken-off sentence left empty say the slide's own words
    touched |= set(fill_missing_notes(slides, request, title=title, subtitle=subtitle))
    # numbers naming computed values take those values
    recomputed: list[str] = []
    if computed:
        mended_calc, recomputed = calc_check.check_slides(slides, computed)
        touched |= set(mended_calc)
        if recomputed:
            log.warning("deck values set back to the computed ones: %s", recomputed[:12])
    for index in sorted(touched):
        yield {"type": "slide", "slide": auto_fit(slides[index]), "done": True}
    # a rewrite above may have redrawn a chart from the model's figures: the table's stand
    for index in place_code_charts(
            slides, request, [request, *(untrusted_context or []), *given_extra]):
        touched.add(index)
        yield {"type": "slide", "slide": auto_fit(slides[index]), "done": True}
    before = list(slides)
    if computed and (charts := place_gantt_charts(slides, request,
                                                  room=gantt_room(request, slides))):
        log.info("deck Gantt charts set from the computed schedules: %d", charts)
    # never shipped: a slide still empty or holding internal text after its one rewrite
    gone = [(i, s) for i, s in enumerate(slides) if unshippable(s)]
    if gone and len(gone) < len(slides):
        slides[:] = [s for s in slides if not unshippable(s)]
        names = ", ".join(f"「{s.get('title') or i + 1}」" for i, s in gone)
        log.warning("deck slides dropped unwritten: %s", names)
        yield {"type": "step", "id": "dropped", "status": "error",
               "label": f"내용을 작성하지 못한 장 {len(gone)}개를 제외했습니다",
               "detail": f"다시 작성해도 내용이 비어 있거나 올바르지 않아 제외한 장: {names}"}
    if [id(s) for s in slides] != [id(s) for s in before]:
        refresh_agenda(slides, before)
    findings = quality_gate.deck_findings(slides)
    findings += [{"code": "long_line", "where": f"{i + 1}장", "detail": lines[0][:160]}
                 for i, lines in long_bullets(slides).items()]
    findings += [{"code": "table_without_values",
                  "where": f"{i + 1}장 {str(s.get('title') or '')[:30]}", "detail": ""}
                 for i, s in enumerate(slides)
                 if str(s.get("id")) in as_table and s.get("layout") != "table"]
    if findings:
        log.warning("deck quality findings: %s", [(f["code"], f["where"]) for f in findings][:12])
    # bracket blanks (「[담당자]」): gaps, not defects
    blanks, named = placeholders.summary(
        s for slide in slides for s in quality_gate._strings(
            {k: v for k, v in slide.items() if k not in ("image", "diagram")}))
    quality_detail = "\n".join(filter(None, [
        f"채울 빈칸: {named}" if blanks else "",
        ("계산한 값으로 수정: " + "; ".join(recomputed[:12])) if recomputed else "",
    ]))
    yield {
        "type": "step", "id": "quality",
        "label": ("품질 점검: 문제 없음" if not findings else f"품질 점검 {len(findings)}건")
        + (f" · 계산 값 {len(recomputed)}곳 수정" if recomputed else "")
        + (f" · 빈칸 {blanks}개" if blanks else ""),
        "status": "done" if not findings else "error",
        **({"detail": quality_detail} if quality_detail else {}),
    }
    log.info("deck written: %d slides (asked %s)", len(slides), requested_slides(request))
    yield {"type": "deck", "slides": harmonize(slides)}
    yield {"type": "usage", **usage}
