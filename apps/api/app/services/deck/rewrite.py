"""Writing one slide again."""

from __future__ import annotations

import re
from typing import Any

from app.core import logs
from app.models.chat import SessionKind
from app.services import revise, slide_patterns
from app.services.context import build_document_messages
from app.services.deck.asks import _NUMBERS_LAYOUTS
from app.services.deck.bullets import _clean_bullets
from app.services.deck.calls import _complete, _json_object
from app.services.deck.cleanup import _rows_any
from app.services.deck.common import log
from app.services.deck.facts import _facts_set
from app.services.deck.fields import _PAIRED, _clean_metrics, _clean_pairs, has_content
from app.services.deck.fit import _fill_pattern, auto_fit, deck_scale
from app.services.deck.layouts import requested_layout
from app.services.deck.notes import (
    _ONLY_GIVEN,
    _plain_notes,
    keep_listed_dates,
    notes_grounded,
    notes_only_given,
    notes_without_echo,
)
from app.services.deck.prompts import _BULLETS_PROMPT, _PROMPTS, _TABLE_PROMPT


class SlideNotWritten(ValueError):
    """Empty rewrite; carries billed usage."""

    def __init__(self, message: str, usage: dict) -> None:
        super().__init__(message)
        self.usage = usage


async def rewrite_slide(
    *,
    request: str,
    slides: list[dict],
    target_id: str,
    model: str,
    api_key: str,
    note: str = "",
    material: list[str] | None = None,
    typed: str = "",
    notes_only: bool = False,
    #: the slide keeps its layout whatever the note says (a check's hand-back)
    keep_layout: bool = False,
) -> tuple[dict, dict]:
    """Rewrites one slide in deck context → `(slide, usage)`; `typed` checked for layout changes."""
    target = next((s for s in slides if s.get("id") == target_id), None)
    if target is None:
        raise KeyError(target_id)
    prompt, layout, room = rewrite_prompt(
        request=request, slides=slides, target_id=target_id, note=note, typed=typed,
        keep_layout=keep_layout)
    text, usage = await _complete(
        model,
        build_document_messages(
            SessionKind.slides, prompt, request=request, untrusted_context=material,
            model=model,
        ),
        api_key,
        room,
    )
    return _finish_rewrite(
        text, usage, target=target, layout=layout, request=request, slides=slides, note=note,
        material=material, typed=typed, notes_only=notes_only)


#: Similarity ratio at or above which a slide line counts as repeating a note line.
_ECHO_RATIO = 0.8
_ECHO_MIN_CHARS = 8


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", str(text or "")).lower()


def strip_note_echo(slide: dict[str, Any], note: str) -> dict[str, Any]:
    """The slide without lines that repeat a line of `note` (the instruction it was rewritten
    under), e.g. 「7장은 필수 요소로 확인」. A line repeats when its letters equal a note line's,
    one contains the other at about the same length, or they are 80% alike."""
    from difflib import SequenceMatcher

    lines = [p for p in (_plain(x) for x in re.split(r"[.\n。;]+|(?<=[」』])\s", note or ""))
             if len(p) >= _ECHO_MIN_CHARS]
    if not lines:
        return slide

    def echoes(text: Any) -> bool:
        mine = _plain(text)
        if len(mine) < _ECHO_MIN_CHARS:
            return False
        for line in lines:
            if mine == line:
                return True
            shorter, longer = sorted((mine, line), key=len)
            if shorter in longer and len(shorter) / len(longer) >= _ECHO_RATIO:
                return True
            if SequenceMatcher(None, mine, line).ratio() >= _ECHO_RATIO:
                return True
        return False

    out = dict(slide)
    if isinstance(out.get("bullets"), list):
        out["bullets"] = [b for b in out["bullets"] if not echoes(b)]
    for key in ("body", "notes"):
        if isinstance(out.get(key), str) and echoes(out[key]):
            out[key] = ""
    return out


def rewrite_prompt(*, request: str, slides: list[dict], target_id: str, note: str = "",
                   typed: str = "", keep_layout: bool = False) -> tuple[str, str, int]:
    """`(prompt, layout, room)` of one slide's rewrite."""
    target = next((s for s in slides if s.get("id") == target_id), None)
    if target is None:
        raise KeyError(target_id)
    outline = "\n".join(f"{i + 1}. {s.get('title') or ''}" for i, s in enumerate(slides))
    written = "\n".join(
        f"{s.get('title')}: {' / '.join(s.get('bullets') or []) or (s.get('body') or '')}"
        for s in slides
        if s.get("id") != target_id
    )
    layout = str(target.get("layout") or "bullets")
    # layout change: user's words first, planner's paraphrase second
    if not keep_layout:
        layout = requested_layout(typed) or requested_layout(note) or layout
    template = _PROMPTS.get(layout) or (_TABLE_PROMPT if layout == "table" else _BULLETS_PROMPT)
    prompt = template.format(
        heading=target.get("title") or "",
        outline=outline,
        written=written[-3000:] or "(none yet)",
        count="6~8" if layout == "two-column" else "3~5",
        request=request[:1500],
    )
    if note.strip():
        # labelled, else read as request
        prompt += f"\n\nWhy this slide is rewritten now (must be reflected):\n{note.strip()[:600]}"

    room = 900 if layout in ("table", "chart", "timeline", "two-column") else 600
    return prompt, layout, room


def _finish_rewrite(text: str, usage: dict, *, target: dict, layout: str, request: str,
                    slides: list[dict], note: str, material: list[str] | None, typed: str,
                    notes_only: bool) -> tuple[dict, dict]:
    """The rewritten slide from the model's answer `text`: the same fields, id, accent and
    picture kept, so a rewrite is always one slide for one slide."""
    parsed = _json_object(text)
    if layout in slide_patterns.BY_NAME and not notes_only:
        # pattern rewrite in own shape; id/accent/picture kept, old fields dropped
        rewritten = {
            k: v for k, v in target.items()
            if k
            not in ("bullets", "body", "rows", "metrics", "chart", "items", "columns", *_PAIRED)
        }
        rewritten["layout"] = layout
        _fill_pattern(rewritten, parsed)
        if has_content(rewritten):
            rewritten["notes"] = str(parsed.get("notes") or target.get("notes") or "").strip()
            fitted = auto_fit(rewritten)
            return keep_listed_dates(fitted, typed), usage
    rows = _rows_any(parsed, text)
    pairs = _clean_pairs(parsed.get(layout), layout) if layout in _PAIRED else []
    bullets = _clean_bullets(parsed.get("bullets"))
    body = str(parsed.get("body") or "").strip()
    notes = str(parsed.get("notes") or "").strip()
    chart = parsed.get("chart") if layout == "chart" else None
    if not (isinstance(chart, dict) and chart.get("categories") and chart.get("series")):
        chart = None
    metrics = _clean_metrics(parsed.get("metrics")) if layout in ("metrics", "big-number") else []
    # notes-only or title-only asks keep the slide
    asked_title = revise.requested_title(typed)
    if not (rows or pairs or bullets or body or notes or chart or metrics):
        if asked_title:
            return {**target, "title": asked_title}, usage
        log.warning(
            "slide rewrite empty for %s: %s", logs.safe(target.get("title")), logs.safe(text[:240])
        )
        raise SlideNotWritten("빈 슬라이드", usage)

    # merged: id, accent, picture survive
    result = {**target}
    if notes_only:
        # notes-only ask: slide words untouched, notes filtered as in drafts
        plain = _plain_notes(notes)
        strict = notes_only_given(notes_without_echo(plain, result), result, request)
        if not strict and _ONLY_GIVEN.search(request or ""):
            # 「적어 준 것만」: reading the slide beats no notes
            strict = notes_only_given(plain, result, request)
        given_text = "\n".join([request, *(material or [])])
        notes = notes_grounded(strict, _facts_set(given_text), given_text)
        if not notes:
            raise SlideNotWritten("노트 없음", usage)
        result["notes"] = notes
        return result, usage
    # title changed only when asked
    new_title = str(parsed.get("title") or "").strip()
    if re.search(r"제목|타이틀|\btitle\b|헤드라인", f"{typed} {note}", re.I):
        # user's quoted title wins; parser tells new from old
        asked = revise.requested_title(typed)
        if asked:
            result["title"] = asked
        elif new_title:
            result["title"] = new_title
    if chart:
        result["chart"] = chart
        result["layout"] = "chart"
        for field in ("bullets", "rows", "metrics", *_PAIRED):
            result.pop(field, None)
        rows, pairs, bullets = [], [], []
    elif metrics:
        result["metrics"] = metrics
        result["layout"] = layout
        for field in ("bullets", "rows", "chart", *_PAIRED):
            result.pop(field, None)
        rows, pairs, bullets = [], [], []
        if layout == "metrics":
            body = ""
    # what the new words are drawn as; an older shape's fields would be drawn first
    structured = bool(chart or metrics or rows or pairs)
    if rows:
        result["rows"] = rows
        result["layout"] = "table"
        for field in ("bullets", "body", "metrics", "chart", *_PAIRED):
            result.pop(field, None)
        bullets, body = [], ""
    elif pairs:
        result[layout] = pairs
        result["layout"] = layout
        others = (f for f in _PAIRED if f != layout)
        for field in ("bullets", "body", "rows", "chart", "metrics", *others):
            result.pop(field, None)
        bullets, body = [], ""
    if (bullets or body) and not structured and layout != str(target.get("layout") or ""):
        # a change of shape asked and words came back: the old shape's fields go
        for field in ("rows", "metrics", "chart", *_PAIRED):
            result.pop(field, None)
        if result.get("layout") in _NUMBERS_LAYOUTS:
            result["layout"] = "bullets"
    if bullets:
        result["bullets"] = bullets
        # old body (maybe UNWRITTEN) must go
        result.pop("body", None)
    if body:
        result["body"] = body
        result.pop("bullets", None)
    if notes:
        result["notes"] = notes
    # verdicts belonged to the old text
    result.pop("factCheck", None)
    result.pop("textScale", None)
    # no line of the note it was rewritten under stays on the slide
    result = strip_note_echo(result, note)
    fitted = auto_fit(result)
    # keeps deck body size unless it must shrink
    own = float(fitted.get("textScale") or 1.0)
    scale = min(own, deck_scale(slides))
    if scale >= 1.0:
        fitted.pop("textScale", None)
    else:
        fitted["textScale"] = scale
    fitted = keep_listed_dates(fitted, typed)
    return fitted, usage
