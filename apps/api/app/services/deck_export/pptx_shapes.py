"""PPTX shapes: text boxes, cards, bullets."""

from __future__ import annotations

import io

import PIL.Image
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from app.services import charts, deck_type, pptx_edit
from app.services.deck_export.common import _BODY_BOTTOM, _BODY_TOP, _K, _u
from app.services.deck_export.layout import _band_labels, _card_words
from app.services.deck_export.looks import (
    _EMU_PER_PT,
    _FACES,
    _INK,
    _LOOKS,
    _WHITE,
    Look,
    _block,
    _card_style,
    _mix,
    _rgb,
    _wrap,
)


def _shape(slide, kind, *, left: float, top: float, width: float, height: float):
    return slide.shapes.add_shape(
        kind,
        Emu(int(left * _EMU_PER_PT)),
        Emu(int(top * _EMU_PER_PT)),
        Emu(int(width * _EMU_PER_PT)),
        Emu(int(height * _EMU_PER_PT)),
    )


def _box(
    slide,
    look: Look,
    *,
    left: float,
    top: float,
    width: float,
    height: float,
    fill: RGBColor,
    line: RGBColor,
):
    """Card, band or metric box per the look."""
    kind = MSO_SHAPE.ROUNDED_RECTANGLE if look.radius else MSO_SHAPE.RECTANGLE
    shape = _shape(slide, kind, left=left, top=top, width=width, height=height)
    if look.radius:
        # fraction of the shorter side
        shape.adjustments[0] = min(0.5, (look.radius * 2.4) / max(1.0, min(width, height)))
    shape.fill.solid()
    if look.card == "outlined":
        shape.fill.fore_color.rgb = _rgb(look.bg)
        shape.line.color.rgb = line
        shape.line.width = Emu(int(0.75 * _EMU_PER_PT))
    else:
        shape.fill.fore_color.rgb = fill
        shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _badge(slide, look: Look, *, left: float, top: float, side: float, colour: RGBColor):
    """Numbered mark: square or disc."""
    kind = MSO_SHAPE.OVAL if look.badge == "circle" else MSO_SHAPE.RECTANGLE
    shape = _shape(slide, kind, left=left, top=top, width=side, height=side)
    shape.fill.solid()
    shape.fill.fore_color.rgb = colour
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _font(
    run,
    *,
    size: int,
    bold: bool = False,
    colour: RGBColor = _INK,
    faces: tuple[str, str] = _FACES["gothic"],
) -> None:
    """Sets a run's font; `font.name` writes only `a:latin`, Hangul needs `a:ea`."""
    latin, east_asian = faces
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = colour
    run.font.name = latin
    properties = run.font._rPr
    for tag in ("a:ea", "a:cs"):
        element = properties.makeelement(qn(tag), {"typeface": east_asian})
        properties.append(element)


def _pptx_pairs(
    slide,
    pairs: list[tuple[str, str]],
    *,
    layout: str,
    accent: RGBColor,
    tint: RGBColor,
    muted: RGBColor,
    width: float,
    left: float = 72.0,
    paint,
    look: Look | None = None,
    hair: RGBColor | None = None,
    top: float = _BODY_TOP,
    room: float = _BODY_BOTTOM - _BODY_TOP,
    scale: float = 1.0,
    measure: str | None = None,
    compact: bool = False,
) -> None:
    """Paired layout (bands, tiles, steps, cards, timeline); `compact`: strip under a figure."""
    look = look or _LOOKS["editorial"]
    hair = hair or RGBColor(0xE6, 0xE6, 0xE6)
    if layout == "bands":
        height = min(72.0, (room - 10 * (len(pairs) - 1)) / max(len(pairs), 1))
        band = max(_u("bandMin"), min(_u("bandMax"), height / 3))
        label, names = _band_labels([name for name, _ in pairs],
                                    max(deck_type.FLOOR_PT, band * scale), width, height)
        for index, (_name, text) in enumerate(pairs):
            y = top + index * (height + 10)
            _box(
                slide, look, left=left, top=y, width=label, height=height, fill=accent, line=accent
            )
            if look.card == "outlined":
                _block(slide, left=left, top=y, width=label, height=height, colour=accent)
            _box(
                slide,
                look,
                left=left + label + 8,
                top=y,
                width=width - label - 8,
                height=height,
                fill=tint,
                line=hair,
            )
            box = _textbox(slide, left=left, top=y, width=label, height=height)
            box.vertical_anchor = MSO_ANCHOR.MIDDLE
            lines, fitted = names[index]
            for k, line in enumerate(lines):
                paragraph = box.paragraphs[0] if k == 0 else box.add_paragraph()
                paragraph.alignment = PP_ALIGN.CENTER
                run = paragraph.add_run()
                run.text = line
                paint(run, size=int(fitted), bold=True, colour=_WHITE, fixed=True)
            body = _textbox(
                slide,
                left=left + label + 24,
                top=y + 10,
                width=width - label - 40,
                height=height - 20,
            )
            body.vertical_anchor = MSO_ANCHOR.MIDDLE
            run = body.paragraphs[0].add_run()
            run.text = text
            paint(run, size=band)
        return

    if layout == "tiles":
        span = (width - 16 * (len(pairs) - 1)) / max(len(pairs), 1)
        side = min(span, 96.0)
        for index, (mark, name) in enumerate(pairs):
            item_left = left + index * (span + 16)
            _badge(slide, look, left=item_left, top=top + 20, side=side, colour=accent)
            box = _textbox(
                slide, left=item_left, top=top + 20 + side / 2 - 26, width=side, height=52
            )
            box.paragraphs[0].alignment = PP_ALIGN.CENTER
            run = box.paragraphs[0].add_run()
            run.text = mark
            paint(run, size=_u("tileMark"), bold=True, colour=_WHITE)
            under = _textbox(
                slide, left=item_left - 8, top=top + 32 + side, width=side + 16, height=44
            )
            under.paragraphs[0].alignment = PP_ALIGN.CENTER
            run = under.paragraphs[0].add_run()
            run.text = name
            paint(run, size=_u("tileName"), colour=muted)
        return

    if layout == "steps":
        gap = 18.0
        span = (width - gap * (len(pairs) - 1)) / max(len(pairs), 1)
        side = 44.0
        if len(pairs) > 1:
            # rule from first to last badge centre
            _block(
                slide,
                left=left + side / 2,
                top=top + 20 + side / 2 - 1,
                width=width - span,
                height=2,
                colour=tint,
            )
        for index, (name, text) in enumerate(pairs):
            item_left = left + index * (span + gap)
            _badge(slide, look, left=item_left, top=top + 20, side=side, colour=accent)
            box = _textbox(slide, left=item_left, top=top + 20 + 8, width=side, height=30)
            box.paragraphs[0].alignment = PP_ALIGN.CENTER
            run = box.paragraphs[0].add_run()
            run.text = f"{index + 1:02d}"
            paint(run, size=_u("stepBadge"), bold=True, colour=_WHITE)
            title = _textbox(slide, left=item_left, top=top + 20 + side + 12, width=span, height=36)
            run = title.paragraphs[0].add_run()
            run.text = name
            paint(run, size=_u("stepName"), bold=True)
            body = _textbox(slide, left=item_left, top=top + 20 + side + 50, width=span, height=140)
            body.paragraphs[0].line_spacing = Pt(
                _u("stepText") * scale * deck_type.LEADING["stepText"]
            )
            run = body.paragraphs[0].add_run()
            run.text = text
            paint(run, size=_u("stepText"), colour=muted)
        return

    if layout == "cards":
        gap = 18.0
        span = (width - gap * (len(pairs) - 1)) / max(len(pairs), 1)
        # compact: two lines' height, foot kept clear
        height = min((42 if compact else 100) * _K, room - (24 if compact else 10))
        name_pt = 14.0 if compact else _u("cardName")
        text_pt = 12.0 if compact else _u("cardText")
        if compact and measure:
            # under a figure: grow to longest text (no spill)
            need = max(
                26
                + name_pt * scale * 1.3
                * max(1, len(_wrap(name, measure, name_pt * scale, span - 28)))
                + 10 + text_pt * scale * deck_type.LEADING["cardText"]
                * len(_wrap(text, measure, text_pt * scale, span - 28)) + 14
                for name, text in pairs
            )
            height = min(max(height, need), room - 24)
        style = "" if compact else _card_style(pairs, measure, scale, span, height)
        if style == "marked":
            height = room - 24
        for index, (name, text) in enumerate(pairs):
            item_left = left + index * (span + gap)
            _box(
                slide,
                look,
                left=item_left,
                top=top + 10,
                width=span,
                height=height,
                fill=tint,
                line=hair,
            )
            _block(slide, left=item_left, top=top + 10, width=span, height=5, colour=accent)
            if style:
                # name and text a step larger; a number above them, spread down the card
                mark_pt, name_pt, text_pt = (
                    _u("cardMark"), _u("cardNameShort"), _u("cardTextShort"))
                words_top = top + 26
                if style == "marked":
                    mark = _textbox(slide, left=item_left + 14, top=top + 26, width=span - 28,
                                    height=mark_pt * scale * 1.3)
                    run = mark.paragraphs[0].add_run()
                    run.text = f"{index + 1:02d}"
                    paint(run, size=mark_pt, bold=True, colour=_mix(accent, 45, onto=tint))
                    # name and text at the foot of the card
                    words_top = top + 10 + height - 14 - max(
                        _card_words(n, t, measure, measure, scale, span - 28) for n, t in pairs) - 8
                title = _textbox(slide, left=item_left + 14, top=words_top, width=span - 28,
                                 height=name_pt * scale * 1.4)
                run = title.paragraphs[0].add_run()
                run.text = name
                paint(run, size=name_pt, bold=True, colour=accent)
                body = _textbox(
                    slide, left=item_left + 14, top=words_top + name_pt * scale * 1.4 + 8,
                    width=span - 28,
                    height=top + 10 + height - 14 - (words_top + name_pt * scale * 1.4 + 8),
                )
                body.paragraphs[0].line_spacing = Pt(
                    text_pt * scale * deck_type.LEADING["cardText"])
                run = body.paragraphs[0].add_run()
                run.text = text
                paint(run, size=text_pt)
                continue
            name_lines = len(_wrap(name, measure, name_pt * scale, span - 28)) if measure else 1
            name_height = name_pt * scale * 1.3 * max(1, name_lines) + 6
            title = _textbox(
                slide, left=item_left + 14, top=top + 26, width=span - 28, height=name_height
            )
            title.paragraphs[0].line_spacing = Pt(name_pt * scale * 1.3)
            run = title.paragraphs[0].add_run()
            run.text = name
            paint(run, size=name_pt, bold=True, colour=accent)
            body = _textbox(
                slide,
                left=item_left + 14,
                top=top + 26 + name_height + 4,
                width=span - 28,
                height=height - 40 - name_height,
            )
            body.paragraphs[0].line_spacing = Pt(text_pt * scale * deck_type.LEADING["cardText"])
            run = body.paragraphs[0].add_run()
            run.text = text
            paint(run, size=text_pt)
        return

    # timeline
    axis = 128.0
    step = min(56.0, room / max(len(pairs), 1))
    line = max(_u("lineMin"), min(_u("lineMax"), step / 2.3))
    _block(slide, left=left + axis, top=top, width=1.5, height=step * len(pairs), colour=tint)
    for index, (when, what) in enumerate(pairs):
        y = top + index * step
        date = _textbox(slide, left=left, top=y, width=axis - 12, height=30)
        date.paragraphs[0].alignment = PP_ALIGN.RIGHT
        run = date.paragraphs[0].add_run()
        run.text = when
        paint(run, size=line, bold=True, colour=accent)
        _block(slide, left=left + axis - 3.5, top=y + 8, width=8, height=8, colour=accent)
        body = _textbox(slide, left=left + axis + 16, top=y, width=width - axis - 16, height=step)
        body.paragraphs[0].line_spacing = Pt(line * scale * deck_type.LEADING["line"])
        run = body.paragraphs[0].add_run()
        run.text = what
        paint(run, size=line)


def _pptx_chart(
    slide,
    chart: dict,
    *,
    accent,
    muted,
    width: float,
    faces: tuple[str, str],
    left: float = 72.0,
    top: float = _BODY_TOP,
    room: float = _BODY_BOTTOM - _BODY_TOP,
) -> None:
    """Native PowerPoint chart (editable worksheet), styled by `services.charts`."""
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE

    payload = CategoryChartData()
    payload.categories = chart["categories"]
    for name, values in chart["series"]:
        payload.add_series(name or " ", values)

    frame = slide.shapes.add_chart(
        XL_CHART_TYPE.LINE_MARKERS if chart["kind"] == "line" else XL_CHART_TYPE.COLUMN_CLUSTERED,
        Emu(int(left * _EMU_PER_PT)),
        Emu(int(top * _EMU_PER_PT)),
        Emu(int(width * _EMU_PER_PT)),
        Emu(int(room * _EMU_PER_PT)),
        payload,
    )
    charts.apply(
        frame.chart,
        kind=chart["kind"],
        unit=chart.get("unit") or "",
        accent=accent,
        muted=muted,
        faces=faces,
    )


def _cell_rule(cell, colour: RGBColor, points: float) -> None:
    """Bottom rule as `a:lnB`, inserted first in `a:tcPr` (schema order, else repair prompt)."""
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls, qn

    properties = cell._tc.get_or_add_tcPr()
    for existing in properties.findall(qn("a:lnB")):
        properties.remove(existing)
    properties.insert(
        0,
        parse_xml(
            f'<a:lnB {nsdecls("a")} w="{int(points * 12700)}" cap="flat"'
            ' cmpd="sng" algn="ctr">'
            f'<a:solidFill><a:srgbClr val="{colour}"/></a:solidFill>'
            "</a:lnB>"
        ),
    )


#: Placeholder mark for outline pane and screen readers; per-slide idx: title 0, body 1.
_PH = (
    '<p:ph xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    ' type="{kind}" idx="{index}"/>'
)


def _bullet(
    paragraph, *, colour: RGBColor, size: float, char: str = "•", em: float = pptx_edit.HANG_EM
) -> None:
    """A real bullet (`a:buChar`) in `colour` before the paragraph's text, which hangs `em`
    of its `size` under itself (`marL` and a negative `indent`) the way a bulleted list does in
    PowerPoint."""
    pptx_edit.set_bullet(
        paragraph._p, char=char, colour=str(colour), hang=int(size * em * _EMU_PER_PT)
    )


def _placeholder(box, kind: str, index: int) -> None:
    """Marks a textbox as a `kind` placeholder (outline text)."""
    from pptx.oxml import parse_xml

    box._element.nvSpPr.nvPr.append(parse_xml(_PH.format(kind=kind, index=index)))


def _textbox(
    slide,
    *,
    left: float,
    top: float,
    width: float,
    height: float,
    placeholder: tuple[str, int] | None = None,
):
    box = slide.shapes.add_textbox(
        Emu(int(left * _EMU_PER_PT)),
        Emu(int(top * _EMU_PER_PT)),
        Emu(int(width * _EMU_PER_PT)),
        Emu(int(height * _EMU_PER_PT)),
    )
    if placeholder:
        _placeholder(box, *placeholder)
    frame = box.text_frame
    frame.word_wrap = True
    return frame


def _outline_placeholder(slide, kind: str, index: int, text: str, colour: RGBColor) -> None:
    """Hidden 1×1 placeholder for outline text (masters re-apply placeholder geometry)."""
    frame = _textbox(slide, left=0, top=0, width=1, height=1, placeholder=(kind, index))
    frame.clear()
    for line_index, line in enumerate(text.splitlines() or [text]):
        paragraph = frame.paragraphs[0] if line_index == 0 else frame.add_paragraph()
        run = paragraph.add_run()
        run.text = line
        # LibreOffice ignores `cNvPr hidden`: 1 pt in ground colour
        run.font.size = Pt(1)
        run.font.color.rgb = colour
    frame._parent.element.nvSpPr.cNvPr.set("hidden", "1")


def _fill(
    data: bytes, *, box: tuple[float, float]
) -> tuple[float, float, float, float, float, float]:
    """`(width, height, left, top, right, bottom)`: cover-fit size and 0–1 crop fractions."""
    box_width, box_height = box
    try:
        with PIL.Image.open(io.BytesIO(data)) as picture:
            width, height = picture.size
    except Exception:  # noqa: BLE001 — caller handles bad bytes
        return box_width, box_height, 0.0, 0.0, 0.0, 0.0
    if not width or not height:
        return box_width, box_height, 0.0, 0.0, 0.0, 0.0
    scale = max(box_width / width, box_height / height)
    drawn_width, drawn_height = width * scale, height * scale
    horizontal = max(0.0, (drawn_width - box_width) / drawn_width / 2)
    vertical = max(0.0, (drawn_height - box_height) / drawn_height / 2)
    return drawn_width, drawn_height, horizontal, vertical, horizontal, vertical
