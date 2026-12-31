"""DOCX blocks: links, footnotes, charts, boxes, pictures."""

from __future__ import annotations

import io
import re

from app.services import charts as chartkit
from app.services import design, doc_type
from app.services.report_export.common import _escape, log
from app.services.report_export.docx_styles import _BODY, _DOCX_FOOTNOTE_HEAD
from app.services.report_export.layout import _picture_size
from app.services.report_export.markdown import _MARK

_URL = re.compile(r"https?://[^\s<>()\[\]「」]{1,500}[^\s<>()\[\]「」.,;:]")


def _linked_runs(paragraph, text: str) -> None:
    """`text` as runs with live hyperlinks."""
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    cursor = 0
    for found in _URL.finditer(text):
        if before := text[cursor : found.start()]:
            paragraph.add_run(before)
        url = found.group(0)
        rel = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), rel)
        run = OxmlElement("w:r")
        props = OxmlElement("w:rPr")
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "1F4E99")
        underline = OxmlElement("w:u")
        underline.set(qn("w:val"), "single")
        props.append(color)
        props.append(underline)
        run.append(props)
        written = OxmlElement("w:t")
        written.text = url
        written.set(qn("xml:space"), "preserve")
        run.append(written)
        link.append(run)
        paragraph._p.append(link)
        cursor = found.end()
    if rest := text[cursor:]:
        paragraph.add_run(rest)


class _Footnotes:
    """Hand-written footnotes part (no python-docx API); invalid XML triggers Word repair."""

    def __init__(self) -> None:
        self.notes: list[str] = []

    def write(self, paragraph, text: str, notes: dict[str, str]) -> None:
        """Prose line with real footnote references; unmatched marks dropped."""
        cursor = 0
        for found in _MARK.finditer(text):
            if before := text[cursor : found.start()]:
                _linked_runs(paragraph, before)
            if note := notes.get(found.group(1)):
                self.add(paragraph, note)
            cursor = found.end()
        if rest := text[cursor:]:
            _linked_runs(paragraph, rest)

    def add(self, paragraph, text: str) -> None:
        """One note and its prose mark."""
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        self.notes.append(text)
        run = paragraph.add_run()
        properties = OxmlElement("w:rPr")
        style = OxmlElement("w:rStyle")
        style.set(qn("w:val"), "FootnoteReference")
        properties.append(style)
        vertical = OxmlElement("w:vertAlign")
        vertical.set(qn("w:val"), "superscript")
        properties.append(vertical)
        run._r.append(properties)
        reference = OxmlElement("w:footnoteReference")
        # ids -1, 0 are separators
        reference.set(qn("w:id"), str(len(self.notes)))
        run._r.append(reference)

    def attach(self, document) -> None:
        """Writes and relates the part, if any notes."""
        if not self.notes:
            return
        from docx.opc.constants import RELATIONSHIP_TYPE as RT  # noqa: N814
        from docx.opc.packuri import PackURI
        from docx.opc.part import Part

        body = "".join(
            f'<w:footnote w:id="{index}"><w:p><w:pPr>'
            '<w:pStyle w:val="FootnoteText"/></w:pPr><w:r><w:rPr>'
            '<w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteRef/></w:r>'
            f'<w:r><w:t xml:space="preserve"> {_escape(note)}</w:t></w:r>'
            "</w:p></w:footnote>"
            for index, note in enumerate(self.notes, start=1)
        )
        xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            + _DOCX_FOOTNOTE_HEAD
            + body
            + "</w:footnotes>"
        )
        part = Part(
            PackURI("/word/footnotes.xml"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
            xml.encode("utf-8"),
            document.part.package,
        )
        document.part.relate_to(part, RT.FOOTNOTES)


_DOCX_CHART_DRAWING = (
    '<w:drawing xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    ' xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
    ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    ' xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'
    ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<wp:inline distT="0" distB="0" distL="0" distR="0">'
    '<wp:extent cx="{cx}" cy="{cy}"/>'
    '<wp:docPr id="{n}" name="Chart {n}"/>'
    "<a:graphic><a:graphicData"
    ' uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
    '<c:chart r:id="{rid}"/>'
    "</a:graphicData></a:graphic>"
    "</wp:inline></w:drawing>"
)


#: Namespace no Office app knows: a chart's picture sits in an `mc:Choice` requiring it, so Word and
#: LibreOffice take the native `mc:Fallback` chart while the in-app editor (reads Choice first) shows the picture
_EDITOR_PICTURE_NS = "urn:kloudchat:editor-picture"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _docx_chart(document, chart: dict, index: int, style: dict | None,
                fallback: dict | None = None) -> bool:
    """Native Word chart, or `False`; part, rels and content types must agree. `fallback`:
    the chart's picture, shown where no chart is drawn (`_EDITOR_PICTURE_NS`)."""
    from docx.opc.constants import CONTENT_TYPE as CT
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml import parse_xml
    from pptx.dml.color import RGBColor

    built = chartkit.part(
        chart["kind"],
        chart["categories"],
        chart["series"],
        unit=chart.get("unit") or "",
        accent=RGBColor.from_string((style["accent"] if style else design.DOC_ACCENT).lstrip("#").upper()),
        muted=RGBColor.from_string((style["muted"] if style else "#666666").lstrip("#").upper()),
        faces=chartkit.FACES["serif" if style and style.get("font") == "serif" else "gothic"],
    )
    if built is None:
        return False
    chart_xml, workbook = built

    try:
        package = document.part.package
        chart_part = Part(
            PackURI(f"/word/charts/chart{index}.xml"), CT.DML_CHART, chart_xml, package
        )
        # workbook rel needed for editable data
        chart_part.relate_to(
            Part(
                PackURI(f"/word/embeddings/chart{index}.xlsx"),
                CT.SML_SHEET,
                workbook,
                package,
            ),
            RT.PACKAGE,
        )
        relationship_id = document.part.relate_to(chart_part, RT.CHART)
    except Exception as exc:  # noqa: BLE001 — a chart is not worth a failed export
        log.warning("could not attach a chart to the docx: %s", exc)
        return False

    drawing = parse_xml(
        _DOCX_CHART_DRAWING.format(
            cx=int(150 * 36000),
            cy=int(85 * 36000),
            n=index,
            rid=relationship_id,
        )
    )
    if fallback is not None:
        from docx.oxml.ns import qn

        body = document.element.body
        before = len(body)
        _docx_picture(document, fallback)
        picture = next((d for b in list(body)[before - 1:] for d in b.iter(qn("w:drawing"))),
                       None)
        if picture is not None:
            # the chart's own size, as the picture is drawn
            for ext in drawing.iter(qn("wp:extent")):
                shown = next(picture.iter(qn("wp:extent")))
                ext.set("cx", shown.get("cx"))
                ext.set("cy", shown.get("cy"))
            either = parse_xml(
                f'<mc:AlternateContent xmlns:mc="{_MC}" xmlns:kcpic="{_EDITOR_PICTURE_NS}">'
                '<mc:Choice Requires="kcpic"/><mc:Fallback/></mc:AlternateContent>')
            run = picture.getparent()
            run.replace(picture, either)
            either[0].append(picture)
            either[1].append(drawing)
            return True
    paragraph = document.add_paragraph()
    paragraph.alignment = 1
    run = paragraph.add_run()
    run._r.append(drawing)
    return True


def _docx_steps(document, steps: list[tuple[str, str]]) -> None:
    """Numbered procedure as a two-column table; literal numbers."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt

    if not steps:
        return
    table = document.add_table(rows=len(steps), cols=2)
    table.style = "Table Grid"
    for row, (name, detail) in enumerate(steps):
        left = table.cell(row, 0).paragraphs[0]
        left.alignment = WD_ALIGN_PARAGRAPH.CENTER
        number = left.add_run(str(row + 1))
        number.bold = True
        number.font.size = Pt(12)

        right = table.cell(row, 1).paragraphs[0]
        title = right.add_run(name)
        title.bold = True
        if detail:
            right.add_run(f"  {detail}")
        table.rows[row].cells[0].width = Mm(12)
    document.add_paragraph().paragraph_format.space_after = Pt(4)


def _docx_kpi(document, figures: list[tuple[str, str]]) -> None:
    """Figure strip as a borderless Word table."""
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    if not figures:
        return
    table = document.add_table(rows=2, cols=len(figures))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for column, (value, label) in enumerate(figures):
        top = table.cell(0, column).paragraphs[0]
        top.alignment = WD_ALIGN_PARAGRAPH.CENTER
        top.paragraph_format.keep_with_next = True
        run = top.add_run(value)
        run.bold = True
        run.font.size = Pt(doc_type.TYPE["kpi"])

        bottom = table.cell(1, column).paragraphs[0]
        bottom.alignment = WD_ALIGN_PARAGRAPH.CENTER
        note = bottom.add_run(label)
        note.font.size = Pt(doc_type.TYPE["kpiLabel"])
        note.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    document.add_paragraph().paragraph_format.space_after = Pt(4)


def _docx_cards(document, cards: list[tuple[str, list[str]]]) -> None:
    """Card grid as a two-column Word table."""
    from docx.shared import Pt

    if not cards:
        return
    rows = (len(cards) + 1) // 2
    table = document.add_table(rows=rows, cols=2)
    table.style = "Table Grid"
    for index, (title, items) in enumerate(cards):
        cell = table.cell(index // 2, index % 2)
        head = cell.paragraphs[0]
        head.paragraph_format.space_after = Pt(3)
        run = head.add_run(title)
        run.bold = True
        run.font.size = Pt(11)
        for item in items:
            line = cell.add_paragraph()
            line.paragraph_format.space_after = Pt(2)
            written = line.add_run(f"· {item}")
            written.font.size = Pt(9.5)
    document.add_paragraph().paragraph_format.space_after = Pt(4)


def _docx_core_box(document, callout: tuple[str, list[str]], space: dict[str, float]) -> None:
    """1쪽 보고 핵심 lines in a thin black box (`_pdf_core_box`)."""
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    title, lines = callout
    if not title:
        return
    _docx_gap(document, space["callout"])
    table = document.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    _docx_box(table, 6)
    table.autofit = False
    label, body = table.cell(0, 0), table.cell(0, 1)
    # widths on grid and cells: LibreOffice reads one, Word the other
    table.columns[0].width, table.columns[1].width = Cm(2.2), Cm(14.8)
    label.width, body.width = Cm(2.2), Cm(14.8)
    label.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    head = label.paragraphs[0]
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.paragraph_format.space_after = Pt(0)
    head.add_run(title).bold = True
    for index, line in enumerate(lines or [""]):
        written = body.paragraphs[0] if index == 0 else body.add_paragraph()
        written.paragraph_format.space_after = Pt(0)
        written.add_run(line)
    _docx_gap(document, space["callout"])


def _docx_gap(document, points: float) -> None:
    """Empty paragraph `points` tall."""
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Pt

    gap = document.add_paragraph(style=_BODY)
    form = gap.paragraph_format
    form.space_before = form.space_after = Pt(0)
    form.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    form.line_spacing = Pt(max(1.0, points))


def _docx_box(table, size: int) -> None:
    """Black rules round every cell."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    properties = table._tbl.tblPr
    borders = properties.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        properties.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        found = borders.find(qn(f"w:{edge}"))
        if found is None:
            found = OxmlElement(f"w:{edge}")
            borders.append(found)
        found.set(qn("w:val"), "single")
        found.set(qn("w:sz"), str(size))
        found.set(qn("w:space"), "0")
        found.set(qn("w:color"), "000000")


def _docx_callout(document, callout: tuple[str, list[str]]) -> None:
    """Boxed line as a one-cell table."""
    from docx.shared import Pt

    title, lines = callout
    if not title:
        return
    table = document.add_table(rows=1, cols=1)
    table.style = "Table Grid"
    cell = table.cell(0, 0)
    head = cell.paragraphs[0]
    head.paragraph_format.space_after = Pt(2)
    run = head.add_run(title)
    run.bold = True
    for line in lines:
        written = cell.add_paragraph()
        written.paragraph_format.space_after = Pt(2)
        written.add_run(line).font.size = Pt(9.5)
    document.add_paragraph().paragraph_format.space_after = Pt(4)


def _docx_picture(document, picture: dict) -> None:
    """Centred figure with caption."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    data = picture.get("data")
    if not data:
        return
    width_pt, height_pt = _picture_size(data)
    try:
        # both dimensions, else Word lets portrait pictures fill the page
        document.add_picture(io.BytesIO(data), width=Pt(width_pt), height=Pt(height_pt))
    except Exception as exc:  # noqa: BLE001 — a bad picture is not a failed export
        log.warning("could not place a picture in the docx: %s", exc)
        return
    document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption = str(picture.get("caption") or "")
    if caption:
        paragraph = document.add_paragraph(caption)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_after = Pt(8)
        for run in paragraph.runs:
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
