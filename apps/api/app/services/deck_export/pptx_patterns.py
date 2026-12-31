"""Pattern slides painted to PPTX."""

from __future__ import annotations

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from app.services import charts, pptx_edit
from app.services.deck_export.looks import _EMU_PER_PT, Look
from app.services.deck_export.pdf_shapes import _tick_label
from app.services.deck_export.pptx_shapes import _font, _shape, _textbox
from app.services.deck_export.scenes import _pattern_scene, _Scene
from app.services.deck_export.shades import _autofit, _floats, _List, _rgb_of, _shade, _Text


def _pptx_scene(slide, scene: _Scene, faces: tuple[str, str]) -> None:
    """Paints a scene as shapes and textboxes."""
    from pptx.enum.text import MSO_AUTO_SIZE

    def outline(shape, fill, line, width) -> None:
        if fill is not None:
            shape.fill.solid()
            shape.fill.fore_color.rgb = _rgb_of(fill)
        else:
            shape.fill.background()
        if line is not None:
            shape.line.color.rgb = _rgb_of(line)
            shape.line.width = Emu(int(width * _EMU_PER_PT))
        else:
            shape.line.fill.background()
        shape.shadow.inherit = False

    for item in scene.items:
        kind = item[0]
        if kind == "pdf":
            continue
        if kind == "list":
            listed: _List = item[1]
            # at the floor the scene reached, never smaller (`_autofit` is PowerPoint's)
            size = listed.size
            frame = _textbox(slide, left=listed.x, top=listed.y, width=listed.w, height=listed.h)
            frame.margin_left = frame.margin_right = 0
            frame.margin_top = frame.margin_bottom = 0
            for position, words in enumerate(listed.items):
                paragraph = frame.paragraphs[0] if position == 0 else frame.add_paragraph()
                paragraph.line_spacing = Pt(size * listed.leading)
                paragraph.space_after = Pt(size * 0.55)
                pptx_edit.set_bullet(
                    paragraph._p, colour=str(_rgb_of(listed.dot)), hang=int(18 * _EMU_PER_PT)
                )
                run = paragraph.add_run()
                run.text = words
                _font(run, size=round(size * 2) / 2, colour=_rgb_of(listed.colour), faces=faces)
            _autofit(frame)
            continue
        if kind == "rect":
            _, x, y, w, h, fill, line, width, radius = item
            shape = _shape(
                slide,
                MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
                left=x,
                top=y,
                width=w,
                height=h,
            )
            if radius:
                shape.adjustments[0] = min(0.5, (radius * 2) / max(1.0, min(w, h)))
            outline(shape, fill, line, width)
        elif kind == "oval":
            _, x, y, w, h, fill, line, width = item
            outline(
                _shape(slide, MSO_SHAPE.OVAL, left=x, top=y, width=w, height=h), fill, line, width
            )
        elif kind == "poly":
            _, points, fill, line, width, closed = item
            vertices = [(int(px * _EMU_PER_PT), int(py * _EMU_PER_PT)) for px, py in points]
            builder = slide.shapes.build_freeform(*vertices[0], scale=1.0)
            builder.add_line_segments(vertices[1:], close=closed)
            outline(builder.convert_to_shape(), fill, line, width)
        else:
            text: _Text = item[1]
            frame = _textbox(slide, left=text.x, top=text.y, width=text.w, height=text.h)
            frame.margin_left = frame.margin_right = 0
            frame.margin_top = frame.margin_bottom = 0
            frame.auto_size = MSO_AUTO_SIZE.NONE
            frame.vertical_anchor = {
                "middle": MSO_ANCHOR.MIDDLE,
                "bottom": MSO_ANCHOR.BOTTOM,
            }.get(text.valign, MSO_ANCHOR.TOP)
            paragraph = frame.paragraphs[0]
            paragraph.alignment = {"center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}.get(
                text.align, PP_ALIGN.LEFT
            )
            size = text.size
            if text.cut:
                # whole at its floor, never the `.pdf`'s ellipsis; PowerPoint fits the rest
                _autofit(frame)
            paragraph.line_spacing = Pt(size * text.leading)
            run = paragraph.add_run()
            run.text = text.text
            _font(
                run,
                size=round(size * 2) / 2,
                bold=text.bold,
                colour=_rgb_of(text.colour),
                faces=faces,
            )


def _pptx_pattern(
    slide,
    pattern,
    data: dict,
    *,
    left: float,
    top: float,
    width: float,
    room: float,
    accent: RGBColor,
    ink: RGBColor,
    muted: RGBColor,
    tint: RGBColor,
    hair: RGBColor,
    ground: RGBColor,
    look: Look,
    faces: tuple[str, str],
    font: str,
    bold: str,
    scale: float,
) -> bool:
    """Pattern body by arrangement; False when nothing to draw."""
    scene = _pattern_scene(
        pattern,
        data,
        left=left,
        top=top,
        width=width,
        room=room,
        accent=_floats(accent),
        ink=_floats(ink),
        muted=_floats(muted),
        tint=_floats(tint),
        hair=_floats(hair),
        ground=_floats(ground),
        look=look,
        font=font,
        bold=bold,
        scale=scale,
    )
    if scene is None:
        return False
    _pptx_scene(slide, scene, faces)
    return True


def _pptx_chart_more(
    slide,
    chart: dict,
    *,
    accent: RGBColor,
    muted: RGBColor,
    ink: RGBColor,
    ground: RGBColor,
    width: float,
    faces: tuple[str, str],
    left: float,
    top: float,
    room: float,
) -> None:
    """Pie, donut, hbar and stacked column as native charts."""
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls

    kind = chart["kind"]
    categories = list(chart["categories"])
    series = list(chart["series"])
    round_chart = kind in ("pie", "donut")
    if round_chart:
        series = series[:1]
    if kind == "hbar":
        # PowerPoint bars draw bottom-up: reversed
        categories = categories[::-1]
        series = [(name, values[::-1]) for name, values in series]
    payload = CategoryChartData()
    payload.categories = categories
    for name, values in series:
        payload.add_series(name or " ", values)
    frame = slide.shapes.add_chart(
        {
            "pie": XL_CHART_TYPE.PIE,
            "donut": XL_CHART_TYPE.DOUGHNUT,
            "hbar": XL_CHART_TYPE.BAR_CLUSTERED,
            "stacked": XL_CHART_TYPE.COLUMN_STACKED,
        }[kind],
        Emu(int(left * _EMU_PER_PT)),
        Emu(int(top * _EMU_PER_PT)),
        Emu(int(width * _EMU_PER_PT)),
        Emu(int(room * _EMU_PER_PT)),
        payload,
    )
    graph = frame.chart
    unit = chart.get("unit") or ""
    accent_f = _floats(accent)
    if not round_chart:
        charts.apply(graph, kind="bar", unit=unit, accent=accent, muted=muted, faces=faces)
        plot = graph.plots[0]
        plot.gap_width = 60
        if kind == "stacked":
            plot.overlap = 100
            for position, item in enumerate(plot.series):
                item.format.fill.solid()
                item.format.fill.fore_color.rgb = _rgb_of(_shade(accent_f, position))
        return

    charts._plain_frame(graph)
    graph.has_title = False
    graph.has_legend = True
    graph.legend.position = XL_LEGEND_POSITION.RIGHT
    graph.legend.include_in_layout = False
    charts._text(graph.legend.font, muted, 14, faces)
    plot = graph.plots[0]
    plot.vary_by_categories = True
    for position, point in enumerate(plot.series[0].points):
        point.format.fill.solid()
        point.format.fill.fore_color.rgb = _rgb_of(_shade(accent_f, position))
        point.format.line.color.rgb = ground
        point.format.line.width = Emu(int(1.5 * _EMU_PER_PT))
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.number_format = f'#,##0.##"{unit}"' if unit else "#,##0.##"
    labels.number_format_is_linked = False
    labels.show_value = True
    if kind == "pie":
        labels.position = XL_LABEL_POSITION.OUTSIDE_END
        charts._text(labels.font, ink, 14, faces)
    else:
        charts._text(labels.font, RGBColor(0xFF, 0xFF, 0xFF), 14, faces)
        labels.font.bold = True
    # round plot in a left square, legend right
    side = room * 0.86
    plot_area = graph._chartSpace.find(qn("c:chart")).find(qn("c:plotArea"))
    for existing in plot_area.findall(qn("c:layout")):
        plot_area.remove(existing)
    plot_area.insert(
        0,
        parse_xml(
            f"<c:layout {nsdecls('c')}><c:manualLayout>"
            '<c:layoutTarget val="inner"/><c:xMode val="edge"/><c:yMode val="edge"/>'
            f'<c:x val="{0.12:.4f}"/><c:y val="{0.07:.4f}"/>'
            f'<c:w val="{side / width:.4f}"/><c:h val="{side / room:.4f}"/>'
            "</c:manualLayout></c:layout>"
        ),
    )
    if kind == "donut":
        for hole in plot_area.iter(qn("c:holeSize")):
            hole.set("val", "55")
        total = sum(series[0][1])
        cx = left + width * 0.12 + side / 2
        cy = top + room * 0.07 + side / 2
        box = _textbox(slide, left=cx - side * 0.25, top=cy - 30, width=side * 0.5, height=60)
        box.vertical_anchor = MSO_ANCHOR.MIDDLE
        paragraph = box.paragraphs[0]
        paragraph.alignment = PP_ALIGN.CENTER
        run = paragraph.add_run()
        run.text = f"{_tick_label(total)}{unit}"
        _font(run, size=24, bold=True, colour=accent, faces=faces)
