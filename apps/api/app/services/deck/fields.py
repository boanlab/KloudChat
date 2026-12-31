"""The fields of a slide, cleaned."""

from __future__ import annotations

import re
from typing import Any

from app.services.deck.layouts import _MAX_CELL, _MAX_COLUMNS, _MAX_ROWS, _STRUCTURAL

_MAX_METRICS = 4
_MAX_VALUE = 12
_MAX_LABEL = 16


#: Date-part metric labels; whole word (`일자` ⊂ 일자리).
_CALENDAR = re.compile(
    r"^(년도|연도|마감|기한|일자|신청월|개강|종강|년|월|일|요일"
    r"|마감일|마감월|마감년도|신청일|시작일|종료일|개강일|종강일|접수일|발표일)$"
)


#: a value that is only a blank to fill: 「[금액]」「[ ]」
_BLANK_VALUE = re.compile(r"\[[^\[\]]{0,20}\]")


def blank_numbers(slide: dict) -> bool:
    """Whether a big-number or metrics slide has only blanks for its values, or a statement
    slide's key phrase is a blank (「[금액] 소요」)."""
    if slide.get("layout") == "statement":
        return bool(_BLANK_VALUE.search(str(slide.get("title") or "")))
    if slide.get("layout") not in ("big-number", "metrics"):
        return False
    values = [str(m[0]).strip() for m in slide.get("metrics") or []
              if isinstance(m, (list, tuple)) and m]
    return bool(values) and all(_BLANK_VALUE.fullmatch(v) for v in values)


def _label_fit(label: str) -> str:
    """Metric label within `_MAX_LABEL` wide characters (Latin counts half), cut between words:
    「Local accuracy above 20 pages」 whole, never 「Local accuracy a」."""
    def width(text: str) -> float:
        return sum(0.55 if ord(ch) < 0x2E80 else 1.0 for ch in text)

    if width(label) <= _MAX_LABEL:
        return label
    kept = ""
    for word in label.split(" "):
        if width(f"{kept} {word}".strip()) > _MAX_LABEL:
            break
        kept = f"{kept} {word}".strip()
    kept = re.sub(r"\s+(?:a|an|the|of|in|on|at|for|to|and|or|by|with|above|below|over|under"
                  r"|vs\.?|및|와|과|의)$", "", kept, flags=re.I)
    return kept or label[:_MAX_LABEL]


def _clean_metrics(value: Any) -> list[list[str]]:
    """`[[값, 이름]]` pairs; half-empty and date-part labels dropped."""
    items = value if isinstance(value, list) else []
    out: list[list[str]] = []
    for item in items[:_MAX_METRICS]:
        pair = item if isinstance(item, list) else []
        if len(pair) < 2:
            continue
        figure = str(pair[0]).strip()[:_MAX_VALUE]
        label = _label_fit(" ".join(str(pair[1]).split()))
        last = label.split()[-1] if label.split() else ""
        if figure and label and not _CALENDAR.match(last):
            out.append([figure, label])
    return out


#: Paired layout → (max pairs, left max, right max chars).
_PAIRED = {
    "bands": (4, 10, 90),
    "tiles": (6, 4, 24),
    "timeline": (7, 12, 60),
    "steps": (5, 12, 60),
    "cards": (4, 14, 80),
}


def _cut(text: str, limit: int) -> str:
    """`text` within `limit`, never through a word: a name a little over keeps its last
    letters (「KorQuAD-RAG」), a longer run stops at a space."""
    if len(text) <= limit:
        return text
    if not (re.match(r"[\w-]", text[limit - 1]) and re.match(r"[\w-]", text[limit])):
        return text[:limit].rstrip()
    end = re.match(r"[\w-]*", text[limit:]).end() + limit
    if end <= limit + max(3, limit // 2):
        return text[:end]
    space = text.rfind(" ", 0, limit)
    return text[:space].rstrip() if space > 0 else text[:limit]


def _clean_pairs(value: Any, layout: str) -> list[list[str]]:
    """`[[왼쪽, 오른쪽]]` within `_PAIRED` bounds; half-empty dropped."""
    count, left_max, right_max = _PAIRED[layout]
    items = value if isinstance(value, list) else []
    out: list[list[str]] = []
    for item in items[:count]:
        pair = item if isinstance(item, list) else []
        if len(pair) < 2:
            continue
        left = " ".join(str(pair[0]).split())
        # a band's Latin name (「kube-controller-manager」) is half as wide a letter: the
        # renderers fit it to its label, so it is never cut through
        left = _cut(left, left_max if layout != "bands" or re.search(r"[가-힣]", left)
                    else 2 * left_max + 4)
        right = _cut(" ".join(str(pair[1]).split()), right_max)
        if left and right:
            out.append([left, right])
    return out


def _cell(text: str) -> str:
    """A table cell within `_MAX_CELL`, cut at a word (`_cut`) and never inside a bracket
    it opened."""
    text = " ".join(text.split())
    if len(text) <= _MAX_CELL:
        return text
    cut = _cut(text, _MAX_CELL)
    if cut.count("(") > cut.count(")"):
        rest = text[len(cut):]
        if rest.startswith(")") and len(cut) < _MAX_CELL + 12:
            return cut + ")"
        cut = cut[: cut.rfind("(")].rstrip() or cut
    return cut


def _transposed(rows: list[Any]) -> list[Any]:
    """`rows` turned so items stand as rows when the table is too wide for the slide but its
    transpose fits, so no column is lost to the five-column cap."""
    grid = [row for row in rows if isinstance(row, list)]
    if len(grid) != len(rows) or len(grid) < 2:
        return rows
    width = max(len(row) for row in grid)
    if width <= _MAX_COLUMNS or len(grid) > _MAX_COLUMNS or width > _MAX_ROWS:
        return rows
    padded = [list(row) + [""] * (width - len(row)) for row in grid]
    return [[padded[r][c] for r in range(len(padded))] for c in range(width)]


def _clean_rows(value: Any) -> list[list[str]]:
    """Bounded table rows, ragged padded; empty under two rows. A table too wide but not too
    long is turned, not cut."""
    rows = _transposed(value if isinstance(value, list) else [])
    out: list[list[str]] = []
    for row in rows[:_MAX_ROWS]:
        if not isinstance(row, list):
            continue
        cells = [
            _cell(re.sub(r"\*\*(.+?)\*\*", r"\1", str(cell)).replace("`", "").strip())
            for cell in row[:_MAX_COLUMNS]
        ]
        if any(cells):
            out.append(cells)
    if len(out) < 2:
        return []
    width = max(len(row) for row in out)
    return [row + [""] * (width - len(row)) for row in out]


#: All content fields (paired from `_PAIRED`); drawn figures count as content.
_CONTENT_FIELDS = (
    "bullets", "body", "rows", "metrics", "chart", "diagram", "items", "columns", *_PAIRED
)


def table_values(slide: dict) -> bool:
    """Whether a table slide shows values: a row under the header with a filled cell past the
    row's name (a header alone, or names with empty cells, compares nothing)."""
    rows = slide.get("rows")
    if slide.get("layout") != "table" or not isinstance(rows, list) or len(rows) < 2:
        return False
    return any(isinstance(r, list) and any(str(c).strip() for c in (r[1:] if len(r) > 1 else r))
               for r in rows[1:])


def has_content(slide: dict) -> bool:
    """Whether the slide has content; structural slides by title alone."""
    if slide.get("layout") in _STRUCTURAL:
        return True
    for field in _CONTENT_FIELDS:
        value = slide.get(field)
        if isinstance(value, str):
            if value.strip():
                return True
        elif value:
            return True
    return False


def filled(slides: list[dict]) -> list[dict]:
    """Slides with something on them."""
    return [s for s in slides if has_content(s)]
