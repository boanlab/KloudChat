"""The HWPX file; Hancom rejects rather than repairs."""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable

from app.services import design, doc_type
from app.services.report_export.common import _strip_inline, log
from app.services.report_export.docx import _numbered_from
from app.services.report_export.docx_styles import _emphasis
from app.services.report_export.hwpx_parts import (
    _HWPX_BORDER_FILLS,
    _HWPX_CHAR,
    _HWPX_CHAR_SHAPES,
    _HWPX_COLUMN,
    _HWPX_CONTAINER,
    _HWPX_CONTENT_HPF,
    _HWPX_COVER_BAR,
    _HWPX_GOTHIC,
    _HWPX_HEADER,
    _HWPX_HEADING_SHAPES,
    _HWPX_HEAVY_BOX,
    _HWPX_LINE_SPACING,
    _HWPX_MANIFEST,
    _HWPX_MIMETYPE,
    _HWPX_NUMBER_LEVELS,
    _HWPX_PARA_SHAPES,
    _HWPX_ROW_HEIGHT,
    _HWPX_SERIF,
    _HWPX_THIN_BOX,
    _HWPX_VERSION,
    _hwpx_char_properties,
    _hwpx_char_shapes,
    _hwpx_escape,
    _hwpx_font_faces,
    _hwpx_numberings,
    _hwpx_page_furniture,
    _hwpx_para,
    _hwpx_para_properties,
    _hwpx_para_shapes,
    _hwpx_picture,
    _hwpx_secpr,
    _hwpx_table,
    _hwpx_text_width,
)
from app.services.report_export.layout import (
    _COVER_GAP_MM,
    _COVER_LABEL_COLUMN,
    _COVER_TABLE,
    _COVER_TOP,
    _dateline,
    _diagram_picture,
    _draft_grid,
    _drawn_sections,
    _fields_line,
    _format_of,
    _format_page,
    _HeadingNumbers,
    _is_attachment,
    _last_body,
    _numeric_columns,
    _paper_line,
    _section_lines,
    _shown,
    _table_as_lines,
    _title_block,
    _title_key,
)
from app.services.report_export.markdown import (
    _chart_as_rows,
    _export_grid,
    _hang,
    _in_pairs,
    _raised_marks,
    diagram_key,
)


def _hwpx_title_block(
    title: str,
    block: dict,
    lead: str,
    right: int = 3,
    cover: Callable[[], dict[str, int]] | None = None,
) -> list[str]:
    """`_docx_title_block` as OWPML; `lead` rides in the first run."""
    head = block["head"]
    out: list[str] = []

    def para(text: str, para_pr: int, char_pr: int = 0) -> None:
        nonlocal lead
        if lead:
            out.append(
                f'<hp:p paraPrIDRef="{para_pr}" styleIDRef="0"><hp:run charPrIDRef="{char_pr}">'
                f"{lead}<hp:t>{_hwpx_escape(text)}</hp:t></hp:run></hp:p>"
            )
            lead = ""
        else:
            out.append(_hwpx_para(text, para_pr, char_pr))

    def table(per_row: int, widths: list[int]) -> None:
        pairs = block["fields"]
        if not pairs:
            return
        rows: list[list[str]] = []
        for start in range(0, len(pairs), per_row):
            row: list[str] = []
            for label, value in pairs[start : start + per_row]:
                row += [label, _shown(value, label)]
            rows.append(row + [""] * (per_row * 2 - len(row)))
        try:
            out.append(_hwpx_table(rows, head_char_pr=0, widths=widths * per_row, header_row=False))
        except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
            log.warning("hwpx title block fell back to lines: %s", exc)
            out.extend(_hwpx_para(" · ".join(row), 3) for row in rows)

    if doc_type.space_for(block.get("format")) is not None:
        try:
            box = _hwpx_table(
                [[title]], header_row=False, cell_para_pr=6, cell_char_pr=[2],
                border_fill=_HWPX_HEAVY_BOX,
            )
        except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
            log.warning("hwpx title box fell back to a line: %s", exc)
            para(title, 0, 2)
        else:
            run = '<hp:run charPrIDRef="0">'
            out.append(box.replace(run, run + lead, 1))
            lead = ""
        if block["fields"]:
            para(
                "  ·  ".join(f"{label} {value}" for label, value in _fields_line(block["fields"])),
                right, 5,
            )
        return out
    if head == "cover":
        ids = cover() if cover else {"space": 3, "centre": 0, "gap": 3, "label": 0, "title": 2}
        try:
            # zero-width space: empty rows dropped
            bar = _hwpx_table([["\u200b"]], header_row=False, border_fill=_HWPX_COVER_BAR)
        except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
            log.warning("hwpx cover bar left out: %s", exc)
            para("", ids["space"])
        else:
            run = '<hp:run charPrIDRef="0">'
            out.append(bar.replace(run, run + lead, 1))
            lead = ""
            para("", ids["space"])
        if block["label"]:
            para(block["label"], ids["centre"], ids["label"])
        para(title, ids["centre"], ids["title"])
        if block["subtitle"]:
            para(block["subtitle"], ids["centre"], 4)
        para("", ids["gap"])
        column = _HWPX_COLUMN.set(round(_HWPX_COLUMN.get() * _COVER_TABLE))
        try:
            share = round(_COVER_LABEL_COLUMN * 100)
            start = len(out)
            table(1, [share, 100 - share])
            if len(out) > start:
                # anchored and centred, like Hancom's narrow tables
                out[start] = out[start].replace('treatAsChar="1"', 'treatAsChar="0"', 1).replace(
                    'horzAlign="LEFT"', 'horzAlign="CENTER"', 1
                )
        finally:
            _HWPX_COLUMN.reset(column)
        out.append(
            '<hp:p paraPrIDRef="3" styleIDRef="0" pageBreak="1">'
            '<hp:run charPrIDRef="0"><hp:t/></hp:run></hp:p>'
        )
    elif head == "memo":
        para("", 3)
        table(1, [1, 4])
        para(f"{_title_key(block)}  {title}", 0, 2)
    elif head == "draft":
        para("", 3)
        try:
            out.append(
                _hwpx_table(
                    _draft_grid(block["fields"]),
                    widths=[26, 40, 30, 30, 30],
                    header_row=False,
                    cell_para_pr=[7, 7, 6, 6, 6],
                )
            )
        except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
            log.warning("hwpx 결재란 fell back to lines: %s", exc)
            out.extend(
                _hwpx_para(" · ".join(row), 3) for row in _draft_grid(block["fields"]).flat()
            )
        para(f"{_title_key(block)}  {title}", 0, 2)
    elif head == "press":
        para("보도자료", 1, 3)
        para(title, 0, 2)
        if block["subtitle"]:
            para(block["subtitle"], 0, 4)
        para(_dateline(block["fields"]), 3, 0)
    elif head == "paper":
        para(title, 0, 2)
        if block["subtitle"]:
            para(block["subtitle"], 0, 4)
        for label, value in block["fields"]:
            para(_paper_line(label, value), 6, 0)
        if block["abstract"] is not None:
            para("초록", 2, 4)
            para(_shown(block["abstract"], "초록"), 3, 0)
        if block["keywords"] is not None:
            para(f"핵심어: {_shown(', '.join(block['keywords']), '핵심어')}", 3, 0)
    else:  # header
        if block["label"]:
            para(block["label"], 2, 0)
        para(title, 0, 2)
        if block["subtitle"]:
            para(block["subtitle"], 0, 4)
        table(2, [1, 2])
    return out


def to_hwpx(
    title: str,
    sections: list[dict],
    *,
    tokens: dict[str, str] | None = None,
    page_settings: dict | None = None,
    title_block: dict | None = None,
) -> bytes:
    """`to_docx` document as OWPML, tables sized to the text column."""
    column = _HWPX_COLUMN.set(_hwpx_text_width(_format_page(page_settings, title_block)))
    char = _HWPX_CHAR.set(
        round(doc_type.type_for(_format_of(_title_block(title_block)))["body"] * 100)
    )
    try:
        return _hwpx_document(
            title, sections, tokens=tokens, page_settings=page_settings, title_block=title_block
        )
    finally:
        _HWPX_CHAR.reset(char)
        _HWPX_COLUMN.reset(column)


def _hwpx_document(
    title: str,
    sections: list[dict],
    *,
    tokens: dict[str, str] | None = None,
    page_settings: dict | None = None,
    title_block: dict | None = None,
) -> bytes:
    """`to_docx` document as OWPML; bullets literal, pictures in `BinData/`."""
    style = design.normalise_tokens(tokens) if tokens else None
    body_face = _HWPX_GOTHIC if style and style.get("font") != "serif" else _HWPX_SERIF
    head_block = _title_block(title_block)
    sections = _drawn_sections(sections, head_block)
    fmt = _format_of(head_block)
    scale, space = doc_type.type_for(fmt), doc_type.space_for(fmt)
    char_shapes = _hwpx_char_shapes(scale)
    para_shapes = _hwpx_para_shapes(space)
    char_extras: list[tuple] = []
    char_ids: dict[tuple, int] = {}
    para_extras: list[tuple[int, ...]] = []
    para_ids: dict[tuple, int] = {}

    def colour(value: str, fallback: str) -> str:
        if found := re.fullmatch(r"#([0-9a-f]{6})", value, re.I):
            return "#" + found.group(1).upper()
        if found := re.fullmatch(r"#([0-9a-f]{3})", value, re.I):
            return "#" + "".join(character * 2 for character in found.group(1)).upper()
        return fallback

    def styled_char_id(run_style: dict, base: int) -> int:
        _, base_height, base_bold = char_shapes[base]
        size = str(run_style.get("font-size") or "")
        height = (
            round(float(found.group(1)) * 100)
            if (found := re.fullmatch(r"(\d+(?:\.\d+)?)pt", size, re.I))
            else base_height
        )
        weight = str(run_style.get("font-weight") or "").lower()
        decoration = str(run_style.get("text-decoration") or "").lower()
        key = (
            max(600, min(7200, height)),
            base_bold or weight in {"bold", "600", "700", "800", "900"},
            str(run_style.get("font-style") or "").lower() == "italic",
            "underline" in decoration,
            "line-through" in decoration,
            colour(str(run_style.get("color") or ""), "#000000"),
            colour(str(run_style.get("background-color") or ""), "none"),
            _HWPX_GOTHIC if base in _HWPX_HEADING_SHAPES else body_face,
        )
        if key not in char_ids:
            identifier = len(_HWPX_CHAR_SHAPES) + len(char_extras)
            char_ids[key] = identifier
            char_extras.append((identifier, *key))
        return char_ids[key]

    def styled_para_id(block: dict, base: int) -> int:
        if base >= len(_HWPX_PARA_SHAPES):
            return base
        _, default_align, left, prev, nxt = para_shapes[base]
        block_style = block.get("style") or {}
        align = {
            "left": "LEFT",
            "center": "CENTER",
            "right": "RIGHT",
            "justify": "JUSTIFY",
        }.get(str(block_style.get("text-align") or "").lower(), default_align)
        try:
            spacing = round(float(block_style.get("line-height") or "") * 100)
        except (TypeError, ValueError):
            spacing = _HWPX_LINE_SPACING
        key = (align, left, prev, nxt, max(100, min(300, spacing)))
        if key == (default_align, left, prev, nxt, _HWPX_LINE_SPACING):
            return base
        if key not in para_ids:
            identifier = len(_HWPX_PARA_SHAPES) + len(para_extras)
            para_ids[key] = identifier
            para_extras.append((identifier, *key))
        return para_ids[key]

    def figure_shape() -> int:
        """Right-aligned table-cell shape for figures."""
        key = ("figure",)
        if key not in para_ids:
            identifier = len(_HWPX_PARA_SHAPES) + len(para_extras)
            para_ids[key] = identifier
            para_extras.append((identifier, "RIGHT", 0, 0, 0, _HWPX_LINE_SPACING))
        return para_ids[key]

    def cover_shapes() -> dict[str, int]:
        """Cover page shapes (`_hwpx_title_block`)."""
        given = (paged or {}).get("margins") if isinstance((paged or {}).get("margins"), dict) else {}
        try:
            top = max(10.0, min(35.0, float(given.get("top", 20))))
        except (TypeError, ValueError):
            top = 20.0
        unit = 7200 / 25.4
        # bar is a one-row table
        down = round((_COVER_TOP * 297 - top) * unit) - _HWPX_ROW_HEIGHT - 283

        def shape(key: str, align: str, prev: int, nxt: int) -> int:
            if key not in para_ids:
                para_ids[key] = len(_HWPX_PARA_SHAPES) + len(para_extras)
                para_extras.append((para_ids[key], align, 0, prev, nxt, _HWPX_LINE_SPACING))
            return para_ids[key]

        accent = colour(style["accent"], "#000000") if style and space is None else "#000000"
        return {
            "space": shape("cover-space", "CENTER", max(0, down), 0),
            "centre": shape("cover-centre", "CENTER", 0, 0),
            "gap": shape("cover-gap", "CENTER", round((_COVER_GAP_MM - 6) * unit), 0),
            "label": styled_char_id(
                {"font-size": f"{scale['coverLabel']:g}pt", "color": "#777777"}, 2
            ),
            "title": styled_char_id({"font-size": f"{scale['cover']:g}pt", "color": accent}, 2),
        }

    def hanging_para_id(kind: str, depth: int) -> int:
        """Hanging shape for 개조식/※/붙임 lines (`_docx_hanging`)."""
        em = round(scale["body"] * 100)
        start, hang = _hang(kind, depth)
        after = round(space["item"] * 100) if space is not None else 100
        before = em // 2 if space is not None and kind == "attach" and not depth else 0
        key = ("hang", round(em * start), -round(em * hang), before, after)
        if key not in para_ids:
            identifier = len(_HWPX_PARA_SHAPES) + len(para_extras)
            para_ids[key] = identifier
            para_extras.append(
                (identifier, "LEFT", key[1], before, after, _HWPX_LINE_SPACING, key[2])
            )
        return para_ids[key]

    #: one numbering per numbered list (`_hwpx_numberings`)
    lists: list[int] = []

    def numbered_para_id(numbering: int, depth: int) -> int:
        """A numbered list item's shape: its numbering and level, indented like a bullet."""
        level = min(depth, len(_HWPX_NUMBER_LEVELS) - 1)
        key = ("number", numbering, level)
        if key not in para_ids:
            _, align, left, prev, nxt = para_shapes[(4, 8, 9)[level]]
            identifier = len(_HWPX_PARA_SHAPES) + len(para_extras)
            para_ids[key] = identifier
            para_extras.append((identifier, align, left, prev, nxt, _HWPX_LINE_SPACING, 0,
                                (numbering, level)))
        return para_ids[key]

    def styled_para(block: dict, base_para: int, base_char: int, prefix: str = "") -> str:
        runs: list[str] = []
        if prefix:
            runs.append(
                f'<hp:run charPrIDRef="{base_char}"><hp:t>{_hwpx_escape(prefix)}</hp:t></hp:run>'
            )
        for item in block.get("runs") or []:
            text = _hwpx_escape(str(item.get("text") or "")).replace("\n", "<hp:lineBreak/>")
            runs.append(
                f'<hp:run charPrIDRef="{styled_char_id(item.get("style") or {}, base_char)}">'
                f"<hp:t>{text}</hp:t></hp:run>"
            )
        return (
            f'<hp:p paraPrIDRef="{styled_para_id(block, base_para)}" styleIDRef="0">'
            + "".join(runs)
            + "</hp:p>"
        )

    paged = _format_page(page_settings, title_block)
    lead = f"{_hwpx_secpr(paged)}{_hwpx_page_furniture(title, page_settings)}"
    numbers = _HeadingNumbers(head_block)
    body: list[str] = (
        _hwpx_title_block(
            title, head_block, lead, figure_shape() if space is not None else 3,
            cover=cover_shapes,
        )
        if head_block
        else [
            f'<hp:p paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="2">'
            f"{lead}<hp:t>{_hwpx_escape(title)}</hp:t></hp:run></hp:p>"
        ]
    )
    embedded: list[tuple[str, bytes, str]] = []

    def place(picture: dict) -> list[str]:
        """Picture embedded in place, captioned."""
        data = picture.get("data")
        if not data:
            return []
        mime = str(picture.get("mime") or "image/png").lower()
        # `image/jpg`: Hancom's spelling
        extension = {"image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}.get(mime, "png")
        index = len(embedded) + 1
        embedded.append((f"image{index}", data, extension))
        out = [_hwpx_picture(index, data)]
        caption = str(picture.get("caption") or "").strip()
        if caption:
            # small and regular, as under a figure in the Word file: not a second heading
            out.append(_hwpx_para(caption, 5, 5))
        return out

    closing_at = _last_body(sections)
    for at, section in enumerate(sections):
        heading = (section.get("heading") or "").strip()
        number = numbers.section(section)
        if heading and not _is_attachment(section, head_block):
            body.append(_hwpx_para(f"{number}{heading}", 1, 3))
        #: footnotes under the section; malformed `<hp:footNote>` won't open
        notes: list[tuple[str, str]] = []
        last_kind = ""
        for kind, text, marker, depth in _section_lines(
            section, head_block, at == closing_at, "  "
        ):
            # the line before: a numbered item after other text starts a new list
            previous, last_kind = last_kind, kind
            if kind == "pagebreak":
                body.append(
                    '<hp:p paraPrIDRef="3" styleIDRef="0" pageBreak="1">'
                    '<hp:run charPrIDRef="0"><hp:t/></hp:run></hp:p>'
                )
                continue
            if kind == "note":
                notes.append((marker, _strip_inline(text)))
                continue
            if kind == "table":
                try:
                    figures = bool(_numeric_columns(_export_grid(text).flat()))
                    body.append(
                        _hwpx_table(text, figure_para_pr=figure_shape() if figures else None)
                    )
                except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
                    log.warning("hwpx table fell back to lines: %s", exc)
                    for line in _table_as_lines(text):
                        body.append(_hwpx_para(line, 3))
                continue
            if kind == "image":
                body.extend(place(text))
                continue
            if kind == "chart":
                # browser raster or table; no OWPML chart element
                if drawn := _diagram_picture(section, {"key": diagram_key(marker)}):
                    body.extend(place(drawn))
                    continue
                try:
                    body.append(_hwpx_table(_chart_as_rows(text)))
                except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
                    log.warning("hwpx chart fell back to lines: %s", exc)
                    for line in _table_as_lines(_chart_as_rows(text)):
                        body.append(_hwpx_para(line, 3))
                continue
            if kind == "steps":
                try:
                    body.append(
                        _hwpx_table(
                            [["", "단계", "내용"]]
                            + [[str(i + 1), name, detail] for i, (name, detail) in enumerate(text)],
                            widths=[1, 5, 12],
                            cell_para_pr=[6, 7, 7],
                        )
                    )
                except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
                    log.warning("hwpx steps fell back to lines: %s", exc)
                    for i, (name, detail) in enumerate(text):
                        body.append(_hwpx_para(f"{i + 1}. {name} {detail}".strip(), 3))
                continue
            if kind == "cards":
                try:
                    grid = [
                        [
                            "\n".join([title] + [f"· {line}" for line in items])
                            for title, items in pair
                        ]
                        for pair in _in_pairs(text)
                    ]
                    body.append(_hwpx_table(grid, header_row=False, title_char_pr=1))
                except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
                    log.warning("hwpx cards fell back to lines: %s", exc)
                    for title, items in text:
                        body.append(_hwpx_para(title, 2))
                        for line in items:
                            body.append(_hwpx_para(f"· {line}", 3))
                continue
            if kind == "callout" and space is not None and text[0]:
                label, lines = text
                try:
                    body.append(
                        _hwpx_table(
                            [[label, "\n".join(lines)]], header_row=False, widths=[1, 9],
                            cell_para_pr=[6, 7], cell_char_pr=[3, 0],
                            border_fill=_HWPX_THIN_BOX,
                        )
                    )
                except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
                    log.warning("hwpx core box fell back to lines: %s", exc)
                    body.extend(_hwpx_para(line, 3) for line in [label, *lines])
                continue
            if kind == "callout":
                # one cell: 한글 drops left rules on re-save
                title, lines = text
                try:
                    body.append(_hwpx_table([["\n".join([title] + list(lines))]], header_row=False,
                                            title_char_pr=1))
                except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
                    log.warning("hwpx callout fell back to lines: %s", exc)
                    body.append(_hwpx_para(title, 2))
                    for line in lines:
                        body.append(_hwpx_para(line, 3))
                continue
            if kind == "kpi":
                try:
                    body.append(
                        _hwpx_table(
                            [[v for v, _ in text], [label for _, label in text]],
                            head_char_pr=2,
                            cell_para_pr=6,
                        )
                    )
                except Exception as exc:  # noqa: BLE001 — see `_hwpx_table`
                    log.warning("hwpx kpi fell back to lines: %s", exc)
                    body.append(_hwpx_para(" · ".join(f"{v} {label}" for v, label in text), 3))
                continue
            if kind == "diagram":
                if drawn := _diagram_picture(section, text):
                    body.extend(place(drawn))
                else:
                    body.append(_hwpx_para("[다이어그램]", 5, 0))
                continue
            clean = _raised_marks(_strip_inline(text))
            block = _emphasis(text, _raised_marks)
            if kind == "heading":
                number = numbers.next(2)
                body.append(
                    styled_para(block, 2, 4, number)
                    if block
                    else _hwpx_para(f"{number}{clean}", 2, 4)
                )
            elif kind in ("gaejo", "remark", "attach"):
                # marker plus space: Hancom tab stops differ
                lead_text = (
                    f"{marker}  "
                    if kind == "attach" and marker
                    else (f"{marker} " if marker else "")
                )
                shape = hanging_para_id(kind, depth)
                char = 5 if kind == "remark" else 0
                body.append(
                    styled_para(block, shape, char, lead_text)
                    if block
                    else _hwpx_para(f"{lead_text}{clean}", shape, char)
                )
            elif kind == "number" and "://" not in clean:
                # a real numbered list: 한글 numbers it (one numbering per list, from 1)
                start = _numbered_from(marker)
                if not lists or (start and (previous != "number" or (depth == 0
                                                                      and start == 1))):
                    lists.append(len(lists) + 1)
                body.append(styled_para(block, numbered_para_id(lists[-1], depth), 0)
                            if block else _hwpx_para(clean, numbered_para_id(lists[-1], depth)))
            elif kind in ("bullet", "number"):
                base_para = (4, 8, 9)[min(depth, 2)]
                if "://" in clean:
                    # a reference entry: justified, its long link spreads the words before it
                    base_para = styled_para_id({"style": {"text-align": "left"}}, base_para)
                body.append(
                    styled_para(block, base_para, 0, f"{marker} ")
                    if block
                    else _hwpx_para(f"{marker} {clean}", base_para)
                )
            elif "://" in clean:
                # justified, a long unbreakable link spreads the words before it
                body.append(_hwpx_para(clean, styled_para_id({"style": {"text-align": "left"}},
                                                             3)))
            else:
                body.append(styled_para(block, 3, 0) if block else _hwpx_para(clean, 3))
        for picture in section.get("images") or []:
            body.extend(place(picture))
        for mark, note in notes:
            body.append(_hwpx_para(f"{_raised_marks(f'[^{mark}]')} {note}", 3, 5))

    section_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"'
        ' xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
        ' xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core">' + "".join(body) + "</hs:sec>"
    )

    preview = "\n".join([title] + [(s.get("heading") or "") for s in sections])[:1000]

    # `isEmbeded` (sic) keeps Hancom from dropping it
    items = "".join(
        f'  <opf:item id="{name}" href="BinData/{name}.{extension}"'
        f' media-type="image/{"jpg" if extension == "jpg" else extension}" isEmbeded="1"/>\n'
        for name, _, extension in embedded
    )
    content_hpf = _HWPX_CONTENT_HPF.format(title=_hwpx_escape(title)).replace(
        '  <opf:item id="section0"', items + '  <opf:item id="section0"', 1
    )
    manifest = _HWPX_MANIFEST.replace(
        "</odf:manifest>",
        "".join(
            f' <odf:file-entry odf:full-path="BinData/{name}.{extension}"'
            f' odf:media-type="image/{"jpg" if extension == "jpg" else extension}"/>\n'
            for name, _, extension in embedded
        )
        + "</odf:manifest>",
        1,
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        # `mimetype` first and STORED
        archive.writestr(
            zipfile.ZipInfo("mimetype"), _HWPX_MIMETYPE, compress_type=zipfile.ZIP_STORED
        )
        archive.writestr("version.xml", _HWPX_VERSION)
        archive.writestr("META-INF/container.xml", _HWPX_CONTAINER)
        archive.writestr("META-INF/manifest.xml", manifest)
        archive.writestr("Contents/content.hpf", content_hpf)
        archive.writestr(
            "Contents/header.xml",
            _HWPX_HEADER.format(
                numberings=_hwpx_numberings(len(lists)),
                font_faces=_hwpx_font_faces(),
                border_fills=_HWPX_BORDER_FILLS.replace(
                    "{accent}", colour(style["accent"], "#333333") if style else "#333333"
                ),
                char_properties=_hwpx_char_properties(
                    style["accent"] if style and space is None else None,
                    char_extras,
                    (style or {}).get("visualStyle") or "editorial",
                    body_face,
                    char_shapes,
                ),
                para_properties=_hwpx_para_properties(para_extras, para_shapes),
            ),
        )
        archive.writestr("Contents/section0.xml", section_xml)
        for name, data, extension in embedded:
            archive.writestr(
                zipfile.ZipInfo(f"BinData/{name}.{extension}"),
                data,
                compress_type=zipfile.ZIP_STORED,
            )
        archive.writestr("Preview/PrvText.txt", preview)
    return buffer.getvalue()
