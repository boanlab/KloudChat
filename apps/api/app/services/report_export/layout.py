"""Numbering, columns, sizes and page furniture the formats share."""

from __future__ import annotations

import io
import math
import re
import unicodedata
from typing import Any

import PIL.Image
from reportlab.lib.units import mm

from app.services import doc_formats, doc_type, pictures, richtext, table_figures
from app.services.report_export.common import _strip_inline
from app.services.report_export.markdown import _as_grid, _markdown_to_lines

_TEXT_KINDS = ("body", "bullet", "number", "gaejo", "remark", "attach")
_ATTACH_LINE = re.compile(r"^붙임(?:[\s\u00a0]{1,8}(.*))?$")


def _gaejo_lines(lines: list[tuple[str, Any, str, int]]) -> list[tuple[str, Any, str, int]]:
    """개조식 body lines: bullets by depth, ※ remarks, 붙임 items."""
    out: list[tuple[str, Any, str, int]] = []
    attaching = False
    for kind, text, marker, depth in lines:
        if kind == "bullet":
            level = min(depth, len(doc_formats.GAEJO_MARKERS) - 1)
            if str(text).startswith("※"):
                out.append(("remark", str(text)[1:].strip(), "※", level))
            else:
                out.append(("gaejo", text, doc_formats.GAEJO_MARKERS[level], level))
            attaching = False
            continue
        if kind == "body" and str(text).startswith("※"):
            # orphan ※ at ○ depth
            out.append(("remark", str(text)[1:].strip(), "※", 1))
            attaching = False
            continue
        if kind == "body" and (found := _ATTACH_LINE.match(str(text))):
            out.append(("attach", (found.group(1) or "").strip(), "붙임", 0))
            attaching = True
            continue
        if kind == "number" and attaching:
            out.append(("attach", f"{marker} {text}", "", 1))
            continue
        attaching = False
        out.append((kind, text, marker, depth))
    return out


#: 공문 항목 기호 by level (1. → 가. → 1) → 가)); 「1)」 kept apart from 「1.」 before parsing
_OFFICIAL_PAREN = "\u2063"
_OFFICIAL_ITEM = re.compile(
    rf"^(?:(?P<hangul>[가-하])\.|{_OFFICIAL_PAREN}(?P<paren>\d{{1,2}})\)|(?P<hparen>[가-하])\))\s+(?P<text>.+)$")


#: an item marker the writer typed after the one the format gives (「가. 1. 목적」)
_TYPED_MARKER = re.compile(r"^(?:\d{1,2}[.)]|[가-하][.)]|\(\d{1,2}\)|\([가-하]\))\s{1,4}(?=\S)")


def _untyped(text: Any) -> Any:
    """`text` without a second, typed item marker at its start: one number per item."""
    return _TYPED_MARKER.sub("", text, count=1) if isinstance(text, str) else text


def _official_lines(content: str, grids) -> list[tuple[str, Any, str, int]]:
    """공문 body lines: 1. / 가. / 1) / 가) as hanging items indented by level (규칙 제2조),
    not a Markdown list beside flush-left 가. lines; ※ under the item above."""
    marked = re.sub(r"(?m)^\s{0,8}(\d{1,2})\)\s+", lambda m: f"{_OFFICIAL_PAREN}{m.group(1)}) ",
                    str(content or ""))
    out: list[tuple[str, Any, str, int]] = []
    level = -1
    for kind, text, marker, depth in _markdown_to_lines(marked, grids):
        if kind == "number":
            level = min(depth, 3)
            out.append(("gaejo", _untyped(text), marker, level))
            continue
        if kind == "body" and (item := _OFFICIAL_ITEM.match(str(text))):
            level = 1 if item.group("hangul") else 2 if item.group("paren") else 3
            mark = (f"{item.group('hangul')}." if item.group("hangul") else
                    f"{item.group('paren')})" if item.group("paren") else f"{item.group('hparen')})")
            out.append(("gaejo", _untyped(item.group("text").strip()), mark, level))
            continue
        if kind == "heading":
            # the heading's own number comes from the format; one the writer typed goes
            text = _untyped(str(text))
        if kind == "body" and str(text).startswith("※"):
            out.append(("remark", str(text)[1:].strip(), "※", max(level + 1, 0)))
            continue
        if kind == "body" and (found := _ATTACH_LINE.match(str(text))):
            out.append(("attach", (found.group(1) or "").strip(), "붙임", 0))
            level = -1
            continue
        if kind == "body":
            text = str(text).replace(_OFFICIAL_PAREN, "")
        out.append((kind, text, marker, depth))
    return out


def _closed(lines: list[tuple[str, Any, str, int]], gap: str) -> list[tuple[str, Any, str, int]]:
    """Lines ending in 「끝.」 (시행규칙 제4조제5항); a typed 「끝.」 is replaced."""
    kept: list[tuple[str, Any, str, int]] = []
    for kind, text, marker, depth in lines:
        if kind in _TEXT_KINDS:
            text = doc_formats.without_closing(str(text))
            if not text.strip() and kind != "attach":
                continue
        kept.append((kind, text, marker, depth))
    tail = next(
        (i for i in range(len(kept) - 1, -1, -1) if kept[i][0] not in ("note", "pagebreak")), None
    )
    if tail is not None and kept[tail][0] in _TEXT_KINDS:
        kind, text, marker, depth = kept[tail]
        kept[tail] = (kind, f"{str(text).rstrip()}{gap}끝.", marker, depth)
    else:
        kept.append(("body", f"{gap}끝.", "", 0))
    return kept


#: 개조식 붙임 section heading
_ATTACH_HEADING = re.compile(r"^\s{0,4}붙\s{0,2}임\s{0,4}$")
_NO_ATTACHMENT = re.compile(r"^[\s\-*·]*(?:없음|해당\s?없음|-|—)?[\s.]*$")


#: kinds a 붙임 carries in full after its list
_ATTACHED_KINDS = ("table", "image", "chart", "diagram")


def _is_attachment(section: dict, block: dict | None) -> bool:
    """Whether a 개조식 section is the 붙임 list."""
    return bool(
        block
        and block.get("lists") == "gaejo"
        and _ATTACH_HEADING.match(str(section.get("heading") or ""))
    )


def _drawn_sections(sections: list[dict], block: dict | None) -> list[dict]:
    """Drawn sections; an empty 개조식 붙임 dropped."""
    return [
        s
        for s in sections
        if not (_is_attachment(s, block) and _NO_ATTACHMENT.match(str(s.get("content") or "")))
    ]


def _format_of(block: dict | None) -> str | None:
    """`doc_formats` id whose scale the document takes."""
    return (block or {}).get("format") or None


def _format_page(page_settings: dict | None, title_block: dict | None) -> dict | None:
    """Page settings with format default margins."""
    own = doc_type.margins_for(_format_of(_title_block(title_block)))
    if not own:
        return page_settings
    settings = dict(page_settings or {})
    given = settings.get("margins") if isinstance(settings.get("margins"), dict) else {}
    settings["margins"] = {**own, **given}
    return settings


def _last_body(sections: list[dict]) -> int:
    """Index of the section 「끝.」 closes (last non-reference)."""
    return next(
        (i for i in range(len(sections) - 1, -1, -1) if sections[i].get("id") != "references"),
        -1,
    )


def _section_lines(
    section: dict, block: dict | None, last: bool, gap: str
) -> list[tuple[str, Any, str, int]]:
    """`_markdown_to_lines` for one section in its format (개조식, 「끝.」)."""
    content = section.get("content") or ""
    gaejo = bool(block and block.get("lists") == "gaejo")
    attachment = _is_attachment(section, block)
    if attachment:
        content = doc_formats.attachment_body(content)
    if not gaejo and (block or {}).get("numbering") == "official":
        lines = _official_lines(content, section.get("tables"))
    elif not gaejo:
        lines = _markdown_to_lines(content, section.get("tables"))
    else:
        lines = _gaejo_lines(
            _markdown_to_lines(
                doc_formats.gaejo_markdown(content),
                section.get("tables"),
                levels=len(doc_formats.GAEJO_MARKERS),
            )
        )
    tail: list[tuple[str, Any, str, int]] = []
    if attachment:
        # 「끝.」 closes the 붙임 list; attached items follow on a new page
        end = next(
            (
                i
                for i, line in enumerate(lines)
                if line[0] != "attach" or (i and line[2] == "붙임")
            ),
            len(lines),
        )
        if end and any(line[0] in _ATTACHED_KINDS for line in lines[end:]):
            lines, tail = lines[:end], [("pagebreak", "", "", 0), *lines[end:]]
    if block and block.get("closing") and last:
        lines = _closed(lines, gap)
    return lines + tail


def _field(paragraph, instruction: str, placeholder: str = "") -> None:
    """Word field as `w:fldSimple` (no python-docx API)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), instruction)
    if placeholder:
        run = OxmlElement("w:r")
        text = OxmlElement("w:t")
        text.text = placeholder
        run.append(text)
        field.append(run)
    paragraph._p.append(field)


_TOC_SECTIONS = 6
_TOC_CHARS = 6_000


def _wants_toc(sections: list[dict]) -> bool:
    # text only: an embedded figure's data URI is no reading length
    length = sum(len(re.sub(r"data:[\w/+.-]{1,40};base64,[A-Za-z0-9+/=]+", "",
                            str(s.get("content") or ""))) for s in sections)
    return len(sections) >= _TOC_SECTIONS and length >= _TOC_CHARS


def _numeric_columns(rows: list[list[str]]) -> set[int]:
    """Right-aligned figure columns."""
    return table_figures.figure_columns(rows)


def _diagram_picture(section: dict, drawn: dict) -> dict | None:
    """Browser-stored diagram raster, or `None`."""
    store = section.get("diagrams")
    if not isinstance(store, dict):
        return None
    decoded = pictures.decode(str(store.get(drawn.get("key")) or ""))
    if not decoded:
        return None
    mime, data = decoded
    return {"data": data, "mime": mime, "caption": ""}


# ── documents by purpose ──

_HEADS = ("cover", "header", "memo", "press", "paper", "draft")

#: cover page geometry, matching `docFormats.ts` TITLE_BLOCK_CSS
_COVER_TOP = 0.30
_COVER_GAP_MM = 16.0
_COVER_TABLE = 0.64
_COVER_LABEL_COLUMN = 0.28


def _title_block(block: Any) -> dict | None:
    """Cleaned `titleBlock`, or None."""
    if not isinstance(block, dict) or not block:
        return None
    fields: list[tuple[str, str]] = []
    for pair in block.get("fields") or []:
        if not isinstance(pair, (list, tuple)) or not pair:
            continue
        label = " ".join(str(pair[0] or "").split())
        value = " ".join(str((pair[1] if len(pair) > 1 else "") or "").split())
        if label:
            fields.append((label, value))
    head = str(block.get("head") or "header")
    keywords = block.get("keywords")
    return {
        "head": head if head in _HEADS else "header",
        "label": " ".join(str(block.get("label") or "").split()),
        "numbering": str(block.get("numbering") or "none"),
        "fields": fields,
        "subtitle": " ".join(str(block.get("subtitle") or "").split()),
        # None: no abstract; "": abstract still to write
        "abstract": str(block.get("abstract") or "").strip() if "abstract" in block else None,
        "keywords": (
            [" ".join(str(word).split()) for word in keywords if str(word).strip()]
            if isinstance(keywords, list)
            else None
        ),
        "lists": "gaejo" if block.get("lists") == "gaejo" else "",
        "closing": block.get("closing") is True,
        "format": str(block.get("format") or ""),
        "language": "en" if block.get("language") == "en" else "",
    }


def _title_key(block: dict) -> str:
    """The memo head's title label: 「제목」, in an English head 「Title」."""
    return "Title" if block.get("language") == "en" else "제목"


def _draft_grid(fields: list[tuple[str, str]]) -> richtext.Grid:
    """간이기안문 head grid: register fields left, 결재란 right."""
    register = [pair for pair in fields if pair[0] not in doc_formats.APPROVERS]
    signers = dict(pair for pair in fields if pair[0] in doc_formats.APPROVERS)
    height = max(len(register), 3)
    rows: list[list[richtext.Cell]] = []
    for index in range(height):
        row: list[richtext.Cell] = []
        label, value = register[index] if index < len(register) else ("", "")
        row += [richtext.Cell(label), richtext.Cell(_shown(value, label) if label else "")]
        if index == 0:
            row += [richtext.Cell(name) for name in doc_formats.APPROVERS]
        elif index == 1:
            row += [richtext.Cell("", rowspan=height - 2) for _ in doc_formats.APPROVERS]
        elif index == height - 1:
            row += [richtext.Cell(_shown(signers.get(name, ""), name)) for name in doc_formats.APPROVERS]
        rows.append(row)
    return richtext.Grid(rows=rows)


def _shown(value: str, label: str = "") -> str:
    """Value or its named blank 「[작성자]」."""
    return value or doc_formats.blank(label)


def _paper_line(label: str, value: str) -> str:
    """Author/affiliation line under a paper title."""
    return value if value and label in ("저자", "소속") else f"{label}: {_shown(value, label)}"


def _dateline(fields: list[tuple[str, str]]) -> str:
    """Press release 배포일 · 보도 시점 · 문의처 row."""
    return "  |  ".join(f"{label} {_shown(value, label)}" for label, value in fields)


class _HeadingNumbers:
    """Running heading numbers (`doc_formats.number_heading`); reference list unnumbered."""

    def __init__(self, block: dict | None) -> None:
        self.block = block
        self.style = block["numbering"] if block else "none"
        self.counters = [0, 0, 0]

    def section(self, section: dict) -> str:
        if section.get("id") == "references" or _is_attachment(section, self.block):
            return ""
        return self.next(2 if section.get("level") == 2 else 1)

    def next(self, level: int) -> str:
        if self.style == "none":
            return ""
        self.counters[level - 1] += 1
        for deeper in range(level, 3):
            self.counters[deeper] = 0
        try:
            number = doc_formats.number_heading(self.style, level, self.counters)
        except IndexError:  # past XII: plain digits
            number = f"{self.counters[level - 1]}."
        return f"{number} " if number else ""


def _table_as_lines(rows: richtext.Grid | list[list[str]]) -> list[str]:
    """Table as `기준 · A사 · B사` lines, for the `.hwpx` fallback."""
    kept = [row for row in _as_grid(rows).flat() if any(cell.strip() for cell in row)]
    return [" · ".join(_strip_inline(cell) for cell in row) for row in kept]


def _fields_line(fields: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """개조식 보고 head as `(label, value)` pairs."""
    return [(label, _shown(value, label)) for label, value in fields]


_PICTURE_MM = 150.0
#: below this column fraction: icon, size kept
_PICTURE_GROW_FROM = 0.2
#: small pictures grown to this column fraction
_PICTURE_FLOOR = 0.75
_PICTURE_MAX_MM = 170.0

#: 96 DPI, as Hancom
_POINTS_PER_PIXEL = 72 / 96


def _picture_size(data: bytes) -> tuple[float, float]:
    """`(width, height)` in points, fitted to the column."""
    try:
        with PIL.Image.open(io.BytesIO(data)) as picture:
            pixels_wide, pixels_high = picture.size
    except Exception:  # noqa: BLE001 — an unreadable picture still gets a box
        pixels_wide, pixels_high = 480, 320
    width = max(1, pixels_wide) * _POINTS_PER_PIXEL
    height = max(1, pixels_high) * _POINTS_PER_PIXEL
    column = _PICTURE_MM * mm
    if width < column * _PICTURE_GROW_FROM:
        target = width
    else:
        target = min(column, max(width, column * _PICTURE_FLOOR))
    scale = min(target / width, _PICTURE_MAX_MM * mm / height)
    return width * scale, height * scale

#: text column in HWPUNIT; wider tables pushed off the page
_HWPX_TEXT_WIDTH = 59528 - 8504 - 8504

#: full-width Hangul char at body size, for column sizing
_HWPX_BODY_CHAR = doc_type.hwp("body")
_HWPX_CELL_MARGIN = 141


def _page_header(page_settings: dict, title: str) -> str:
    """The running header: the title by default; one cleared on purpose stays empty."""
    if "header" in page_settings:
        return str(page_settings.get("header") or "").strip()
    return str(title or "").strip()


def _column_weights(
    rows: list[list[str]], cols: int, text_width: int = _HWPX_TEXT_WIDTH
) -> list[int]:
    """Column widths in characters fitting the `.hwpx` text column."""
    budget = (text_width - cols * _HWPX_CELL_MARGIN * 2) // _HWPX_BODY_CHAR
    return _column_shares(rows, cols, budget)


def _ems(text: str) -> float:
    """Width of `text` in ems (Hangul 1, Latin caps/digits ~0.65, other ASCII ~0.5)."""
    width = 0.0
    for character in text:
        if unicodedata.east_asian_width(character) in ("W", "F"):
            width += 1.0
        elif character.isdigit() or character.isupper():
            width += 0.65
        elif character == " ":
            width += 0.3
        else:
            width += 0.55 if ord(character) < 0x2000 else 1.0
    return width


def _column_shares(rows: list[list[str]], cols: int, budget: int) -> list[int]:
    """Column widths in ems summing to `budget`: longest word first, then by text length."""
    rows = [[_strip_inline(cell) for cell in row] for row in rows]

    def longest_word(column: int) -> int:
        return max(
            (
                # bold Latin/digits wider: half an em spare
                math.ceil(_ems(word) + (0.5 if re.search(r"[0-9A-Za-z]", word) else 0))
                for row in rows
                if column < len(row)
                for word in row[column].split()
            ),
            default=1,
        )

    budget = max(budget, cols * 2)
    need = [max(2, min(longest_word(c), budget // 2)) for c in range(cols)]
    if sum(need) >= budget:
        out = [0] * cols
        rest = budget
        for taken, column in enumerate(sorted(range(cols), key=lambda c: need[c])):
            share = rest // (cols - taken)
            out[column] = min(need[column], share)
            rest -= out[column]
        return out
    want = [
        max(
            (math.ceil(_ems(line)) for row in rows if c < len(row) for line in row[c].split("\n")),
            default=1,
        )
        for c in range(cols)
    ]
    # short columns get a full line before prose shares the rest
    for column in sorted(range(cols), key=lambda c: want[c]):
        grown = max(need[column], want[column])
        if want[column] <= budget // cols and sum(need) - need[column] + grown <= budget:
            need[column] = grown
    spare = budget - sum(need)
    extra = [max(0, w - n) for w, n in zip(want, need, strict=True)]
    total = sum(extra)
    if total == 0:
        return need
    out = [n + spare * e // total for n, e in zip(need, extra, strict=True)]
    out[-1] += budget - sum(out)
    return out
