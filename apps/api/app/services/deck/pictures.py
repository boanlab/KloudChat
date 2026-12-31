"""Figures and pictures of a deck."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import AsyncIterator
from typing import Any

from app.services import (
    diagram_render,
    diagrams,
    figure_kinds,
    illustrations,
    slide_patterns,
    usage_fields,
)
from app.services.deck.asks import _NUMBERS_LAYOUTS
from app.services.deck.calls import _complete
from app.services.deck.common import log
from app.services.deck.facts import UNWRITTEN
from app.services.deck.fields import _PAIRED
from app.services.deck.fit import (
    _DIAGRAM_LAYOUTS,
    FIGURE_BODY,
    _figure_adds_nothing,
    _figure_alone,
    _words_under_figure,
    auto_fit,
)
from app.services.deck.notes import _drafted_text, _figure_source, deck_language


async def _draw_figures(
    slides: list[dict[str, Any]],
    *,
    request: str,
    model: str,
    api_key: str,
    usage: dict[str, int],
    wrap: diagrams.Wrap,
    accent: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """Plans and draws the deck's figures; re-announces figured slides."""
    # 「구조와 흐름은 그림으로」 opens step slides to the planner
    asked = diagrams.asks_for_diagrams(request)
    layouts = (*_DIAGRAM_LAYOUTS, "steps") if asked else _DIAGRAM_LAYOUTS
    # a title naming a structure, relation or flow opens its slide whatever its words' shape
    marked = {i: kind for i, slide in enumerate(slides)
              if (kind := figure_wanted(slide, request))}
    eligible = [
        i
        for i, slide in enumerate(slides)
        if (slide["layout"] in layouts
            or i in marked and slide["layout"] not in _NO_FIGURE_LAYOUTS)
        and not slide.get("image")
        and slide.get("body") != UNWRITTEN
    ]
    planned, spent = await diagrams.plan(
        parts=[(str(slide["title"]), _figure_source(slide)) for slide in slides],
        eligible=eligible,
        request=request,
        model=model,
        api_key=api_key,
        complete=_complete,
        slide=True,
        wrap=wrap,
        marked=marked,
        language=deck_language(slides),
    )
    usage["inputTokens"] += spent["inputTokens"]
    usage["outputTokens"] += spent["outputTokens"]
    usage_fields.add_cached(usage, spent)
    # a numbered procedure in the request: its flow shows every step
    steps = diagrams.given_steps(request)
    planned = [dataclasses.replace(row, steps=steps if row.figure == "flow" else row.steps,
                                   request=request)
               for row in planned]
    if not planned:
        log.info("deck figures: none planned for %d eligible slides", len(eligible))
    for row in planned:
        slide = slides[row.index]
        name = row.caption or diagrams.FIGURES[row.figure]
        progress = {"current": row.index + 1, "total": len(slides)}
        yield {
            "type": "step",
            "id": f"dia{row.index}",
            "label": f"도식 생성 중: {name}",
            "status": "running",
            "progress": progress,
        }
        try:
            made, spent, png = await diagrams.make(
                row, model=model, api_key=api_key, slide=True, accent=accent
            )
        except Exception as exc:  # noqa: BLE001 — a slide without its figure is still a slide
            log.warning("slide figure %r not drawn: %s", name, exc)
            yield {
                "type": "step",
                "id": f"dia{row.index}",
                "label": name,
                "status": "error",
                "progress": progress,
            }
            continue
        usage["inputTokens"] += spent["inputTokens"]
        usage["outputTokens"] += spent["outputTokens"]
        usage_fields.add_cached(usage, spent)
        if _figure_adds_nothing(slide, made) and row.index not in marked:
            # a box per card the cards already name: the slide reads better without it
            log.info("slide figure %r dropped: it only names the slide's own entries", name)
            yield {"type": "step", "id": f"dia{row.index}", "label": name,
                   "status": "done", "progress": progress}
            continue
        await _place_figure(slide, made, png, accent)
        yield {
            "type": "step",
            "id": f"dia{row.index}",
            "label": name,
            "status": "done",
            "progress": progress,
        }
        yield {"type": "slide", "slide": auto_fit(slide), "done": True}


#: Layouts whose words narrow beside a picture (`deck_export`: bullets); pair layouts such as
#: bands and cards and the centred statement keep the full width and would run under it.
_PICTURE_LAYOUTS = ("bullets",)

#: Layouts no figure goes on: covers, numbers, a sentence, a table's cells.
_NO_FIGURE_LAYOUTS = ("title", "section", "agenda", "closing", "statement", "quote", "table",
                      *_NUMBERS_LAYOUTS, *sorted(slide_patterns.NUMERIC))


def figure_wanted(slide: dict, request: str = "") -> str:
    """`relation`, `method` or `flow` when the slide's title names one
    (`diagrams.wanted_figure`)."""
    if slide.get("layout") in ("title", "section", "agenda", "closing"):
        return ""
    return diagrams.wanted_figure(str(slide.get("title") or ""), request)


async def _place_figure(slide: dict, made: dict, png: bytes, accent: str) -> None:
    """The drawn figure on its slide, words under it (`_words_under_figure`)."""
    slide["diagram"] = made
    # drawn with the deck's own shapes: panel/PDF/report match the .pptx
    slide["image"] = {
        "src": diagram_render.data_uri(png),
        "caption": str(made.get("caption") or ""),
        "fit": "contain",
        "position": "right",
        "size": "full",
        "diagram": True,
        "renderer": "pptx",
        "key": made.get("key", ""),
    }
    _words_under_figure(slide)
    if _figure_alone(slide) and figure_kinds.from_source(str(made.get("source") or "")):
        # the figure takes the whole body: its picture drawn for that box, as the .pptx
        tall = await diagram_render.render_png(
            str(made["source"]), accent or "#2563EB", box=FIGURE_BODY)
        if tall:
            slide["image"]["src"] = diagram_render.data_uri(tall)


#: 「4장을 구조도로 바꿔 줘」: a diagram asked for on a slide
_FIGURE_ASK = re.compile(
    r"(?:구조도|흐름도|관계도|개념도|비교도|다이어그램|도식|도해|(?:구조|흐름|관계|과정|절차)[^\n.]{0,12}?그림)"
    r"\s{0,3}(?:[(（][^()（）]{0,12}[)）]\s{0,3})?(?:으로|로|을|를|도)?\s{0,8}"
    r"(?:바꿔|바꾸|그려|그리|만들|넣어|넣|보여|표현|추가|해\s{0,2}줘)"
    r"|\b(?:draw|make|turn)\b.{0,40}\b(?:diagram|flowchart)\b",
    re.I,
)
_FIGURE_DROP = re.compile(r"빼|지워|삭제|없애|제거|\b(?:remove|delete|drop)\b", re.I)
#: kind a slide figure ask names; the slide title's when it names none
_ASKED_KIND = (
    (re.compile(r"관계"), "relation"),
    (re.compile(r"흐름|과정|절차|flow", re.I), "flow"),
    (re.compile(r"비교"), "compare"),
    (re.compile(r"개념"), "concept"),
    (re.compile(r"구조|아키텍처|architecture", re.I), "method"),
)


def asks_slide_figure(text: str) -> bool:
    """Whether an edit asks for a diagram on the slide (「구조도(그림)로 바꿔줘」), not for its
    removal."""
    return bool(_FIGURE_ASK.search(text or "")) and not _FIGURE_DROP.search(text or "")


def asked_figure_kind(text: str, slide: dict, request: str = "") -> str:
    """`method`, `flow`, `compare`, `concept` or `relation` for an edit's diagram ask: the kind
    it names, else the slide title's, else a structure."""
    head = (_FIGURE_ASK.search(text or "") or re.match("", "")).group(0)
    for pattern, kind in _ASKED_KIND:
        if pattern.search(head):
            return kind
    return figure_wanted(slide, request) or "method"


async def figure_slide(
    *,
    request: str,
    slides: list[dict],
    target_id: str,
    instruction: str,
    model: str,
    api_key: str,
) -> tuple[dict, dict]:
    """One slide redrawn as the diagram an edit asks for → `(slide, usage)`: drawn from the
    slide's own words and the ask, its words moved under the figure; raises when undrawable."""
    target = next((s for s in slides if s.get("id") == target_id), None)
    if target is None:
        raise KeyError(target_id)
    kind = asked_figure_kind(instruction, target, request)
    title = str(target.get("title") or "")
    words = _figure_source(target)
    # a structure's groups hold the parts the deck names for them on their own slides
    members = group_members(slides, target) if kind in ("method", "relation") else {}
    held = "\n".join(f"{group}: {', '.join(names)}" for group, names in members.items())
    own = _part_names(target)
    # the slide's points say what its subject does: the subject's parts are the boxes
    roles = bool(members) and not any(group in own for group in members)
    #: what the figure shows, kept with it (the ask is the drawing's, not the figure's)
    about = f"{title}: {' / '.join(words.splitlines())}"[:1200]
    planned = diagrams.Planned(
        index=0,
        figure="method" if kind == "relation" else kind,
        description=f"{instruction.strip()[:400]}\n{about}"[
            :1200] + (f"\nDraw every one of these parts inside its group:\n{held}"
                      if held else "") + (
            f"\nThe slide's points ({' / '.join(own)}) say what the group does, not its parts:"
            " the boxes are the parts listed above; a point may name a line or stay out."
            if roles and own else ""),
        caption=title[:40],
        context="\n".join(filter(None, [words, held])),
        request=request,
        language=deck_language(slides),
        relation=kind == "relation",
    )
    accent = str(target.get("accent") or "")
    made, usage, png = await diagrams.make(
        planned, model=model, api_key=api_key, slide=True, accent=accent)
    left_out = [name for names in members.values() for name in names
                if not _drawn(name, str(made.get("source") or ""))]
    if left_out:
        # parts left out: drawn once more with them named
        again = dataclasses.replace(planned, description=(
            f"{planned.description}\nThe last drawing left out {', '.join(left_out)}; "
            "draw every listed part."))
        try:
            redone, more, repng = await diagrams.make(
                again, model=model, api_key=api_key, slide=True, accent=accent)
        except Exception as exc:  # noqa: BLE001 — the first drawing stands
            log.info("figure redraw for left-out parts failed: %s", exc)
        else:
            usage = {k: usage.get(k, 0) + more.get(k, 0) for k in ("inputTokens", "outputTokens")}
            missing = [n for n in left_out if not _drawn(n, str(redone.get("source") or ""))]
            if len(missing) < len(left_out):
                made, png = redone, repng
    # boxes named in the slide (its words, the parts the deck lists for it) or the deck
    local = "\n".join([instruction, title, words, held, request])
    wider = "\n".join(f"{s.get('title') or ''}\n{_figure_source(s)}" for s in slides)
    # a structure's boxes only: a flow's steps may say the slide's sentences in short
    invented = (diagrams.ungrounded(str(made.get("source") or ""), local, wider)
                if kind in ("method", "relation") else [])
    if invented:
        # a box the text never names (「클러스터 운영」 over three points): drawn once more
        again = dataclasses.replace(planned, description=(
            f"{planned.description}\nThe last drawing had boxes no text names: "
            f"{', '.join(invented)}. Every box is a part the slide or the deck names, "
            "in its words; no box summing the others up."))
        try:
            redone, more, repng = await diagrams.make(
                again, model=model, api_key=api_key, slide=True, accent=accent)
        except Exception as exc:  # noqa: BLE001 — judged below
            log.info("figure redraw for invented parts failed: %s", exc)
        else:
            usage = {k: usage.get(k, 0) + more.get(k, 0) for k in ("inputTokens", "outputTokens")}
            still = diagrams.ungrounded(str(redone.get("source") or ""), local, wider)
            if len(still) < len(invented):
                made, png, invented = redone, repng, still
        if invented:
            raise ValueError(f"figure names parts the deck does not: {', '.join(invented)}")
    result = {k: v for k, v in target.items() if k not in ("image", "diagram", "textScale")}
    if result.get("layout") in _NO_FIGURE_LAYOUTS:
        result["layout"] = "bullets"
    made = {**made, "description": about}
    await _place_figure(result, made, png, accent)
    result.pop("factCheck", None)
    return auto_fit(result), usage


#: a part name read off a line (「kube-apiserver: 모든 API 요청 처리」 → kube-apiserver)
_PART_HEAD = re.compile(r"^\s*([^:：\n]{2,30}?)\s*[:：]")
#: parts a group holds at most
_GROUP_PARTS = 8


def _part_names(slide: dict) -> list[str]:
    """The parts a slide lists by name: paired heads, items, 「name: words」 bullets."""
    names: list[str] = []
    for key in (*_PAIRED, "items"):
        for entry in slide.get(key) or []:
            head = (entry[0] if isinstance(entry, list) and entry
                    else entry.get("title") or entry.get("name") if isinstance(entry, dict)
                    else "")
            names.append(str(head or "").strip())
    for bullet in slide.get("bullets") or []:
        if m := _PART_HEAD.match(str(bullet)):
            names.append(m.group(1).strip())
    return [n for n in dict.fromkeys(names) if 2 <= len(n) <= 30 and not n.isdigit()]


def group_members(slides: list[dict], target: dict) -> dict[str, list[str]]:
    """Per group the target slide names (its cards', bands' heads), the parts another slide
    titled after that group lists (「컨트롤 플레인」 → kube-apiserver, etcd …)."""
    groups = _part_names(target)
    out = _members_of(slides, target, groups, groups)
    subject = title_subject(str(target.get("title") or ""))
    if not out and subject and subject not in groups:
        # cards naming what the subject does (「전체 제어」), not its parts: the subject's parts
        # as the deck lists them (「컨트롤 플레인: 클러스터의 두뇌」 → API Server, etcd …)
        out = _members_of(slides, target, [subject], [subject, *groups])
    return out


#: 「컨트롤 플레인: 클러스터의 두뇌」 → 컨트롤 플레인
_TITLE_HEAD = re.compile(r"^\s*([^:：—–\n]{2,24}?)\s*(?:[:：—–]|\s-\s)")
_SUBJECT_TAIL = re.compile(r"\s*(?:의\s*)?(?:역할|기능|개요|소개|특징|구조|구성)$")


def title_subject(title: str) -> str:
    """What a slide title is about: its head before 「:」, else the title minus a closing
    「역할·기능·개요…」 (「워커 노드의 역할」 → 워커 노드); `` when that leaves the title."""
    if m := _TITLE_HEAD.match(title or ""):
        return m.group(1).strip()
    bare = _SUBJECT_TAIL.sub("", (title or "").strip())
    return bare if bare and bare != (title or "").strip() and len(bare) >= 2 else ""


def _members_of(slides: list[dict], target: dict, groups: list[str],
                known: list[str]) -> dict[str, list[str]]:
    """Per group, the parts other slides titled after it (and no other `known` group) list."""
    out: dict[str, list[str]] = {}
    for group in groups:
        key = re.sub(r"\s", "", group).lower()
        for slide in slides:
            if slide is target or slide.get("id") == target.get("id"):
                continue
            title = re.sub(r"\s", "", str(slide.get("title") or "")).lower()
            # a slide about this group alone, not one comparing the groups
            if key not in title or any(re.sub(r"\s", "", g).lower() in title
                                       for g in known if g != group):
                continue
            names = [n for n in _part_names(slide) if n not in known]
            if names:
                out.setdefault(group, [])
                out[group] = list(dict.fromkeys([*out[group], *names]))[:_GROUP_PARTS]
    return out


def _drawn(name: str, source: str) -> bool:
    """Whether a figure's source names a part (case and spacing aside)."""
    flat = re.sub(r"[\s\-_]", "", source).lower()
    return re.sub(r"[\s\-_]", "", name).lower() in flat


async def _draw_pictures(
    slides: list[dict[str, Any]],
    *,
    image_model: dict,
    request: str,
    model: str,
    api_key: str,
    usage: dict[str, int],
    wrap,
) -> AsyncIterator[dict[str, Any]]:
    """Pictures the deck draws for itself on text slides with no figure or picture yet."""
    eligible = [
        i for i, slide in enumerate(slides)
        if slide.get("layout") in _PICTURE_LAYOUTS and not slide.get("image")
        and not slide.get("diagram")
        # a structure, relation or flow is a diagram's, never an illustration's
        and not figure_wanted(slide, request)
    ]
    planned, spent = await illustrations.plan(
        parts=[(str(s.get("title") or ""), _drafted_text(s)) for s in slides],
        eligible=eligible,
        request=request,
        model=model,
        api_key=api_key,
        complete=_complete,
        slide=True,
        wrap=wrap,
        limit=1 if len(slides) < 6 else illustrations.MAX_PICTURES,
        language=deck_language(slides),
    )
    usage["inputTokens"] += spent["inputTokens"]
    usage["outputTokens"] += spent["outputTokens"]
    usage_fields.add_cached(usage, spent)
    for row in planned:
        slide = slides[row.index]
        name = row.caption or "이미지"
        progress = {"current": row.index + 1, "total": len(slides)}
        yield {"type": "step", "id": f"fig{row.index}", "label": f"이미지 생성 중: {name}",
               "status": "running", "progress": progress}
        picture = await illustrations.draw(
            row, image_model=image_model, api_key=api_key, aspect="4:3")
        if picture is None:
            yield {"type": "step", "id": f"fig{row.index}", "label": name, "status": "error",
                   "progress": progress}
            continue
        usage["inputTokens"] += picture.pop("_in", 0)
        usage["outputTokens"] += picture.pop("_out", 0)
        slide["image"] = {"src": picture["src"], "caption": picture["caption"]}
        yield {"type": "step", "id": f"fig{row.index}", "label": name, "status": "done",
               "progress": progress}
        yield {"type": "slide", "slide": auto_fit(slide), "done": True}
