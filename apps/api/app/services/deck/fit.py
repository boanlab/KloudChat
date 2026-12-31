"""Layout fitted to how much a slide holds."""

from __future__ import annotations

import re

from app.services import (
    deck_type,
    diagram_shapes,
    figure_kinds,
    quality_gate,
    slide_patterns,
    units,
)
from app.services.deck.bullets import _clean_bullets, _within_sentences
from app.services.deck.charts import _clean_chart
from app.services.deck.fields import _PAIRED, _clean_metrics
from app.services.deck.layouts import _HEAD_LINE, _STRUCTURAL
from app.services.deck.notes import _entry_line

#: Shared type scale (`deck_type`); body only steps down (22 → 12 pt), never grows.
_SCALES = deck_type.SCALES
#: Deck-wide body floor; a crowded slide keeps its own smaller step.
_COMMON_FLOOR = _SCALES[1]
#: at 18 pt the words fill under this share of the body: set at 22 pt instead
_SPARSE = 0.5


#: Layouts a drawn figure may replace (steps/timelines draw their own flow).
_DIAGRAM_LAYOUTS = ("bullets", "two-column", "cards", "bands", "tiles")


#: Figure band height above words (slide units).
_FIGURE_BAND = 70.0

#: Words kept under a figure: cards (count, length) or bullet lines.
_UNDER_CARDS = 4
_CARD_CHARS = 44
_UNDER_LINES = 3
_LINE_CHARS = 60
#: Short-line list kept whole under a figure.
_UNDER_LINES_SHORT = 6
_SHORT_LINE_CHARS = 24


def _clipped(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


#: a card under a figure holds more on a row of fewer cards (it wraps, never clipped)
_CARD_ROOM = {1: 120, 2: 90, 3: 60}
_SENTENCE_END = re.compile(r"(?<=[.!?。])\s+|(?<=[다요죠음함됨임])\.\s*")


def _fitted(text: str, limit: int) -> str:
    """`text` within `limit` characters: whole, else its whole leading sentences, else
    clipped."""
    if len(text) <= limit:
        return text
    ends = [m.start() for m in _SENTENCE_END.finditer(text) if 0 < m.start() <= limit]
    if ends and ends[-1] >= limit // 3:
        return text[:ends[-1]].rstrip() + ("." if text[ends[-1] - 1] not in ".!?。" else "")
    return _clipped(text, limit)


def _figure_words(slide: dict) -> str:
    """Every word the slide's figure shows (names, notes, cells, labels)."""
    source = str((slide.get("diagram") or {}).get("source") or "")
    slots = figure_kinds.from_source(source)
    if slots is not None:
        return " ".join(quality_gate._strings(slots))
    try:
        graph = diagram_shapes.parse(source)
    except Exception:  # noqa: BLE001 — unparsed: nothing counts as shown
        graph = None
    if graph is None:
        return ""
    return " ".join([*(n.label for n in graph.nodes.values()),
                     *(e.label for e in graph.edges if e.label)])


def _figure_names(slide: dict) -> list[str]:
    """The names of a fixed-shape figure's parts that it draws with their words (a step and
    its note, a compared aspect and its cells); a bare name (a pillar, a side) draws none."""
    slots = figure_kinds.from_source(str((slide.get("diagram") or {}).get("source") or ""))
    if slots is None:
        return []
    names: list[str] = []
    def walk(value: object) -> None:
        if isinstance(value, dict):
            name = value.get("name") if value.get("note") else value.get("aspect")
            if isinstance(name, str):
                names.append(name)
            for inner in value.values():
                walk(inner)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)
    walk(slots)
    return names


def _names_a_part(line: str, names: list[str]) -> bool:
    """Whether a 「label: words」 line is about one of the figure's parts (「철거: …」 beside
    the step 「철거」, 「시범: …」 beside 「시범 운영」)."""
    label, colon, rest = line.partition(":")
    label = re.sub(r"\s+", "", label)
    if not colon or not rest.strip() or not 2 <= len(label) <= 12:
        return False
    return any(label in re.sub(r"\s+", "", name) or re.sub(r"\s+", "", name) in label
               for name in names)


def _restates(line: str, shown: str) -> bool:
    """Whether a line only says what the figure shows: most of its words, endings off
    (「배치합니다」 → 「배치」), are in the figure."""
    name, colon, rest = line.partition(":")
    if colon and rest.strip() and len(name) <= 12:
        line = rest  # 「구체: 가구를 배치합니다」: the words after a short label
    words = [w for w in re.findall(r"[가-힣A-Za-z0-9%~]+", line) if len(w) >= 2]
    if not words or not shown:
        return False
    seen = sum(word[:max(2, len(word) - 3)] in shown for word in words)
    return seen >= 0.75 * len(words)


#: the body box a figure alone on a slide fills (`deck_export`: slide width less margins,
#: body height less the caption line)
FIGURE_BODY = (deck_type.TITLE_WIDTH * deck_type.K,
               (deck_type.BODY_BOTTOM - deck_type.BODY_TOP) * deck_type.K - 30)


def _figure_alone(slide: dict) -> bool:
    """Whether nothing but the figure is left on the slide."""
    return not any(slide.get(key) for key in (
        "bullets", "body", "rows", "metrics", "chart", "items", "columns", *_PAIRED))


def _figure_adds_nothing(slide: dict, made: dict) -> bool:
    """A free-drawn figure (no fixed shape) on a cards, steps or other paired slide whose
    every box only repeats words the slide already shows."""
    if not any(slide.get(key) for key in _PAIRED):
        return False
    source = str(made.get("source") or "")
    if figure_kinds.from_source(source) is not None:
        return False
    try:
        graph = diagram_shapes.parse(source)
    except Exception:  # noqa: BLE001 — unparsed: keep what was drawn
        graph = None
    if graph is None:
        return False
    labels = [n.label for n in graph.nodes.values()]
    said = " ".join(quality_gate._strings({k: slide.get(k) for k in ("title", *_PAIRED)}))
    return bool(labels) and all(_restates(label, said) for label in labels)


def _words_under_figure(slide: dict) -> None:
    """Figured slide: few words under the figure (≤ 4 cards or ≤ 3 bullets), rest to notes;
    words that only restate the figure go to notes too, and a figure that says it all takes
    the whole body."""
    layout = str(slide.get("layout") or "")
    spill: list[str] = []
    shown = _figure_words(slide)
    if layout == "cards":
        pairs = [p for p in (slide.get("cards") or []) if isinstance(p, list) and p]
        kept: list[list[str]] = []
        shown_count = min(_UNDER_CARDS, sum(
            1 for pair in pairs if not _restates(_entry_line(pair), shown)))
        room = _CARD_ROOM.get(shown_count, _CARD_CHARS)
        for pair in pairs:
            name = str(pair[0]).strip()
            text = " ".join(str(cell).strip() for cell in pair[1:] if str(cell).strip())
            if _restates(f"{name}: {text}" if text else name, shown):
                spill.append(f"{name}: {text}" if text else name)
            elif len(kept) < _UNDER_CARDS:
                kept.append([name, _fitted(text, room)])
                if len(text) > room:
                    spill.append(f"{name}: {text}")
            else:
                spill.append(f"{name}: {text}")
        slide["cards"] = kept
        if not kept:
            slide["layout"] = "bullets"  # the figure says it all: it takes the whole body
            slide.pop("cards", None)
    else:
        lines: list[str] = []
        for key in _PAIRED:
            for pair in slide.pop(key, None) or []:
                if isinstance(pair, dict):  # {"title", "body"} counts as a pair
                    lines.append(_entry_line(pair))
                    continue
                if not isinstance(pair, list) or not pair:
                    continue
                name = str(pair[0]).strip()
                text = " ".join(str(cell).strip() for cell in pair[1:] if str(cell).strip())
                lines.append(f"{name}: {text}" if name and text else name or text)
        # a table's rows under their header, a line each
        rows = [row for row in slide.pop("rows", None) or [] if isinstance(row, list)]
        lines.extend(_entry_line(row) for row in rows[1:] or rows)
        lines.extend(str(b).strip() for b in (slide.get("bullets") or []) if str(b).strip())
        if body := str(slide.get("body") or "").strip():
            lines.append(body)
        lines = [line for line in lines if line]
        said = [line for line in lines if _restates(line, shown)]
        names = _figure_names(slide)
        about = [line for line in lines if _names_a_part(line, names)]
        covered = [line for line in lines if line in about or line in said]
        if about and 4 * len(covered) >= 3 * len(lines):
            # a line per part: the figure's own list again (its notes were drawn from them)
            said = covered
        if said:
            spill.extend(said)
            lines = [line for line in lines if line not in said]
            if not lines:
                # the figure says it all: it takes the whole body
                slide["layout"] = "bullets"
                slide["bullets"], slide["body"] = [], ""
                for key in ("items", "columns", "metrics"):
                    slide.pop(key, None)
                notes = str(slide.get("notes") or "").strip()
                slide["notes"] = "\n".join(filter(None, [notes, *spill]))[:800]
                return
        if not lines:
            # other shapes count as words
            for key in ("items", "columns", "metrics"):
                for entry in slide.get(key) or []:
                    lines.append(_entry_line(entry))
            lines = [line for line in lines if line]
        if not lines:
            # figure alone: notes' opening or source sentence beneath
            drawn_from = str((slide.get("diagram") or {}).get("description") or "")
            source = str(slide.get("notes") or "") or drawn_from
            sentences = re.split(r"(?<=[.!?。다])" + units.NO_NUMBER_DOT_BREAK + r"\s+", source)
            lines = [x.strip() for x in sentences if len(x.strip()) >= 8][:2]
        slide["layout"] = "bullets"
        # short user-written list stays whole (text shrinks)
        keep = _UNDER_LINES_SHORT if len(lines) <= _UNDER_LINES_SHORT and all(
            len(line) <= _SHORT_LINE_CHARS for line in lines
        ) else _UNDER_LINES
        slide["bullets"] = [_fitted(line, _LINE_CHARS) for line in lines[:keep]]
        slide["body"] = ""
        spill = [line for line in lines[:keep] if len(line) > _LINE_CHARS] + lines[keep:]
    if spill:
        notes = str(slide.get("notes") or "").strip()
        slide["notes"] = "\n".join(filter(None, [notes, *spill]))[:800]


def _body_width(slide: dict) -> float:
    """Text column width (slide units), narrowed by a picture."""
    width = float(deck_type.TITLE_WIDTH)
    image = slide.get("image") or {}
    if image.get("src") and slide.get("layout") != "title":
        share = {"small": 0.32, "medium": 0.42, "large": 0.54}.get(
            str(image.get("size") or ""), 0.42
        )
        width = width * (1 - share) - 16
    return width


def _fill_pattern(slide: dict, data: dict) -> None:
    """Pattern field from the answer within limits; bullets when shape mismatches."""
    pattern = slide_patterns.BY_NAME[slide["layout"]]
    if pattern.shape == "pairs":
        raw = data.get("items")
        if raw is None:
            # field named after the layout or an older paired layout, or pairs under bullets
            raw = next((data[k] for k in (slide["layout"], *_PAIRED) if data.get(k)), None)
        if raw is None and any(isinstance(b, (list, dict)) for b in data.get("bullets") or []):
            raw = data["bullets"]
        if items := slide_patterns.clean_pairs(pattern.name, raw):
            slide["items"] = items
            return
    elif pattern.shape == "columns":
        if columns := slide_patterns.clean_columns(pattern.name, data.get("columns")):
            slide["columns"] = columns
            return
    elif pattern.shape == "metrics":
        if metrics := _clean_metrics(data.get("metrics")):
            slide["metrics"] = metrics[: pattern.count[1]]
            return
    elif pattern.shape == "chart":
        chart = data.get("chart")
        if isinstance(chart, dict):
            chart = {**chart, "kind": "bar"}
        if cleaned := _clean_chart(chart):
            cleaned["kind"] = pattern.params.get("kind", "bar")
            slide["chart"] = cleaned
            return
    elif pattern.shape == "text":
        line = " ".join(str(data.get("body") or "").split()).strip('"“”')
        if line:
            slide["body"] = _within_sentences(line, pattern.right_max)
            if slide["body"] != line:
                # the rest is said, not shown
                slide["notes"] = f"{slide.get('notes') or ''} {line}".strip()[:800]
            return
    bullets = _clean_bullets(data.get("bullets"))
    if pattern.shape == "pairs" and (items := _pairs_from_bullets(pattern.name, bullets)):
        # bullet answer reshaped into the pattern
        slide["items"] = items
        return
    slide["layout"] = "bullets"
    slide["bullets"] = bullets


def _pairs_from_bullets(name: str, bullets: list[str]) -> list[list[str]]:
    """Bullets as pattern items (「head: line」 split; optional-right lists whole); `[]` if cut."""
    if not bullets:
        return []
    matches = [_HEAD_LINE.match(b) for b in bullets]
    dashed = [b.split(" – ", 1) for b in bullets]
    if all(matches):
        pairs = [[m.group("head").strip(), m.group("body").strip()] for m in matches if m]
    elif all(len(d) == 2 for d in dashed):
        # 「headline – detail」, a pair joined into a line
        pairs = [[d[0].strip().rstrip("."), d[1].strip()] for d in dashed]
    else:
        pairs = [[b, ""] for b in bullets]
    items = slide_patterns.clean_pairs(name, pairs)
    # cut at a word or a sentence's end is still the item; a half-gone one is not
    return items if len(items) == len(pairs) and all(
        len(new[0]) >= len(old[0]) // 2 for new, old in zip(items, pairs, strict=True)) else []


def _pattern_need(slide: dict, scale: float, width: float) -> float:
    """Pattern body height: text by lines, drawn arrangements by fixed boxes."""
    pattern = slide_patterns.BY_NAME.get(str(slide.get("layout") or ""))
    if pattern is None:
        return 0.0
    U, L = deck_type.units, deck_type.LEADING
    size = U("body") * scale
    if pattern.render == "list":
        left = width * 0.32
        return sum(
            max(
                deck_type.lines(str(i[0]), size, left),
                deck_type.lines(str(i[1]) if len(i) > 1 else "", size, width - left - 16),
            )
            * size
            * L["body"]
            + size * deck_type.BULLET_GAP
            for i in slide.get("items") or []
        )
    if pattern.render == "columns":
        cols = slide.get("columns") or []
        if not cols:
            return 0.0
        span = (width - 16 * (len(cols) - 1)) / len(cols) - 12
        return 24 * scale + max(
            sum(deck_type.lines(str(i), size, span) * size * L["body"] + 4 for i in c["items"])
            for c in cols
        )
    if pattern.render == "text":
        big = U("paragraph") * scale * 1.3
        return deck_type.lines(str(slide.get("body") or ""), big, width * 0.8) * big * 1.3 + 20
    # drawn arrangements shrink to the body box
    return 110.0 * scale


def _need(slide: dict, scale: float) -> float:
    """Body height (slide units) at `scale` plus extra title lines; mirrors `SlideView`."""
    U, L = deck_type.units, deck_type.LEADING
    layout = str(slide.get("layout") or "bullets")
    width = _body_width(slide)
    title = str(slide.get("title") or "")
    title_size = deck_type.title_pt(title) / deck_type.K
    title_lines = deck_type.lines(title, title_size, deck_type.TITLE_WIDTH)
    need = max(0, title_lines - 1) * title_size * L["title"]
    bullets = [str(b) for b in (slide.get("bullets") or []) if str(b).strip()]
    if layout == "agenda":
        size = U("agenda") * scale
        columns = 2 if len(bullets) > 4 else 1
        column_width = (width - 20 * (columns - 1)) / columns - 22
        rows = [
            deck_type.lines(b, size, column_width) * size * L["agenda"] + 10 * scale + 1
            for b in bullets
        ]
        per_column = -(-len(rows) // columns)
        need += max(sum(rows[:per_column]), sum(rows[per_column:]))
    elif layout == "two-column" and len(bullets) >= 5:
        size = U("bodyNarrow") * scale
        column_width = (width - 20) / 2 - 12
        half = -(-len(bullets) // 2)
        cost = [deck_type.lines(b, size, column_width) * size * L["body"] for b in bullets]
        gap = size * deck_type.BULLET_GAP
        need += max(
            sum(cost[:half]) + gap * (half - 1), sum(cost[half:]) + gap * (len(bullets) - half - 1)
        )
    elif bullets:
        size = U("body") * scale
        need += sum(deck_type.lines(b, size, width - 12) * size * L["body"] for b in bullets)
        need += size * deck_type.BULLET_GAP * (len(bullets) - 1)
    if slide.get("body") and not bullets:
        size = U("paragraph") * scale
        need += deck_type.lines(str(slide["body"]), size, width) * size * L["paragraph"] + 2
    # deck-drawn figure: band above words
    figured = bool(slide.get("diagram"))
    if figured:
        need += _FIGURE_BAND + 6
    for key, fixed in (
        ("cards", 36.0 if figured else 104.0),
        ("steps", 0.0),
        ("tiles", 0.0),
        ("bands", 0.0),
        ("timeline", 0.0),
    ):
        pairs = [p for p in (slide.get(key) or []) if isinstance(p, (list, tuple)) and len(p) >= 2]
        if not pairs:
            continue
        if key == "steps":
            span = (width - 8 * (len(pairs) - 1)) / len(pairs)
            text = max(deck_type.lines(str(p[1]), U("stepText") * scale, span) for p in pairs)
            need += (
                8
                + 22
                + 7
                + U("stepName") * scale * 1.3
                + 3
                + text * U("stepText") * scale * L["stepText"]
            )
        elif key == "tiles":
            need += 8 + 62 + 7 + U("tileName") * scale * 1.5 * 2
        else:
            # bands/timelines share the body height
            need += fixed
    rows = slide.get("rows") or []
    if rows:
        # rows sized by count; long cells use the reserve
        need += deck_type.table_row_height(len(rows)) * len(rows)
    if layout in slide_patterns.BY_NAME:
        return need + _pattern_need(slide, scale, width)
    metrics = slide.get("metrics") or []
    if metrics and layout != "big-number":
        need += 6 + 14 + U("metric") * scale * 1.1 + 5 + U("metricLabel") * scale * 1.5 + 16
    return need


def auto_fit(slide: dict) -> dict:
    """Sets `textScale`: 18 pt by default, 22 when the words fill little of the body, a lower
    step (16 → 12) when they overflow; manual scales kept."""
    if (
        slide.get("textScale") not in (None, 1, 1.0)
        or slide.get("layout") in _STRUCTURAL
        and slide.get("layout") != "agenda"
        or slide.get("layout") == "closing"
    ):
        return slide
    room = deck_type.BODY_BOTTOM - deck_type.BODY_TOP
    if _need(slide, 1.0) <= room * _SPARSE and _need(slide, _SCALES[0]) <= room:
        scale = _SCALES[0]
    else:
        scale = next((s for s in _SCALES[1:] if _need(slide, s) <= room), _SCALES[-1])
    if scale == 1.0:
        slide.pop("textScale", None)
    else:
        slide["textScale"] = scale
    return slide


def _body_slides(slides: list[dict]) -> list[dict]:
    return [
        s
        for s in slides
        if (s.get("layout") not in _STRUCTURAL or s.get("layout") == "agenda")
        and s.get("layout") != "closing"
    ]


def harmonize(slides: list[dict]) -> list[dict]:
    """One deck body size: smallest needed step, not below 18 pt (crowded slides keep their own);
    22 only when every body slide is sparse."""
    body = _body_slides(slides)
    needed = [float(s.get("textScale") or 1.0) for s in body]
    common = max(min(needed, default=1.0), _COMMON_FLOOR)
    for slide in body:
        own = float(slide.get("textScale") or 1.0)
        scale = min(own, common)
        if scale == 1.0:
            slide.pop("textScale", None)
        else:
            slide["textScale"] = scale
    return slides


def deck_scale(slides: list[dict]) -> float:
    """Deck body size: the step most body slides use."""
    body = _body_slides(slides)
    if not body:
        return 1.0
    seen = [float(s.get("textScale") or 1.0) for s in body]
    return max(set(seen), key=lambda value: (seen.count(value), value))
