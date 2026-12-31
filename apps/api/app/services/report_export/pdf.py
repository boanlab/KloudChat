"""The PDF file."""

from __future__ import annotations

import io
import re

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import HRFlowable, KeepTogether, PageBreak, SimpleDocTemplate, Spacer
from reportlab.platypus import Image as RLImage

from app.services import design, doc_type, fonts
from app.services.report_export.common import Paragraph, _escape, _strip_inline, log
from app.services.report_export.docx import _at_depth
from app.services.report_export.docx_styles import _emphasis
from app.services.report_export.layout import (
    _diagram_picture,
    _drawn_sections,
    _format_of,
    _HeadingNumbers,
    _is_attachment,
    _last_body,
    _page_header,
    _picture_size,
    _section_lines,
    _title_block,
)
from app.services.report_export.markdown import _MARK, _hang, _is_table_caption
from app.services.report_export.pdf_blocks import (
    _pdf_block_style,
    _pdf_callout,
    _pdf_cards,
    _pdf_chart,
    _pdf_core_box,
    _pdf_kpi,
    _pdf_picture,
    _pdf_steps,
    _pdf_styled,
    _pdf_table,
)
from app.services.report_export.pdf_cover import _pdf_title_block


def to_pdf(
    title: str,
    sections: list[dict],
    *,
    tokens: dict[str, str] | None = None,
    page_settings: dict | None = None,
    title_block: dict | None = None,
) -> bytes:
    # embedded Korean face (services/fonts.py); gothic unless serif design
    style = design.normalise_tokens(tokens) if tokens else None
    korean = fonts.korean(style["font"] if style else "gothic")
    bold_face = fonts.korean(style["font"] if style else "gothic", bold=True)
    head_block = _title_block(title_block)
    sections = _drawn_sections(sections, head_block)
    fmt = _format_of(head_block)
    T, L = doc_type.type_for(fmt), doc_type.leading_for(fmt)
    space = doc_type.space_for(fmt)
    heading_colour = {"textColor": HexColor(style["accent"])} if style else {}
    if space is not None:
        # black memo: ink headings in gothic
        heading_colour = {"textColor": HexColor(style["ink"] if style else "#1a1a1a")}
        bold_face = fonts.korean("gothic", bold=True)

    visual_style = (style or {}).get("visualStyle") or "editorial"
    accent_colour = HexColor(style["accent"]) if style else HexColor(design.DOC_ACCENT)
    base = getSampleStyleSheet()
    title_size, h1_size = T["title"], T["h1"]
    title_options = (
        {
            "fontSize": title_size,
            "leading": title_size * L["title"],
            "textColor": HexColor("#ffffff"),
            "backColor": accent_colour,
            "borderPadding": 18,
        }
        if visual_style == "poster"
        else {
            "fontSize": title_size,
            "leading": title_size * L["title"],
            "textColor": HexColor(style["ink"] if style else "#1a1a1a"),
        }
        if visual_style == "minimal"
        else {"fontSize": title_size, "leading": title_size * L["title"], **heading_colour}
    )
    h1_options = (
        {
            "fontSize": h1_size,
            "leading": h1_size * L["heading"],
            "textColor": accent_colour,
            "spaceBefore": 18,
            "spaceAfter": 9,
        }
        if visual_style == "poster"
        else {
            "fontSize": h1_size,
            "leading": h1_size * L["heading"],
            "textColor": HexColor(style["muted"] if style else "#666666"),
            "spaceBefore": 16,
            "spaceAfter": 5,
        }
        if visual_style == "minimal"
        else {
            "fontSize": h1_size,
            "leading": h1_size * L["heading"],
            "spaceBefore": 14,
            "spaceAfter": 6,
            **heading_colour,
        }
    )
    styles = {
        # left-aligned, unlike reportlab's Title
        "title": ParagraphStyle(
            "t",
            parent=base["Title"],
            fontName=bold_face,
            alignment=TA_LEFT,
            **title_options,
        ),
        "h1": ParagraphStyle(
            "h1",
            parent=base["Heading1"],
            fontName=bold_face,
            keepWithNext=1,
            **h1_options,
        ),
        "h2": ParagraphStyle(
            "h2",
            parent=base["Heading2"],
            fontName=bold_face,
            keepWithNext=1,
            fontSize=T["h2"],
            leading=T["h2"] * L["heading"],
            spaceBefore=10,
            spaceAfter=4,
        ),
        # justified, as an official document reads (body and bullets)
        "body": ParagraphStyle(
            "b",
            parent=base["BodyText"],
            fontName=korean,
            fontSize=T["body"],
            leading=T["body"] * L["body"],
            alignment=TA_JUSTIFY,
            spaceAfter=6,
        ),
        "bullet": ParagraphStyle(
            "li",
            parent=base["BodyText"],
            fontName=korean,
            fontSize=T["body"],
            leading=T["body"] * L["body"],
            alignment=TA_JUSTIFY,
            leftIndent=10 * mm,
            bulletIndent=4 * mm,
            spaceAfter=3,
        ),
        "note": ParagraphStyle(
            "note",
            parent=base["BodyText"],
            fontName=korean,
            fontSize=T["note"],
            leading=T["note"] * L["note"],
            textColor=HexColor(style["muted"]) if style else HexColor("#666666"),
            leftIndent=6 * mm,
            firstLineIndent=-6 * mm,
            spaceAfter=1,
        ),
        "cell": ParagraphStyle(
            "cell",
            parent=base["BodyText"],
            fontName=korean,
            fontSize=T["table"],
            leading=T["table"] * L["table"],
            alignment=TA_LEFT,
            spaceAfter=0,
        ),
        "caption": ParagraphStyle(
            "cap",
            parent=base["BodyText"],
            fontName=korean,
            fontSize=T["caption"],
            leading=T["caption"] * L["note"],
            alignment=TA_CENTER,
            textColor=HexColor(style["muted"]) if style else HexColor("#666666"),
            spaceBefore=2,
            spaceAfter=2,
        ),
    }

    styles["cell-head"] = ParagraphStyle("cell-head", parent=styles["cell"], fontName=bold_face)
    styles["cell-figure"] = ParagraphStyle("cell-figure", parent=styles["cell"], alignment=TA_RIGHT)
    if space is not None:
        styles["h1"] = ParagraphStyle(
            "h1-format",
            parent=styles["h1"],
            spaceBefore=space["headingBefore"],
            spaceAfter=space["headingAfter"],
        )
    page_settings = page_settings or {}
    margins = page_settings.get("margins") if isinstance(page_settings.get("margins"), dict) else {}
    margins = {**(doc_type.margins_for(fmt) or {}), **margins}
    left_mm, right_mm = float(margins.get("left", 22)), float(margins.get("right", 22))
    text_width = A4[0] - (left_mm + right_mm) * mm - 12  # the frame's own padding

    numbers = _HeadingNumbers(head_block)
    story: list = (
        _pdf_title_block(
            title, head_block, styles, bold_face, text_width,
            accent=accent_colour, top_mm=float(margins.get("top", 22)),
        )
        if head_block
        else [Paragraph(_escape(title), styles["title"]), Spacer(1, 8 * mm)]
    )
    closing_at = _last_body(sections)
    em = T["body"]

    def hanging(kind: str, depth: int) -> ParagraphStyle:
        """개조식/※/붙임 line with a hanging marker (`_docx_hanging`)."""
        start, hang = _hang(kind, depth)
        size = T["note"] if kind == "remark" else T["body"]
        return ParagraphStyle(
            f"{kind}-{depth}",
            parent=styles["body"],
            fontSize=size,
            leading=size * (L["note"] if kind == "remark" else L["body"]),
            leftIndent=em * (start + hang),
            bulletIndent=em * start,
            bulletFontName=korean,
            bulletFontSize=size,
            spaceAfter=space["item"] if space is not None else 3,
            spaceBefore=size / 2 if space is not None and kind == "attach" and not depth else 0,
        )

    for index, section in enumerate(sections):
        if _is_attachment(section, head_block) or not str(section.get("heading") or "").strip():
            pass  # no heading: the 붙임 lines close the body, or a body with no chapters
        else:
            if index and space is None:
                story.append(Spacer(1, 4 * mm))
            number = numbers.section(section)
            story.append(
                Paragraph(
                    _escape(f"{number}{section.get('heading')}" if section.get("heading") else ""),
                    styles["h1"],
                )
            )
        notes: list[tuple[str, str]] = []
        # non-breaking: reportlab folds plain spaces
        for kind, text, marker, depth in _section_lines(
            section, head_block, index == closing_at, "\u00a0\u00a0"
        ):
            if kind == "pagebreak":
                story.append(PageBreak())
                continue
            if kind == "table":
                accent = HexColor(style["accent"]) if style else HexColor(design.DOC_ACCENT)
                if drawn := _pdf_table(text, styles, accent, text_width):
                    gap = Spacer(1, 2 * mm)
                    # 「표 1.」 caption moves with its table
                    if story and _is_table_caption(story[-1]):
                        story[-1].keepWithNext = 1
                        gap.keepWithNext = 1
                    story.append(gap)
                    story.append(drawn)
                    story.append(Spacer(1, 3 * mm))
                continue
            if kind == "image":
                for flowable in _pdf_picture(text, styles):
                    story.append(flowable)
                continue
            if kind == "note":
                # no reportlab footnote model: gathered under the section
                notes.append((marker, _strip_inline(text)))
                continue
            if kind == "chart":
                story.append(Spacer(1, 3 * mm))
                story.append(_pdf_chart(text, style))
                story.append(Spacer(1, 4 * mm))
                continue
            if kind == "steps":
                if drawn := _pdf_steps(text, styles, style):
                    story.append(Spacer(1, 2 * mm))
                    story.append(drawn)
                    story.append(Spacer(1, 4 * mm))
                continue
            if kind == "kpi":
                if strip := _pdf_kpi(text, styles, style):
                    strip = KeepTogether(strip)
                    story.append(Spacer(1, 3 * mm))
                    story.append(strip)
                    story.append(Spacer(1, 4 * mm))
                continue
            if kind == "cards":
                if grid := _pdf_cards(text, styles, style):
                    story.append(Spacer(1, 3 * mm))
                    story.append(grid)
                    story.append(Spacer(1, 4 * mm))
                continue
            if kind == "callout":
                if space is not None and (boxed := _pdf_core_box(text, styles, text_width)):
                    story.append(Spacer(1, space["callout"]))
                    story.append(boxed)
                    story.append(Spacer(1, space["callout"]))
                elif boxed := _pdf_callout(text, styles, style):
                    story.append(Spacer(1, 3 * mm))
                    story.append(boxed)
                    story.append(Spacer(1, 4 * mm))
                continue
            if kind == "diagram":
                if picture := _diagram_picture(section, text):
                    for flowable in _pdf_picture(picture, styles):
                        story.append(flowable)
                else:
                    story.append(
                        Paragraph(
                            _escape("[다이어그램 — 화면에서 한 번 열면 그림으로 저장됩니다]"),
                            styles["caption"],
                        )
                    )
                continue
            plain = _strip_inline(text)
            block = _emphasis(text)
            clean = _MARK.sub(
                lambda found: f"<super>{_escape(found.group(1))}</super>",
                _escape(plain),
            )
            if block and not _MARK.search(plain):
                clean = _pdf_styled(block, plain)
            if kind == "heading":
                paragraph_style = _pdf_block_style(styles["h2"], block) if block else styles["h2"]
                story.append(Paragraph(_escape(numbers.next(2)) + clean, paragraph_style))
            elif kind in ("gaejo", "remark", "attach"):
                style_for = hanging(kind, depth)
                story.append(
                    Paragraph(
                        clean,
                        _pdf_block_style(style_for, block) if block else style_for,
                        bulletText=marker or None,
                    )
                )
            elif kind in ("bullet", "number"):
                # `bulletText` hangs marker; aligns multi-digit numbers
                story.append(
                    Paragraph(
                        clean,
                        _pdf_block_style(_at_depth(styles["bullet"], depth), block)
                        if block
                        else _at_depth(styles["bullet"], depth),
                        bulletText=marker,
                    )
                )
            else:
                paragraph_style = (
                    _pdf_block_style(styles["body"], block) if block else styles["body"]
                )
                story.append(Paragraph(clean, paragraph_style))
        for picture in section.get("images") or []:
            data = picture.get("data")
            if not data:
                continue
            width, height = _picture_size(data)
            caption = str(picture.get("caption") or "")
            try:
                image = RLImage(io.BytesIO(data), width=width, height=height)
                image.hAlign = "CENTER"
                figure: list = [image]
            except Exception as exc:  # noqa: BLE001 — a bad picture is not a failed export
                log.warning("could not place a picture in the report pdf: %s", exc)
                continue
            if caption:
                figure.append(Paragraph(_escape(caption), styles["caption"]))
            story.append(Spacer(1, 3 * mm))
            story.append(KeepTogether(figure))
            story.append(Spacer(1, 3 * mm))

        if notes:
            story.append(Spacer(1, 3 * mm))
            story.append(
                HRFlowable(
                    width="35%",
                    thickness=0.5,
                    color=HexColor(style["muted"]) if style else HexColor("#666666"),
                    spaceAfter=2,
                    hAlign="LEFT",
                )
            )
            for mark, note in notes:
                story.append(
                    Paragraph(f"<super>{_escape(mark)}</super> {_escape(note)}", styles["note"])
                )

    buffer = io.BytesIO()

    def decorate(pdf, document, page: int, total: int) -> None:
        pdf.saveState()
        pdf.setFont(korean, 8)
        pdf.setFillColor(HexColor("#777777"))
        header = _page_header(page_settings, title)
        if header and (page > 1 or bool(page_settings.get("firstPageHeader", False))):
            pdf.drawString(document.leftMargin, A4[1] - 10 * mm, header)
        footer = str(page_settings.get("footer") or "")
        if footer:
            pdf.drawString(document.leftMargin, 9 * mm, footer)
        numbering = str(page_settings.get("pageNumbers") or "page-total")
        if numbering != "none":
            label = f"{page} / {total}" if numbering == "page-total" else str(page)
            pdf.drawRightString(A4[0] - document.rightMargin, 9 * mm, label)
        pdf.restoreState()

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=left_mm * mm,
        rightMargin=right_mm * mm,
        topMargin=float(margins.get("top", 22)) * mm,
        bottomMargin=float(margins.get("bottom", 20)) * mm,
        title=title,
    )

    class NumberedCanvas(pdfcanvas.Canvas):
        """Two-pass page replay for correct `1 / N` numbering."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._page_states: list[dict] = []

        def showPage(self) -> None:  # noqa: N802 - ReportLab API
            self._page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._page_states)
            for page, state in enumerate(self._page_states, 1):
                self.__dict__.update(state)
                decorate(self, document, page, total)
                super().showPage()
            super().save()

    document.build(story, canvasmaker=NumberedCanvas)
    return buffer.getvalue()


_FRAME_PADDING_MM = 6 / 72 * 25.4
#: start of the 붙임 list (편람 p.52)
_ATTACH_START = re.compile(r"^\s*붙임(?:[\s\u00a0]|$)", re.M)
