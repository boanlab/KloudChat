"""Markdown read into lines and blocks."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from app.services import pictures, richtext
from app.services.report_export.common import citation_text

_TABLE_CAPTION = re.compile(r"^\s*(?:<[^>]+>\s*)*(?:표|Table)\s?\d{1,3}\s?[.:]")


def _is_table_caption(flowable: object) -> bool:
    """Whether a story item is a 「표 1. …」 caption paragraph."""
    text = getattr(flowable, "text", None)
    if text is None:
        return False
    return bool(_TABLE_CAPTION.match(str(text)))


def with_references(
    sections: list[dict], sources: list[dict] | None, style: str = "APA"
) -> list[dict]:
    """Export sections plus the reference list."""
    if not sources:
        return sections
    from app.services.citations import drop_restated_references

    entries = [citation_text(source, style) for source in sources]
    return [
        # writer's restated references dropped
        *drop_restated_references(sections, sources),
        {
            "id": "references",
            "heading": "참고문헌",
            "level": 1,
            "status": "done",
            # IEEE entries carry their own 「[n]」: not numbered twice
            "content": ("\n\n".join(entries) if style.upper() == "IEEE" else
                        "\n".join(f"{index}. {entry}" for index, entry in enumerate(entries, 1))),
        },
    ]


_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
_IMAGE = re.compile(r"^\s*!\[([^\]]*)\]\(([^)]+)\)\s*$")
_FENCE = re.compile(r"^\s*```\s*([A-Za-z0-9_-]*)\s*$")
#: a horizontal rule; a document file draws none
_THEMATIC = re.compile(r"^\s{0,3}(?:-\s*){3,}$|^\s{0,3}(?:\*\s*){3,}$|^\s{0,3}(?:_\s*){3,}$")
#: a quotation line, written as its text
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
#: an HTML comment other than a page break
_COMMENT = re.compile(r"^\s{0,8}<!--[\s\S]{0,2000}?--!?>\s{0,8}$")
#: a task-list box at the start of an item
_TASK = re.compile(r"^\[([ xX])\]\s+")
_PAGE_BREAK = re.compile(r"^\s*<!--\s*pagebreak\s*-->\s*$", re.I)


_MARK = re.compile(r"\[\^([^\]]{1,16})\]")

_SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


def _raised_marks(text: str) -> str:
    """`[^1]` → `¹`, for the formats with no footnote model."""

    def raise_one(found: re.Match[str]) -> str:
        mark = found.group(1)
        return mark.translate(_SUPERSCRIPT) if mark.isdigit() else f"({mark})"

    return _MARK.sub(raise_one, text)


def _marks_in(text: str) -> set[str]:
    """Footnote numbers cited in a line."""
    return {found.group(1) for found in _MARK.finditer(text)}


_NOTE = re.compile(r"^\[\^([^\]]{1,16})\]:\s*(.+)$")


def _chart_as_rows(chart: dict) -> list[list[str]]:
    """Chart numbers as a table, for formats without charts."""
    head = ["항목", *[name or "값" for name, _ in chart["series"]]]
    body = [
        [category, *[_number(series[row]) for _, series in chart["series"]]]
        for row, category in enumerate(chart["categories"])
    ]
    return [head, *body]


def _number(value: float) -> str:
    """Value without a spurious decimal point."""
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}".rstrip("0")


def _chart_block(source: str) -> dict | None:
    """`chart` fence (`kind | unit`, `axis | series…`, rows) as numbers, or `None`."""
    lines = [line.strip() for line in (source or "").splitlines() if line.strip()]
    if len(lines) < 3:
        return None

    head = [cell.strip() for cell in lines[0].split("|")]
    kind = head[0].lower() if head else "bar"
    if kind not in ("bar", "line"):
        kind = "bar"
    unit = head[1] if len(head) > 1 else ""

    names = [cell.strip() for cell in lines[1].split("|")][1:]
    if not names:
        return None

    categories: list[str] = []
    columns: list[list[float]] = [[] for _ in names]
    for line in lines[2:]:
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) < len(names) + 1 or not cells[0]:
            continue
        try:
            values = [float(cell.replace(",", "")) for cell in cells[1 : len(names) + 1]]
        except ValueError:
            continue
        categories.append(cells[0])
        for column, value in zip(columns, values, strict=True):
            column.append(value)

    if len(categories) < 2:
        return None
    return {
        "kind": kind,
        "unit": unit,
        "categories": categories[:8],
        "series": [(name, column[:8]) for name, column in zip(names[:2], columns, strict=False)],
    }


def _kpi_rows(source: str, *, limit: int = 4) -> list[tuple[str, str]]:
    """`[(값, 이름)]` from a `kpi`/`steps` fence, split on the first `|`."""
    out: list[tuple[str, str]] = []
    for line in (source or "").splitlines():
        if "|" not in line:
            continue
        value, _, label = line.partition("|")
        value, label = value.strip(), label.strip()
        if value and label:
            out.append((value, label))
    return out[:limit]


def _in_pairs(
    cards: list[tuple[str, list[str]]],
) -> list[list[tuple[str, list[str]]]]:
    """Cards in pairs; odd last card padded."""
    padded: list[tuple[str, list[str]]] = list(cards)
    if len(padded) % 2:
        padded.append(("", []))
    return [padded[i : i + 2] for i in range(0, len(padded), 2)]


def _cards(source: str, *, limit: int = 6) -> list[tuple[str, list[str]]]:
    """`[(제목, [줄, …])]` from a `cards` fence: `## 제목` then `- 줄` lines; six cards at most."""
    cards: list[tuple[str, list[str]]] = []
    for raw in (source or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            cards.append((line.lstrip("#").strip(), []))
        elif cards:
            cards[-1][1].append(line.lstrip("-*").strip() or line)
    return [(title, items) for title, items in cards if title][:limit]


def _callout(source: str) -> tuple[str, list[str]]:
    """`(제목, [줄, …])` from a `callout` fence; the first line is the title."""
    lines = [raw.strip() for raw in (source or "").splitlines() if raw.strip()]
    if not lines:
        return ("", [])
    return (lines[0].lstrip("#").strip(), [line.lstrip("-*").strip() for line in lines[1:]])


def diagram_key(source: str) -> str:
    """Whitespace-insensitive diagram source key, shared with the browser's raster store."""
    normalised = "\n".join(line.rstrip() for line in (source or "").strip().splitlines())
    return hashlib.sha256(normalised.encode()).hexdigest()[:16]


_RULE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")


def _cells(line: str) -> list[str]:
    """One row's cells; escaped pipes kept."""
    body = _ROW.match(line).group(1)  # type: ignore[union-attr]
    return [cell.replace("\\|", "|").strip() for cell in re.split(r"(?<!\\)\|", body)]


def _as_grid(rows: richtext.Grid | list[list[str]]) -> richtext.Grid:
    """Any grid input as a grid."""
    if isinstance(rows, richtext.Grid):
        return rows
    return richtext.Grid(
        rows=[[richtext.Cell(cell.replace("<br>", "\n")) for cell in row] for row in rows]
    )


def _export_grid(rows: richtext.Grid | list[list[str]]) -> richtext.Grid:
    """Structural rows kept; only unstructured rows lose empty lines."""
    grid = _as_grid(rows)
    if not any(cell.text.strip() for row in grid.rows for cell in row):
        return richtext.Grid()
    if isinstance(rows, richtext.Grid):
        return grid
    return richtext.Grid(rows=[row for row in grid.rows if any(c.text.strip() for c in row)])


def _matched(
    written: list[list[str]], grids: list[richtext.Grid], used: set[int]
) -> richtext.Grid | None:
    """Source grid of a GFM table, matched by text."""
    for index, grid in enumerate(grids):
        if index in used:
            continue
        if grid.flat(newline="<br>") == written:
            used.add(index)
            return grid
    return None


_MARKERS = ("•", "–", "·")
#: indent per level, in points
_INDENT = 14.0


def _unfenced(lines: list[str]) -> list[tuple[str, Any, str, int]]:
    """Plain fence lines as prose; pictures as pictures."""
    out: list[tuple[str, Any, str, int]] = []
    for one in lines:
        if not one.strip():
            continue
        if "](data:image/" in one or re.match(r"^\s*!\[[^\]]*\]\(", one):
            out.extend(_markdown_to_lines(one.strip()))
        else:
            out.append(("body", one, "", 0))
    return out


def _markdown_to_lines(
    text: str, grids: list[richtext.Grid] | None = None, levels: int = len(_MARKERS)
) -> list[tuple[str, Any, str, int]]:
    """`(kind, payload, marker, depth)` per line; depth capped at `levels`."""
    text = richtext.detach_tables(richtext.unquote_tables(text))
    out: list[tuple[str, Any, str, int]] = []
    number = 0
    counts: dict[int, int] = {}
    #: indents of the open list levels: a child sits under its parent's text,
    #: two spaces under 「- 」, three under 「1. 」
    indents: list[int] = []

    def level_at(indent: int) -> int:
        while indents and indents[-1] > indent:
            indents.pop()
        if not indents or indents[-1] < indent:
            indents.append(indent)
        return len(indents) - 1
    rows: list[list[str]] = []
    table_source: list[str] = []
    plain_source: list[str] = []
    last_row_offset = 0
    spare = list(grids or [])
    used: set[int] = set()
    ruled = False
    fence: list[str] | None = None
    fence_lang = ""

    def flush_plain() -> None:
        if plain_source:
            # unmatched run: plain Markdown fallback (no grids, no recursion)
            out.extend(_markdown_to_lines("\n".join(plain_source)))
            plain_source.clear()

    def close_table(*, final: bool = True) -> None:
        nonlocal rows, ruled, table_source
        ruled = False
        if rows:
            width = max(len(row) for row in rows)
            padded = [row + [""] * (width - len(row)) for row in rows]
            found = _matched(padded, spare, used)
            if found is not None:
                flush_plain()
                out.append(("table", found, "", 0))
            elif spare:
                plain_source.extend(table_source)
            else:
                plain = [row for row in padded if any(cell.strip() for cell in row)]
                out.append(("table", _as_grid(plain), "", 0))
        rows = []
        table_source = []
        if final:
            flush_plain()

    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if fence is not None:
            if _FENCE.match(line):
                source = "\n".join(fence)
                if fence_lang.lower() == "chart":
                    if drawn := _chart_block(source):
                        # source in marker slot for `.hwpx` raster lookup
                        out.append(("chart", drawn, source, 0))
                elif fence_lang.lower() == "steps":
                    if steps := _kpi_rows(source, limit=8):
                        out.append(("steps", steps, "", 0))
                elif fence_lang.lower() == "kpi":
                    if figures := _kpi_rows(source):
                        out.append(("kpi", figures, "", 0))
                elif fence_lang.lower() == "cards":
                    if cards := _cards(source):
                        out.append(("cards", cards, "", 0))
                elif fence_lang.lower() == "callout":
                    if callout := _callout(source):
                        if callout[0]:
                            out.append(("callout", callout, "", 0))
                elif fence_lang.lower() == "mermaid":
                    out.append(("diagram", {"source": source, "key": diagram_key(source)}, "", 0))
                else:
                    # other fences as prose; embedded pictures drawn, not printed as base64
                    out.extend(_unfenced(fence))
                fence = None
                fence_lang = ""
            else:
                fence.append(raw)
            continue
        if found := _FENCE.match(line):
            close_table()
            fence = []
            fence_lang = found.group(1)
            continue
        if _PAGE_BREAK.match(line):
            close_table()
            number = 0
            counts.clear()
            out.append(("pagebreak", "", "", 0))
            continue
        if not line.strip():
            # blank line does not end a table
            if not rows:
                close_table()
            continue
        if not rows and (_THEMATIC.match(line) or _COMMENT.match(line)):
            close_table()
            continue
        if quoted := _QUOTE.match(line):
            line = quoted.group(1).rstrip()
            if not line:
                continue
        if _RULE.match(line) and rows and (not spare or "-" in line):
            # HTML grids: empty rows for covered cells; second rule row starts a new table
            if ruled:
                head = rows.pop()
                head_source = table_source[last_row_offset:]
                table_source = table_source[:last_row_offset]
                close_table(final=False)
                rows.append(head)
                table_source.extend(head_source)
                last_row_offset = 0
            table_source.append(line)
            ruled = True
            continue
        if _ROW.match(line):
            number = 0
            counts.clear()
            rows.append(_cells(line))
            last_row_offset = len(table_source)
            table_source.append(line)
            continue
        close_table()
        if picture := _IMAGE.match(line):
            # embedded pictures only: no network calls in export
            decoded = pictures.decode(picture.group(2).strip())
            if decoded:
                mime, data = decoded
                out.append(
                    ("image", {"data": data, "mime": mime, "caption": picture.group(1)}, "", 0)
                )
            continue
        if heading := re.match(r"^#{2,6}\s+(.*)$", line):
            number = 0
            counts.clear()
            indents.clear()
            out.append(("heading", heading.group(1).strip(), "", 0))
        elif note := _NOTE.match(line):
            number = 0
            counts.clear()
            indents.clear()
            out.append(("note", note.group(2).strip(), note.group(1), 0))
        elif bullet := re.match(r"^(\s*)[-*+]\s+(.*)$", line):
            number = 0
            counts.clear()
            depth = min(level_at(len(bullet.group(1))), levels - 1)
            item = _TASK.sub(
                lambda box: "☑ " if box.group(1) in "xX" else "☐ ", bullet.group(2).strip()
            )
            out.append(("bullet", item, _MARKERS[min(depth, len(_MARKERS) - 1)], depth))
        elif numbered := re.match(r"^(\s*)(\d{1,9})[.)]\s+(.*)$", line):
            depth = min(level_at(len(numbered.group(1))), len(_MARKERS) - 1)
            # per-level counts; `is None` since a list may start at 0
            counts[depth] = (
                counts[depth] + 1 if counts.get(depth) is not None else int(numbered.group(2))
            )
            for deeper in [d for d in counts if d > depth]:
                del counts[deeper]
            number = counts[depth]
            out.append(("number", numbered.group(3).strip(), f"{number}.", depth))
        else:
            number = 0
            counts.clear()
            indents.clear()
            out.append(("body", line.strip(), "", 0))
    close_table()
    if fence:
        # unclosed fence: truncated document
        out.extend(_unfenced(fence))
    return out


#: 개조식 geometry in body ems (편람 p.52): 2타 per depth, hanging marker
_GAEJO_STEP = 1.0
_GAEJO_HANG = 1.5
#: 붙임 hang: six 타
_ATTACH_HANG = 3.0
def _hang(kind: str, depth: int) -> tuple[float, float]:
    """`(start, hang)` in body ems for a 개조식, ※ or 붙임 line."""
    if kind == "attach":
        return (0.0, _ATTACH_HANG) if depth == 0 else (_ATTACH_HANG, 0.0)
    return depth * _GAEJO_STEP, _GAEJO_HANG
