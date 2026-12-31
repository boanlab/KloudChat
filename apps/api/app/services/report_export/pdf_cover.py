"""PDF title block."""

from __future__ import annotations

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, PageBreak, Spacer, Table, TableStyle

from app.services import doc_formats, doc_type, placeholders
from app.services.report_export.common import Paragraph, _escape
from app.services.report_export.layout import (
    _COVER_GAP_MM,
    _COVER_LABEL_COLUMN,
    _COVER_TABLE,
    _COVER_TOP,
    _draft_grid,
    _fields_line,
    _title_key,
)


def _pdf_title_block(
    title: str,
    block: dict,
    styles: dict,
    bold_face: str,
    width: float = 170 * mm,
    accent=None,
    top_mm: float = 22.0,
) -> list:
    """`_docx_title_block` for reportlab; `top_mm` places a cover title."""
    head = block["head"]
    T = doc_type.type_for(block.get("format"))
    if space := doc_type.space_for(block.get("format")):
        boxed = ParagraphStyle(
            "tb-boxed", parent=styles["title"], fontName=bold_face, alignment=TA_CENTER,
            spaceBefore=0, spaceAfter=0,
        )
        frame = Table([[Paragraph(_escape(title), boxed)]], colWidths=[width])
        frame.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1.5, HexColor("#1a1a1a")),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story: list = [frame]
        if block["fields"]:
            line = ParagraphStyle(
                "tb-line", parent=styles["body"], fontSize=T["small"],
                leading=T["small"] * 1.4, alignment=TA_RIGHT, spaceBefore=3, spaceAfter=0,
            )
            shown = "&nbsp;&nbsp;·&nbsp;&nbsp;".join(
                f'<font name="{bold_face}">{_escape(label)}</font>&nbsp;'
                + (
                    _escape(value)
                    if not placeholders.is_blank(value)
                    else f'<font color="#999999">{_escape(value)}</font>'
                )
                for label, value in _fields_line(block["fields"])
            )
            story.append(Paragraph(shown, line))
        story.append(Spacer(1, space["head"]))
        return story
    centred = head in ("cover", "paper")
    align = TA_CENTER if centred else TA_LEFT

    def styled(name: str, parent: str, **options) -> ParagraphStyle:
        return ParagraphStyle(name, parent=styles[parent], alignment=align, **options)

    title_style = styled("tb-title", "title")
    small = styled("tb-small", "body", textColor=HexColor("#666666"))
    subtitle = styled(
        "tb-sub", "body", fontSize=T["h1"], leading=T["h1"] * 1.4, textColor=HexColor("#555555")
    )
    cell = ParagraphStyle("tb-cell", parent=styles["body"], spaceAfter=0)
    label_cell = ParagraphStyle("tb-label", parent=cell, fontName=bold_face)

    def value(text: str, label: str = "") -> str:
        if text and not placeholders.is_blank(text):
            return _escape(text)
        return f'<font color="#999999">{_escape(text or doc_formats.blank(label))}</font>'

    def fields_table(
        per_row: int, widths: tuple[float, float], ruled: bool = False
    ) -> Table | None:
        pairs = block["fields"]
        if not pairs:
            return None
        rows: list[list] = []
        for start in range(0, len(pairs), per_row):
            row: list = []
            for label, text in pairs[start : start + per_row]:
                row += [Paragraph(_escape(label), label_cell), Paragraph(value(text, label), cell)]
            row += [""] * (per_row * 2 - len(row))
            rows.append(row)
        table = Table(rows, colWidths=[w * mm for w in widths] * per_row)
        lines = (
            [
                ("LINEABOVE", (0, 0), (-1, 0), 1.0, HexColor("#333333")),
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor("#bbbbbb")),
                ("LINEBELOW", (0, -1), (-1, -1), 1.0, HexColor("#333333")),
            ]
            if ruled
            else [("GRID", (0, 0), (-1, -1), 0.4, HexColor("#bbbbbb"))]
        )
        table.setStyle(
            TableStyle(
                [
                    *lines,
                    *[
                        ("BACKGROUND", (c, 0), (c, -1), HexColor("#f4f4f4"))
                        for c in range(0, per_row * 2, 2)
                    ],
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        if head == "cover":
            table.hAlign = "CENTER"
        return table

    story: list = []
    if head == "cover":
        # own page: accent bar, upper-third title, body from page two
        bar = 2.2
        story.append(
            HRFlowable(width="100%", thickness=bar, color=accent or HexColor("#333333"),
                       spaceBefore=0, spaceAfter=0)
        )
        frame_top = top_mm * mm + 6  # reportlab's frame keeps 6 pt inside the margin
        story.append(Spacer(1, max(0.0, _COVER_TOP * A4[1] - frame_top - bar)))
        if block["label"]:
            story.append(
                Paragraph(
                    _escape(block["label"]),
                    styled("tb-kind", "body", fontName=bold_face, fontSize=T["coverLabel"],
                           leading=T["coverLabel"] * 1.4, textColor=HexColor("#777777"),
                           spaceAfter=0),
                )
            )
            story.append(Spacer(1, 5 * mm))
        story.append(
            Paragraph(
                _escape(title),
                styled("tb-cover", "title", fontSize=T["cover"], leading=T["cover"] * 1.3,
                       spaceBefore=0, spaceAfter=0),
            )
        )
        if block["subtitle"]:
            story.append(Spacer(1, 4 * mm))
            story.append(Paragraph(_escape(block["subtitle"]), subtitle))
        story.append(Spacer(1, _COVER_GAP_MM * mm))
        across = width * _COVER_TABLE / mm
        label_mm = across * _COVER_LABEL_COLUMN
        if table := fields_table(1, (label_mm, across - label_mm)):
            story.append(table)
        story.append(PageBreak())
    elif head == "memo":
        if table := fields_table(1, (35, 135), ruled=True):
            story.append(table)
        story.append(Spacer(1, 5 * mm))
        story.append(
            Paragraph(
                f'<font size="{T["h1"]}">{_title_key(block)}</font>&nbsp;&nbsp;{_escape(title)}', title_style
            )
        )
        story.append(Spacer(1, 4 * mm))
    elif head == "draft":
        story.append(_pdf_draft_grid(block["fields"], cell, label_cell, value))
        story.append(Spacer(1, 5 * mm))
        story.append(
            Paragraph(
                f'<font size="{T["h1"]}">{_title_key(block)}</font>&nbsp;&nbsp;{_escape(title)}', title_style
            )
        )
        story.append(Spacer(1, 4 * mm))
    elif head == "press":
        story.append(
            Paragraph(
                "보도자료",
                styled("tb-press", "h1", spaceBefore=0, textColor=HexColor("#666666")),
            )
        )
        story.append(Paragraph(_escape(title), title_style))
        if block["subtitle"]:
            story.append(Paragraph(_escape(block["subtitle"]), subtitle))
        story.append(Spacer(1, 2 * mm))
        story.append(HRFlowable(width="100%", thickness=0.8, color=HexColor("#333333")))
        dateline = "&nbsp;&nbsp;|&nbsp;&nbsp;".join(
            f'<font name="{bold_face}">{_escape(label)}</font> {value(text, label)}'
            for label, text in block["fields"]
        )
        story.append(Paragraph(dateline, small))
        story.append(HRFlowable(width="100%", thickness=0.4, color=HexColor("#bbbbbb")))
        story.append(Spacer(1, 6 * mm))
    elif head == "paper":
        story.append(Paragraph(_escape(title), title_style))
        if block["subtitle"]:
            story.append(Paragraph(_escape(block["subtitle"]), subtitle))
        for label, text in block["fields"]:
            shown = (
                _escape(text)
                if text and label in ("저자", "소속")
                else f"{_escape(label)}: {value(text, label)}"
            )
            story.append(Paragraph(shown, styled(f"tb-line-{label}", "body", spaceAfter=1)))
        story.append(Spacer(1, 5 * mm))
        if block["abstract"] is not None:
            story.append(Paragraph(f'<font name="{bold_face}">초록</font>', styles["body"]))
            story.append(Paragraph(value(block["abstract"], "초록"), styles["body"]))
        if block["keywords"] is not None:
            story.append(
                Paragraph(
                    f'<font name="{bold_face}">핵심어:</font> '
                    + value(", ".join(block["keywords"]), "핵심어"),
                    styles["body"],
                )
            )
        story.append(Spacer(1, 4 * mm))
    else:  # header
        if block["label"]:
            story.append(Paragraph(_escape(block["label"]), small))
        story.append(Paragraph(_escape(title), title_style))
        if block["subtitle"]:
            story.append(Paragraph(_escape(block["subtitle"]), subtitle))
        if table := fields_table(2, (28, 57)):
            story.append(Spacer(1, 2 * mm))
            story.append(table)
        story.append(Spacer(1, 6 * mm))
    return story


def _pdf_draft_grid(fields: list[tuple[str, str]], cell, label_cell, value) -> Table:
    """`_draft_grid` for reportlab."""
    grid = _draft_grid(fields)
    flat = grid.flat()
    labels = {label for label, _ in fields}
    centred = ParagraphStyle("tb-sign", parent=cell, alignment=TA_CENTER)
    centred_label = ParagraphStyle("tb-sign-label", parent=label_cell, alignment=TA_CENTER)
    rows = []
    for r, cells in enumerate(flat):
        row = []
        for c, text in enumerate(cells):
            if text in labels and (c == 0 or r == 0):
                row.append(Paragraph(_escape(text), centred_label if c >= 2 else label_cell))
            elif c == 1 or (c >= 2 and text):
                shown = value(text)
                row.append(Paragraph(shown, centred if c >= 2 else cell))
            else:
                row.append("")
        rows.append(row)
    height = len(flat)
    table = Table(
        rows,
        colWidths=[w * mm for w in (26, 40, 30, 30, 30)][: grid.width],
        rowHeights=[None, 12 * mm, *([None] * (height - 2))] if height > 2 else None,
    )
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, HexColor("#555555")),
                ("BACKGROUND", (0, 0), (0, -1), HexColor("#f4f4f4")),
                ("BACKGROUND", (2, 0), (-1, 0), HexColor("#f4f4f4")),
                *(
                    [("SPAN", (c, 1), (c, height - 2)) for c in range(2, grid.width)]
                    if height > 2
                    else []
                ),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    table.hAlign = "LEFT"
    return table
