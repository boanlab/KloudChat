"""Tables, columns and what a slide holds."""

from __future__ import annotations

import base64
import io
import re

import PIL.Image

from app.services import deck, deck_type, figure_text, pictures, slide_patterns
from app.services.deck_export.common import (
    _BODY_BOTTOM,
    _BODY_TOP,
    _K,
    _PAIRED,
    _W,
    _has_pattern_words,
    _u,
    log,
)
from app.services.deck_export.looks import _wrap


def _column_rows(
    columns: list[tuple[str, list[str]]], font: str | None, scale: float, span: float, height: float
) -> float:
    """Item size for row-per-item comparison columns: the larger of `columnRow`, `columnRowSmall`
    at which every item fits two lines (as `_fit_text` wraps), else 0 (dotted list)."""
    if not font or not columns:
        return 0.0
    count = max(len(items) for _, items in columns)
    if not 1 <= count <= 5:
        return 0.0
    row, measure = height / count, (span - 54) * 0.94
    words = [item for _, items in columns for item in items]
    for key in ("columnRow", "columnRowSmall"):
        size = _u(key) * scale
        most = max((len(_wrap(item, font, size, measure)) for item in words), default=0)
        if most <= 2 and most * size * 1.3 + 16 <= row:
            return size
    return 0.0


def _card_words(name: str, text: str, font: str, bold: str, scale: float, width: float) -> float:
    """Height of a large card's name, gap and text; the row's tallest sets every card's words
    at the same height above the foot."""
    name_pt, text_pt = _u("cardNameShort") * scale, _u("cardTextShort") * scale
    return (name_pt * 1.3 * len(_wrap(name, bold, name_pt, width)) + 8
            + text_pt * deck_type.LEADING["cardText"] * len(_wrap(text, font, text_pt, width)))


def _band_labels(
    names: list[str], size: float, width: float, height: float
) -> tuple[float, list[tuple[list[str], float]]]:
    """Bands' label column, as wide as the widest name at `size` (96 pt up to a third of the
    row), and each name's lines and size in it: shrunk to the floor, then wrapped, never cut;
    a tenth to spare for the viewer's own face."""
    need = max((figure_text.width(name, size, bold=True) for name in names), default=0) * 1.1 + 18
    label = max(96.0, min(need, width / 3))
    floor = min(size, deck_type.FLOOR_PT)
    return label, [figure_text.fit(name, label, height, size, bold=True, min_size=floor)
                   for name in names]


#: a cell's left and right margin (pt), as `_build_pptx` sets it
_CELL_MARGIN = 9 * _K


def _cell_lines(text: str, size: float, bold: bool, width: float) -> int:
    """Lines `text` takes in a cell `width` pt wide at `size` pt, wrapped at spaces (a word
    longer than the line breaks where it must, as PowerPoint does)."""
    room = max(width - 2 * _CELL_MARGIN, size)
    count = 0
    for paragraph in str(text).split("\n"):
        line = 0.0
        lines = 1
        for word in paragraph.split(" "):
            span = figure_text.width(word + " ", size, bold=bold)
            if line and line + span > room:
                lines += 1
                line = 0.0
            while span > room:
                lines += 1
                span -= room
            line += span
        count += lines
    return count


def table_fit(rows: list[list[str]], width: float, room: float) -> tuple[float, list[float], bool]:
    """`(cell size pt, row heights pt, fits)` for a table `width` pt wide in `room` pt of height.

    Starts at the size for its row count and steps down to the floor while wrapped rows exceed
    the room (rows grow with their text)."""
    if not rows:
        return 0.0, [], True
    count = max(len(row) for row in rows)
    widths = [width * share for share in deck_type.column_shares(rows)] or [width]
    size = deck_type.table_size(len(rows)) * _K
    floor = float(deck_type.FLOOR_PT)
    while True:
        pad = deck_type.table_pad(len(rows)) * _K
        leading = size * deck_type.LEADING["table"]
        heights = []
        for r, row in enumerate(rows):
            shared = r > 0 and deck_type.shared_value(row, count) is not None
            lines = 1
            for c, text in enumerate(row[:count]):
                if shared and c > 1:
                    break
                span = sum(widths[1:]) if shared and c == 1 else widths[min(c, len(widths) - 1)]
                lines = max(lines, _cell_lines(str(text), size, r == 0 or c == 0, span))
            heights.append(lines * leading + 2 * pad)
        if sum(heights) <= room or size <= floor:
            return size, heights, sum(heights) <= room
        size = max(floor, size - 1.0)


def table_room() -> tuple[float, float]:
    """`(width, height)` pt a table has on a plain content slide."""
    return _W - 144, _BODY_BOTTOM - _BODY_TOP


def _columns_of(data: dict, bullets: list[str], layout: str) -> list[list[str]]:
    """Side-by-side columns: explicit `columns`, else bullets halved."""
    given = [list(c) for c in (data.get("columns") or []) if c]
    if layout == "two-column" and len(given) >= 2:
        return given
    return _split_columns(bullets) if layout == "two-column" else [bullets]


def _split_columns(bullets: list[str]) -> list[list[str]]:
    """Two columns, top-to-bottom then across; one column under five items."""
    if len(bullets) < 5:
        return [bullets]
    half = (len(bullets) + 1) // 2
    return [bullets[:half], bullets[half:]]


#: Foot logo height and width cap.
_LOGO_HEIGHT = 18.0
_LOGO_MAX_WIDTH = 120.0


def _logo_of(tokens: dict[str, str] | None) -> tuple[bytes, float, float] | None:
    """`(bytes, width, height)` of the logo at `_LOGO_HEIGHT`, or None."""
    raw = (tokens or {}).get("logo") or ""
    if not raw.startswith("data:image/"):
        return None
    try:
        blob = base64.b64decode(raw.split(",", 1)[1], validate=False)
        with PIL.Image.open(io.BytesIO(blob)) as picture:
            width, height = picture.size
    except Exception:  # noqa: BLE001 — undecodable mark: none
        log.warning("could not read the design system's logo")
        return None
    if not width or not height:
        return None
    drawn_width = min(_LOGO_MAX_WIDTH, _LOGO_HEIGHT * width / height)
    return blob, drawn_width, _LOGO_HEIGHT * min(1.0, _LOGO_MAX_WIDTH / max(drawn_width, 1e-6))

#: Layouts drawn reversed out of the accent.
_COVERS = ("title", "section", "closing")
#: words centred across the whole slide; a picture there would cover them (web shows none)
_WORDS_ACROSS = ("statement", "quote")


def _written(slides: list[dict]) -> list[dict]:
    """Slides minus `deck.facts.UNWRITTEN` ones; numbering by position."""
    return [
        slide
        for slide in slides
        if not (str(slide.get("body") or "").strip() == deck.facts.UNWRITTEN and not _filled(slide))
    ]


def _filled(slide: dict) -> bool:
    """Whether the slide has more than the placeholder."""
    return any(
        slide.get(key) for key in ("bullets", "rows", "metrics", "chart", "image", *_PAIRED)
    ) or _has_pattern_words(slide, slide_patterns.BY_NAME.get(str(slide.get("layout") or "")))


def _strip_need(
    pairs: list[tuple[str, str]], layout: str, width: float, font: str, bold: str, scale: float
) -> float:
    """Height the compact card strip needs, so no sentence is cut."""
    if layout != "cards" or not pairs:
        return 0.0
    gap = 18.0
    span = (width - gap * (len(pairs) - 1)) / len(pairs)
    name_pt, text_pt = 14.0 * scale, 12.0 * scale
    lead = text_pt * deck_type.LEADING["cardText"]
    return 10 + max(
        26
        + name_pt * 1.3 * max(1, len(_wrap(name, bold, name_pt, span - 28)[:2]))
        + 10 + lead * len(_wrap(text, font, text_pt, span - 28)) + 14
        for name, text in pairs
    )


def _pairs_of(slide: dict, layout: str) -> list[tuple[str, str]]:
    """`[(왼쪽, 오른쪽)]` with both halves filled; else empty."""
    if layout not in _PAIRED:
        return []
    out: list[tuple[str, str]] = []
    for item in slide.get(layout) or []:
        pair = item if isinstance(item, (list, tuple)) else ()
        if len(pair) >= 2 and str(pair[0]).strip() and str(pair[1]).strip():
            out.append((str(pair[0]).strip(), str(pair[1]).strip()))
    return out


def _chart_of(slide: dict) -> dict | None:
    """Drawable chart or None; series cut to the shortest paired length."""
    chart = slide.get("chart")
    if not isinstance(chart, dict):
        return None
    categories = [str(c) for c in (chart.get("categories") or [])]
    series: list[tuple[str, list[float | None]]] = []
    for item in chart.get("series") or []:
        if not isinstance(item, dict):
            continue
        values: list[float | None] = []
        for raw in item.get("values") or []:
            try:
                values.append(float(str(raw).replace(",", "")) if raw is not None else None)
            except (TypeError, ValueError):
                # 「집계 중」, null: a value the source does not have yet is a gap, not the
                # end of the series (the categories after it keep their values)
                values.append(None)
        while values and values[-1] is None:
            values.pop()
        if any(v is not None for v in values):
            series.append((str(item.get("name") or ""), values))
    if not categories or not series:
        return None
    width = min(len(categories), max(len(values) for _, values in series))
    if width < 2:
        return None
    return {
        "kind": "line" if str(chart.get("kind")) == "line" else "bar",
        "unit": str(chart.get("unit") or ""),
        "categories": categories[:width],
        "series": [(name, (values + [None] * width)[:width]) for name, values in series],
    }


def _picture_of(slide: dict) -> tuple[bytes, str] | None:
    """`(bytes, caption)` from `image.data` or a `data:` `image.src`."""
    raw = slide.get("image")
    if not isinstance(raw, dict):
        return None
    caption = str(raw.get("caption") or "")
    data = raw.get("data")
    if isinstance(data, bytes | bytearray) and data:
        return bytes(data), caption
    decoded = pictures.decode(str(raw.get("src") or ""))
    return (decoded[1], caption) if decoded else None


def _fit(data: bytes, *, box: tuple[float, float]) -> tuple[float, float]:
    """Picture size within `box` (pt), aspect kept."""
    max_width, max_height = box
    try:
        with PIL.Image.open(io.BytesIO(data)) as picture:
            width, height = picture.size
    except Exception:  # noqa: BLE001 — unmeasurable picture gets the box
        return max_width, max_height
    if not width or not height:
        return max_width, max_height
    scale = min(max_width / width, max_height / height)
    return width * scale, height * scale


_WRITTEN_NUMBER = re.compile(r"^\s*(?:\d{1,2}|[IVX]{1,4})\s?[.)．:]\s*")


def _without_written_numbers(slides: list[dict]) -> list[dict]:
    """Strips model-written 「01.」 from dividers/agenda (they print their own)."""
    def bare(text: object) -> str:
        return _WRITTEN_NUMBER.sub("", str(text or "")).strip() or str(text or "")

    out = []
    for slide in slides:
        if slide.get("layout") == "section" and slide.get("number"):
            slide = {**slide, "title": bare(slide.get("title"))}
        elif slide.get("layout") == "agenda" and slide.get("bullets"):
            slide = {**slide, "bullets": [bare(b) for b in slide["bullets"]]}
        out.append(slide)
    return out


def figure_sources(slides: list[dict]) -> list[str]:
    """The drawn figures' sources, to lay out ahead (`elk_layout.prepare`) of `to_pptx`."""
    out = []
    for slide in slides:
        made = slide.get("diagram")
        if isinstance(made, dict) and made.get("source"):
            out.append(str(made["source"]))
    return out


def written_slides(slides: list[dict]) -> list[dict]:
    """The slides a `.pptx` gets, in order (what `render_on` draws)."""
    return _written(_without_written_numbers(slides))


def columns_of(data: dict, bullets: list[str]) -> list[list[str]]:
    """A two-column slide's columns, as the export splits them."""
    return _columns_of(data, bullets, str(data.get("layout") or "two-column"))
