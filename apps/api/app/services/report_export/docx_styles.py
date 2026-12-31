"""DOCX styles, fonts and page setup."""

from __future__ import annotations

import re
from collections.abc import Callable

from app.services import doc_type, richtext
from app.services.report_export.common import _EMPHASIS, _EMPHASIS_STYLE, _strip_inline
from app.services.report_export.layout import (
    _column_shares,
    _field,
    _HeadingNumbers,
    _is_attachment,
    _numeric_columns,
)
from app.services.report_export.markdown import _export_grid


def _emphasis(text: str, finish: Callable[[str], str] = lambda part: part) -> dict | None:
    """A Markdown line's bold, italic and strikethrough as styled runs, or None when it has
    none; a line with a link keeps the link writer instead."""
    if "://" in text or not _EMPHASIS.search(text):
        return None
    runs: list[dict] = []
    cursor = 0
    for found in _EMPHASIS.finditer(text):
        if before := finish(_strip_inline(text[cursor:found.start()])):
            runs.append({"text": before, "style": {}})
        kind = found.lastgroup or "bold"
        runs.append({"text": finish(_strip_inline(found.group(kind))),
                     "style": dict(_EMPHASIS_STYLE[kind])})
        cursor = found.end()
    if rest := finish(_strip_inline(text[cursor:])):
        runs.append({"text": rest, "style": {}})
    return {"runs": runs}


def _docx_styled(paragraph, block: dict, fallback: str) -> None:
    """Editable HTML block as Word paragraph/run properties."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    block_style = block.get("style") or {}
    alignment = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }.get(str(block_style.get("text-align") or "").lower())
    if alignment is not None:
        paragraph.alignment = alignment
    try:
        if line_height := block_style.get("line-height"):
            paragraph.paragraph_format.line_spacing = float(line_height)
    except (TypeError, ValueError):
        pass

    runs = block.get("runs") or [{"text": fallback, "style": {}}]
    for item in runs:
        run = paragraph.add_run(str(item.get("text") or ""))
        style = item.get("style") or {}
        weight = str(style.get("font-weight") or "").lower()
        run.bold = weight in {"bold", "600", "700", "800", "900"}
        run.italic = str(style.get("font-style") or "").lower() == "italic"
        decoration = str(style.get("text-decoration") or "").lower()
        run.underline = "underline" in decoration
        run.font.strike = "line-through" in decoration
        if family := str(style.get("font-family") or "").split(",")[0].strip(" '\""):
            run.font.name = family
        size = str(style.get("font-size") or "")
        if found := re.fullmatch(r"(\d+(?:\.\d+)?)pt", size, re.I):
            run.font.size = Pt(max(6, min(72, float(found.group(1)))))
        colour = str(style.get("color") or "")
        if found := re.fullmatch(r"#([0-9a-f]{6})", colour, re.I):
            run.font.color.rgb = RGBColor.from_string(found.group(1).upper())
        elif found := re.fullmatch(r"#([0-9a-f]{3})", colour, re.I):
            value = "".join(character * 2 for character in found.group(1))
            run.font.color.rgb = RGBColor.from_string(value.upper())
        background = str(style.get("background-color") or "")
        if found := re.fullmatch(r"#([0-9a-f]{6}|[0-9a-f]{3})", background, re.I):
            value = found.group(1)
            if len(value) == 3:
                value = "".join(character * 2 for character in value)
            shading = OxmlElement("w:shd")
            shading.set(qn("w:fill"), value.upper())
            run._r.get_or_add_rPr().append(shading)


def _page_setup(document, settings: dict | None = None) -> None:
    """A4, 20mm margins (python-docx defaults to US Letter)."""
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm

    settings = settings or {}
    margins = settings.get("margins") if isinstance(settings.get("margins"), dict) else {}
    for section in document.sections:
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.left_margin = Mm(float(margins.get("left", 20)))
        section.right_margin = Mm(float(margins.get("right", 20)))
        section.top_margin = Mm(float(margins.get("top", 20)))
        section.bottom_margin = Mm(float(margins.get("bottom", 20)))
        header_text = str(settings.get("header") or "")
        if header_text:
            header = section.header.paragraphs[0]
            header.text = header_text
        if not bool(settings.get("firstPageHeader", False)):
            section.different_first_page_header_footer = True
            section.first_page_header.paragraphs[0].text = ""
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer_text = str(settings.get("footer") or "")
        if footer_text:
            footer.add_run(footer_text + " · ")
        page_numbers = str(settings.get("pageNumbers") or "page-total")
        if page_numbers != "none":
            _field(footer, "PAGE", "1")
            if page_numbers == "page-total":
                footer.add_run(" / ")
                _field(footer, "NUMPAGES", "1")


def _update_fields_on_open(document) -> None:
    """Word field refresh on open, for the 목차."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    settings_element = document.settings.element
    if settings_element.find(qn("w:updateFields")) is None:
        flag = OxmlElement("w:updateFields")
        flag.set(qn("w:val"), "true")
        settings_element.append(flag)


def _docx_margins(document, margins: dict[str, float]) -> None:
    """Page margins in mm on every section."""
    from docx.shared import Mm

    for section in document.sections:
        section.top_margin = Mm(margins["top"])
        section.bottom_margin = Mm(margins["bottom"])
        section.left_margin = Mm(margins["left"])
        section.right_margin = Mm(margins["right"])


def _docx_type_scale(document, fmt: str | None = None) -> None:
    """Word built-in styles at document scale; template faces/colours kept."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Pt

    scale, leading = doc_type.type_for(fmt), doc_type.leading_for(fmt)
    space = doc_type.space_for(fmt)

    sizes = {
        "Title": ("title", True),
        "Heading 1": ("h1", True),
        "Heading 2": ("h2", True),
        "Heading 3": ("h3", True),
        "Heading 4": ("body", True),
        "Normal": ("body", False),
        "Body Text": ("body", False),
        "List Bullet": ("body", False),
        "List Number": ("body", False),
        "Caption": ("caption", False),
        "List Bullet 2": ("body", False),
        "List Bullet 3": ("body", False),
        "표 머리": ("table", True),
        "표 본문": ("table", False),
        "표 숫자": ("table", False),
    }
    for name, (key, bold) in sizes.items():
        try:
            style = document.styles[name]
        except KeyError:
            continue
        style.font.size = Pt(scale[key])
        if bold:
            style.font.bold = True
        if key == "body":
            style.paragraph_format.line_spacing = leading["body"]
            if not name.startswith("Heading"):
                # justified, as an official document reads
                style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        elif key == "table":
            style.paragraph_format.line_spacing = leading["table"]
        if space is None:
            continue
        # Word ratio multiplies the face's line height (~1.3 Hangul): 160% as points instead
        form = style.paragraph_format
        if name.startswith("Heading"):
            form.space_before = Pt(space["headingBefore"])
            form.space_after = Pt(space["headingAfter"])
            ratio = leading["heading"]
        elif name == "Title":
            form.space_before = form.space_after = Pt(0)
            ratio = leading["title"]
        else:
            if key == "body" and not bold:
                form.space_after = Pt(space["item"])
            ratio = leading["table" if key == "table" else "body"]
        form.line_spacing = Pt(round(scale[key] * ratio, 1))
        form.line_spacing_rule = WD_LINE_SPACING.AT_LEAST


def _korean_fonts(document) -> None:
    """맑은 고딕/Calibri on default styles (python-docx sets no East Asian font)."""
    from docx.oxml.ns import qn
    from docx.shared import RGBColor

    for name in (
        "Normal",
        "Body Text",
        "Title",
        "Heading 1",
        "Heading 2",
        "Heading 3",
        "Heading 4",
        "List Bullet",
        "List Bullet 2",
        "List Bullet 3",
    ):
        try:
            style = document.styles[name]
        except KeyError:
            continue
        style.font.name = "Calibri"
        # theme colour overridden with ink; accent per heading
        if name.startswith("Heading") or name == "Title":
            style.font.color.rgb = RGBColor(0x1A, 0x1A, 0x1A)
            style.font.italic = False
            colour = style.element.rPr.find(qn("w:color"))
            if colour is not None:
                for attribute in ("w:themeColor", "w:themeShade", "w:themeTint"):
                    colour.attrib.pop(qn(attribute), None)
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            from docx.oxml import OxmlElement

            fonts = OxmlElement("w:rFonts")
            rpr.append(fonts)
        fonts.set(qn("w:eastAsia"), "맑은 고딕")
        fonts.set(qn("w:ascii"), "Calibri")
        fonts.set(qn("w:hAnsi"), "Calibri")
        # Word reads theme faces first
        for attribute in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            fonts.attrib.pop(qn(attribute), None)


_BODY_STYLES = (
    "Normal", "Body Text", "List Bullet", "List Bullet 2", "List Bullet 3", "List Number",
    "List Number 2", "List Number 3", "Quote", "Caption", "안내", "안내 목록", "표 본문",
)


def _docx_body_face(document, serif: bool) -> None:
    """Body styles in 바탕/맑은 고딕; headings keep the file's face."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    face = "바탕" if serif else "맑은 고딕"
    for name in _BODY_STYLES:
        style = _docx_style(document, name)
        if style is None:
            continue
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.append(fonts)
        fonts.set(qn("w:eastAsia"), face)
        fonts.attrib.pop(qn("w:eastAsiaTheme"), None)


def _docx_heading_face(run) -> None:
    """Run in the heading face (맑은 고딕)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    rpr = run._r.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    fonts.set(qn("w:eastAsia"), "맑은 고딕")


def _table_of_contents(document) -> None:
    """목차 field over headings; placeholder until Word updates."""
    from docx.shared import Pt

    heading = document.add_paragraph("목차", style="Heading 1")
    heading.paragraph_format.space_after = Pt(6)
    _field(
        document.add_paragraph(),
        'TOC \\o "1-2" \\h \\z \\u',
        "목차를 보려면 이 줄에서 F9 를 누르세요.",
    )
    # no page break: unexpanded field would leave page 1 empty


def _listed_contents(document, sections: list[dict], block: dict | None,
                     field: bool = False) -> None:
    """The 목차 as the top-level headings, numbered as in the body; no page numbers. Its own
    head is bold body text, not a Heading 1: a chapter count (「3장」) skips it. `field`: the
    lines are the result of a TOC field, which Word refreshes with page numbers."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    heading = document.add_paragraph(style=_BODY)
    label = heading.add_run("목차")
    label.bold = True
    label.font.size = Pt(doc_type.TYPE["h1"])
    heading.paragraph_format.space_after = Pt(6)
    numbers = _HeadingNumbers(block)
    lines = []
    for section in sections:
        name = str(section.get("heading") or "").strip()
        number = numbers.section(section)
        if not name or section.get("level") == 2 or _is_attachment(section, block):
            continue
        line = document.add_paragraph(f"{number}{name}", style=_BODY)
        line.paragraph_format.space_after = Pt(2)
        lines.append(line)
    if not field or not lines:
        return

    def mark(kind: str):
        run = OxmlElement("w:r")
        char = OxmlElement("w:fldChar")
        char.set(qn("w:fldCharType"), kind)
        run.append(char)
        return run

    code = OxmlElement("w:r")
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = ' TOC \\o "1-2" \\h \\z \\u '
    code.append(instr)
    first = lines[0]._p
    head = first.find(qn("w:pPr"))
    at = 0 if head is None else list(first).index(head) + 1
    for offset, element in enumerate((mark("begin"), code, mark("separate"))):
        first.insert(at + offset, element)
    lines[-1]._p.append(mark("end"))


def _docx_cell_margins(table, vertical_pt: float = 3.0, horizontal_pt: float = 6.0) -> None:
    """Cell padding; Word's default is a hair."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    properties = table._tbl.tblPr
    margins = properties.find(qn("w:tblCellMar"))
    if margins is None:
        margins = OxmlElement("w:tblCellMar")
        # schema order: `tblLook` last in `tblPr`
        look = properties.find(qn("w:tblLook"))
        if look is not None:
            look.addprevious(margins)
        else:
            properties.append(margins)
    for side, points in (
        ("top", vertical_pt),
        ("bottom", vertical_pt),
        ("left", horizontal_pt),
        ("right", horizontal_pt),
    ):
        node = margins.find(qn(f"w:{side}"))
        if node is None:
            node = OxmlElement(f"w:{side}")
            margins.append(node)
        node.set(qn("w:w"), str(int(points * 20)))
        node.set(qn("w:type"), "dxa")


def _docx_style(document, name: str):
    """Named style or `None`."""
    try:
        return document.styles[name]
    except KeyError:
        return None


def _docx_table_styles(document) -> None:
    """Fallback `표 머리`/`표 본문`/`표 숫자` paragraph styles."""
    from docx.enum.style import WD_STYLE_TYPE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    base = _docx_style(document, _BODY) or document.styles["Normal"]
    for name, bold, right in (
        ("표 머리", True, False),
        ("표 본문", False, False),
        ("표 숫자", False, True),
    ):
        if _docx_style(document, name) is not None:
            continue
        style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = document.styles["표 본문"] if right else base
        style.font.size = Pt(doc_type.TYPE["table"])
        style.font.bold = bold
        style.paragraph_format.space_after = Pt(0)
        style.paragraph_format.line_spacing = doc_type.LEADING["table"]
        # justified, Hangul in a narrow cell spreads letter by letter (「응 답 지 연」)
        style.paragraph_format.alignment = (
            WD_ALIGN_PARAGRAPH.RIGHT if right else WD_ALIGN_PARAGRAPH.LEFT)


def _docx_table(document, rows: richtext.Grid | list[list[str]], accent: str = "") -> None:
    """Word table: repeating head row, width shares, merges; text written after merging."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Emu, Pt

    grid = _export_grid(rows)
    if not grid.rows:
        return
    width = grid.width
    flat = grid.flat()
    numeric = _numeric_columns(flat)
    _docx_table_styles(document)
    table = document.add_table(rows=len(grid.rows), cols=width)
    table.style = _docx_style(document, "보고서 표") or "Table Grid"
    _docx_cell_margins(table)

    # widths before merge so merged cells sum their parts
    section = document.sections[-1]
    text_width = int(section.page_width - section.left_margin - section.right_margin)
    em = Pt(doc_type.TYPE["table"])
    padding = Pt(12)
    room = max(0, text_width - width * padding)
    shares = _column_shares(flat, width, max(width * 2, int(room // em)))
    total = sum(shares) or width
    column_widths = [int(padding + room * share // total) for share in shares]
    column_widths[-1] += text_width - sum(column_widths)
    table.autofit = False
    for c, size in enumerate(column_widths):
        table.columns[c].width = Emu(size)
        for row in table.rows:
            row.cells[c].width = Emu(size)
    properties = table._tbl.tblPr
    table_width = properties.find(qn("w:tblW"))
    if table_width is None:
        table_width = OxmlElement("w:tblW")
        properties.append(table_width)
    table_width.set(qn("w:w"), str(text_width * 1440 // 914400))
    table_width.set(qn("w:type"), "dxa")
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    table.rows[0]._tr.get_or_add_trPr().append(repeat)

    head_style = _docx_style(document, "표 머리")
    cell_style = _docx_style(document, "표 본문")
    figure_style = _docx_style(document, "표 숫자")
    covered: set[tuple[int, int]] = set()
    for r, row in enumerate(grid.rows):
        column = 0
        for source in row:
            while (r, column) in covered:
                column += 1
            if column >= width:
                break
            across = min(source.colspan, width - column)
            down = min(source.rowspan, len(grid.rows) - r)
            for dr in range(down):
                for dc in range(across):
                    if (dr, dc) != (0, 0):
                        covered.add((r + dr, column + dc))
            cell = table.cell(r, column)
            if across > 1 or down > 1:
                cell = cell.merge(table.cell(r + down - 1, column + across - 1))
            lines = [_strip_inline(line) for line in source.text.split("\n")] or [""]
            cell.text = lines[0]
            for extra in lines[1:]:
                cell.add_paragraph(extra)
            right = column in numeric and across == 1
            style = head_style if r == 0 else figure_style if right else cell_style
            for paragraph in cell.paragraphs:
                paragraph.style = style
                if r == 0 and right:
                    paragraph.alignment = figure_style.paragraph_format.alignment
            if r == 0 and accent:
                # schema order: `tcBorders` before `shd`, after width/spans
                properties = cell._tc.get_or_add_tcPr()
                borders = OxmlElement("w:tcBorders")
                bottom = OxmlElement("w:bottom")
                bottom.set(qn("w:val"), "single")
                bottom.set(qn("w:sz"), "10")
                bottom.set(qn("w:color"), accent.lstrip("#").upper())
                borders.append(bottom)
                properties.append(borders)
                shade = OxmlElement("w:shd")
                shade.set(qn("w:val"), "clear")
                shade.set(qn("w:fill"), "F2F2F2")
                properties.append(shade)
            column += across
    document.add_paragraph(style=_BODY).paragraph_format.space_after = Pt(4)


#: separator notes (ids -1, 0) required, or Word repairs the file
_DOCX_FOOTNOTE_HEAD = (
    '<w:footnote w:type="separator" w:id="-1"><w:p><w:pPr><w:spacing w:after="0"'
    ' w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:separator/></w:r></w:p></w:footnote>'
    '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:pPr><w:spacing'
    ' w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r>'
    "<w:continuationSeparator/></w:r></w:p></w:footnote>"
)


_BODY = "Body Text"
