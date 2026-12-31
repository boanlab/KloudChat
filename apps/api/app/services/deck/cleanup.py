"""Leftovers of model output removed."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from app.services import hangul, internal_words, key_figures, placeholders, quality_gate, units
from app.services.deck.calls import _rows_from_text
from app.services.deck.common import log
from app.services.deck.facts import UNWRITTEN
from app.services.deck.fields import _clean_rows, has_content
from app.services.deck.fit import auto_fit
from app.services.deck.layouts import _STRUCTURAL
from app.services.deck.notes import unnumbered

#: slide numbers a written agenda line cites: 「(슬라이드 1~4)」 「(4~8번)」 「(11번)」
_AGENDA_NUMBERS = re.compile(
    r"(?P<pre>슬라이드\s{0,2})?(?<![\d.,])(?P<a>\d{1,2})"
    r"(?:\s{0,2}(?P<dash>[~∼〜\-–])\s{0,2}(?P<b>\d{1,2}))?(?P<post>\s{0,2}번(?!째))?(?![\d.,%])"
)


def _renumbered(line: str, slides: list[dict], before: list[dict]) -> str:
    """`line`'s slide numbers (counted from the title slide, as `before` stood) moved to where
    those slides now are, slides added between them taken into the span."""
    where = {id(s): i + 1 for i, s in enumerate(slides)}

    def span(a: int, b: int) -> tuple[int, int] | None:
        kept = [where[id(before[i - 1])] for i in range(a, b + 1) if id(before[i - 1]) in where]
        if not kept:
            return None
        after = [where[id(before[i - 1])] for i in range(b + 1, len(before) + 1)
                 if id(before[i - 1]) in where]
        # added slides up to the next kept one belong to this span
        return min(kept), (min(after) - 1 if after else len(slides))

    def fix(m: re.Match) -> str:
        if not (m.group("pre") or m.group("post")):
            return m.group(0)
        a, b = int(m.group("a")), int(m.group("b") or m.group("a"))
        if not 1 <= a <= b <= len(before) or (got := span(a, b)) is None:
            return m.group(0)
        lo, hi = got
        numbers = f"{lo}" if lo == hi else f"{lo}{m.group('dash') or '~'}{hi}"
        return f"{m.group('pre') or ''}{numbers}{m.group('post') or ''}"

    return _AGENDA_NUMBERS.sub(fix, line)


def refresh_agenda(slides: list[dict], before: list[dict]) -> None:
    """After slides were dropped or added, the agenda lists the deck as it now is: lines drawn
    from slide titles redrawn, dropped slides' lines removed, cited slide numbers moved."""
    now = {unnumbered(str(s.get("title") or "")) for s in slides}
    was = {unnumbered(str(s.get("title") or "")) for s in before}
    gone = was - now
    for slide in slides:
        if slide.get("layout") != "agenda":
            continue
        lines = [str(b) for b in slide.get("bullets") or []]
        if lines and all(line in was for line in lines):
            slide["bullets"] = _agenda_lines(slides)
        else:
            if gone:
                lines = [b for b in lines if unnumbered(b) not in gone]
            slide["bullets"] = [_renumbered(b, slides, before) for b in lines]
        auto_fit(slide)


def _bullets_from_notes(notes: object, limit: int = 4) -> list[str]:
    """Speaker notes as bullets when the number guard emptied a chart/metrics slide."""
    text = " ".join(str(n) for n in notes) if isinstance(notes, list) else str(notes or "")
    stops = r"(?<=[.!?。])" + units.NO_NUMBER_DOT_BREAK + r"\s+|(?<=다\.)\s*"
    parts = [p.strip() for p in re.split(stops, text) if p.strip()]
    return [p.rstrip(".。")[:60] for p in parts[:limit] if len(p) >= 4]


def repeats_table(rows: list[list[str]], earlier: list[Any]) -> bool:
    """Whether the body rows of `rows` (two or more) are all rows of a table shown before:
    the same table again under another title or header."""
    def body(table: Any) -> set[tuple[str, ...]]:
        if not isinstance(table, list):
            return set()
        return {tuple(" ".join(str(c).split()).lower() for c in row)
                for row in table[1:] if isinstance(row, list)}

    mine = body(rows)
    return len(mine) >= 2 and any(mine <= body(table) for table in earlier)


def dedupe_rows(rows: list[list[str]]) -> list[list[str]]:
    """Drops later table rows repeating an earlier row (same numbers + 2 shared words)."""
    if len(rows) < 3:
        return rows

    def words(row: list[str]) -> set[str]:
        return {w for w in re.findall(r"[가-힣A-Za-z]{2,}", " ".join(map(str, row)))}

    def numbers(row: list[str]) -> set[str]:
        found = re.findall(r"\d[\d,]*(?:\.\d+)?", " ".join(map(str, row)))
        return {n.replace(",", "") for n in found}

    kept = [rows[0]]
    for row in rows[1:]:
        mine_n, mine_w = numbers(row), words(row)
        same = any(
            (mine_n and mine_n <= numbers(prev) and len(mine_w & words(prev)) >= 2)
            or (not mine_n and mine_w and mine_w <= words(prev))
            for prev in kept[1:]
        )
        if not same:
            kept.append(row)
    return kept if len(kept) >= 2 else rows


def _rows_any(parsed: dict[str, Any], text: str) -> list[list[str]]:
    """Table rows in any given form: `rows`, `table`, objects, or pipe text."""
    for key in ("rows", "table", "cells"):
        value = parsed.get(key)
        header = next((h for k in ("header", "headers", "columns")
                       if isinstance(h := parsed.get(k), list) and h
                       and all(isinstance(c, (str, int, float)) for c in h)), None)
        if isinstance(value, dict):
            header = next((h for k in ("header", "headers", "columns")
                           if isinstance(h := value.get(k), list) and h), header)
            value = value.get("rows") or value.get("cells")
        if isinstance(value, list) and value and all(isinstance(r, dict) for r in value):
            keys = list(value[0].keys())
            value = [keys, *[[str(r.get(k, "")) for k in keys] for r in value]]
        elif (header and isinstance(value, list) and value
              and all(isinstance(r, list) for r in value)
              and [str(c).strip() for c in value[0]] != [str(c).strip() for c in header]):
            # header apart from the value rows
            value = [list(header), *value]
        if rows := _clean_rows(value):
            return rows
    return _clean_rows(_rows_from_text(text))


#: a note sentence handing over to a slide that is not there
_NEXT_SLIDE = re.compile(
    r"[^.!?\n]*(?:다음\s{0,2}(?:으로|슬라이드|장)|이어서|이제\s{0,2}(?:다음|이어))[^.!?\n]*"
    r"(?:살펴보|보겠|넘어가|알아보|이어가)[^.!?\n]*[.!?]?\s*")


def end_without_next(slides: list[dict]) -> list[int]:
    """The last slide's notes lose a 「다음으로 … 살펴보겠습니다」 hand-over; returns indices."""
    if not slides or not isinstance(slides[-1].get("notes"), str):
        return []
    notes = slides[-1]["notes"]
    kept = _NEXT_SLIDE.sub("", notes).strip()
    if kept == notes.strip() or not kept:
        return []
    slides[-1]["notes"] = kept
    return [len(slides) - 1]


def mend_mixed_script(slides: list[dict], vocabulary: str) -> list[int]:
    """Mends Cyrillic slipped into Hangul (「프로мп트」); returns indices."""
    deck_words = " ".join(json.dumps(s, ensure_ascii=False) for s in slides)
    words = f"{vocabulary[:20000]} {deck_words}"

    def fix(value):
        if isinstance(value, str):
            value, kana = hangul.repair_kana(value, vocabulary[:20000])
            mended, slips = hangul.repair_mixed_script(value, words)
            slips = kana + slips
            # written 「A × B → D」 with a wrong D
            worked = units.fix_written_sums(units.fix_written_arithmetic(mended))
            return worked, bool(slips) or worked != mended
        if isinstance(value, list):
            pairs = [fix(v) for v in value]
            return [v for v, _ in pairs], any(c for _, c in pairs)
        return value, False

    changed = []
    for index, slide in enumerate(slides):
        hit = False
        for key in ("title", "body", "notes", "bullets", "items", "cards", "steps", "tiles",
                    "timeline", "bands", "columns", "rows", "metrics"):
            if key in slide:
                slide[key], did = fix(slide[key])
                hit = hit or did
        if hit:
            changed.append(index)
    return changed


_NOTE_WRAPPER = re.compile(
    r'^\s*\{\s*\\?"[a-z_]{3,30}\\?"\s*:\s*\\?"?(?P<body>.*?)\\?"?\s*\}?\s*$', re.S
)


def _mend_operands(value, settled):
    if isinstance(value, str):
        return key_figures.mend_operands(value, settled)
    if isinstance(value, list):
        return [_mend_operands(v, settled) for v in value]
    if isinstance(value, dict):
        return {k: _mend_operands(v, settled) for k, v in value.items()}
    return value


def mend_scaled_numbers(slides: list[dict], material: str) -> list[int]:
    """Restores amounts off by a power of ten from the material's; returns changed slides."""
    changed: list[int] = []
    for index, written, said in quality_gate.scaled_numbers(slides, material):

        def swap(value, _old=written, _new=said):
            if isinstance(value, str):
                return value.replace(_old, _new)
            if isinstance(value, list):
                return [swap(v) for v in value]
            if isinstance(value, dict):
                return {k: swap(v) for k, v in value.items()}
            return value

        slide = slides[index]
        slides[index] = {k: (v if k in ("image", "id") else swap(v)) for k, v in slide.items()}
        log.info("slide %d: %r put back to the material's %r", index + 1, written, said)
        changed.append(index)
    return sorted(set(changed))


#: a bracket around a value already written (「[구체적 하락 수치: 3.1포인트]」)
_WRAPPED_VALUE = re.compile(
    r"(?<!\[)\[(?P<label>[가-힣][^\[\]\n:：]{0,30}?)\s?[:：]\s?(?P<value>[^\[\]\n]{0,40}?\d"
    r"[^\[\]\n]{0,20}?)\](?!\()")
#: a template blank in slide words (「[장점]」, 「[구조 설명]」, 「[경량화 필요성 구체적 수치]」)
_TEMPLATE_BLANK = re.compile(r"(?<!\[)\[[가-힣][가-힣 ·]{0,24}\](?![(\[])")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
#: blanks on one slide that make it a template, not a slide
TEMPLATE_BLANKS = 3


def _map_words(value: Any, fix: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return fix(value)
    if isinstance(value, list):
        return [_map_words(v, fix) for v in value]
    if isinstance(value, dict):
        return {k: _map_words(v, fix) for k, v in value.items()}
    return value


def unwrap_known_values(slides: list[dict], material: str) -> list[int]:
    """A bracket around a value the material gives taken off (「[구체적 하락 수치: 3.1포인트]」
    → 「구체적 하락 수치: 3.1포인트」); a value not in the material stays."""
    known = set(_NUMBER.findall(material or ""))
    changed: list[int] = []

    def fix(text: str) -> str:
        def unwrap(m: re.Match) -> str:
            numbers = _NUMBER.findall(m.group("value"))
            if numbers and all(n in known for n in numbers):
                return f"{m.group('label').strip()}: {m.group('value').strip()}"
            return m.group(0)

        return _WRAPPED_VALUE.sub(unwrap, text)

    for index, slide in enumerate(slides):
        mended = {k: (v if k in ("image", "id", "diagram", "chart") else _map_words(v, fix))
                  for k, v in slide.items()}
        if mended != slide:
            slides[index] = mended
            changed.append(index)
    return changed


def template_blanks(slide: dict) -> list[str]:
    """The template blanks on a slide (「[장점]」 in every cell of a comparison table); a field
    the person fills in (「[담당자]」 「[기한]」 「[금액]」) is not one."""
    words = quality_gate._strings({k: v for k, v in slide.items()
                                   if k not in ("image", "diagram", "id")})
    return [m.group(0) for text in words for m in _TEMPLATE_BLANK.finditer(text)
            if not any(pattern.search(m.group(0)) for pattern, _ in placeholders._FIELD_NAMES)
            and not re.search(r"이름|성명|서명|연락|날짜|일시|시간|주소", m.group(0))]


#: Note turning into deck Markdown: heading, fence, 「발표 노트」 label.
_DECK_IN_NOTES = re.compile(r"(?:^|\s)#{1,3}\s|```|\*{1,2}발표\s?노트\*{1,2}|(?:^|\s)-{2,3}\s+#")
#: Next slides' JSON run on after a note.
_JSON_RUN_ON = re.compile(
    r'\\?"\s*[}\]]{1,4}\s*,?\s*[\[{]\s*\\?"(?:title|bullets|layout|speaker_notes|notes|body|rows|chart|slides)'
    r'\\?"\s*:|\\?"\s*[}\]]{0,4}\s*,\s*\\?"(?:title|bullets|layout|speaker_notes|notes|body|rows|chart)\\?"\s*:')
#: a JSON list of strings run into a note: 「…발굴 방법", "3. 중간 점검", …」
_NOTE_LIST_RUN_ON = re.compile(r'\\?"\s*,\s*\\?"')
#: Latin words a Korean deck may keep: names, acronyms, units, links.
_KEPT_LATIN = re.compile(r"https?://\S+|\b[A-Z0-9][A-Z0-9.&/+-]{0,9}\b|\b[A-Z][a-z]{1,20}(?:[A-Z][a-z]{1,20}){1,6}\b")


def foreign_slides(slides: list[dict], request: str) -> list[int]:
    """Slides of a Korean request written in another language (names/acronyms/links excepted)."""
    from app.services.context import instruction_part

    asked = instruction_part(request or "")
    if len(re.findall(r"[가-힣]", asked)) < 2 * len(re.findall(r"[A-Za-z]", asked)):
        return []
    out = []
    for index, slide in enumerate(slides):
        words = "\n".join(quality_gate._strings({k: v for k, v in slide.items()
                                                 if k not in ("image", "id", "layout", "accent")}))
        words = re.sub(r"```.*?```", "", words, flags=re.S)
        latin = len(re.findall(r"[A-Za-z]", _KEPT_LATIN.sub("", words)))
        if latin > 40 and latin > len(re.findall(r"[가-힣]", words)):
            out.append(index)
    return out


def strip_json_residue(slides: list[dict]) -> list[int]:
    """Strips leftover JSON wrappers from notes/body; returns changed slides."""
    changed = []
    for index, slide in enumerate(slides):
        hit = False
        for key in ("notes", "body"):
            text = slide.get(key)
            if not isinstance(text, str):
                continue
            clean = text
            if m := _NOTE_WRAPPER.match(clean):
                clean = m.group("body")
            clean = re.sub(r'\s*\\?"\s*\}\s*$', "", clean).replace('\\"', '"').strip()
            if run_on := _JSON_RUN_ON.search(clean):
                clean = clean[:run_on.start()].rstrip()
            if key == "notes" and (run_on := _NOTE_LIST_RUN_ON.search(clean)):
                # the note up to its last whole sentence before the run-on list
                head = clean[:run_on.start()]
                ends = [m.end() for m in re.finditer(r"[.!?。](?=\s|$)", head)]
                clean = head[:ends[-1]].strip() if ends else ""
            if key == "notes" and clean.endswith('"') and clean.count('"') % 2:
                clean = clean[:-1].rstrip()  # a stray closing quote: 「…잡아 줍니다."」
            if key == "notes" and (rest := _DECK_IN_NOTES.search(clean)):
                # whole-deck Markdown pasted after the note
                clean = clean[:rest.start()].rstrip(" -—")
            if clean != text:
                slide[key] = clean
                hit = True
        if hit:
            changed.append(index)
    return changed


#: the writer's own JSON in slide words: 「[ { "slide_id": "slide-cover」, 「{"notes": …」 (a
#: lecture's JSON example names other keys and stays)
_JSON_FRAGMENT = re.compile(
    r'(?:[\[{]\s{0,4})+\\?"(?:slide_?id|slides|title|subtitle|bullets|layout|notes|'
    r'speaker_notes|body|rows|chart|items|columns|metrics|id|type)\\?"\s{0,4}[:,\]}]'
    r'|\\?"slide_id\\?"')
#: a spoken sentence's end: punctuation, or a Korean final ending (「…입니다」 「…해요」), not
#: a noun that ends in the same letter (「…전략 개요」 「…필요」)
_SPOKEN_END = re.compile(
    r"(?:[.!?。…]|(?<=니다)|(?<=[아어에예해세지네군래죠]요)|(?<=죠)|(?<=니까)|(?<=[가-힣]다))"
    r"[\"'」』”’)\]]{0,2}(?=\s|$)")
#: a note's last word stopping before its verb: 「…돌파한 결과임을」 「…비교하고」
_CUT_WORD = re.compile(r"[가-힣](?:을|를|은|는|의|에|에서|와|과|으로|로|며|하고|및|등)$")


def finished_notes(notes: str) -> str:
    """Notes cut back to their last whole sentence (「… 412ms에서 38ms로」 broke off); notes
    with no sentence end at all are left as they are, unless they stop before their verb
    (「…결과임을」): those are empty, for `fill_missing_notes` to say the slide instead."""
    text = (notes or "").rstrip()
    ends = list(_SPOKEN_END.finditer(text))
    if not text or (ends and ends[-1].end() == len(text)):
        return text
    if ends:
        return text[: ends[-1].end()].rstrip()
    # no whole sentence at all: nothing to cut back to; a broken-off one is no speech
    return "" if _CUT_WORD.search(text) else text


def _leaf_clean(text: str) -> str:
    """Slide words without the writer's internal text: a JSON fragment and what follows it,
    the 「이 장을 쓰지 못했습니다」 stand-in."""
    if m := _JSON_FRAGMENT.search(text):
        text = text[: m.start()].rstrip(" \t-—:,")
    return "" if text.strip().strip("> ") == UNWRITTEN else text


def strip_internal_text(slides: list[dict]) -> list[int]:
    """Internal text the writer left on slides taken off: JSON fragments, the unwritten
    stand-in (kept only while nothing else is on the slide), broken-off notes."""
    changed: list[int] = []
    for index, slide in enumerate(slides):
        before = json.dumps(slide, ensure_ascii=False, sort_keys=True, default=str)
        body = str(slide.get("body") or "").strip()
        for key, value in list(slide.items()):
            if key in ("id", "layout", "image", "diagram", "chart", "accent", "body"):
                continue
            if isinstance(value, str):
                slide[key] = _leaf_clean(value)
            elif isinstance(value, list):
                kept = []
                for item in value:
                    if isinstance(item, str):
                        item = _leaf_clean(item)
                        if not item.strip():
                            continue
                    elif isinstance(item, list):
                        item = [_leaf_clean(c) if isinstance(c, str) else c for c in item]
                    kept.append(item)
                slide[key] = kept
        if body == UNWRITTEN:
            # the stand-in goes once anything else is on the slide
            slide.pop("body")
            if not has_content(slide):
                slide["body"] = UNWRITTEN
        elif body:
            slide["body"] = _leaf_clean(str(slide["body"])) or ""
            if not slide["body"]:
                slide.pop("body")
        if isinstance(slide.get("notes"), str):
            # the writer's instructions and work account are not what the speaker says
            slide["notes"] = finished_notes(internal_words.strip_work_sentences(slide["notes"]))
        if json.dumps(slide, ensure_ascii=False, sort_keys=True, default=str) != before:
            changed.append(index)
    return changed


def unshippable(slide: dict) -> str:
    """Why a slide must not reach the person as it is, or ''."""
    if str(slide.get("body") or "").strip() == UNWRITTEN:
        return "unwritten"
    if not has_content(slide):
        return "empty"
    words = "\n".join(quality_gate._strings({k: v for k, v in slide.items()
                                             if k not in ("image", "diagram")}))
    if _JSON_FRAGMENT.search(words) or UNWRITTEN in words:
        return "internal"
    return ""


_AGENDA_LINES = 10


def _agenda_lines(slides: list[dict]) -> list[str]:
    """Agenda lines: dividers when ≥ 2, else body slides; at most ten, set in two columns
    past four."""
    names = [s["title"] for s in slides if s.get("layout") == "section"]
    if len(names) < 2:
        names = [s["title"] for s in slides if s.get("layout") not in (*_STRUCTURAL, "closing")]
    return [unnumbered(str(n)) for n in names if str(n).strip()][:_AGENDA_LINES]
