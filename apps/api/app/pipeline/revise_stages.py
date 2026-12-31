"""Revision stages: route, widen, rewrite, consistency over the document on screen."""

from __future__ import annotations

import datetime as dt
import logging
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

from app.core import logs
from app.pipeline import registry
from app.pipeline.bundle import Bundle, Document, Material, Part, Plan, Request
from app.pipeline.stage import Base, Context, Stop
from app.services import (
    consistency,
    doc_formats,
    internal_words,
    output_language,
    revise,
    revised_tables,
    richtext,
    units,
    usage_fields,
    weekdays,
)
from app.services import deck as deck_service

log = logging.getLogger("app.routers.sessions")


def _report():
    from app.services import report

    return report


def _names(bundle: Bundle) -> list[str]:
    key = "title" if bundle.request.is_deck else "heading"
    return [str(p.get(key) or "") for p in bundle.document.sections]


def _part_event(part: dict, is_deck: bool) -> dict:
    return ({"type": "slide", "slide": part, "done": True} if is_deck else {
        "type": "section", "sectionId": part.get("id"), "heading": part.get("heading"),
        "content": part.get("content"), "done": True,
    })


def _stopped(bundle: Bundle, text: str = "", *, error: str = "") -> list[dict]:
    """Events for an early-ending revision: message, usage, done."""
    events = []
    if text:
        events.append({"type": "delta", "text": text})
    if error:
        events.append({"type": "error", "message": error})
    events.append({"type": "usage", **bundle.usage, "credits": 0})
    events.append({"type": "done"})
    return events


def _listed(names: list[str], closed: str, opened: str) -> str:
    """「표 5, 그림 3은」: names joined, the particle after the last read aloud."""
    return ", ".join(names) + revise._particle(names[-1] if names else "", closed, opened)


def _typed(bundle: Bundle) -> str:
    """The instruction as the rewrite reads it: minus what route did by hand (a title)."""
    plan = bundle.plan.revision
    return (plan.typed if plan is not None and plan.typed else "") or bundle.request.instruction


def _tidy_tables(bundle: Bundle) -> list[dict]:
    """Section events for parts the table tidy changed: one copy of each table (the revised
    part's), captions over tables, 〔표〕 resolved, block tokens gone."""
    if bundle.request.is_deck:
        return []
    parts = bundle.document.sections
    plan = bundle.plan.revision
    targets = set(plan.targets) if plan is not None else set()
    rank = {i: 2 if i in targets else 1 for i in bundle.plan.order}
    before = [str(p.get("content") or "") for p in parts]
    report = _report()
    unfenced = [p if str(p.get("format") or "markdown") != "markdown"
                else {**p, "content": report.markup.unfence_pictures(str(p.get("content") or ""))}
                for p in parts]
    tidied = report.captions.caption_figures_and_tables(revised_tables.tidy(
        unfenced, rank, bundle.document.original))
    if [str(p.get("content") or "") for p in tidied] == before:
        return []
    bundle.document.sections = tidied
    return [_part_event(part, False) for i, part in enumerate(tidied)
            if str(part.get("content") or "") != before[i]]


def strings(value: Any) -> list[str]:
    """All strings inside a slide."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


def _policy_marked(body: str, request: str, material: list[str], data: dict) -> str:
    """`body` with 「(확인 필요)」 on what states a limit, approval, rule or weekday no
    material does."""
    from app.services import stated_days, stated_policy

    given = "\n".join([request, *material])
    quotes = "\n".join(str(src.get("quote") or "") for src in data.get("sources") or [])
    for piece in stated_policy.pieces(body):
        if said := (stated_policy.untraced(piece, given, quotes)
                    or stated_days.untraced(piece, given,
                                            stated_days.context_of("", body, piece))):
            body = stated_policy.mark(body, piece, said)
    return body


def _figures_marked(body: str, request: str, material: list[str], data: dict,
                    original: list[str]) -> str:
    """`body` with 「(확인 필요)」 on a percentage, and with no figures in the material a sum of
    money, that neither the document before the edit nor the request, material or sources
    give or work out, and on a count of whole things with a fraction none states."""
    report = _report()
    quotes = [str(src.get("quote") or "") for src in data.get("sources") or []]
    evidence = [request, *material, *quotes, *original]
    if not deck_service.layouts.has_numbers(request, material):
        body = report.numbers._without_invented_money(body, evidence)
    body = report.numbers._without_fractional_counts(body, evidence)
    return report.numbers._without_invented_percents(body, evidence)


class Route(Base):
    """Revision target: swaps and term replacements by hand; else the planner."""

    name = "revise-route"
    kind = "model"
    reads = ("request", "document.sections", "document.data", "plan.title")
    writes = ("document.sections", "plan.title", "plan.revision", "document.changed",
              "document.by_hand", "document.data")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req, doc = _report(), bundle.request, bundle.document
        is_deck, instruction, parts = req.is_deck, req.instruction, doc.sections
        names = _names(bundle)
        plan = bundle.plan.revision
        # the document as loaded: tables it had are no copies this edit made
        doc.original = [str(p.get("content") or "") for p in parts]
        if revise.asks_question(instruction):
            # a question about the document or conversation: answered, nothing rewritten
            yield {"type": "step", "id": "route", "label": "질문에 답변하는 중",
                   "status": "running"}
            try:
                answer, used = await answer_about(bundle, names)
            except Exception as exc:  # noqa: BLE001 — said, not a crash
                log.info("document question failed: %s", logs.safe(exc))
                answer, used = "", {"inputTokens": 0, "outputTokens": 0}
            bundle.usage["inputTokens"] += int(used.get("inputTokens", 0))
            bundle.usage["outputTokens"] += int(used.get("outputTokens", 0))
            yield {"type": "step", "id": "route", "label": "질문에 답변함", "status": "done"}
            english = output_language.typed_in_english(instruction)
            for event in _stopped(bundle, answer or (
                    "Couldn't answer from the document. Ask again in a moment."
                    if english else "문서를 읽고 답변하지 못했습니다. 잠시 뒤 다시 질문하세요.")):
                yield event
            raise Stop("a question")
        changed = 0
        typed = instruction
        if accent := revise.theme_accent(instruction):
            # a theme's colour: the document's design, by hand; no slide or section rewritten
            doc.data = {**doc.data, "design": {**dict(doc.data.get("design") or {}),
                                               "accent": accent}}
            yield {"type": "step", "id": "route", "status": "done",
                   "label": f"강조색 변경: {accent}"}
            if is_deck:
                # a slide that carries its own accent takes the new one
                parts = [{**p, "accent": accent} if p.get("accent") else p for p in parts]
                for part in parts:
                    yield _part_event(part, is_deck)
            doc.sections, doc.by_hand, doc.changed = parts, True, 1
            bundle.plan.revision = revise.Plan(scope="parts", targets=[],
                                               note=f"강조색 → {accent}")
            return
        head = dict(doc.data.get("titleBlock") or {}) if not is_deck else {}
        filled = revise.title_block_fields(instruction, head.get("fields") or [])
        if filled:
            # the document's head (작성일, 작성 부서, 작성자 …), by hand: no part rewritten
            head["fields"] = [[name, filled.get(str(name), value)]
                              for name, value, *_ in head.get("fields") or []]
            doc.data = {**doc.data, "titleBlock": head}
            yield {"type": "step", "id": "route", "status": "done",
                   "label": "문서 상단 정보 입력: "
                   + ", ".join(f"{k} {v}" for k, v in filled.items())}
            doc.sections, doc.by_hand, doc.changed = parts, True, len(filled)
            bundle.plan.revision = revise.Plan(
                scope="parts", targets=[],
                note=", ".join(f"{k} → {v}" for k, v in filled.items()))
            return
        rename = None if is_deck else revise.title_rename(instruction, names)
        if rename is not None and rename[1] is None:
            # the document's title, by hand; the rest of the sentence goes on without it
            bundle.plan.title = rename[0]
            typed = revise.without_title_clause(instruction)
            yield {"type": "step", "id": "route", "status": "done",
                   "label": f"제목 변경 중: {rename[0]}"}
            changed = 1
            if not typed:
                plan = revise.Plan(scope="parts", targets=[], note=f"제목 → {rename[0]}")
        swap = revise.term_swap(typed) if typed else None
        reorder = revise.order_swap(typed, names) if swap is None and typed else None
        move = (revise.part_move(typed, names) if swap is None and reorder is None and typed
                else None)
        if move is not None:
            # manual move: no rewrite, nothing else moves
            moving, after = move
            where = "맨 앞" if after < 0 else f"{names[after]} 뒤"
            parts = revise.moved(parts, moving, after)
            yield {"type": "step", "id": "route", "status": "done",
                   "label": f"이동 중: {names[moving]} → {where}"}
            for part in parts:
                yield _part_event(part, is_deck)
            plan = revise.Plan(scope="parts", targets=[], note=f"{names[moving]} → {where}")
            changed = 1
            reorder = move
        elif reorder is not None:
            # swap by hand: model would redraw the deck (and add a 목차)
            first, second = reorder
            parts[first], parts[second] = parts[second], parts[first]
            if not is_deck:
                # conclusion moved to front: no re-listing
                parts = report.echo.trim_leading_conclusion(parts)
            yield {"type": "step", "id": "route", "status": "done",
                   "label": f"순서 변경 중: {names[first]} ↔ {names[second]}"}
            for part in parts:
                yield _part_event(part, is_deck)
            plan = revise.Plan(scope="parts", targets=[],
                               note=f"{names[first]} ↔ {names[second]}")
            changed = 2
        elif swap is not None:
            # term swap by hand: exact, instant, nothing else moves
            old_term, new_term = swap
            parts, hits = revise.replace_term(parts, old_term, new_term)
            bundle.plan.title, title_hits = revise.replace_term(bundle.plan.title, old_term,
                                                                new_term)
            hits += title_hits
            yield {"type": "step", "id": "route",
                   "label": f"용어 변경 중: {old_term} → {new_term}",
                   "status": "done" if hits else "error"}
            if not hits:
                doc.sections = parts
                for event in _stopped(bundle, f"문서에서 찾지 못했습니다: 「{old_term}」"):
                    yield event
                raise Stop("term not found")
            for part in parts:
                yield _part_event(part, is_deck)
            plan = revise.Plan(scope="parts", targets=[], note=f"{old_term} → {new_term}")
            changed += hits
        elif typed:
            yield {"type": "step", "id": "route", "label": "수정할 내용 확인 중",
                   "status": "running"}
        removals = (revise.numbered_removals(typed) if typed and not is_deck and swap is None
                    and reorder is None else [])
        if removals:
            # 「표 2와 그림 1은 빼고」: those blocks and the prose citing them, by hand
            before = [str(p.get("content") or "") for p in parts]
            parts, taken, absent = revise.drop_numbered(parts, removals)
            doc.removed += taken
            doc.missed += absent
            for name in taken:
                # 「2절의 표 2」: the part it left, for the rewrite of the same edit
                at, _, what = name.partition("절의 ")
                part_id = str(parts[int(at) - 1].get("id") or "")
                doc.emptied.setdefault(part_id, []).append(what)
            changed += len(taken)
            rest = revise.without_numbered_removals(typed)
            yield {"type": "step", "id": "route", "status": "done" if taken else "error",
                   "label": "제거 중: " + ", ".join(f"{k} {n}" for k, n in removals)}
            for i, part in enumerate(parts):
                if str(part.get("content") or "") != before[i]:
                    yield _part_event(part, False)
            if not changed and not rest:
                doc.sections = parts
                for event in _stopped(bundle, f"요청한 {_listed(absent, '은', '는')} 문서에서 "
                                              "찾지 못해 변경한 내용이 없습니다."):
                    yield event
                raise Stop("nothing numbered to remove")
            if rest != typed:
                if plan is not None:
                    # the planner read the whole sentence; the rest is planned again
                    bundle.usage["inputTokens"] += plan.usage["inputTokens"]
                    bundle.usage["outputTokens"] += plan.usage["outputTokens"]
                    usage_fields.add_cached(bundle.usage, plan.usage)
                typed = rest
                plan = None if typed else revise.Plan(scope="parts", targets=[], note=", ".join(
                    taken))
                if typed and (asks := revise.section_asks(
                        typed, names, [str(p.get("content") or "") for p in parts])):
                    plan = revise.Plan(scope="parts", targets=sorted(asks[0]), note=typed,
                                       clauses=asks[0], summary=asks[1])
        visual = (is_deck and swap is None and reorder is None
                  and not (plan is not None and (plan.inserts or plan.restructures))
                  and (revise.only_removes_picture(typed) or revise.only_removes_chart(typed)))
        if visual:
            # 「그림 빼줘」 / 「차트 빼줘」: the slides that carry one, by hand, whatever the
            # planner guessed
            chart = revise.only_removes_chart(typed)
            named = revise.named_slides(typed)
            within = [i for i in range(len(parts)) if not named or i + 1 in named]
            carrying = [i for i in within if (deck_service.losses.chart_of(parts[i]) if chart
                                              else deck_service.losses.picture_of(parts[i]))]
            if not carrying:
                where = ("·".join(f"{n}장" for n in sorted(named)) + "에는" if named
                         else "슬라이드에")
                said = (f"{where} 제거할 {'차트가' if chart else '이미지가'} 없어 "
                        "변경한 내용이 없습니다.")
                charts = (
                    [] if chart else [i for i in within if deck_service.losses.chart_of(parts[i])]
                )
                if charts:
                    # a chart may be what 「그림」 means: asked, not guessed
                    said += (" 차트는 " + ", ".join(
                        f"{i + 1}장 「{parts[i].get('title') or ''}」" for i in charts)
                        + f"에 있습니다. 차트를 제거하려면 「{charts[0] + 1}장 차트 빼줘」처럼 "
                        "입력하세요.")
                yield {"type": "step", "id": "route", "status": "done",
                       "label": "제거할 차트 없음" if chart else "제거할 이미지 없음"}
                for event in _stopped(bundle, said):
                    yield event
                raise Stop("nothing to remove")
            if plan is not None:
                bundle.usage["inputTokens"] += plan.usage["inputTokens"]
                bundle.usage["outputTokens"] += plan.usage["outputTokens"]
                usage_fields.add_cached(bundle.usage, plan.usage)
            plan = revise.Plan(scope="parts", targets=carrying, note=typed)
        plan = plan or await revise.plan(
            message=typed, title=bundle.plan.title, parts=names,
            model=req.outline_model or req.model, api_key=req.api_key,
        )
        if typed != instruction:
            plan.typed = typed
        if typed and swap is None and reorder is None and not is_deck:
            # a table edit goes where that table is, whatever the planner guessed
            plan = revise.table_target(plan, names, [str(p.get("content") or "") for p in parts],
                                       typed)
            asks = (revise.section_asks(typed, names, [str(p.get("content") or "") for p in parts])
                    if plan.scope in ("parts", "whole") else None)
            if asks is not None:
                # every ask names its part: those parts only, each with its own asks
                plan = revise.Plan(scope="parts", targets=sorted(asks[0]), note=plan.note,
                                   usage=plan.usage, typed=plan.typed, clauses=asks[0],
                                   summary=asks[1])
        bundle.usage["inputTokens"] += plan.usage["inputTokens"]
        bundle.usage["outputTokens"] += plan.usage["outputTokens"]
        usage_fields.add_cached(bundle.usage, plan.usage)
        if plan.inserts:
            # new parts written one by one and slotted in
            position = plan.after + 1
            for offset, name in enumerate(plan.names):
                if is_deck:
                    neighbour = parts[min(max(position - 1, 0), len(parts) - 1)]
                    parts.insert(position + offset, {
                        "id": f"sl{position + offset}_{uuid.uuid4().hex[:6]}",
                        "title": name,
                        "layout": deck_service.layouts.requested_layout(instruction)
                        or deck_service.layouts.requested_layout(plan.note)
                        or "bullets",
                        "accent": neighbour.get("accent"),
                    })
                else:
                    parts.insert(position + offset, {
                        "id": uuid.uuid4().hex,
                        "heading": name,
                        "content": "",
                        "format": "markdown",
                        "status": "done",
                    })
            plan = revise.Plan(
                scope="parts",
                targets=list(range(position, position + len(plan.names))),
                note=plan.note,
                usage=plan.usage,
                typed=plan.typed,
            )
        doc.sections = parts
        by_hand = swap is not None or reorder is not None or not typed
        doc.by_hand, bundle.plan.revision = by_hand, plan
        if not by_hand and plan.scope == "ask":
            # an outline reading of words that ask no change: nothing done, asked what to change
            yield {"type": "step", "id": "route", "label": "수정할 곳 질문", "status": "done"}
            english = output_language.typed_in_english(instruction)
            example = "3장을 표로 바꿔줘" if is_deck else "2절을 두 문장으로 줄여줘"
            sample = "Make slide 3 a table" if is_deck else "Shorten section 2"
            for event in _stopped(bundle, (
                    "No changes were made. Say which part to change and how. Example: "
                    f"“{sample}”"
                    if english else "변경한 내용이 없습니다. 수정할 부분과 방법을 입력하세요. "
                    f"예: 「{example}」")):
                yield event
            raise Stop("what to change")
        if not by_hand and not plan.revises:
            # new-document request: said, not acted on
            yield {"type": "step", "id": "route", "label": "새 문서 요청", "status": "done"}
            for event in _stopped(bundle, "현재 문서를 수정하는 요청으로 보이지 않습니다. "
                                          "새 문서를 만들려면 「새로 써 줘」라고 입력하세요."):
                yield event
            raise Stop("not a revision")
        if not by_hand:
            yield {"type": "step", "id": "route", "label": revise.label(plan, _names(bundle)),
                   "status": "done"}
        doc.changed = changed


class Widen(Base):
    """Changed fact revised wherever it's stated or relied on; pre-pass rerun for settled values."""

    name = "revise-widen"
    kind = "model"
    reads = ("request", "document", "material.parts", "plan.revision")
    writes = ("plan.order", "plan.widened", "computed.prepass")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req, doc = _report(), bundle.request, bundle.document
        plan = bundle.plan.revision
        bundle.plan.order = list(plan.targets)
        typed = _typed(bundle)
        if plan.clauses:
            # asks that each name their part: only one stating a new value reaches others
            typed = " ".join(c for asks in plan.clauses.values() for c in asks
                             if consistency._STATED_VALUE.search(c) and not revise.rewords(c))
        if doc.by_hand or req.is_deck or not consistency.changes_content(typed):
            return
        names = _names(bundle)
        widened = consistency.dependents(
            typed, names, [str(p.get("content") or "") for p in doc.sections],
            bundle.plan.order)
        bundle.plan.widened = widened
        bundle.plan.order += widened
        given = "\n\n".join(
            x for x in (report.writing._request_material(req.text), *bundle.material.document)
            if x.strip())
        pre = await consistency.settle_again(
            bundle.spec.format_id, req.text, req.instruction, given, model=req.model,
            api_key=req.api_key)
        bundle.computed.prepass = pre
        if pre is not None and pre.runs:
            ran = [r["skill"] for r in pre.runs if not r.get("skipped")]
            yield {
                "type": "step", "id": "prepass", "status": "done",
                "label": "사전 계산(수정 반영): " + ", ".join(dict.fromkeys(ran)) if ran
                else "사전 계산(수정 반영) 해당 없음",
                "detail": " · ".join(f"{r['skill']}: {r['summary']}" for r in pre.runs)[:1500],
            }
        if widened:
            yield {
                "type": "step", "id": "route", "status": "done",
                "label": "함께 수정할 곳: " + " · ".join(names[i] for i in widened),
            }


class Rewrite(Base):
    """Per-part rewrite with context, held to material by code; one bad part ≠ failed turn."""

    name = "revise-rewrite"
    kind = "model"
    reads = ("request", "document", "material.parts", "computed.prepass", "plan")
    writes = ("document.sections", "document.changed", "document.missed", "document.failed")

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        report, req, doc = _report(), bundle.request, bundle.document
        is_deck, instruction, request = req.is_deck, req.instruction, req.text
        parts, plan, data = doc.sections, bundle.plan.revision, doc.data
        material = bundle.material.document
        names, widened = _names(bundle), bundle.plan.widened
        settled_blocks = consistency.blocks_for_rewrite(bundle.computed.prepass)
        doc_format = bundle.spec.format_id
        #: a part whose rewrite came back empty, unparsable or as talk
        unreadable = False
        #: slides asked to join or split items they do not have as a list (a table's rows):
        #: said by the action asked, kept
        unjoined: list[tuple[int, str]] = []
        today = req.today if isinstance(req.today, dt.date) else None
        #: the document as it stood: its percentages and sums are no new ones
        deck_before = "\n".join(s for p in parts for s in strings(p)) if is_deck else ""
        #: rules the person set for the whole conversation, added to every part's note
        standing = standing_note(req.turn.get("standing"))
        parts_before = [] if is_deck else [str(p.get("content") or "") for p in parts]
        for index in bundle.plan.order:
            part = parts[index]
            label = names[index] or f"{index + 1}"
            # this part's own asks; an asked summary is written by code after the loop
            asks = [c for c in plan.clauses.get(index, []) if not revise.summary_lines_asked(c)]
            if not is_deck and plan.clauses and not asks and index not in widened:
                continue
            yield {"type": "step", "id": f"r{index}", "label": label, "status": "running"}
            try:
                if is_deck:
                    # a many-slide instruction: each slide reads its own ask (「3장을 표로…
                    # 8장 그림은 빼줘」 does not turn 8장 into a table)
                    asked = revise.slide_clause(instruction, index)
                    taken = []
                    if revise.removes_picture(asked) and (
                        what := deck_service.losses.picture_of(part)
                    ):
                        part = parts[index] = deck_service.losses.without_picture(part)
                        taken.append(what)
                    if revise.removes_chart(asked) and deck_service.losses.chart_of(part):
                        part = parts[index] = deck_service.losses.without_chart(part)
                        taken.append("차트")
                    doc.removed += [f"{index + 1}장의 {what}" for what in taken]
                    if taken and (revise.only_removes_picture(asked)
                                  or revise.only_removes_chart(asked)):
                        # by hand: nothing else to write
                        yield {"type": "slide", "slide": part, "done": True}
                        doc.changed += 1
                        yield {"type": "step", "id": f"r{index}", "label": label,
                               "status": "done"}
                        continue
                #: a change of form only (「4장을 번호 목록으로」): the slide's own content
                form = (deck_service.layouts.requested_layout(asked)
                        if is_deck and deck_service.asks.form_only(asked) else None)
                if form and deck_service.asks.shown_layout(part) != form and (
                        shaped := deck_service.asks.reshaped(part, form)) is not None:
                    # put into the shape by code: no item rewritten, none invented
                    written, spent = shaped, {"inputTokens": 0, "outputTokens": 0}
                    parts[index] = written
                    yield {"type": "slide", "slide": written, "done": True}
                elif is_deck and revise.joins_items(asked) and (
                        joined := deck_service.asks.joined_items(
                            part, deck_service.asks.items_asked(asked))) is not None:
                    # the slide's items joined into the count asked by code, every fact kept
                    written, spent = joined, {"inputTokens": 0, "outputTokens": 0}
                    parts[index] = written
                    yield {"type": "slide", "slide": written, "done": True}
                elif is_deck and revise.joins_items(asked) and deck_service.asks.items_asked(
                        asked) and part.get("rows"):
                    # a table's rows are not items to join: the slide stays, the reply says so
                    unjoined.append((index, "나누기" if revise.splits_items(asked) else "합치기"))
                    yield {"type": "step", "id": f"r{index}", "label": label, "status": "done"}
                    continue
                elif is_deck and revise.joins_items(asked) and (
                        want := deck_service.asks.items_asked(asked)) and (
                        (held := deck_service.asks.items_held(part)) == want or not held and not (
                            revise.splits_items(asked) and part.get("body"))):
                    # no list to join (a chart alone) or the count already there: the slide
                    # stays, no rewrite passed off as the edit
                    doc.unlisted.append((index + 1, held, deck_service.losses.picture_of(part)))
                    yield {"type": "step", "id": f"r{index}", "label": label, "status": "done"}
                    continue
                elif is_deck and deck_service.pictures.asks_slide_figure(asked):
                    # 「구조도로 바꿔 줘」: the slide drawn as that diagram, not rewritten as words
                    written, spent = await deck_service.pictures.figure_slide(
                        request=request,
                        slides=parts,
                        target_id=str(part.get("id") or ""),
                        instruction=asked,
                        model=req.model,
                        api_key=req.api_key,
                    )
                    parts[index] = written
                    yield {"type": "slide", "slide": written, "done": True}
                elif is_deck:
                    written, spent = await deck_service.rewrite.rewrite_slide(
                        request=request,
                        slides=parts,
                        target_id=str(part.get("id") or ""),
                        model=req.model,
                        api_key=req.api_key,
                        note=(plan.note if asked == instruction else asked) + (
                            _OWN_POINTS if deck_service.layouts.requested_layout(asked) else ""
                        ) + standing,
                        material=material,
                        typed=asked,
                        notes_only=revise.notes_only(asked),
                    )
                    if revise.meta_talk(" ".join(strings(written))):
                        raise ValueError("본문 대신 대화 답이 나옴")
                    if (joined := deck_service.asks.merged_points(
                            part, written, deck_service.asks.items_asked(asked))) is not None:
                        # 「항목을 하나로」 answered with none: the items joined, not dropped
                        written = joined
                    elif (want := deck_service.asks.items_asked(asked)) and len(
                            deck_service.asks.points_of(written)) > want and (
                            fewer := deck_service.asks.joined_items(written, want)) is not None:
                        # more items than asked (「두 개로 나눠줘」 answered with six): joined
                        # into the count, every point kept
                        written = fewer
                    lost = deck_service.losses.lost_figures(part, written, asked)
                    if not lost and (gone := deck_service.losses.lost_figures(part, written)):
                        # an ask that may take figures away: not asked again, said
                        doc.dropped.append(f"{index + 1}장 {', '.join(gone)}")
                    if lost:
                        # figures the slide showed, left out: asked once more to keep them
                        try:
                            again, more = await deck_service.rewrite.rewrite_slide(
                                request=request, slides=parts,
                                target_id=str(part.get("id") or ""), model=req.model,
                                api_key=req.api_key,
                                note=(plan.note if asked == instruction else asked)
                                + f"\nKeep every figure the slide shows now: {', '.join(lost)}."
                                + standing,
                                material=material, typed=asked)
                        except Exception as exc:  # noqa: BLE001 — the first rewrite stands
                            log.info("slide rewrite to keep figures failed: %s", logs.safe(exc))
                        else:
                            spent = {k: spent.get(k, 0) + more.get(k, 0)
                                     for k in ("inputTokens", "outputTokens")}
                            still = deck_service.losses.lost_figures(part, again, asked)
                            if len(still) < len(lost) and not revise.meta_talk(
                                    " ".join(strings(again))):
                                written, lost = again, still
                        if lost:
                            doc.dropped.append(f"{index + 1}장 {', '.join(lost)}")
                    if isinstance(written.get("notes"), str):
                        # what the speaker says, not how the writer made it; nothing the slide
                        # shows said to be absent
                        written["notes"] = deck_service.losses.notes_agree(
                            written, internal_words.strip_work_sentences(written["notes"]))
                    asked_layout = deck_service.layouts.requested_layout(asked)
                    if asked_layout and deck_service.asks.unmet_asks(written, asked) and (
                            lined := deck_service.asks.reshaped(written, asked_layout,
                                                          unnamed=True)) is not None:
                        # the asked shape written out as lines (「Local 27B – $4 – 9s」): put
                        # into it by code
                        written = lined
                    if form and deck_service.asks.unmet_asks(written, asked):
                        # shape change asked but not produced: slide kept, reply says so
                        doc.dropped = [d for d in doc.dropped
                                       if not d.startswith(f"{index + 1}장 ")]
                        bundle.usage["inputTokens"] += spent["inputTokens"]
                        bundle.usage["outputTokens"] += spent["outputTokens"]
                        usage_fields.add_cached(bundle.usage, spent)
                        yield {"type": "step", "id": f"r{index}", "label": label,
                               "status": "done"}
                        continue
                    # a guard blank or a dangling unit the slide carried: not kept
                    deck_service.losses.settle_blanks([written])
                    parts[index] = written
                    yield {"type": "slide", "slide": written, "done": True}
                else:
                    before = str(part.get("content") or "")
                    spent = {"inputTokens": 0, "outputTokens": 0}
                    rejected = ""
                    note = (
                        consistency.dependent_note(instruction)
                        if index in widened
                        else "Change only what the request below asks of this section; leave "
                        "every other sentence, table and figure of it as written.\n"
                        f"사용자가 이 절에 요청한 것(그대로 반영): {' / '.join(asks)}"
                        if asks
                        else f"{plan.note}\n사용자가 입력한 문장(그대로 반영): "
                        f"{(plan.typed or instruction).strip()[:400]}"
                    )
                    note += standing + figure_note(" ".join(asks) or instruction)
                    #: numbered tables and figures this edit took out of the part
                    emptied = doc.emptied.get(str(part.get("id") or ""), [])
                    if emptied:
                        note += (f"\nThe person had {', '.join(emptied)} taken out of this "
                                 "section: add no table or figure in its place.")
                    #: a first version that passed the checks but missed a shortening ask
                    passed = ""
                    #: what the section may state besides itself: the request and material
                    given = "\n".join([request, *material])
                    for _attempt in range(2):
                        body, used = await report.sections.rewrite_section(
                            request=request,
                            heading=label,
                            sections=richtext.normalise(parts),
                            target_id=str(part.get("id") or ""),
                            model=req.model,
                            api_key=req.api_key,
                            # planner paraphrase + typed words, so dropped details still land
                            note=note + (
                                f"\nThe last version of this section was rejected: {rejected}. "
                                "Write only the section's text for its reader: no plan of the "
                                "rewrite, no notes on how it is written, no instructions."
                                if rejected else ""),
                            sources=list(data.get("sources") or []),
                            material=[*material, *settled_blocks],
                            doc_format=doc_format,
                        )
                        for key in spent:
                            spent[key] += used[key]
                        if not body.strip():
                            raise ValueError("빈 결과")
                        if revise.meta_talk(body) or report.markup.error_text(body, request):
                            # reply to the person or an error message, not a part: keep it
                            raise ValueError("본문 대신 대화 답이 나옴")
                        # existing figure kept unless redrawn or removal asked
                        body = revise.keep_figure(before, body, instruction)
                        # a table or figure asked away stays away
                        body = revise.drop_added(before, body, emptied,
                                                 revise.without_numbered_removals(
                                                     " ".join(asks) or _typed(bundle)))
                        body = richtext.detach_tables(body)
                        # written sums on the rewritten lines only
                        body = revise.on_new_lines(
                            before, body,
                            lambda t: units.fix_written_sums(units.fix_written_arithmetic(t)))
                        # arithmetic checked, not trusted
                        body = report.echo.drop_kpi(
                            report.numbers.fix_point_units(
                                report.markup.undouble_words(
                                    report.numbers.fix_percent_formulas(
                                        report.numbers.fix_ledger_magnitudes(
                                            report.numbers.fix_products(body), request
                                        )
                                    )
                                )
                            )
                        )
                        #: the sentences as written, before echoes and repeats are cut
                        uncut = body
                        body = report.echo.trim_table_echo(body)
                        # no repeats of earlier sections, except requested additions
                        if not re.search(r"추가|넣어|덧붙|더\s*써|보태", instruction):
                            earlier = [
                                re.sub(r"<[^<>]{0,2000}>", " ", str(p.get("content") or ""))
                                for p in parts[:index]
                                if not is_deck
                            ]
                            gaejo = any(
                                f.id == (data.get("titleBlock") or {}).get("format")
                                and f.lists == "gaejo"
                                for f in doc_formats.FORMATS
                            )
                            body = report.echo.trim_restatements(
                                body, earlier, keep_items=gaejo,
                                question=bool(report.echo.QUESTION_HEADING.search(label)))[0]
                        counted = revise.sentences_asked(" / ".join(asks) or _typed(bundle))
                        if counted[0] and revise.count_met(uncut, *counted) and not (
                                revise.count_met(body, *counted)):
                            # the sentences counted out as asked: none cut as an echo
                            body = uncut
                        # the writer's plan and notes, not the text; spacing as written
                        noted = internal_words.strip_work_notes(body, request=request,
                                                                document=True)
                        if noted.strip() and re.sub(r"\s", "", noted) != re.sub(r"\s", "", body):
                            body = noted
                        asked_of = " / ".join(asks) or _typed(bundle)
                        # a line to the person about the rewrite (「다음은 요청하신 대로 …」)
                        body = revise.without_preamble(body)
                        # sentences naming internal blocks go before the count is read
                        body = internal_words.scrub(body)
                        shortening = revise.shortening_asked(asked_of)
                        if shortening:
                            # the ask restated as a sentence of the part: not its content
                            body = revise.without_ask_echo(body)
                            # a day put beside a weekday the part says: the weekday stays
                            body = revise.without_added_dates(before, body)
                            if want := revise.sentences_asked(asked_of)[0]:
                                # a sentence pointing at the table: the table's, not counted
                                body = revise.fold_table_pointers(body, want)
                        # a weekday beside a date: the calendar's
                        body = weekdays.fix_weekdays(body, context=given, today=today)[0]
                        # the part's pictures, which the writer is not shown, kept like its figure
                        body = revise.keep_pictures(before, body, instruction)
                        # a P0 the rewrite brought in, or a shortened part that became another
                        # part: sent back once, then the part stays
                        faults = revise.new_faults(before, body, heading=label,
                                                   instruction=instruction)
                        if loss := revise.shortening_loss(before, body,
                                                          " / ".join(asks) or _typed(bundle)):
                            # shortening shortens: a table or list gone whole, or far more
                            # cut than asked, is sent back, then the part stays
                            faults.append(loss)
                        if shortening:
                            faults += revise.drift_faults(before, body, [
                                str(p.get("content") or "") for i, p in enumerate(parts)
                                if i != index])
                        if not faults:
                            short = revise.shortening_faults(before, body, asked_of, given)
                            want, most = revise.sentences_asked(asked_of)
                            if short and not passed and want:
                                # a sentence count asked and missed: sent back once
                                if revise.count_met(body, want, most):
                                    # the count met, facts missed: the count holds
                                    short.insert(0, f"Keep it to {want} sentence"
                                                 f"{'s' if want > 1 else ''}: put the facts "
                                                 "below into them")
                                passed, rejected = body, " / ".join(short)[:600]
                                continue
                            break
                        rejected = " / ".join(faults)[:400]
                        log.warning("revision of %r failed the checks: %s", logs.safe(label),
                                    logs.safe(rejected))
                    asked_of = " / ".join(asks) or _typed(bundle)
                    want, most = revise.sentences_asked(asked_of)
                    if passed and (faults or revise.better_shortening(
                            before, passed, body, asked_of, given)):
                        # the version sent back came out worse: the first one stands
                        body, faults = passed, []
                    if want and not faults and not revise.count_met(body, want, most):
                        # still off the count: clauses joined or split where they meet, by code
                        body = revise.fit_count(body, want)
                    if (want and not faults and revise.count_met(before, want, most)
                            and not revise.count_met(body, want, most)):
                        # part already has the requested count: kept, reply says so
                        doc.already.append((index + 1, want))
                        bundle.usage["inputTokens"] += spent["inputTokens"]
                        bundle.usage["outputTokens"] += spent["outputTokens"]
                        usage_fields.add_cached(bundle.usage, spent)
                        yield {"type": "step", "id": f"r{index}", "label": label,
                               "status": "done"}
                        continue
                    if not faults and revise.shortening_asked(asked_of):
                        # figures and boxes the shortening took out: said, not passed over
                        doc.removed += revise.removed_blocks(before, body, index + 1)
                    if not faults and revise.shortening_faults(before, body, asked_of, given):
                        # what the shortened part misses or brought in: said in the reply
                        if want and not revise.count_met(body, want, most):
                            doc.counted.append((index + 1, want, revise.sentence_count(body)))
                        if lost := revise.lost_facts(before, body):
                            doc.dropped.append(f"{index + 1}절 {', '.join(lost)}")
                        if added := revise.added_facts(before, body, given):
                            doc.added.append(f"{index + 1}절 {', '.join(added)}")
                    if faults:
                        bundle.usage["inputTokens"] += spent["inputTokens"]
                        bundle.usage["outputTokens"] += spent["outputTokens"]
                        usage_fields.add_cached(bundle.usage, spent)
                        doc.failed.append(label)
                        raise ValueError(f"검사를 통과하지 못함: {rejected}")
                    body = internal_words.scrub(body)
                    # a limit, approval or rule the material only asks about: marked
                    body = _policy_marked(body, request, material, data)
                    # a percentage or sum the edit brought in that nothing gives: marked
                    body = _figures_marked(body, request, material, data, parts_before)
                    # part rename only; the document title is set by route
                    rename = revise.title_rename(instruction, names)
                    renamed = (rename[0] if rename is not None and index not in widened and (
                        rename[1] == index or rename[1] == -1 and len(plan.targets) == 1)
                        else None)
                    parts[index] = {
                        **part,
                        **({"heading": renamed} if renamed else {}),
                        "content": richtext.tidy_tables(body),
                        "format": "markdown",
                        "status": "done",
                    }
                    parts[index].pop("factCheck", None)
                    if renamed:
                        label = renamed
                    yield {
                        "type": "section",
                        "sectionId": part.get("id"),
                        "heading": label,
                        "content": body,
                        "done": True,
                    }
            except Exception as exc:  # noqa: BLE001 — one bad part is not a failed turn
                log.warning("revision of %r failed: %s", logs.safe(label), logs.safe(exc))
                unreadable = True
                yield {"type": "step", "id": f"r{index}", "label": label, "status": "error"}
                continue
            bundle.usage["inputTokens"] += spent["inputTokens"]
            bundle.usage["outputTokens"] += spent["outputTokens"]
            usage_fields.add_cached(bundle.usage, spent)
            doc.changed += 1
            doc.touched.append(index)
            yield {"type": "step", "id": f"r{index}", "label": label, "status": "done"}
        if not is_deck and plan.summary and parts:
            # the asked summary: its lines by the model, the block and its place by code
            yield {"type": "step", "id": "summary", "label": f"{plan.summary}줄 요약",
                   "status": "running"}
            block = await _summary(bundle, plan.summary)
            if block is not None:
                first = str(parts[0].get("content") or "")
                # an earlier 「핵심」 block replaced, not stacked
                first = re.sub(r"^\s*```callout\n핵심\n[\s\S]*?\n```\s*", "", first)
                parts[0] = {**parts[0], "content": f"{block}\n\n{first.lstrip()}",
                            "format": "markdown", "status": "done"}
                parts[0].pop("factCheck", None)
                yield {"type": "section", "sectionId": parts[0].get("id"),
                       "heading": names[0], "content": parts[0]["content"], "done": True}
                doc.changed += 1
            yield {"type": "step", "id": "summary", "label": f"{plan.summary}줄 요약",
                   "status": "done" if block is not None else "error"}
        if is_deck and doc.touched:
            from app.pipeline.check_stages import edited_percents

            # a percentage the edit introduced with no source: marked as at creation
            sources = [str(src.get("quote") or "") for src in data.get("sources") or []]
            for n in edited_percents(parts, doc.touched, request=request,
                                     material=[*material, *sources], before=deck_before,
                                     strong=bool(req.strong)):
                yield {"type": "slide", "slide": parts[n], "done": True}
        if is_deck:
            # said only when the slide as drawn shows it (a table, the picture gone)
            doc.unmet = [f"{i + 1}장 {what}" for i in bundle.plan.order if i < len(parts)
                         for what in deck_service.asks.unmet_asks(
                             parts[i], revise.slide_clause(instruction, i))]
            doc.unmet += [f"{i + 1}장 항목 {action}" for i, action in unjoined]
        if not doc.changed and doc.unmet and not doc.failed and not unreadable:
            # only another shape asked and the slide's content does not go into it: said
            yield {"type": "step", "id": "route", "label": "형식을 변경하지 못함", "status": "done"}
            for event in _stopped(bundle, _unshaped(doc.unmet, output_language.typed_in_english(
                    instruction))):
                yield event
            raise Stop("shape not made")
        if not doc.changed and doc.unlisted and not doc.failed and not unreadable:
            # every slide asked had nothing to join or the count already: said, no new version
            from app.pipeline.save_stages import unlisted_said

            for event in _stopped(bundle, unlisted_said(
                    doc.unlisted, english=output_language.typed_in_english(instruction))):
                yield event
            raise Stop("items already as asked")
        if not doc.changed and doc.already and not doc.failed and not unreadable:
            # every part asked already had the sentence count: nothing to change, said
            from app.pipeline.save_stages import already_said

            for event in _stopped(bundle, already_said(
                    doc.already, english=output_language.typed_in_english(instruction))):
                yield event
            raise Stop("count already met")
        if not doc.changed:
            said = ("수정한 내용이 검사를 통과하지 못해 이전 버전을 유지했습니다. "
                    "다시 요청하세요." if doc.failed
                    else "모델의 응답을 읽을 수 없어 수정하지 못했습니다. 다시 요청하세요."
                    if unreadable else "수정하지 못했습니다. 잠시 뒤 다시 시도하세요.")
            for event in _stopped(bundle, error=said):
                yield event
            raise Stop("nothing changed")
        for event in _tidy_tables(bundle):
            yield event
        if not is_deck:
            # said only when the asked table shape is really there
            doc.missed += revise.missing_shapes(
                _typed(bundle), [str(p.get("content") or "") for p in doc.sections])
            if plan.summary and not _summary_made(doc.sections):
                doc.missed.append(f"{plan.summary}줄 요약")


#: a slide put into another shape: its items come from what is stated, not to fill a count
_OWN_POINTS = ("\nThe new shape holds only points this slide, the other slides or the material "
               "state, the slide's title kept. When they hold fewer items than the request "
               "counts, write fewer: make up no item to reach a number.")


def _unshaped(unmet: list[str], english: bool) -> str:
    """The reply when no asked shape could be made: which slide, which shape, nothing changed."""
    from app.pipeline.save_stages import _en_item

    joins = all(u.endswith(("항목 합치기", "항목 나누기")) for u in unmet)
    splits = all(u.endswith("항목 나누기") for u in unmet)
    if english:
        said = ", ".join(map(_en_item, unmet))
        why = (f"a table's rows are not a list of items to {'split' if splits else 'join'}"
               if joins else "they do not share the same fields")
        return (f"No changes were made. Couldn't apply {said} using the slide's own points: "
                f"{why}. Describe the rows and columns or the items you want, then ask again.")
    why = (f"표의 행은 {'나눌' if splits else '합칠'} 항목 목록이 아니어서" if joins
           else "슬라이드 내용을 같은 항목으로 나눌 수 없어")
    return (f"변경한 내용이 없습니다. {why} 다음 요청을 반영하지 못했습니다: "
            f"{', '.join(unmet)}. 표의 행·열이나 목록 항목을 입력하면 그대로 만듭니다.")


def _summary_made(parts: list[dict]) -> bool:
    return bool(parts) and str(parts[0].get("content") or "").startswith("```callout\n핵심\n")


async def _summary(bundle: Bundle, lines: int) -> str | None:
    """The summary asked at the document's start, `lines` lines; None when it did not come."""
    report, req, doc = _report(), bundle.request, bundle.document
    document = "\n\n".join(
        f"## {p.get('heading') or ''}\n"
        + re.sub(r"!\[[^\]]*\]\([^)]*\)|```callout\n핵심\n[\s\S]*?\n```", "",
                 str(p.get("content") or ""))
        for p in doc.sections)[:8000]
    head = doc.data.get("titleBlock") or {}
    fields = [str(f[1]) for f in head.get("fields") or [] if isinstance(f, list) and len(f) > 1]
    try:
        text, used = await report.calls._complete(
            req.model,
            [{"role": "user", "content": revise.SUMMARY_PROMPT.format(
                n=lines, title=bundle.plan.title, document=document)}],
            req.api_key,
            600,
        )
    except Exception as exc:  # noqa: BLE001 — the rest of the edit stands
        log.warning("summary for the edit failed: %s", logs.safe(exc))
        return None
    bundle.usage["inputTokens"] += used.get("inputTokens", 0)
    bundle.usage["outputTokens"] += used.get("outputTokens", 0)
    usage_fields.add_cached(bundle.usage, used)
    return revise.summary_block(text, lines, bundle.plan.title, fields)


class Consistency(Base):
    """Cross-part inconsistencies found by code, repaired once, rechecked."""

    name = "consistency"
    kind = "check"
    reads = ("request", "document.sections", "material.parts", "computed.prepass", "plan")
    writes = ("document.sections", "findings.aligned")

    def skip(self, bundle: Bundle) -> str:
        if not bundle.plan.order or bundle.request.is_deck:
            return "nothing rewritten to align" if not bundle.plan.order else "a deck"
        if not consistency.changes_content(_typed(bundle)):
            return "the instruction changes no fact"
        return ""

    async def run(self, bundle: Bundle, ctx: Context) -> AsyncIterator[dict]:
        req, doc = bundle.request, bundle.document
        parts = doc.sections
        before_parts = [str(p.get("content") or "") for p in parts]
        try:
            parts, aligned, spent = await consistency.align(
                parts, changed=set(bundle.plan.revision.targets), instruction=req.instruction,
                request=req.text, material="\n\n".join(bundle.material.document),
                pre=bundle.computed.prepass, model=req.model, api_key=req.api_key)
            bundle.usage["inputTokens"] += int(spent.get("inputTokens", 0))
            bundle.usage["outputTokens"] += int(spent.get("outputTokens", 0))
            usage_fields.add_cached(bundle.usage, spent)
        except Exception:  # noqa: BLE001 — the revision stands; the step says it was not read
            log.exception("revision consistency check failed")
            aligned = {"type": "step", "id": "consistency", "status": "error",
                       "label": "일관성 점검 실패"}
        doc.sections = parts
        clauses = bundle.plan.revision.clauses if bundle.plan.revision is not None else {}
        for index, part in enumerate(parts):
            content = str(part.get("content") or "")
            want, most = revise.sentences_asked(" / ".join(clauses.get(index, [])))
            if (want and content != before_parts[index] and revise.count_met(
                    before_parts[index], want, most) and not revise.count_met(content, want, most)):
                # the count the rewrite met, undone by the repair: said
                doc.counted.append((index + 1, want, revise.sentence_count(content)))
            if content != before_parts[index]:
                yield {
                    "type": "section", "sectionId": part.get("id"), "heading": part.get("heading"),
                    "content": part.get("content"), "done": True,
                }
        for event in _tidy_tables(bundle):
            yield event
        bundle.findings.aligned = aligned
        yield aligned


for _stage in (Route(), Widen(), Rewrite(), Consistency()):
    registry.register(_stage)


#: how much of the document and the conversation a question reads
_ASKED_DOC, _ASKED_TALK = 24_000, 8_000

_QUESTION = (
    "The person asks a question about the document below or about this conversation. Answer "
    "it from them only: quote or point to the part (its number and title), say plainly when "
    "the document or the conversation does not say, and change nothing. Answer briefly in the "
    "person's language (Korean by default, 합니다체).\n\n"
    "# Document 「{title}」\n{document}\n\n# Conversation so far\n{talk}\n\n"
    "# Rules the person set\n{rules}\n\n# Question\n{question}"
)


async def answer_about(bundle: Bundle, names: list[str]) -> tuple[str, dict]:
    """The person's question about the document or the conversation (「몇 장으로 해 달라고
    했죠?」, 「제가 고친 부분 남아 있나요?」), answered from them; `(text, usage)`."""
    req = bundle.request
    parts = bundle.document.sections
    lines = []
    for index, part in enumerate(parts):
        body = " / ".join(strings(part)) if req.is_deck else str(part.get("content") or "")
        lines.append(f"## {index + 1}. {names[index] if index < len(names) else ''}\n{body}")
    talk = "\n".join(f"{m.get('role')}: {m.get('content')}"
                      for m in req.turn.get("history") or [])
    prompt = _QUESTION.format(
        title=bundle.plan.title, document="\n\n".join(lines)[:_ASKED_DOC],
        talk=talk[-_ASKED_TALK:] or "(없음)",
        rules="\n".join(f"- {r}" for r in req.turn.get("standing") or []) or "(없음)",
        question=req.instruction[:2000])
    text, used = await _report().calls._complete(
        req.model, [{"role": "user", "content": prompt}], req.api_key, 900)
    return text.strip(), used


def figure_note(asked: str) -> str:
    """A section asked for a diagram (「도식을 넣어 주세요」): drawn as a mermaid figure in the
    section, not answered with a sentence about one."""
    if not deck_service.pictures.asks_slide_figure(asked or ""):
        return ""
    return ("\nThe person asked for a diagram in this section: add exactly one ```mermaid``` "
            "figure (a flowchart or structure diagram) drawn only from what the section and "
            "the material state, with a one-line caption under it; keep the section's text. "
            "Invent no step, actor or number for it.")


def standing_note(rules: object) -> str:
    """Conversation-wide rules (e.g. 「앞으로 기관명은 익명으로」) as a rewrite note's last
    lines."""
    lines = [" ".join(str(x).split()) for x in rules or [] if str(x).strip()] \
        if isinstance(rules, list) else []
    if not lines:
        return ""
    return ("\nThe person set these rules earlier in the conversation; they hold for this "
            "rewrite too (keep to every one):\n" + "\n".join(f"- {x}" for x in lines))


def bundle_for(*, request: str, instruction: str, model: dict, planner: dict | None,
               api_key: str, is_deck: bool, title: str, data: dict, parts: list[dict],
               material: list[str], plan: revise.Plan | None, format_id: str,
               usage: dict, session_id: str = "", turn: dict | None = None) -> Bundle:
    """Revision bundle: loaded document, instruction, material."""
    from app.pipeline.bundle import Spec

    req = Request(text=request, model=model["id"], api_key=api_key,
                  outline_model=(planner or {}).get("id", ""), instruction=instruction,
                  is_deck=is_deck, session_id=session_id, turn=dict(turn or {}))
    return Bundle(
        request=req, spec=Spec(format_id=format_id),
        material=Material(parts=[Part(text, "attachment") for text in material]),
        plan=Plan(title=title, revision=plan),
        document=Document(sections=parts, data=data),
        usage=usage,
    )


__all__ = ["bundle_for", "strings"]
