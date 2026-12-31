"""PDF shapes: text boxes, cards, charts."""

from __future__ import annotations

from reportlab.pdfbase import pdfmetrics

from app.services import deck_type, figure_text
from app.services.deck_export.common import _BODY_BOTTOM, _H, _K, _u
from app.services.deck_export.layout import _band_labels, _card_words
from app.services.deck_export.looks import _LOOKS, Look, _card_style, _mix_floats, _wrap


def _pdf_box(
    pdf,
    look: Look,
    *,
    left: float,
    bottom: float,
    width: float,
    height: float,
    fill,
    line,
    bg,
) -> None:
    """`.pdf` twin of `_box`."""
    if look.card == "outlined":
        pdf.setFillColorRGB(*bg)
        pdf.setStrokeColorRGB(*line)
        pdf.setLineWidth(0.75)
        if look.radius:
            pdf.roundRect(left, bottom, width, height, look.radius * 1.2, stroke=1, fill=1)
        else:
            pdf.rect(left, bottom, width, height, stroke=1, fill=1)
        return
    pdf.setFillColorRGB(*fill)
    if look.radius:
        pdf.roundRect(left, bottom, width, height, look.radius * 1.2, stroke=0, fill=1)
    else:
        pdf.rect(left, bottom, width, height, stroke=0, fill=1)


def _pdf_badge(pdf, look: Look, *, left: float, bottom: float, side: float, colour) -> None:
    pdf.setFillColorRGB(*colour)
    if look.badge == "circle":
        pdf.circle(left + side / 2, bottom + side / 2, side / 2, stroke=0, fill=1)
    else:
        pdf.rect(left, bottom, side, side, stroke=0, fill=1)


def _pdf_pairs(
    pdf,
    pairs: list[tuple[str, str]],
    *,
    layout: str,
    accent,
    tint,
    muted,
    ink,
    top: float,
    width: float,
    font: str,
    scale: float,
    left: float = 72.0,
    look: Look | None = None,
    hair=None,
    bg=None,
    room: float | None = None,
    bold: str | None = None,
    compact: bool = False,
) -> None:
    """`.pdf` twin of `_pptx_pairs` (explicit wrapping)."""
    bold = bold or font
    room = room if room is not None else top - (_H - _BODY_BOTTOM)
    look = look or _LOOKS["editorial"]
    hair = hair or (0.902, 0.902, 0.902)
    bg = bg or (1.0, 1.0, 1.0)

    def S(n: float) -> float:
        return n * scale

    if layout == "bands":
        height = min(72.0, (room - 10 * (len(pairs) - 1)) / max(len(pairs), 1))
        band = max(_u("bandMin"), min(_u("bandMax"), height / 3))
        lead = band * deck_type.LEADING["band"]
        label, names = _band_labels([name for name, _ in pairs], S(band), width, height)
        for index, (_name, text) in enumerate(pairs):
            bottom = top - height - index * (height + 10)
            pdf.setFillColorRGB(*accent)
            pdf.rect(left, bottom, label, height, stroke=0, fill=1)
            _pdf_box(
                pdf,
                look,
                left=left + label + 8,
                bottom=bottom,
                width=width - label - 8,
                height=height,
                fill=tint,
                line=hair,
                bg=bg,
            )
            pdf.setFillColorRGB(1, 1, 1)
            lines, fitted = names[index]
            pdf.setFont(bold, fitted)
            step = fitted * figure_text.LINE
            for k, line in enumerate(lines):
                pdf.drawCentredString(
                    left + label / 2,
                    bottom + height / 2 + step * ((len(lines) - 1) / 2 - k) - fitted * 0.35,
                    line,
                )
            pdf.setFillColorRGB(*ink)
            pdf.setFont(font, S(band))
            lines = _wrap(text, font, S(band), width - label - 40)[:3]
            line_top = bottom + height / 2 + S(lead) * (len(lines) - 1) / 2 - S(band) * 0.35
            for offset, line in enumerate(lines):
                pdf.drawString(left + label + 24, line_top - offset * S(lead), line)
        return

    if layout == "tiles":
        span = (width - 16 * (len(pairs) - 1)) / max(len(pairs), 1)
        side = min(span, 96.0)
        for index, (mark, name) in enumerate(pairs):
            item_left = left + index * (span + 16)
            _pdf_badge(pdf, look, left=item_left, bottom=top - side - 20, side=side, colour=accent)
            pdf.setFillColorRGB(1, 1, 1)
            pdf.setFont(bold, S(_u("tileMark")))
            pdf.drawCentredString(
                item_left + side / 2, top - side / 2 - 20 - S(_u("tileMark")) * 0.35, mark
            )
            pdf.setFillColorRGB(*muted)
            pdf.setFont(font, S(_u("tileName")))
            for offset, line in enumerate(_wrap(name, font, S(_u("tileName")), side + 16)[:2]):
                pdf.drawCentredString(
                    item_left + side / 2,
                    top - side - 20 - S(_u("tileName")) * 1.5 - offset * S(_u("tileName")) * 1.5,
                    line,
                )
        return

    if layout == "steps":
        gap = 18.0
        span = (width - gap * (len(pairs) - 1)) / max(len(pairs), 1)
        side = 44.0
        square_top = top - 20
        if len(pairs) > 1:
            pdf.setFillColorRGB(*tint)
            pdf.rect(left + side / 2, square_top - side / 2 - 1, width - span, 2, stroke=0, fill=1)
        for index, (name, text) in enumerate(pairs):
            item_left = left + index * (span + gap)
            _pdf_badge(
                pdf, look, left=item_left, bottom=square_top - side, side=side, colour=accent
            )
            pdf.setFillColorRGB(1, 1, 1)
            pdf.setFont(bold, S(_u("stepBadge")))
            pdf.drawCentredString(
                item_left + side / 2,
                square_top - side / 2 - S(_u("stepBadge")) * 0.35,
                f"{index + 1:02d}",
            )
            pdf.setFillColorRGB(*ink)
            pdf.setFont(bold, S(_u("stepName")))
            name_base = square_top - side - 12 - S(_u("stepName"))
            pdf.drawString(item_left, name_base, name)
            pdf.setFillColorRGB(*muted)
            text_size = S(_u("stepText"))
            text_lead = text_size * deck_type.LEADING["stepText"]
            pdf.setFont(font, text_size)
            for offset, line in enumerate(_wrap(text, font, text_size, span - 4)[:4]):
                pdf.drawString(item_left, name_base - 8 - text_size - offset * text_lead, line)
        return

    if layout == "cards":
        gap = 18.0
        span = (width - gap * (len(pairs) - 1)) / max(len(pairs), 1)
        # compact: two lines' height, foot kept clear
        height = min((42 if compact else 100) * _K, room - (24 if compact else 10))
        card_top = top - 10
        name_size = S(14.0 if compact else _u("cardName"))
        text_size = S(12.0 if compact else _u("cardText"))
        text_lead = text_size * deck_type.LEADING["cardText"]
        if compact:
            # under a figure: grow to longest text (no cut)
            need = max(
                20
                + name_size * (1 + 1.3 * (len(_wrap(name, bold, name_size, span - 28)[:2]) - 1))
                + 12 + text_size
                + text_lead * (len(_wrap(text, font, text_size, span - 28)) - 1) + 12
                for name, text in pairs
            )
            height = min(max(height, need), room - 24)
        style = "" if compact else _card_style(pairs, font, scale, span, height)
        if style == "marked":
            height = room - 24
        for index, (name, text) in enumerate(pairs):
            item_left = left + index * (span + gap)
            _pdf_box(
                pdf,
                look,
                left=item_left,
                bottom=card_top - height,
                width=span,
                height=height,
                fill=tint,
                line=hair,
                bg=bg,
            )
            pdf.setFillColorRGB(*accent)
            pdf.rect(item_left, card_top - 5, span, 5, stroke=0, fill=1)
            if style:
                # as `_pptx_pairs`: larger name and text, a number above them
                mark_size, name_size_s, text_size_s = (
                    S(_u("cardMark")), S(_u("cardNameShort")), S(_u("cardTextShort")))
                words_top = card_top - 16
                if style == "marked":
                    pdf.setFillColorRGB(*_mix_floats(accent, 45, onto=tint))
                    pdf.setFont(bold, mark_size)
                    pdf.drawString(item_left + 14, card_top - 20 - mark_size, f"{index + 1:02d}")
                    words_top = card_top - height + 14 + max(
                        _card_words(n, t, font, bold, scale, span - 28) for n, t in pairs) + 8
                pdf.setFillColorRGB(*accent)
                pdf.setFont(bold, name_size_s)
                pdf.drawString(item_left + 14, words_top - name_size_s, name)
                pdf.setFillColorRGB(*ink)
                pdf.setFont(font, text_size_s)
                lead = text_size_s * deck_type.LEADING["cardText"]
                first = words_top - name_size_s * 1.4 - 8 - text_size_s
                for offset, line in enumerate(_wrap(text, font, text_size_s, span - 28)):
                    pdf.drawString(item_left + 14, first - offset * lead, line)
                continue
            pdf.setFont(bold, name_size)
            name_lines = _wrap(name, bold, name_size, span - 28)[:2]
            name_base = card_top - 20 - name_size
            for offset, line in enumerate(name_lines):
                pdf.drawString(item_left + 14, name_base - offset * name_size * 1.3, line)
            name_base -= (len(name_lines) - 1) * name_size * 1.3
            pdf.setFillColorRGB(*ink)
            pdf.setFont(font, text_size)
            first = name_base - 12 - text_size
            lines = _wrap(text, font, text_size, span - 28)[
                : max(1, int((first - (card_top - height) - 10) / text_lead) + 1)
            ]
            for offset, line in enumerate(lines):
                pdf.drawString(item_left + 14, first - offset * text_lead, line)
        return

    # timeline
    axis = 128.0
    step = min(56.0, room / max(len(pairs), 1))
    line_size = S(max(_u("lineMin"), min(_u("lineMax"), step / 2.3)))
    line_lead = line_size * deck_type.LEADING["line"]
    pdf.setFillColorRGB(*tint)
    pdf.rect(left + axis, top - step * len(pairs), 1.5, step * len(pairs), stroke=0, fill=1)
    for index, (when, what) in enumerate(pairs):
        line_top = top - 4 - line_size - index * step
        pdf.setFillColorRGB(*accent)
        pdf.setFont(bold, line_size)
        pdf.drawRightString(left + axis - 12, line_top, when)
        pdf.rect(left + axis - 3.25, line_top - 1, 8, 8, stroke=0, fill=1)
        pdf.setFillColorRGB(*ink)
        pdf.setFont(font, line_size)
        for offset, line in enumerate(_wrap(what, font, line_size, width - axis - 16)[:2]):
            pdf.drawString(left + axis + 16, line_top - offset * line_lead, line)


def _pdf_chart(
    pdf,
    chart: dict,
    *,
    accent: tuple[float, float, float],
    muted: tuple[float, float, float],
    top: float,
    width: float,
    font: str,
    left: float = 72.0,
) -> None:
    """`.pdf` twin of `_pptx_chart`, drawn over a zero floor."""
    bottom = _H - _BODY_BOTTOM + 6
    height = top - bottom - 30
    if height < 60 or width < 100:
        return

    values = [value for _, series in chart["series"] for value in series if value is not None]
    if max(values + [0]) <= 0:
        return
    ceiling = _nice_ceiling(max(values))
    categories = chart["categories"]
    step = width / len(categories)

    pdf.setFont(font, 11)
    for tick in range(5):
        y = bottom + height * tick / 4
        pdf.setStrokeColorRGB(0.9, 0.9, 0.9)
        pdf.setLineWidth(0.5)
        pdf.line(left, y, left + width, y)
        pdf.setFillColorRGB(*muted)
        pdf.drawRightString(left - 6, y - 4, _tick_label(ceiling * tick / 4))
    if unit := chart.get("unit"):
        pdf.setFillColorRGB(*muted)
        pdf.drawString(left - 30, bottom + height + 12, unit)

    for series_index, (_name, series) in enumerate(chart["series"]):
        colour = accent if series_index == 0 else tuple(c + (1 - c) * 0.55 for c in accent)
        if chart["kind"] == "line":
            pdf.setStrokeColorRGB(*colour)
            pdf.setLineWidth(2.5)
            path = pdf.beginPath()
            points = [
                (left + step * (position + 0.5), bottom + height * (value / ceiling))
                for position, value in enumerate(series)
                if value is not None
            ]
            for position, (x, y) in enumerate(points):
                path.moveTo(x, y) if position == 0 else path.lineTo(x, y)
            pdf.drawPath(path)
            pdf.setFillColorRGB(*colour)
            for x, y in points:
                pdf.circle(x, y, 3, stroke=0, fill=1)
        else:
            # series side by side in the slot
            count = len(chart["series"])
            span = step * 0.6 / count
            pdf.setFillColorRGB(*colour)
            for position, value in enumerate(series):
                if value is None:
                    continue
                x = left + step * (position + 0.5) - (step * 0.6) / 2 + span * series_index
                pdf.rect(x, bottom, span, height * (value / ceiling), stroke=0, fill=1)

    pdf.setFillColorRGB(*muted)
    pdf.setFont(font, 12)
    for position, label in enumerate(categories):
        _draw_category(pdf, label, left + step * (position + 0.5), bottom, font, step - 6)

    if len(chart["series"]) > 1:
        x = left
        pdf.setFont(font, 12)
        for series_index, (name, _values) in enumerate(chart["series"]):
            colour = accent if series_index == 0 else tuple(c + (1 - c) * 0.55 for c in accent)
            pdf.setFillColorRGB(*colour)
            pdf.circle(x + 4, bottom - 36, 3.5, stroke=0, fill=1)
            pdf.setFillColorRGB(*muted)
            pdf.drawString(x + 13, bottom - 40, name)
            x += 24 + pdfmetrics.stringWidth(name, font, 12)


def _nice_ceiling(highest: float) -> float:
    """Scale top rounded to 1/2/2.5/5/10 × 10ⁿ, as PowerPoint."""
    import math

    if highest <= 0:
        return 1.0
    power = 10 ** math.floor(math.log10(highest))
    for multiple in (1, 2, 2.5, 5, 10):
        if highest <= multiple * power:
            return multiple * power
    return highest


def _tick_label(value: float) -> str:
    """Gridline label: integer ≥ 10, one decimal below."""
    return f"{value:,.0f}" if abs(value) >= 10 else f"{value:,.1f}".rstrip("0").rstrip(".")


def _typescale(slide: dict) -> float:
    """`textScale` clamped to 0.5–2.0 (client-PATCHable)."""
    try:
        value = float(slide.get("textScale") or 1.0)
    except (TypeError, ValueError):
        return 1.0
    return min(2.0, max(0.5, value))


def _category_lines(text: str, font: str, size: float, width: float) -> list[str]:
    """A chart category over at most two lines, broken at spaces only: a word is never cut
    (a lone word wider than `width` runs over rather than lose letters)."""
    lines: list[str] = []
    for word in text.split():
        if lines and len(lines) < 2 and pdfmetrics.stringWidth(f"{lines[-1]} {word}", font,
                                                               size) <= width:
            lines[-1] = f"{lines[-1]} {word}"
        elif len(lines) < 2:
            lines.append(word)
        else:
            lines[-1] = f"{lines[-1]} {word}"
    return lines or [text]


def _draw_category(pdf, label: str, x: float, floor: float, font: str, width: float) -> None:
    """A column chart's category under its slot: one line at 12pt, two at 10pt."""
    lines = _category_lines(label, font, 12, width)
    if len(lines) == 1:
        pdf.drawCentredString(x, floor - 18, lines[0])
        return
    pdf.setFont(font, 10)
    for offset, line in enumerate(_category_lines(label, font, 10, width)):
        pdf.drawCentredString(x, floor - 14 - 12 * offset, line)
    pdf.setFont(font, 12)
