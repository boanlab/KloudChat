"""DOCX title block and cover."""

from __future__ import annotations

from app.services import doc_type, placeholders
from app.services.report_export.docx_blocks import _docx_box
from app.services.report_export.docx_styles import _BODY, _docx_cell_margins, _docx_heading_face
from app.services.report_export.layout import (
    _COVER_GAP_MM,
    _COVER_LABEL_COLUMN,
    _COVER_TABLE,
    _COVER_TOP,
    _draft_grid,
    _shown,
    _title_key,
)


def _docx_title_block(
    document, title: str, block: dict, visualise_heading, accent: str | None = None
) -> None:
    """Document head by purpose (cover, field table, memo, press, paper)."""
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    grey = RGBColor(0x99, 0x99, 0x99)
    muted = RGBColor(0x66, 0x66, 0x66)
    head = block["head"]
    centred = head in ("cover", "paper")

    def value_run(paragraph, value: str, label: str = "", **kwargs):
        run = paragraph.add_run(_shown(value, label))
        if not value or placeholders.is_blank(value):
            run.font.color.rgb = grey
        for key, setting in kwargs.items():
            setattr(run, key, setting)
        return run

    def line(
        text: str = "",
        *,
        size: float = 0,
        bold: bool = False,
        colour=None,
        before: float = 0,
        after: float = 4,
        center: bool = centred,
    ):
        paragraph = document.add_paragraph(style=_BODY)
        if text:
            run = paragraph.add_run(text)
            run.bold = bold
            if size:
                run.font.size = Pt(size)
            if colour is not None:
                run.font.color.rgb = colour
        paragraph.paragraph_format.space_before = Pt(before)
        paragraph.paragraph_format.space_after = Pt(after)
        if center:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        return paragraph

    def heading(prefix: str = "") -> None:
        paragraph = document.add_heading("", level=0)
        if prefix:
            paragraph.add_run(prefix)
        paragraph.add_run(title)
        visualise_heading(paragraph, 0)
        if prefix:
            paragraph.runs[0].font.size = Pt(doc_type.TYPE["h1"])
        if centred:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def table(pairs: list[tuple[str, str]], per_row: int, widths: tuple[float, float]) -> None:
        if not pairs:
            return
        rows = -(-len(pairs) // per_row)
        grid = document.add_table(rows=rows, cols=per_row * 2)
        try:
            grid.style = "Table Grid"
        except Exception:  # noqa: BLE001 — a 서식 file without the style keeps its own
            pass
        _docx_cell_margins(grid)
        if head == "cover":
            grid.alignment = WD_TABLE_ALIGNMENT.CENTER
        for index, (label, value) in enumerate(pairs):
            row, column = divmod(index, per_row)
            label_cell = grid.cell(row, column * 2)
            value_cell = grid.cell(row, column * 2 + 1)
            label_cell.width, value_cell.width = Cm(widths[0]), Cm(widths[1])
            label_run = label_cell.paragraphs[0].add_run(label)
            label_run.bold = True
            value_run(value_cell.paragraphs[0], value, label)

    fields = block["fields"]
    if space := doc_type.space_for(block.get("format")):
        # 1쪽 보고: boxed title, head fields right-aligned below
        scale = doc_type.type_for(block.get("format"))
        frame = document.add_table(rows=1, cols=1)
        frame.style = "Table Grid"
        _docx_box(frame, 12)
        boxed = frame.cell(0, 0).paragraphs[0]
        boxed.alignment = WD_ALIGN_PARAGRAPH.CENTER
        boxed.paragraph_format.space_before = Pt(3)
        boxed.paragraph_format.space_after = Pt(3)
        run = boxed.add_run(title)
        run.bold = True
        run.font.size = Pt(scale["title"])
        _docx_heading_face(run)
        if fields:
            row = line(size=scale["small"], before=3, after=space["head"], center=False)
            row.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            for index, (label, value) in enumerate(fields):
                if index:
                    row.add_run("  ·  ").font.size = Pt(scale["small"])
                key = row.add_run(f"{label} ")
                key.bold = True
                key.font.size = Pt(scale["small"])
                value_run(row, value, label).font.size = Pt(scale["small"])
        else:
            line(after=space["head"])
        return
    if head == "cover":
        _docx_cover(document, title, block, visualise_heading, accent, line, table)
    elif head == "memo":
        table(fields, 1, (3.5, 12.5))
        line(after=2)
        heading(f"{_title_key(block)}  ")
    elif head == "draft":
        _docx_draft_grid(document, fields, value_run)
        line(after=2)
        heading(f"{_title_key(block)}  ")
    elif head == "press":
        line("보도자료", size=doc_type.TYPE["h1"], bold=True, after=6)
        heading()
        if block["subtitle"]:
            line(block["subtitle"], size=doc_type.TYPE["h1"], colour=muted, after=8)
        dateline = line(after=12)
        for index, (label, value) in enumerate(fields):
            if index:
                dateline.add_run("  |  ").font.color.rgb = grey
            dateline.add_run(f"{label} ").bold = True
            value_run(dateline, value, label)
    elif head == "paper":
        heading()
        if block["subtitle"]:
            line(block["subtitle"], size=doc_type.TYPE["h1"], colour=muted)
        for label, value in fields:
            paragraph = line(after=2)
            if value and label in ("저자", "소속"):
                paragraph.add_run(value)
            else:
                paragraph.add_run(f"{label}: ")
                value_run(paragraph, value, label)
        if block["abstract"] is not None:
            line("초록", bold=True, before=12, after=2, center=False)
            value_run(line(after=6, center=False), block["abstract"], "초록")
        if block["keywords"] is not None:
            paragraph = line(after=10, center=False)
            paragraph.add_run("핵심어: ").bold = True
            value_run(paragraph, ", ".join(block["keywords"]), "핵심어")
    else:  # header
        if block["label"]:
            line(block["label"], size=doc_type.TYPE["caption"], colour=muted, after=2)
        heading()
        if block["subtitle"]:
            line(block["subtitle"], size=doc_type.TYPE["h2"], colour=muted, after=6)
        table(fields, 2, (2.6, 5.4))
        line(after=4)


#: `w:pPr` children after `w:pBdr`, in schema order
_PPR_AFTER_BORDERS = (
    "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
    "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd",
    "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents",
    "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
    "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
)


def _docx_put_borders(properties, borders) -> None:
    """Inserts `borders` at its schema place."""
    properties.insert_element_before(borders, *_PPR_AFTER_BORDERS)


def _docx_cover(document, title: str, block: dict, visualise_heading, accent, line, table) -> None:
    """Cover page: accent bar, label and title on the upper third, centred head table, page break."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Emu, Pt, RGBColor

    page = document.sections[-1]
    top = page.top_margin if page.top_margin is not None else Emu(int(20 * 36000))
    width = (page.page_width or Emu(int(210 * 36000))) - (page.left_margin or 0) - (
        page.right_margin or 0
    )

    bar = line(after=0, center=False)
    borders = OxmlElement("w:pBdr")
    edge = OxmlElement("w:top")
    edge.set(qn("w:val"), "single")
    edge.set(qn("w:sz"), "24")  # 3 pt
    edge.set(qn("w:space"), "0")
    edge.set(qn("w:color"), (accent or "#333333").lstrip("#").upper())
    borders.append(edge)
    _docx_put_borders(bar._p.get_or_add_pPr(), borders)
    bar.paragraph_format.line_spacing = Pt(2)
    room = max(0.0, _COVER_TOP * 297 / 25.4 * 72 - Emu(top).pt - 2)
    if block["label"]:
        line(block["label"], size=doc_type.TYPE["coverLabel"], bold=True,
             colour=RGBColor(0x77, 0x77, 0x77), before=room, after=10)
    paragraph = document.add_heading("", level=0)
    paragraph.add_run(title)
    visualise_heading(paragraph, 0)
    # bar only, no title rule (also cleared in the Title style)
    properties = paragraph._p.get_or_add_pPr()
    for found in properties.findall(qn("w:pBdr")):
        properties.remove(found)
    clear = OxmlElement("w:pBdr")
    for side in ("top", "bottom"):
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:val"), "nil")
        clear.append(edge)
    _docx_put_borders(properties, clear)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(0)
    if not block["label"]:
        paragraph.paragraph_format.space_before = Pt(room)
    for run in paragraph.runs:
        run.font.size = Pt(doc_type.TYPE["cover"])
    if block["subtitle"]:
        line(block["subtitle"], size=doc_type.TYPE["h1"], colour=RGBColor(0x66, 0x66, 0x66),
             before=8, after=0)
    line(after=0).paragraph_format.space_before = Pt(_COVER_GAP_MM * 72 / 25.4 - 12)
    across = width * _COVER_TABLE / 360000  # cm
    table(block["fields"], 1, (across * _COVER_LABEL_COLUMN, across * (1 - _COVER_LABEL_COLUMN)))
    if block["fields"] and document.tables:
        grid = document.tables[-1]
        grid.autofit = False
        twips = [round(across * share * 567) for share in (_COVER_LABEL_COLUMN, 1 - _COVER_LABEL_COLUMN)]
        for column, size in zip(grid._tbl.tblGrid.findall(qn("w:gridCol")), twips, strict=False):
            column.set(qn("w:w"), str(size))
        wide = grid._tbl.tblPr.find(qn("w:tblW"))
        if wide is None:
            wide = OxmlElement("w:tblW")
            grid._tbl.tblPr.append(wide)
        wide.set(qn("w:w"), str(sum(twips)))
        wide.set(qn("w:type"), "dxa")
        for row in grid.rows:
            shade = OxmlElement("w:shd")
            shade.set(qn("w:val"), "clear")
            shade.set(qn("w:fill"), "F2F2F2")
            row.cells[0]._tc.get_or_add_tcPr().append(shade)
    document.add_page_break()


def _docx_draft_grid(document, fields: list[tuple[str, str]], value_run) -> None:
    """`_draft_grid` as a Word table."""
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm

    grid = _draft_grid(fields)
    flat = grid.flat()
    height, width = len(flat), grid.width
    table = document.add_table(rows=height, cols=width)
    try:
        table.style = "Table Grid"
    except Exception:  # noqa: BLE001 — a 서식 file without the style keeps its own
        pass
    _docx_cell_margins(table)
    for column, size in enumerate((2.6, 3.6, 3.0, 3.0, 3.0)[:width]):
        for row in table.rows:
            row.cells[column].width = Cm(size)
    labels = {label for label, _ in fields}
    for r, cells in enumerate(flat):
        for c, text in enumerate(cells):
            paragraph = table.cell(r, c).paragraphs[0]
            if c >= 2:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if not text:
                continue
            if text in labels and (c == 0 or r == 0):
                paragraph.add_run(text).bold = True
            else:
                value_run(paragraph, text)
    if height > 2:
        for c in range(2, width):
            table.cell(1, c).merge(table.cell(height - 2, c))
    table.rows[1].height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    table.rows[1].height = Cm(1.0)
