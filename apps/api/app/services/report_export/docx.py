"""The DOCX file."""

from __future__ import annotations

import io
import re

from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm

from app.services import design, doc_type
from app.services.report_export.common import _strip_inline, log
from app.services.report_export.docx_blocks import (
    _docx_callout,
    _docx_cards,
    _docx_chart,
    _docx_core_box,
    _docx_kpi,
    _docx_picture,
    _docx_steps,
    _Footnotes,
)
from app.services.report_export.docx_cover import _docx_title_block
from app.services.report_export.docx_styles import (
    _BODY,
    _docx_body_face,
    _docx_margins,
    _docx_style,
    _docx_styled,
    _docx_table,
    _docx_type_scale,
    _emphasis,
    _korean_fonts,
    _listed_contents,
    _page_setup,
    _table_of_contents,
    _update_fields_on_open,
)
from app.services.report_export.layout import (
    _diagram_picture,
    _drawn_sections,
    _format_of,
    _format_page,
    _HeadingNumbers,
    _is_attachment,
    _last_body,
    _section_lines,
    _title_block,
    _wants_toc,
)
from app.services.report_export.markdown import (
    _INDENT,
    _MARK,
    _chart_as_rows,
    _hang,
    _marks_in,
    diagram_key,
)


def to_docx(
    title: str,
    sections: list[dict],
    *,
    tokens: dict[str, str] | None = None,
    template: str | bytes = "",
    page_settings: dict | None = None,
    title_block: dict | None = None,
    body_from_design: bool = False,
    charts_as_pictures: bool = False,
    static_toc: bool = False,
    form_mode: bool = False,
) -> bytes:
    """Word file of the report.

    For editors without fields or DrawingML charts: `charts_as_pictures` places a chart's stored
    raster, `static_toc` writes the 목차 as headings instead of a TOC field. `form_mode`
    (`docx_form`): body only, in the `template` form's own styles, page and type (no title, head,
    accent or house type scale).
    """
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

    style = design.normalise_tokens(tokens) if tokens else None
    head_block = _title_block(title_block)
    sections = _drawn_sections(sections, head_block)
    fmt = _format_of(head_block)
    space = doc_type.space_for(fmt)
    #: colour only (a run typeface would override the template); none for black memos
    accent = (
        RGBColor.from_string(style["accent"].lstrip("#").upper())
        if style and space is None and not form_mode
        else None
    )

    def recolour(heading) -> None:
        if accent is None:
            return
        for run in heading.runs:
            run.font.color.rgb = accent

    # 서식 Word file as template; unreadable falls back to defaults
    document = None
    if template:
        try:
            document = Document(io.BytesIO(template) if isinstance(template, bytes)
                                else template)
        except Exception as exc:  # noqa: BLE001 — a plain export beats none
            log.warning("docx template unreadable: %s", exc)
    document_is_plain = document is None
    if document is None:
        document = Document()
        _page_setup(document, _format_page(page_settings, title_block))
    elif form_mode:
        pass
    elif page_settings:
        _page_setup(document, _format_page(page_settings, title_block))
    elif own := doc_type.margins_for(fmt):
        _docx_margins(document, own)
    visual_style = "form" if form_mode else (style or {}).get("visualStyle") or "editorial"

    def visualise_heading(paragraph, level: int) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        if visual_style == "form":
            # a form's own heading styles
            return
        if visual_style == "editorial":
            recolour(paragraph)
            if level == 0 and accent is not None:
                properties = paragraph._p.get_or_add_pPr()
                borders = properties.find(qn("w:pBdr"))
                if borders is None:
                    borders = OxmlElement("w:pBdr")
                    properties.append(borders)
                bottom = OxmlElement("w:bottom")
                bottom.set(qn("w:val"), "single")
                bottom.set(qn("w:sz"), "10")
                bottom.set(qn("w:space"), "6")
                bottom.set(qn("w:color"), (style or {})["accent"].lstrip("#").upper())
                borders.append(bottom)
            return

        for run in paragraph.runs:
            if visual_style == "poster":
                run.font.size = Pt(doc_type.TYPE["title" if level == 0 else "h1"])
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if level == 0 else accent
                run.font.bold = True
            else:
                run.font.size = Pt(doc_type.TYPE["title" if level == 0 else "h1"])
                run.font.color.rgb = (
                    RGBColor(0x1A, 0x1A, 0x1A) if level == 0 else RGBColor(0x66, 0x66, 0x66)
                )
                run.font.bold = level == 0
        if visual_style == "poster" and level == 0:
            shade = OxmlElement("w:shd")
            shade.set(qn("w:fill"), (style or {}).get("accent", design.DOC_ACCENT).lstrip("#"))
            paragraph._p.get_or_add_pPr().append(shade)

    numbers = _HeadingNumbers(head_block)
    if form_mode:
        # the form carries its own title, cover and head
        pass
    elif head_block:
        _docx_title_block(
            document, title, head_block, visualise_heading,
            accent=style["accent"] if style else None,
        )
    else:
        title_heading = document.add_heading(title, level=0)
        visualise_heading(title_heading, 0)
    if _wants_toc(sections) and static_toc:
        # a real TOC field (Word updates it on open, with page numbers) whose result is the
        # headings listed: what an editor that runs no field shows
        _listed_contents(document, sections, head_block, field=True)
        _update_fields_on_open(document)
    elif _wants_toc(sections):
        _table_of_contents(document)
        _update_fields_on_open(document)
    if document_is_plain:
        _korean_fonts(document)
    elif body_from_design:
        _docx_body_face(document, serif=bool(style and style.get("font") == "serif"))
    # document scale applies to 서식 files too, not to a form's own
    if not form_mode:
        _docx_type_scale(document, fmt)

    footnotes = _Footnotes()
    numbering = _DocxNumbering(document)
    list_id = 0
    charts = 0
    closing_at = _last_body(sections)
    for at, section in enumerate(sections):
        number = numbers.section(section)
        # no empty heading for a heading-less body
        if not _is_attachment(section, head_block) and str(section.get("heading") or "").strip():
            section_heading = document.add_heading(
                f"{number}{section.get('heading') or ''}" if section.get("heading") else "",
                level=1,
            )
            visualise_heading(section_heading, 1)
        lines = _section_lines(section, head_block, at == closing_at, "  ")
        #: notes read ahead, written after the citing sentence
        notes = {mark: str(body) for kind, body, mark, _ in lines if kind == "note"}
        cited: set[str] = set()
        previous = ""
        for kind, text, marker, depth in lines:
            kind_before, previous = previous, kind
            if kind == "pagebreak":
                document.add_page_break()
                continue
            if kind == "table":
                _docx_table(document, text, (style or {}).get("accent", ""))
                continue
            if kind == "image":
                _docx_picture(document, text)
                continue
            if kind == "kpi":
                _docx_kpi(document, text)
                continue
            if kind == "steps":
                _docx_steps(document, text)
                continue
            if kind == "cards":
                _docx_cards(document, text)
                continue
            if kind == "callout":
                if space is not None:
                    _docx_core_box(document, text, space)
                else:
                    _docx_callout(document, text)
                continue
            if kind == "chart":
                drawn = (_diagram_picture(section, {"key": diagram_key(marker)})
                         if charts_as_pictures else None)
                charts += 1
                # a native, editable chart; its picture beside it for an editor that draws
                # no chart
                if _docx_chart(document, text, charts, style, fallback=drawn):
                    continue
                if drawn:
                    _docx_picture(document, drawn)
                    continue
                _docx_table(document, _chart_as_rows(text), (style or {}).get("accent", ""))
                continue
            if kind == "diagram":
                if picture := _diagram_picture(section, text):
                    _docx_picture(document, picture)
                else:
                    note = document.add_paragraph(
                        "[다이어그램 — 화면에서 한 번 열면 그림으로 저장됩니다]", style=_BODY
                    )
                    note.paragraph_format.space_after = Pt(6)
                continue
            clean = _strip_inline(text)
            if kind == "note":
                # uncited notes as prose
                if marker not in cited:
                    document.add_paragraph(clean, style=_BODY)
                continue
            block = _emphasis(text)
            if kind == "heading":
                paragraph = document.add_heading("", level=2)
                if number := numbers.next(2):
                    paragraph.add_run(number)
                if block:
                    _docx_styled(paragraph, block, clean)
                else:
                    paragraph.add_run(clean)
            elif kind == "bullet":
                nested = _docx_style(
                    document, ("List Bullet", "List Bullet 2", "List Bullet 3")[min(depth, 2)]
                )
                paragraph = document.add_paragraph(style=nested or "List Bullet")
                if block and not _MARK.search(clean):
                    _docx_styled(paragraph, block, clean)
                else:
                    footnotes.write(paragraph, clean, notes)
                if depth and nested is None:
                    paragraph.paragraph_format.left_indent = Inches(0.25 * (depth + 1))
                cited |= _marks_in(clean)
            elif kind in ("gaejo", "remark", "attach"):
                paragraph = document.add_paragraph(style=_BODY)
                _docx_hanging(paragraph, kind, marker, depth, fmt)
                if block and not _MARK.search(clean):
                    _docx_styled(paragraph, block, clean)
                else:
                    footnotes.write(paragraph, clean, notes)
                if kind == "remark":
                    for run in paragraph.runs:
                        run.font.size = Pt(doc_type.type_for(fmt)["note"])
                cited |= _marks_in(clean)
            elif kind == "number":
                # a real numbered list (Word renumbers it as items come and go), each list
                # from 1; not "List Number", whose numbering runs on across lists
                if list_start := _numbered_from(marker):
                    list_id = numbering.start(list_start) if kind_before != "number" or (
                        depth == 0 and list_start == 1) else list_id
                paragraph = document.add_paragraph(style=_BODY)
                numbering.put(paragraph, list_id, depth)
                if block and not _MARK.search(clean):
                    _docx_styled(paragraph, block, clean)
                else:
                    footnotes.write(paragraph, clean, notes)
                paragraph.paragraph_format.space_after = Pt(3)
                cited |= _marks_in(clean)
            else:
                paragraph = document.add_paragraph(style=_BODY)
                if block and not _MARK.search(clean):
                    _docx_styled(paragraph, block, clean)
                else:
                    footnotes.write(paragraph, clean, notes)
                paragraph.paragraph_format.space_after = Pt(6)
                cited |= _marks_in(clean)
        for picture in section.get("images") or []:
            _docx_picture(document, picture)

    footnotes.attach(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


_NUMBERED = re.compile(r"\(?(\d{1,4})[.)]")


def _numbered_from(marker: str) -> int:
    """The number a list item's marker states (「3.」 → 3), 0 when it states none."""
    found = _NUMBERED.match((marker or "").strip())
    return int(found.group(1)) if found else 0


class _DocxNumbering:
    """Real Word numbering for a report's numbered lists: one definition (1. / 1) / (1) by
    level), and one numbering instance per list, so each starts from its own first number
    and renumbers when an item is added or taken out in Word."""

    _LEVELS = (("decimal", "%1."), ("decimal", "%2)"), ("decimal", "(%3)"))

    def __init__(self, document) -> None:
        self.document = document
        self.abstract: int | None = None

    def _define(self) -> int:
        from docx.oxml import parse_xml

        root = self.document.part.numbering_part.element
        used = [int(x) for x in root.xpath("./w:abstractNum/@w:abstractNumId")]
        ident = max(used, default=0) + 1
        levels = "".join(
            f'<w:lvl w:ilvl="{level}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>'
            f'<w:lvlText w:val="{text}"/><w:lvlJc w:val="left"/>'
            f'<w:pPr><w:ind w:left="{360 * (level + 1) + 360}" w:hanging="360"/></w:pPr>'
            "</w:lvl>"
            for level, (fmt, text) in enumerate(self._LEVELS)
        )
        made = parse_xml(
            '<w:abstractNum xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            f' w:abstractNumId="{ident}"><w:multiLevelType w:val="hybridMultilevel"/>'
            f"{levels}</w:abstractNum>")
        # abstract definitions come before the numbering instances
        first_num = root.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}num")
        if first_num is not None:
            first_num.addprevious(made)
        else:
            root.append(made)
        return ident

    def start(self, at: int = 1) -> int:
        """A new list, its first item numbered `at`; its numbering id."""
        from docx.oxml import parse_xml

        if self.abstract is None:
            self.abstract = self._define()
        root = self.document.part.numbering_part.element
        used = [int(x) for x in root.xpath("./w:num/@w:numId")]
        ident = max(used, default=0) + 1
        root.append(parse_xml(
            '<w:num xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            f' w:numId="{ident}"><w:abstractNumId w:val="{self.abstract}"/>'
            f'<w:lvlOverride w:ilvl="0"><w:startOverride w:val="{max(1, at)}"/></w:lvlOverride>'
            "</w:num>"))
        return ident

    def put(self, paragraph, list_id: int, depth: int) -> None:
        if not list_id:
            list_id = self.start()
        props = paragraph._p.get_or_add_pPr()
        props.get_or_add_numPr().get_or_add_ilvl().val = min(depth, len(self._LEVELS) - 1)
        props.get_or_add_numPr().get_or_add_numId().val = list_id


def _docx_hanging(
    paragraph, kind: str, marker: str, depth: int, fmt: str | None = None
) -> None:
    """개조식 item, ※ note or 붙임 line: marker, tab, hanging text."""
    from docx.shared import Pt

    scale, space = doc_type.type_for(fmt), doc_type.space_for(fmt)
    em = scale["body"]
    start, hang = _hang(kind, depth)
    form = paragraph.paragraph_format
    form.left_indent = Pt(em * (start + hang))
    form.first_line_indent = Pt(-em * hang)
    form.space_after = Pt(space["item"] if space is not None else 3)
    if space is not None and kind == "attach" and not depth:
        form.space_before = Pt(em / 2)
    if marker:
        form.tab_stops.add_tab_stop(Pt(em * (start + hang)))
        run = paragraph.add_run(f"{marker}\t")
        if kind == "remark":
            run.font.size = Pt(scale["note"])


def _at_depth(style, depth: int):
    """List style indented by `depth`; cloned since styles are shared."""
    if not depth:
        return style
    return ParagraphStyle(
        f"{style.name}-{depth}",
        parent=style,
        leftIndent=style.leftIndent + depth * (_INDENT / 72 * 25.4) * mm,
        bulletIndent=style.bulletIndent + depth * (_INDENT / 72 * 25.4) * mm,
    )
