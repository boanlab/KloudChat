"""The PPTX file."""

from __future__ import annotations

import io
import re

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Pt

from app.services import (
    deck_type,
    design,
    diagram_shapes,
    figure_kinds,
    fonts,
    pptx_edit,
    slide_patterns,
)
from app.services.deck_export.common import (
    _BODY_BOTTOM,
    _BODY_TOP,
    _FOOT_RULE,
    _H,
    _K,
    _TITLE_TOP,
    _W,
    _has_pattern_words,
    _has_words,
    _inline_runs,
    _picture_span,
    _u,
    _unless_title,
    log,
)
from app.services.deck_export.layout import (
    _COVERS,
    _WORDS_ACROSS,
    _chart_of,
    _columns_of,
    _fit,
    _logo_of,
    _pairs_of,
    _picture_of,
    _split_columns,
    _strip_need,
    _without_written_numbers,
    _written,
    table_fit,
)
from app.services.deck_export.looks import (
    _DARK_BG,
    _DARK_INK,
    _DARK_MUTED,
    _EMU_PER_PT,
    _FACES,
    _INK,
    _MUTED,
    _WHITE,
    _block,
    _Drawn,
    _look_of,
    _mix,
    _rgb,
    _wrap,
)
from app.services.deck_export.pdf_shapes import _typescale
from app.services.deck_export.pptx_patterns import _pptx_chart_more, _pptx_pattern
from app.services.deck_export.pptx_shapes import (
    _box,
    _bullet,
    _cell_rule,
    _fill,
    _font,
    _outline_placeholder,
    _pptx_chart,
    _pptx_pairs,
    _shape,
    _textbox,
)
from app.services.deck_export.scenes import _MORE_CHARTS, _pattern_chart_of
from app.services.deck_export.shades import _OVERFLOW, _overflowed


def to_pptx(
    title: str,
    slides: list[dict],
    *,
    tokens: dict[str, str] | None = None,
    dark: bool = False,
    template: str = "",
    overflow: list[dict] | None = None,
) -> bytes:
    """Deck as .pptx on the blank layout; `template` supplies master and theme.

    `overflow`, when given, receives slides whose text does not fit at its floor."""
    found: list[tuple[int, dict, list[str]]] = []
    token = _OVERFLOW.set(None)
    try:
        data = _build_pptx(
            title, slides, tokens=tokens, dark=dark, template=template, found=found
        )
    finally:
        _OVERFLOW.reset(token)
    if overflow is not None:
        overflow += [
            {"slideId": str(slide.get("id") or ""), "index": index, "what": cut}
            for index, slide, cut in found
            if cut
        ]
    return pptx_edit.written_bullets_only(data)


def render_on(form: bytes, title: str, slides: list[dict], *,
              tokens: dict[str, str] | None = None) -> bytes:
    """The deck drawn bare into a PowerPoint form's own package, one scratch slide per written
    slide after the form's own (`pptx_form` moves what is drawn onto the form's layouts)."""
    token = _OVERFLOW.set(None)
    try:
        return _build_pptx(title, slides, tokens=tokens, dark=False, template=form, found=[],
                           bare=True)
    finally:
        _OVERFLOW.reset(token)


def _build_pptx(
    title: str,
    slides: list[dict],
    *,
    tokens: dict[str, str] | None,
    dark: bool,
    template: str | bytes,
    found: list[tuple[int, dict, list[str]]],
    bare: bool = False,
) -> bytes:
    slides = _without_written_numbers(slides)
    style = design.normalise_tokens(tokens) if tokens else None
    faces = _FACES[style["font"]] if style else _FACES["gothic"]
    ink = _rgb(style["ink"]) if style else _INK
    muted = _rgb(style["muted"]) if style else _MUTED
    if dark:
        # dark ground: neutrals swap
        ink, muted = _DARK_INK, _DARK_MUTED

    mark = _logo_of(style)
    footer = (style or {}).get("footer") or ""

    #: Current slide `textScale` (list so `paint` sees rebinding).
    typescale = [1.0]
    #: `.pdf` face for measuring title lines.
    measure = fonts.korean(style["font"] if style else "gothic")
    measure_bold = fonts.korean(style["font"] if style else "gothic", bold=True)

    def paint(
        run,
        *,
        size: float,
        bold: bool = False,
        colour: RGBColor | None = None,
        fixed: bool = False,
    ) -> None:
        # titles fixed; rest scaled, floored
        factor = 1.0 if fixed else typescale[0]
        _font(
            run,
            size=max(deck_type.FLOOR_PT, round(size * factor)),
            bold=bold,
            colour=colour or ink,
            faces=faces,
        )

    def native_figure(
        slide, data: dict, *, left: float, top: float, width: float, height: float,
        accent: RGBColor,
    ) -> bool:
        """Slide's own figure as shapes; False keeps the picture."""
        made = data.get("diagram")
        source = str((made.get("source") if isinstance(made, dict) else None) or "")
        slots = figure_kinds.from_source(source)
        graph = diagram_shapes.parse(source) if slots is None else None
        if slots is None and graph is None:
            return False
        try:
            if slots is not None:
                figure_kinds.draw(slide, slots, left=left, top=top, width=width,
                                  height=height, accent=accent, font=faces[1])
            else:
                diagram_shapes.draw_pptx(
                    slide, graph, left=left, top=top, width=width, height=height,
                    accent=accent, font=faces[1],
                )
        except Exception as exc:  # noqa: BLE001 — picture is the fallback
            log.warning("figure not drawn as shapes, keeping the picture: %s", exc)
            return False
        return True

    def paint_rich(
        paragraph,
        data: dict,
        key: str,
        text: str,
        *,
        size: float,
        bold: bool = False,
        colour: RGBColor | None = None,
        fixed: bool = False,
    ) -> None:
        html = (data.get("richText") or {}).get(key)
        scale = {1: 0.65, 2: 0.8, 3: 1.0, 4: 1.2, 5: 1.5, 6: 2.0, 7: 3.0}
        for value, inline in _inline_runs(html, text):
            run = paragraph.add_run()
            run.text = value
            run_colour = colour
            raw_colour = str(inline.get("color") or "")
            if re.fullmatch(r"#[0-9a-fA-F]{6}", raw_colour):
                run_colour = _rgb(raw_colour)
            paint(
                run,
                size=max(
                    8,
                    round(size * float(inline.get("scale") or scale.get(inline.get("size"), 1.0))),
                ),
                bold=bool(inline.get("bold", bold)),
                colour=run_colour,
                fixed=fixed,
            )
            run.font.italic = bool(inline.get("italic"))
            run.font.underline = bool(inline.get("underline"))

    # free shapes, not template placeholders
    if isinstance(template, bytes):
        presentation = Presentation(io.BytesIO(template))
    else:
        presentation = Presentation(template) if template else Presentation()
    presentation.slide_width = Emu(int(_W * _EMU_PER_PT))
    presentation.slide_height = Emu(int(_H * _EMU_PER_PT))
    if bare:
        # a form's layouts: the one with the fewest placeholders; its copies are removed
        blank = min(presentation.slide_layouts, key=lambda lay: len(lay.placeholders))
    else:
        blank = presentation.slide_layouts[6]
    visual_style = "form" if bare else (style or {}).get("visualStyle") or "editorial"

    for index, data in enumerate(_written(slides)):
        cut: list[str] = []
        _OVERFLOW.set(cut)
        found.append((index, data, cut))
        slide = presentation.slides.add_slide(blank)
        if bare:
            for holder in list(slide.placeholders):
                holder._element.getparent().remove(holder._element)
        typescale[0] = _typescale(data)
        if dark:
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = _DARK_BG
        look = _look_of(visual_style)
        if look.own_neutrals and not dark:
            ink, muted = _rgb(look.ink), _rgb(look.muted)
        # slide accent, else design system's
        accent = _rgb(data.get("accent") or (style or {}).get("accent"))
        if visual_style == "mono":
            accent = ink
        ground = _rgb(look.bg)
        tint = _mix(accent, look.tint, onto=ground) if look.tint else RGBColor(0xF2, 0xF2, 0xF2)
        hair = _rgb(look.hair)
        layout = data.get("layout") or "bullets"

        cover = layout in _COVERS
        #: Cover text on the accent (white ink).
        on_accent = look.cover in ("gradient", "glow")
        if bare:
            pass
        elif cover:
            fill = slide.background.fill
            if look.cover == "gradient":
                try:
                    fill.gradient()
                    fill.gradient_angle = 45.0
                    stops = fill.gradient_stops
                    stops[0].color.rgb = accent
                    stops[1].color.rgb = _mix(
                        accent, 48 if visual_style == "poster" else 62, onto=_INK
                    )
                    for extra in list(stops)[2:]:
                        extra.color.rgb = stops[1].color.rgb
                except Exception as exc:  # noqa: BLE001 — a ground, not the deck
                    log.warning("could not fill a cover with a gradient: %s", exc)
                    fill.solid()
                    fill.fore_color.rgb = accent
            elif look.cover == "wash":
                fill.solid()
                fill.fore_color.rgb = _mix(accent, 10)
            else:
                fill.solid()
                fill.fore_color.rgb = ground
                if look.cover == "glow":
                    for ring, pct in ((520, 22), (400, 38), (280, 58)):
                        disc = _shape(
                            slide,
                            MSO_SHAPE.OVAL,
                            left=_W - ring * 0.55,
                            top=_H - ring * 0.45,
                            width=ring,
                            height=ring,
                        )
                        disc.fill.solid()
                        disc.fill.fore_color.rgb = _mix(accent, pct, onto=ground)
                        disc.line.fill.background()
                        disc.shadow.inherit = False
                elif look.cover == "paper":
                    disc = _shape(
                        slide, MSO_SHAPE.OVAL, left=_W - 300, top=44, width=456, height=456
                    )
                    disc.fill.solid()
                    disc.fill.fore_color.rgb = accent
                    disc.line.fill.background()
                    disc.shadow.inherit = False
                elif look.cover == "split":
                    _block(slide, left=0, top=0, width=384, height=_H, colour=accent)
                elif look.cover == "brackets":
                    ink_line = ink
                    _block(slide, left=62, top=67, width=6, height=72, colour=ink_line)
                    _block(slide, left=62, top=67, width=53, height=6, colour=ink_line)
                    _block(slide, left=_W - 68, top=_H - 139, width=6, height=72, colour=ink_line)
                    _block(slide, left=_W - 115, top=_H - 73, width=53, height=6, colour=ink_line)
        else:
            if look.bg.lower() != "#ffffff":
                slide.background.fill.solid()
                slide.background.fill.fore_color.rgb = ground
            if look.ornament == "left-bar":
                _block(slide, left=0, top=0, width=14, height=_H, colour=accent)
            elif look.ornament == "top-band":
                _block(slide, left=0, top=0, width=_W, height=14, colour=accent)
            elif look.ornament == "corner-circle":
                disc = _shape(slide, MSO_SHAPE.OVAL, left=_W - 96, top=-84, width=168, height=168)
                disc.fill.solid()
                disc.fill.fore_color.rgb = _mix(accent, 12, onto=ground)
                disc.line.fill.background()
                disc.shadow.inherit = False
            elif look.ornament == "bottom-rule":
                _block(slide, left=0, top=_H - 10, width=_W * 0.6, height=10, colour=accent)
                _block(
                    slide,
                    left=_W * 0.6,
                    top=_H - 10,
                    width=_W * 0.4,
                    height=10,
                    colour=_mix(accent, 40, onto=ground),
                )
            elif look.ornament == "gutter":
                _block(slide, left=0, top=0, width=7, height=_H, colour=accent)
                counter = _textbox(slide, left=22, top=_H - 118, width=80, height=50)
                run = counter.paragraphs[0].add_run()
                run.text = f"{index + 1:02d}"
                paint(run, size=_u("gutterNumber"), bold=True, colour=accent)
            elif look.ornament == "frame":
                frame_line = _shape(
                    slide, MSO_SHAPE.RECTANGLE, left=24, top=24, width=_W - 48, height=_H - 48
                )
                frame_line.fill.background()
                frame_line.line.color.rgb = ink
                frame_line.line.width = Emu(int(1.0 * _EMU_PER_PT))
                frame_line.shadow.inherit = False
            elif look.ornament == "bottom-band":
                _block(slide, left=0, top=_H - 53, width=_W, height=53, colour=tint)

        heading = str(data.get("title") or "")
        body = str(data.get("body") or "")
        bullets = [str(b) for b in (data.get("bullets") or []) if str(b).strip()]
        rows = [[str(cell) for cell in row] for row in (data.get("rows") or []) if row]
        metrics = [
            [str(pair[0]), str(pair[1])]
            for pair in (data.get("metrics") or [])
            if isinstance(pair, list) and len(pair) >= 2
        ]
        chart = _chart_of(data)
        picture = None if layout in _WORDS_ACROSS else _picture_of(data)
        picture_span = _picture_span(data)
        pairs = _pairs_of(data, layout)
        pattern = slide_patterns.BY_NAME.get(layout)
        if pattern is not None and pattern.shape == "chart":
            chart = _pattern_chart_of(data, pattern)
        pattern_words = _has_pattern_words(data, pattern)
        picture_left = bool(
            picture
            and (bullets or rows or metrics or chart or body or pattern_words)
            and str((data.get("image") or {}).get("position") or "") == "left"
        )
        # a wide figure with a few lines (`image.strip`, set by `pptx_doc.deck`): the lines
        # form a strip under a full-width picture instead of a column that shrinks it
        strip = bool(picture and bullets and not (rows or metrics or chart or body)
                     and (data.get("image") or {}).get("strip"))
        strip_height = 0.0
        # picture beside text narrows it; alone, centred
        text_width = (
            _W
            - 144
            - (
                picture_span + 24
                if picture and not strip
                and (bullets or rows or metrics or chart or body or pattern_words)
                else 0
            )
        )
        text_left = 72 + (picture_span + 24 if picture_left and not strip else 0)

        #: Past the accent block on a split cover.
        cover_left = 72 + 336 if look.cover == "split" else 72
        cover_size = _u(
            "coverPoster"
            if visual_style == "poster"
            else "coverMono"
            if visual_style == "mono"
            else "cover"
        )
        #: Body box; long titles lower its top.
        body_top, room = _BODY_TOP, _BODY_BOTTOM - _BODY_TOP
        if layout == "closing":
            cover_ink = _WHITE if on_accent else ink
            cover_muted = _mix(_WHITE, 80, onto=accent) if on_accent else muted
            if look.cover == "split":
                counter = _textbox(slide, left=60, top=_H - 130, width=200, height=80)
                run = counter.paragraphs[0].add_run()
                run.text = "END"
                paint(run, size=_u("splitNumber"), bold=True, colour=_mix(_WHITE, 35, onto=accent))
            if look.cover != "brackets":
                _block(
                    slide,
                    left=cover_left,
                    top=120,
                    width=106,
                    height=7,
                    colour=_WHITE if on_accent else accent,
                )
            closing_size = _u("closing") * typescale[0]
            closing_lines = len(
                _wrap(heading or "마무리", measure, closing_size, _W - 72 - cover_left)
            )
            frame = _textbox(
                slide,
                left=cover_left,
                top=140,
                width=_W - 72 - cover_left,
                height=closing_size * 1.2 * max(1, closing_lines) + 8,
                placeholder=("title", 0),
            )
            frame.paragraphs[0].alignment = PP_ALIGN.LEFT
            paint_rich(
                frame.paragraphs[0],
                data,
                "title",
                heading or "마무리",
                size=_u("closing"),
                bold=True,
                colour=cover_ink,
            )
            if bullets:
                listing = _textbox(
                    slide,
                    left=cover_left,
                    top=140 + closing_size * 1.2 * max(1, closing_lines) + 20,
                    width=_W - 72 - cover_left,
                    height=200,
                    placeholder=("body", 1),
                )
                for position, text in enumerate(bullets[:3]):
                    paragraph = listing.paragraphs[0] if position == 0 else listing.add_paragraph()
                    paragraph.alignment = PP_ALIGN.LEFT
                    paragraph.space_after = Pt(10)
                    _bullet(
                        paragraph,
                        colour=cover_muted,
                        size=max(deck_type.FLOOR_PT, round(_u("closingBullets") * typescale[0])),
                        char="—",
                        # a dash is a full em wide: the text a space after it
                        em=1.5,
                    )
                    paint_rich(
                        paragraph,
                        data,
                        f"bullets.{position}",
                        text,
                        size=_u("closingBullets"),
                        colour=cover_ink,
                    )
            if body:
                foot = _textbox(slide, left=cover_left, top=_H - 120, width=_W - 144, height=50)
                foot.paragraphs[0].alignment = PP_ALIGN.LEFT
                paint_rich(
                    foot.paragraphs[0],
                    data,
                    "body",
                    body,
                    size=_u("closingBody"),
                    bold=True,
                    colour=cover_ink,
                )
        elif cover:
            cover_ink = _WHITE if on_accent else ink
            cover_muted = _mix(_WHITE, 80, onto=accent) if on_accent else muted
            if look.cover == "split":
                counter = _textbox(slide, left=60, top=_H - 130, width=200, height=80)
                run = counter.paragraphs[0].add_run()
                number_text = str(data.get("number") or "").replace(".", "") or "01"
                run.text = "END" if layout == "closing" else number_text
                paint(run, size=_u("splitNumber"), bold=True, colour=_mix(_WHITE, 35, onto=accent))
            if (
                look.cover != "split"
                and layout == "section"
                and (number := str(data.get("number") or ""))
            ):
                counter = _textbox(slide, left=72, top=150, width=200, height=40)
                run = counter.paragraphs[0].add_run()
                run.text = number
                paint(
                    run,
                    size=_u("sectionNumber"),
                    bold=True,
                    colour=_mix(_WHITE, 70, onto=accent) if on_accent else accent,
                )
            elif look.cover != "brackets":
                _block(
                    slide,
                    left=cover_left + 10,
                    top=186,
                    width=106,
                    height=7,
                    colour=_WHITE if on_accent else accent,
                )
            frame = _textbox(
                slide,
                left=cover_left,
                top=210,
                width=(_W - 72 - cover_left) - (300 if look.cover == "paper" else 0),
                height=180,
            )
            frame.paragraphs[0].alignment = PP_ALIGN.LEFT
            paint_rich(
                frame.paragraphs[0],
                data,
                "title",
                heading or title,
                size=cover_size,
                bold=True,
                colour=cover_ink,
            )
            if body:
                paragraph = frame.add_paragraph()
                paragraph.alignment = PP_ALIGN.LEFT
                paragraph.space_before = Pt(14)
                paint_rich(paragraph, data, "body", body, size=_u("coverBody"), colour=cover_muted)
            _outline_placeholder(
                slide,
                "ctrTitle",
                0,
                "\n".join(part for part in (heading or title, body) if part),
                accent if on_accent else ground,
            )
        elif layout == "statement":
            _block(slide, left=(_W - 62) / 2, top=176, width=62, height=5, colour=accent)
            frame = _textbox(
                slide, left=90, top=196, width=_W - 180, height=160, placeholder=("title", 0)
            )
            frame.paragraphs[0].alignment = PP_ALIGN.CENTER
            paint_rich(
                frame.paragraphs[0],
                data,
                "title",
                heading,
                size=_u("statement"),
                bold=True,
                colour=accent,
            )
            if body:
                under = _textbox(
                    slide, left=120, top=360, width=_W - 240, height=80, placeholder=("body", 1)
                )
                under.paragraphs[0].alignment = PP_ALIGN.CENTER
                paint_rich(
                    under.paragraphs[0], data, "body", body, size=_u("statementBody"), colour=muted
                )
        elif layout == "quote":
            frame = _textbox(
                slide,
                left=90,
                top=170,
                width=_W - 180,
                height=200,
                placeholder=("title", 0),
            )
            paragraph = frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.LEFT
            run = paragraph.add_run()
            run.text = f"“{body}”" if body else heading
            paint(run, size=_u("quote"), bold=True, colour=accent)
            if body and heading:
                caption = frame.add_paragraph()
                caption.space_before = Pt(16)
                run = caption.add_run()
                run.text = heading
                paint(run, size=_u("quoteBy"), colour=muted)
        else:
            title_size = deck_type.title_pt(heading, text_width / _K)
            title_line = title_size * deck_type.LEADING["title"]
            title_lines = max(1, len(_wrap(heading, measure, title_size, text_width)))
            frame = _textbox(
                slide,
                left=text_left,
                top=_TITLE_TOP,
                width=text_width,
                height=title_line * title_lines + 6,
                placeholder=("title", 0),
            )
            frame.paragraphs[0].alignment = PP_ALIGN.LEFT
            frame.paragraphs[0].line_spacing = Pt(title_line)
            paint_rich(
                frame.paragraphs[0], data, "title", heading, size=title_size, bold=True, fixed=True
            )
            # tab under the title; body loses a line per extra title line
            tab_top = _TITLE_TOP + title_line * title_lines + 6 * _K
            if not bare:
                _block(slide, left=text_left, top=tab_top, width=62, height=5, colour=accent)
            body_top = _BODY_TOP + title_line * (title_lines - 1)
            room = _BODY_BOTTOM - body_top

            # self-drawn figure: full-width band, words compact below
            compact = False
            if picture and (data.get("image") or {}).get("diagram") and _has_words(data):
                image_bytes, _caption = picture
                text_width, text_left = _W - 144, 72.0
                need = _strip_need(
                    pairs, layout, text_width, measure, measure_bold, typescale[0]
                )
                band = max(room * 0.3, min(room * 0.56, room - need - 32))
                band_width, band_height = _fit(image_bytes, box=(text_width, band))
                drawn = native_figure(
                    slide, data, left=text_left, top=body_top, width=text_width,
                    height=min(room * 0.5, band), accent=accent,
                )
                if drawn:
                    band_height = min(room * 0.5, band)
                try:
                    if drawn:
                        raise _Drawn
                    slide.shapes.add_picture(
                        io.BytesIO(image_bytes),
                        Emu(int((text_left + (text_width - band_width) / 2) * _EMU_PER_PT)),
                        Emu(int(body_top * _EMU_PER_PT)),
                        Emu(int(band_width * _EMU_PER_PT)),
                        Emu(int(band_height * _EMU_PER_PT)),
                    )
                except _Drawn:
                    pass
                except Exception as exc:  # noqa: BLE001 — bad picture, export continues
                    log.warning("could not place a figure band into the deck: %s", exc)
                body_top += band_height + 8
                room -= band_height + 8
                picture = None
                compact = True

            if (
                pattern is not None
                and pattern.shape != "chart"
                and _pptx_pattern(
                    slide,
                    pattern,
                    data,
                    left=text_left,
                    top=body_top,
                    width=text_width,
                    room=room,
                    accent=accent,
                    ink=ink,
                    muted=muted,
                    tint=tint,
                    hair=hair,
                    ground=ground,
                    look=look,
                    faces=faces,
                    font=measure,
                    bold=measure_bold,
                    scale=typescale[0],
                )
            ):
                pass
            elif pairs:
                _pptx_pairs(
                    slide,
                    pairs,
                    layout=layout,
                    accent=accent,
                    tint=tint,
                    muted=muted,
                    width=text_width,
                    left=text_left,
                    paint=paint,
                    look=look,
                    hair=hair,
                    top=body_top,
                    room=room,
                    scale=typescale[0],
                    measure=measure,
                    compact=compact,
                )
            elif chart:
                # lines that go with the chart (「3분기 컨설팅은 집계 중」) under it, not lost
                notes = [str(b) for b in bullets[:3] if str(b).strip()]
                note_size = float(deck_type.FLOOR_PT) + 2
                note_room = len(notes) * note_size * 1.5 + (8 if notes else 0)
                chart_room = max(room - note_room, room * 0.6)
                if chart["kind"] in _MORE_CHARTS:
                    _pptx_chart_more(
                        slide,
                        chart,
                        accent=accent,
                        muted=muted,
                        ink=ink,
                        ground=ground,
                        width=text_width,
                        faces=faces,
                        left=text_left,
                        top=body_top,
                        room=chart_room,
                    )
                else:
                    _pptx_chart(
                        slide,
                        chart,
                        accent=accent,
                        muted=muted,
                        width=text_width,
                        faces=faces,
                        left=text_left,
                        top=body_top,
                        room=chart_room,
                    )
                if notes:
                    box = _textbox(slide, left=text_left, top=body_top + chart_room + 8,
                                   width=text_width, height=room - chart_room - 8)
                    for position, line in enumerate(notes):
                        paragraph = box.paragraphs[0] if position == 0 else box.add_paragraph()
                        run = paragraph.add_run()
                        run.text = line
                        paint(run, size=note_size, colour=muted)
            elif metrics and layout == "big-number":
                figure, label = metrics[0]
                box = _textbox(
                    slide,
                    left=text_left,
                    top=body_top,
                    width=text_width,
                    height=140,
                    placeholder=("body", 1),
                )
                run = box.paragraphs[0].add_run()
                run.text = figure
                paint(run, size=_u("bigNumber"), bold=True, colour=accent)
                run = box.paragraphs[0].add_run()
                run.text = f"  {label}"
                paint(run, size=_u("bigNumberLabel"), colour=muted)
                if body:
                    under = _textbox(
                        slide, left=text_left, top=body_top + 150, width=text_width, height=80
                    )
                    paint_rich(under.paragraphs[0], data, "body", body, size=_u("bigNumberBody"))
            elif bullets and layout == "agenda":
                columns = _split_columns(bullets) if len(bullets) > 4 else [bullets]
                span = (text_width - 24 * (len(columns) - 1)) / len(columns)
                per = max(len(column) for column in columns)
                step = min(66.0, room / max(per, 1))
                number = 0
                for column_index, column in enumerate(columns):
                    left = text_left + column_index * (span + 24)
                    for position, text in enumerate(column):
                        number += 1
                        y = body_top + position * step
                        counter = _textbox(slide, left=left, top=y, width=64, height=step)
                        run = counter.paragraphs[0].add_run()
                        run.text = f"{number:02d}"
                        paint(run, size=_u("agendaNumber"), bold=True, colour=accent)
                        name = _textbox(
                            slide,
                            left=left + 64,
                            top=y + 4,
                            width=span - 64,
                            height=step,
                            placeholder=("body", 1) if number == 1 else None,
                        )
                        run = name.paragraphs[0].add_run()
                        run.text = text
                        paint(run, size=_u("agenda"))
                        _block(
                            slide, left=left, top=y + step - 6, width=span, height=0.75, colour=hair
                        )
            elif metrics:
                span = (text_width - 24 * (len(metrics) - 1)) / len(metrics)
                for position, (figure, label) in enumerate(metrics):
                    left = text_left + position * (span + 24)
                    _box(
                        slide,
                        look,
                        left=left,
                        top=body_top + 8,
                        width=span,
                        height=150,
                        fill=tint,
                        line=hair,
                    )
                    _block(slide, left=left, top=body_top + 8, width=span, height=5, colour=accent)
                    box = _textbox(
                        slide,
                        left=left,
                        top=body_top + 20,
                        width=span,
                        height=130,
                    )
                    run = box.paragraphs[0].add_run()
                    run.text = figure
                    paint(run, size=_u("metric"), bold=True, colour=accent)
                    under = box.add_paragraph()
                    under.space_before = Pt(6)
                    run = under.add_run()
                    run.text = label
                    paint(run, size=_u("metricLabel"), colour=muted)
            elif rows:
                # sized by what the cells hold, not the row count alone: wrapped rows grow
                cell_size, row_heights, _fits = table_fit(
                    rows, text_width, _BODY_BOTTOM - body_top)
                shape = slide.shapes.add_table(
                    len(rows),
                    max(len(row) for row in rows),
                    Emu(int(text_left * _EMU_PER_PT)),
                    Emu(int(body_top * _EMU_PER_PT)),
                    Emu(int(text_width * _EMU_PER_PT)),
                    Emu(int(sum(row_heights) * _EMU_PER_PT)),
                )
                table = shape.table
                # column shares by widest cell, same as the panel
                for column_index, share in enumerate(deck_type.column_shares(rows)):
                    table.columns[column_index].width = Emu(int(text_width * share * _EMU_PER_PT))
                for table_row, height in zip(table.rows, row_heights, strict=True):
                    table_row.height = Emu(int(height * _EMU_PER_PT))
                cell_pad = deck_type.table_pad(len(rows)) * _K
                # off: avoids theme's banded style
                table.first_row = False
                table.horz_banding = False
                for r, row in enumerate(rows):
                    # one value shared by every column: one cell across them, as in the panel
                    shared = r > 0 and deck_type.shared_value(row, len(table.columns)) is not None
                    if shared:
                        table.cell(r, 1).merge(table.cell(r, len(table.columns) - 1))
                    for c, text in enumerate(row):
                        if c >= len(table.columns):
                            continue
                        cell = table.cell(r, c)
                        if r == 0:
                            cell.fill.solid()
                            cell.fill.fore_color.rgb = accent
                        elif r % 2 == 0:
                            cell.fill.solid()
                            cell.fill.fore_color.rgb = tint
                        else:
                            cell.fill.background()
                        if r == 0:
                            pass
                        elif r < len(rows) - 1:
                            _cell_rule(cell, muted, 0.5)
                        if shared and c > 1:
                            continue
                        cell.text = ""
                        cell.margin_left = cell.margin_right = Emu(int(9 * _K * _EMU_PER_PT))
                        cell.margin_top = cell.margin_bottom = Emu(int(cell_pad * _EMU_PER_PT))
                        cell.text_frame.paragraphs[0].line_spacing = Pt(
                            cell_size * typescale[0] * deck_type.LEADING["table"]
                        )
                        run = cell.text_frame.paragraphs[0].add_run()
                        run.text = text
                        paint(
                            run,
                            size=cell_size,
                            bold=r == 0 or c == 0,
                            colour=_WHITE if r == 0 else ink,
                        )
            elif bullets:
                # no column flow in PowerPoint: separate boxes
                columns = [bullets] if strip else _columns_of(data, bullets, layout)
                span = (text_width - (24 * (len(columns) - 1))) / len(columns)
                size = _u("bodyNarrow") if len(columns) > 1 else _u("body")
                drawn = max(deck_type.FLOOR_PT, size * typescale[0])
                line_pt = drawn * look.leading
                gap_pt = drawn * deck_type.BULLET_GAP
                bullet_at = 0
                list_top, list_room = body_top, room
                if strip:
                    # the strip takes what its lines need at the bottom of the body; the
                    # picture gets the rest (`strip_height`), never less than 60%
                    strip_lines = sum(len(_wrap(text, measure, drawn, span - 26) or [""])
                                      for text in bullets)
                    strip_height = min(strip_lines * line_pt + (len(bullets) - 1) * gap_pt + 8,
                                       room * 0.4)
                    list_top, list_room = _BODY_BOTTOM - strip_height, strip_height
                else:
                    list_top, list_room = body_top, room
                for column in columns:
                    # PowerPoint draws them at this size whatever their length: lines past the
                    # box run over the footer, so the slide is reported (`overflow`)
                    lines = sum(len(_wrap(text, measure, drawn, span - 26) or [""])
                                for text in column)
                    if lines * line_pt + max(0, len(column) - 1) * gap_pt > list_room + 0.5:
                        _overflowed("\n".join(column))
                for column_index, column in enumerate(columns):
                    listing = _textbox(
                        slide,
                        left=text_left + column_index * (span + 24),
                        top=list_top,
                        width=span,
                        height=list_room,
                        placeholder=("body", 1) if column_index == 0 else None,
                    )
                    for position, text in enumerate(column):
                        paragraph = (
                            listing.paragraphs[0] if position == 0 else listing.add_paragraph()
                        )
                        paragraph.line_spacing = Pt(line_pt)
                        paragraph.space_after = Pt(gap_pt)
                        # a real bullet in the accent, the text hanging: a wrapped line
                        # starts under the text, and editing the text leaves the bullet alone
                        _bullet(paragraph, colour=accent, size=drawn)
                        paint_rich(paragraph, data, f"bullets.{bullet_at}", text, size=size)
                        bullet_at += 1
            elif body:
                paragraph_frame = _textbox(
                    slide,
                    left=text_left,
                    top=body_top,
                    width=text_width,
                    height=room,
                    placeholder=("body", 1),
                )
                drawn = max(deck_type.FLOOR_PT, _u("paragraph") * typescale[0])
                paragraph_frame.paragraphs[0].line_spacing = Pt(drawn * look.leading)
                paint_rich(
                    paragraph_frame.paragraphs[0],
                    data,
                    "body",
                    body,
                    size=_u("paragraph"),
                    colour=muted,
                )

        if picture:
            image_bytes, image_caption = picture
            image_caption = _unless_title(image_caption, data)
            alone = strip or not (bullets or rows or metrics or chart or body or pattern_words)
            # a strip of lines under the figure takes the bottom of the body
            pic_room = room - (strip_height + 10 if strip else 0.0)
            region_w = (_W - 260) if alone else picture_span
            region_left = 72.0 if alone else (72.0 if picture_left else 72.0 + text_width + 24)
            # the caption's lines come out of the picture's room, never the footer's
            caption_size = max(deck_type.FLOOR_PT, _u("caption") * typescale[0])
            fill = str((data.get("image") or {}).get("fit") or "") == "cover"
            caption_room = 0.0
            for _round in range(4):
                box = (region_w, max(pic_room - caption_room, pic_room * 0.5))
                if fill:
                    _, _, crop_left, crop_top, crop_right, crop_bottom = _fill(image_bytes, box=box)
                    width, height = box
                else:
                    width, height = _fit(image_bytes, box=box)
                    crop_left = crop_top = crop_right = crop_bottom = 0.0
                if not image_caption:
                    break
                # caption is as wide as its figure; a narrower figure wraps more lines, which
                # shrink the figure again until it settles
                caption_width = max(width, region_w)
                lines = len(_wrap(image_caption, measure, caption_size, caption_width - 8) or [""])
                needed = lines * caption_size * 1.3 + 8
                if needed <= caption_room + 0.5:
                    break
                caption_room = max(caption_room, needed)
            caption_width = max(width, region_w)
            left = (_W - width) / 2 if alone else region_left
            top = body_top + max(0.0, (pic_room - caption_room - height) / 2)
            caption_left = min(max(left + width / 2 - caption_width / 2, region_left),
                               region_left + region_w - caption_width)
            if alone:
                caption_left = (_W - caption_width) / 2
            # the caption's line under the figure only when there is a caption
            figure_room = pic_room - max(30.0, caption_room) if image_caption else pic_room
            if (data.get("image") or {}).get("diagram") and native_figure(
                slide, data,
                left=(72 if picture_left else 72 + text_width + 24) if not alone else 72.0,
                top=body_top, width=box[0] if not alone else _W - 144, height=figure_room,
                accent=accent,
            ):
                width, height = (box[0] if not alone else _W - 144), figure_room
                left = (72 if picture_left else 72 + text_width + 24) if not alone else 72.0
                top = body_top
                fill = False
                caption_left = left if not alone else (_W - caption_width) / 2
                picture_drawn = True
            else:
                picture_drawn = False
            try:
                if picture_drawn:
                    raise _Drawn
                shape = slide.shapes.add_picture(
                    io.BytesIO(image_bytes),
                    Emu(int(left * _EMU_PER_PT)),
                    Emu(int(top * _EMU_PER_PT)),
                    Emu(int(width * _EMU_PER_PT)),
                    Emu(int(height * _EMU_PER_PT)),
                )
                if fill:
                    shape.crop_left = crop_left
                    shape.crop_top = crop_top
                    shape.crop_right = crop_right
                    shape.crop_bottom = crop_bottom
            except _Drawn:
                if image_caption:
                    frame = _textbox(
                        slide, left=caption_left, top=top + height + 6, width=caption_width,
                        height=max(24.0, caption_room - 6),
                    )
                    run = frame.paragraphs[0].add_run()
                    run.text = image_caption
                    paint(run, size=_u("caption"), colour=muted)
            except Exception as exc:  # noqa: BLE001 — bad picture, export continues
                log.warning("could not place a picture in the pptx: %s", exc)
            else:
                if image_caption:
                    frame = _textbox(
                        slide, left=caption_left, top=top + height + 6, width=caption_width,
                        height=max(24.0, caption_room - 6),
                    )
                    run = frame.paragraphs[0].add_run()
                    run.text = image_caption
                    paint(run, size=_u("caption"), colour=muted)

        # foot: logo, title, footer left; number right (a form's master has its own)
        if not cover and not bare:
            edge = 72.0
            if mark:
                blob, mark_width, mark_height = mark
                try:
                    slide.shapes.add_picture(
                        io.BytesIO(blob),
                        Emu(int(edge * _EMU_PER_PT)),
                        Emu(int((_H - 60) * _EMU_PER_PT)),
                        Emu(int(mark_width * _EMU_PER_PT)),
                        Emu(int(mark_height * _EMU_PER_PT)),
                    )
                except Exception as exc:  # noqa: BLE001 — a mark, not the deck
                    log.warning("could not place the logo on a pptx slide: %s", exc)
                else:
                    edge += mark_width + 10
            _block(slide, left=72, top=_H - _FOOT_RULE, width=_W - 144, height=0.75, colour=hair)
            name = _textbox(slide, left=edge, top=_H - 62, width=_W - 320 - edge, height=30)
            run = name.paragraphs[0].add_run()
            run.text = title
            paint(run, size=_u("footer"), colour=muted)
            if footer:
                who = _textbox(slide, left=_W - 330, top=_H - 62, width=210, height=30)
                who.paragraphs[0].alignment = PP_ALIGN.RIGHT
                run = who.paragraphs[0].add_run()
                run.text = footer
                paint(run, size=_u("footer"), colour=muted)
            chip = _block(slide, left=_W - 108, top=_H - 60, width=36, height=36, colour=accent)
            frame = chip.text_frame
            frame.word_wrap = False
            frame.margin_left = frame.margin_right = 0
            frame.margin_top = frame.margin_bottom = 0
            frame.paragraphs[0].alignment = PP_ALIGN.CENTER
            run = frame.paragraphs[0].add_run()
            run.text = str(index + 1)
            paint(run, size=_u("pageNumber"), bold=True, colour=_WHITE)
            # a field: a copied or moved slide shows its own number
            pptx_edit.slide_number_field(run._r, index + 1)

        notes = str(data.get("notes") or "").strip()
        if notes:
            slide.notes_slide.notes_text_frame.text = notes

    for slide in presentation.slides:
        # a line break in an item's own text is a break, never a raw LF in a run
        pptx_edit.breaks_in_runs(slide._element)
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()
