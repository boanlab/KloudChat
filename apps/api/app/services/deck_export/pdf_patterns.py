"""Pattern slides painted to PDF."""

from __future__ import annotations

from reportlab.pdfbase import pdfmetrics

from app.services.deck_export.common import _BODY_BOTTOM, _H
from app.services.deck_export.looks import Look
from app.services.deck_export.pdf_shapes import (
    _category_lines,
    _draw_category,
    _nice_ceiling,
    _tick_label,
)
from app.services.deck_export.scenes import _pattern_scene, _Scene
from app.services.deck_export.shades import _Colour, _shade, _Text


def _pdf_scene(pdf, scene: _Scene) -> None:
    """Paints a scene on the canvas (reportlab y flipped)."""
    for item in scene.items:
        if item[0] == "list":
            continue
        if item[0] == "pdf":
            item = item[1]
        kind = item[0]
        if kind in ("rect", "oval"):
            x, y, w, h, fill, line, width = item[1:8]
            if fill is not None:
                pdf.setFillColorRGB(*fill)
            if line is not None:
                pdf.setStrokeColorRGB(*line)
                pdf.setLineWidth(width)
            stroke, filled = int(line is not None), int(fill is not None)
            if kind == "oval":
                pdf.ellipse(x, _H - y - h, x + w, _H - y, stroke=stroke, fill=filled)
            elif item[8]:
                pdf.roundRect(x, _H - y - h, w, h, item[8], stroke=stroke, fill=filled)
            else:
                pdf.rect(x, _H - y - h, w, h, stroke=stroke, fill=filled)
        elif kind == "poly":
            _, points, fill, line, width, closed = item
            path = pdf.beginPath()
            for position, (px, py) in enumerate(points):
                (path.moveTo if position == 0 else path.lineTo)(px, _H - py)
            if closed:
                path.close()
            if fill is not None:
                pdf.setFillColorRGB(*fill)
            if line is not None:
                pdf.setStrokeColorRGB(*line)
                pdf.setLineWidth(width)
                pdf.setLineJoin(1)
                pdf.setLineCap(1)
            pdf.drawPath(path, stroke=int(line is not None), fill=int(fill is not None))
            pdf.setLineJoin(0)
            pdf.setLineCap(0)
        else:
            text: _Text = item[1]
            used = len(text.lines) * text.size * text.leading
            block = text.y
            if text.valign == "middle":
                block += (text.h - used) / 2
            elif text.valign == "bottom":
                block += text.h - used
            pdf.setFillColorRGB(*text.colour)
            pdf.setFont(scene.bold_face if text.bold else scene.font, text.size)
            for position, line in enumerate(text.lines):
                baseline = _H - (
                    block + text.size * text.leading * (position + 0.5) + text.size * 0.35
                )
                if text.align == "center":
                    pdf.drawCentredString(text.x + text.w / 2, baseline, line)
                elif text.align == "right":
                    pdf.drawRightString(text.x + text.w, baseline, line)
                else:
                    pdf.drawString(text.x, baseline, line)


def _pdf_pattern(
    pdf,
    pattern,
    data: dict,
    *,
    left: float,
    top: float,
    width: float,
    room: float,
    accent: _Colour,
    ink: _Colour,
    muted: _Colour,
    tint: _Colour,
    hair: _Colour,
    ground: _Colour,
    look: Look,
    font: str,
    bold: str,
    scale: float,
) -> bool:
    """`.pdf` twin of `_pptx_pattern`; `top` from page top."""
    scene = _pattern_scene(
        pattern,
        data,
        left=left,
        top=top,
        width=width,
        room=room,
        accent=accent,
        ink=ink,
        muted=muted,
        tint=tint,
        hair=hair,
        ground=ground,
        look=look,
        font=font,
        bold=bold,
        scale=scale,
    )
    if scene is None:
        return False
    _pdf_scene(pdf, scene)
    return True


def _divisions(ceiling: float) -> int:
    """Gridline count with whole-number steps: 4, else 5."""
    return 4 if ceiling < 10 or (ceiling / 4) == int(ceiling / 4) else 5


def _pdf_chart_more(
    pdf,
    chart: dict,
    *,
    accent: _Colour,
    muted: _Colour,
    ink: _Colour,
    ground: _Colour,
    top: float,
    width: float,
    font: str,
    bold: str,
    left: float = 72.0,
) -> None:
    """`.pdf` twin of `_pptx_chart_more`; `top` is a canvas y."""
    import math

    kind = chart["kind"]
    unit = chart.get("unit") or ""
    categories = chart["categories"]
    bottom = _H - _BODY_BOTTOM + 6
    height = top - bottom
    if height < 60 or width < 100:
        return

    if kind in ("pie", "donut"):
        values = [max(0.0, v or 0.0) for v in chart["series"][0][1]]
        total = sum(values)
        if total <= 0:
            return
        radius = height * 0.43
        cx, cy = left + width * 0.12 + radius, bottom + height / 2
        start = 90.0
        middles = []
        pdf.setStrokeColorRGB(*ground)
        pdf.setLineWidth(1.5)
        for position, value in enumerate(values):
            extent = 360.0 * value / total
            pdf.setFillColorRGB(*_shade(accent, position))
            if extent >= 359.99:
                pdf.circle(cx, cy, radius, stroke=0, fill=1)
            elif extent > 0:
                pdf.wedge(
                    cx - radius,
                    cy - radius,
                    cx + radius,
                    cy + radius,
                    start - extent,
                    extent,
                    stroke=1,
                    fill=1,
                )
            middles.append(math.radians(start - extent / 2))
            start -= extent
        hole = radius * 0.55 if kind == "donut" else 0.0
        if hole:
            pdf.setFillColorRGB(*ground)
            pdf.circle(cx, cy, hole, stroke=0, fill=1)
            pdf.setFillColorRGB(*accent)
            pdf.setFont(bold, 24)
            pdf.drawCentredString(cx, cy - 8, f"{_tick_label(total)}{unit}")
        pdf.setFont(bold, 14)
        for value, angle in zip(values, middles, strict=True):
            if value <= 0:
                continue
            label = f"{_tick_label(value)}{unit}"
            if hole:
                reach = (radius + hole) / 2
                pdf.setFillColorRGB(1, 1, 1)
            else:
                reach = radius + 18
                pdf.setFillColorRGB(*ink)
            x, y = cx + reach * math.cos(angle), cy + reach * math.sin(angle)
            pdf.drawCentredString(x, y - 5, label)
        legend_x = cx + radius + 60
        line = 26.0
        y = cy + line * (len(categories) - 1) / 2
        pdf.setFont(font, 14)
        for position, name in enumerate(categories):
            pdf.setFillColorRGB(*_shade(accent, position))
            pdf.rect(legend_x, y - 2, 12, 12, stroke=0, fill=1)
            pdf.setFillColorRGB(*muted)
            pdf.drawString(legend_x + 20, y, name)
            y -= line
        return

    series = chart["series"]
    if kind == "hbar":
        values = [value for _, items in series for value in items if value is not None]
        if max(values + [0]) <= 0:
            return
        ceiling = _nice_ceiling(max(values))
        label_w = min(width * 0.3, 240.0)
        plot_left = left + label_w + 12
        plot_w = width - label_w - 12 - 50
        plot_top = top - 6
        plot_bottom = bottom + 24
        step = (plot_top - plot_bottom) / len(categories)
        pdf.setFont(font, 11)
        parts = _divisions(ceiling)
        for tick in range(parts + 1):
            x = plot_left + plot_w * tick / parts
            pdf.setStrokeColorRGB(0.9, 0.9, 0.9)
            pdf.setLineWidth(0.5)
            pdf.line(x, plot_bottom, x, plot_top)
            pdf.setFillColorRGB(*muted)
            pdf.drawCentredString(x, plot_bottom - 16, _tick_label(ceiling * tick / parts))
        if unit:
            pdf.drawString(plot_left + plot_w + 10, plot_bottom - 16, unit)
        thick = step * 0.6 / len(series)
        for position, name in enumerate(categories):
            row_top = plot_top - position * step
            pdf.setFillColorRGB(*muted)
            pdf.setFont(font, 12)
            lines = _category_lines(name, font, 12, label_w)
            if len(lines) == 1 or step < 22:
                pdf.drawRightString(left + label_w, row_top - step / 2 - 4, " ".join(lines))
            else:
                pdf.setFont(font, 10)
                for offset, line in enumerate(lines):
                    pdf.drawRightString(left + label_w, row_top - step / 2 + 2 - 11 * offset, line)
            for series_index, (_name, items) in enumerate(series):
                value = items[position]
                if value is None:
                    # a gap the source has no value for yet: no bar, no label
                    continue
                y = row_top - step * 0.2 - thick * (series_index + 1)
                pdf.setFillColorRGB(*_shade(accent, series_index))
                pdf.rect(plot_left, y, plot_w * max(0.0, value) / ceiling, thick, stroke=0, fill=1)
                if thick < 9:
                    continue
                pdf.setFillColorRGB(*ink)
                pdf.setFont(font, 11)
                pdf.drawString(
                    plot_left + plot_w * max(0.0, value) / ceiling + 4,
                    y + thick / 2 - 4,
                    _tick_label(value),
                )
        return

    # stacked
    sums = [sum(max(0.0, items[i] or 0.0) for _, items in series)
            for i in range(len(categories))]
    if max(sums + [0]) <= 0:
        return
    ceiling = _nice_ceiling(max(sums))
    plot_bottom = bottom + (40 if len(series) > 1 else 20)
    plot_height = top - plot_bottom - 30
    step = width / len(categories)
    pdf.setFont(font, 11)
    parts = _divisions(ceiling)
    for tick in range(parts + 1):
        y = plot_bottom + plot_height * tick / parts
        pdf.setStrokeColorRGB(0.9, 0.9, 0.9)
        pdf.setLineWidth(0.5)
        pdf.line(left, y, left + width, y)
        pdf.setFillColorRGB(*muted)
        pdf.drawRightString(left - 6, y - 4, _tick_label(ceiling * tick / parts))
    if unit:
        pdf.setFillColorRGB(*muted)
        pdf.drawString(left - 30, plot_bottom + plot_height + 12, unit)
    bar = step * 0.5
    for position in range(len(categories)):
        x = left + step * (position + 0.5) - bar / 2
        y = plot_bottom
        for series_index, (_name, items) in enumerate(series):
            value = max(0.0, items[position] or 0.0)
            segment = plot_height * value / ceiling
            pdf.setFillColorRGB(*_shade(accent, series_index))
            pdf.rect(x, y, bar, segment, stroke=0, fill=1)
            y += segment
    pdf.setFillColorRGB(*muted)
    pdf.setFont(font, 12)
    for position, label in enumerate(categories):
        _draw_category(pdf, label, left + step * (position + 0.5), plot_bottom, font, step - 6)
    if len(series) > 1:
        x = left
        for series_index, (name, _values) in enumerate(series):
            pdf.setFillColorRGB(*_shade(accent, series_index))
            pdf.circle(x + 4, plot_bottom - 36, 3.5, stroke=0, fill=1)
            pdf.setFillColorRGB(*muted)
            pdf.drawString(x + 13, plot_bottom - 40, name)
            x += 24 + pdfmetrics.stringWidth(name, font, 12)
