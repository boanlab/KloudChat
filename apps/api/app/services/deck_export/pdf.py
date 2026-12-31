"""The PDF file."""

from __future__ import annotations

import io

from reportlab.lib.colors import Color
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.services import deck_type, design, fonts, slide_patterns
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
)
from app.services.deck_export.looks import (
    _PDF_INK,
    _PDF_MUTED,
    _hex_floats,
    _look_of,
    _mix_floats,
    _wrap,
)
from app.services.deck_export.pdf_patterns import _pdf_chart_more, _pdf_pattern
from app.services.deck_export.pdf_shapes import _pdf_box, _pdf_chart, _pdf_pairs, _typescale
from app.services.deck_export.pptx_shapes import _fill
from app.services.deck_export.scenes import _MORE_CHARTS, _pattern_chart_of


def to_pdf(title: str, slides: list[dict], *, tokens: dict[str, str] | None = None) -> bytes:
    """Deck as PDF, one slide per page, no notes."""
    slides = _without_written_numbers(slides)
    style = design.normalise_tokens(tokens) if tokens else None
    font = fonts.korean(style["font"] if style else "gothic")
    bold = fonts.korean(style["font"] if style else "gothic", bold=True)
    # glyph-less signs → look-alikes (else boxes)
    slides = fonts.drawable_tree(slides, font, bold)
    title = fonts.drawable(title, font, bold)
    ink = _hex_floats(style["ink"]) if style else _PDF_INK
    muted = _hex_floats(style["muted"]) if style else _PDF_MUTED
    mark = _logo_of(style)
    footer = (style or {}).get("footer") or ""
    visual_style = (style or {}).get("visualStyle") or "editorial"
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(_W, _H))
    pdf.setTitle(title)

    look = _look_of(visual_style)
    if look.own_neutrals:
        ink, muted = _hex_floats(look.ink), _hex_floats(look.muted)
    ground = _hex_floats(look.bg)
    for index, data in enumerate(_written(slides)):
        accent = _hex_floats(data.get("accent") or (style or {}).get("accent"))
        if visual_style == "mono":
            accent = ink
        layout = data.get("layout") or "bullets"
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
        # same split as .pptx
        text_width = (
            _W
            - 144
            - (
                picture_span + 24
                if picture and (bullets or rows or metrics or chart or body or pattern_words)
                else 0
            )
        )
        text_left = 72 + (picture_span + 24 if picture_left else 0)

        cover = layout in _COVERS
        on_accent = look.cover in ("gradient", "glow")
        cover_left = 72 + 336 if look.cover == "split" else 72
        tint = _mix_floats(accent, look.tint, onto=ground) if look.tint else (0.949, 0.949, 0.949)
        hair = _hex_floats(look.hair)
        if cover:
            if look.cover == "gradient":
                pdf.setFillColorRGB(*accent)
                pdf.rect(0, 0, _W, _H, stroke=0, fill=1)
                pdf.saveState()
                pdf.linearGradient(
                    0,
                    _H,
                    _W,
                    0,
                    [
                        Color(*accent),
                        Color(
                            *_mix_floats(
                                accent,
                                48 if visual_style == "poster" else 62,
                                onto=_PDF_INK,
                            )
                        ),
                    ],
                    extend=True,
                )
                pdf.restoreState()
            elif look.cover == "wash":
                pdf.setFillColorRGB(*_mix_floats(accent, 10))
                pdf.rect(0, 0, _W, _H, stroke=0, fill=1)
            else:
                pdf.setFillColorRGB(*ground)
                pdf.rect(0, 0, _W, _H, stroke=0, fill=1)
                if look.cover == "glow":
                    for ring, pct in ((520, 22), (400, 38), (280, 58)):
                        pdf.setFillColorRGB(*_mix_floats(accent, pct, onto=ground))
                        pdf.circle(_W - ring * 0.05, ring * 0.05, ring / 2, stroke=0, fill=1)
                elif look.cover == "paper":
                    pdf.setFillColorRGB(*accent)
                    pdf.circle(_W - 72, _H - 272, 228, stroke=0, fill=1)
                elif look.cover == "split":
                    pdf.setFillColorRGB(*accent)
                    pdf.rect(0, 0, 384, _H, stroke=0, fill=1)
                elif look.cover == "brackets":
                    pdf.setFillColorRGB(*ink)
                    pdf.rect(62, _H - 139, 6, 72, stroke=0, fill=1)
                    pdf.rect(62, _H - 73, 53, 6, stroke=0, fill=1)
                    pdf.rect(_W - 68, 67, 6, 72, stroke=0, fill=1)
                    pdf.rect(_W - 115, 67, 53, 6, stroke=0, fill=1)
        else:
            pdf.setFillColorRGB(*ground)
            pdf.rect(0, 0, _W, _H, stroke=0, fill=1)
            if look.ornament == "left-bar":
                pdf.setFillColorRGB(*accent)
                pdf.rect(0, 0, 14, _H, stroke=0, fill=1)
            elif look.ornament == "top-band":
                pdf.setFillColorRGB(*accent)
                pdf.rect(0, _H - 14, _W, 14, stroke=0, fill=1)
            elif look.ornament == "corner-circle":
                pdf.setFillColorRGB(*_mix_floats(accent, 12, onto=ground))
                pdf.circle(_W - 12, _H, 84, stroke=0, fill=1)
            elif look.ornament == "bottom-rule":
                pdf.setFillColorRGB(*accent)
                pdf.rect(0, 0, _W * 0.6, 10, stroke=0, fill=1)
                pdf.setFillColorRGB(*_mix_floats(accent, 40, onto=ground))
                pdf.rect(_W * 0.6, 0, _W * 0.4, 10, stroke=0, fill=1)
            elif look.ornament == "gutter":
                pdf.setFillColorRGB(*accent)
                pdf.rect(0, 0, 7, _H, stroke=0, fill=1)
                pdf.setFont(bold, _u("gutterNumber"))
                pdf.drawString(22, 80, f"{index + 1:02d}")
            elif look.ornament == "frame":
                pdf.setStrokeColorRGB(*ink)
                pdf.setLineWidth(1.0)
                pdf.rect(24, 24, _W - 48, _H - 48, stroke=1, fill=0)
            elif look.ornament == "bottom-band":
                pdf.setFillColorRGB(*tint)
                pdf.rect(0, 0, _W, 53, stroke=0, fill=1)

        # `textScale` scales sizes and advances (no reflow)
        ts = _typescale(data)

        def S(n: float, _ts: float = ts) -> float:
            return max(float(deck_type.FLOOR_PT), n * _ts)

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
            cover_ink = (1.0, 1.0, 1.0) if on_accent else ink
            cover_muted = _mix_floats((1.0, 1.0, 1.0), 80, onto=accent) if on_accent else muted
            if look.cover == "split":
                pdf.setFillColorRGB(*_mix_floats((1.0, 1.0, 1.0), 35, onto=accent))
                pdf.setFont(bold, S(_u("splitNumber")))
                pdf.drawString(60, 60, "END")
            if look.cover != "brackets":
                pdf.setFillColorRGB(*((1, 1, 1) if on_accent else accent))
                pdf.rect(cover_left, _H - 127, 106, 7, stroke=0, fill=1)
            pdf.setFillColorRGB(*cover_ink)
            closing_size = S(_u("closing"))
            pdf.setFont(bold, closing_size)
            y = _H - 140 - closing_size
            for line in _wrap(heading or "마무리", bold, closing_size, _W - 72 - cover_left)[:2]:
                pdf.drawString(cover_left, y, line)
                y -= closing_size * 1.2
            y -= 6
            bullet_size = S(_u("closingBullets"))
            bullet_lead = bullet_size * deck_type.LEADING["body"]
            for text in bullets[:3]:
                pdf.setFillColorRGB(*cover_muted)
                pdf.setFont(font, bullet_size)
                pdf.drawString(cover_left, y, "—")
                pdf.setFillColorRGB(*cover_ink)
                for offset, line in enumerate(
                    _wrap(text, font, bullet_size, _W - 128 - cover_left)[:2]
                ):
                    pdf.drawString(cover_left + 28, y - offset * bullet_lead, line)
                    y -= bullet_lead
                y -= 6
            if body:
                pdf.setFillColorRGB(*cover_ink)
                pdf.setFont(bold, S(_u("closingBody")))
                pdf.drawString(
                    cover_left, 92, _wrap(body, bold, S(_u("closingBody")), _W - 72 - cover_left)[0]
                )
        elif cover:
            cover_ink = (1.0, 1.0, 1.0) if on_accent else ink
            number = str(data.get("number") or "")
            if look.cover == "split":
                pdf.setFillColorRGB(*_mix_floats((1.0, 1.0, 1.0), 35, onto=accent))
                pdf.setFont(bold, S(_u("splitNumber")))
                pdf.drawString(60, 60, number.replace(".", "") or "01")
            if look.cover != "split" and layout == "section" and number:
                pdf.setFillColorRGB(
                    *(_mix_floats((1.0, 1.0, 1.0), 70, onto=accent) if on_accent else accent)
                )
                pdf.setFont(bold, S(_u("sectionNumber")))
                pdf.drawString(cover_left, _H / 2 + 100, number)
            elif look.cover != "brackets":
                pdf.setFillColorRGB(*((1, 1, 1) if on_accent else accent))
                pdf.rect(cover_left + 10, _H / 2 + 74, 106, 7, stroke=0, fill=1)
            pdf.setFillColorRGB(*cover_ink)
            pdf.setFont(bold, S(cover_size))
            y = _H / 2 + 20
            title_width = (_W - 72 - cover_left) - (300 if look.cover == "paper" else 0)
            for line in _wrap(heading or title, bold, S(cover_size), title_width):
                pdf.drawString(cover_left, y, line)
                y -= S(cover_size) * 1.2
            if body:
                pdf.setFillColorRGB(
                    *(_mix_floats((1.0, 1.0, 1.0), 80, onto=accent) if on_accent else muted)
                )
                pdf.setFont(font, S(_u("coverBody")))
                for line in _wrap(body, font, S(_u("coverBody")), _W - 72 - cover_left)[:2]:
                    pdf.drawString(cover_left, y - 6, line)
                    y -= S(_u("coverBody")) * 1.5
        elif layout == "statement":
            pdf.setFillColorRGB(*accent)
            pdf.rect((_W - 62) / 2, _H - 181, 62, 5, stroke=0, fill=1)
            pdf.setFont(bold, S(_u("statement")))
            y = _H / 2 + 10
            for line in _wrap(heading, bold, S(_u("statement")), _W - 180)[:2]:
                pdf.drawCentredString(_W / 2, y, line)
                y -= S(_u("statement")) * 1.25
            if body:
                pdf.setFillColorRGB(*muted)
                pdf.setFont(font, S(_u("statementBody")))
                for line in _wrap(body, font, S(_u("statementBody")), _W - 240)[:2]:
                    pdf.drawCentredString(_W / 2, y - 4, line)
                    y -= S(_u("statementBody")) * 1.5
        elif layout == "quote":
            pdf.setFillColorRGB(*accent)
            pdf.setFont(bold, S(_u("quote")))
            y = _H / 2 + 40
            for line in _wrap(f"“{body or heading}”", bold, S(_u("quote")), _W - 200):
                pdf.drawString(90, y, line)
                y -= S(_u("quote")) * 1.4
            if body and heading:
                pdf.setFillColorRGB(*muted)
                pdf.setFont(font, S(_u("quoteBy")))
                pdf.drawString(90, y - 8, heading)
        else:
            title_size = deck_type.title_pt(heading, text_width / _K)
            title_line = title_size * deck_type.LEADING["title"]
            title_lines = _wrap(heading, bold, title_size, text_width) or [""]
            pdf.setFillColorRGB(*ink)
            pdf.setFont(bold, title_size)
            y = _H - _TITLE_TOP - title_size * 0.9
            for line in title_lines:
                pdf.drawString(text_left, y, line)
                y -= title_line
            # tab under the title; body loses a line per extra title line
            pdf.setFillColorRGB(*accent)
            tab_top = _TITLE_TOP + title_line * len(title_lines) + 6 * _K
            pdf.rect(text_left, _H - tab_top - 5, 62, 5, stroke=0, fill=1)
            body_top = _BODY_TOP + title_line * (len(title_lines) - 1)
            room = _BODY_BOTTOM - body_top

            # figure band, as in pptx
            compact = False
            if picture and (data.get("image") or {}).get("diagram") and _has_words(data):
                image_bytes, _caption = picture
                text_width, text_left = _W - 144, 72.0
                need = _strip_need(pairs, layout, text_width, font, bold, ts)
                band = max(room * 0.3, min(room * 0.56, room - need - 32))
                band_width, band_height = _fit(image_bytes, box=(text_width, band))
                try:
                    pdf.drawImage(
                        ImageReader(io.BytesIO(image_bytes)),
                        text_left + (text_width - band_width) / 2,
                        _H - body_top - band_height,
                        width=band_width,
                        height=band_height,
                        mask="auto",
                    )
                except Exception as exc:  # noqa: BLE001 — bad picture, export continues
                    log.warning("could not place a figure band into the deck pdf: %s", exc)
                body_top += band_height + 8
                room -= band_height + 8
                picture = None
                compact = True
            y = _H - body_top

            if (
                pattern is not None
                and pattern.shape != "chart"
                and _pdf_pattern(
                    pdf,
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
                    font=font,
                    bold=bold,
                    scale=ts,
                )
            ):
                pass
            elif pairs:
                _pdf_pairs(
                    pdf,
                    pairs,
                    layout=layout,
                    accent=accent,
                    tint=tint,
                    muted=muted,
                    ink=ink,
                    top=y,
                    width=text_width,
                    font=font,
                    scale=ts,
                    left=text_left,
                    look=look,
                    hair=hair,
                    bg=ground,
                    room=room,
                    bold=bold,
                    compact=compact,
                )
            elif chart and chart["kind"] in _MORE_CHARTS:
                _pdf_chart_more(
                    pdf,
                    chart,
                    accent=accent,
                    muted=muted,
                    ink=ink,
                    ground=ground,
                    top=y,
                    width=text_width,
                    font=font,
                    bold=bold,
                    left=text_left,
                )
            elif chart:
                _pdf_chart(
                    pdf,
                    chart,
                    accent=accent,
                    muted=muted,
                    top=y,
                    width=text_width,
                    font=font,
                    left=text_left,
                )
            elif metrics and layout == "big-number":
                figure, label = metrics[0]
                figure_size = S(_u("bigNumber"))
                pdf.setFillColorRGB(*accent)
                pdf.setFont(bold, figure_size)
                pdf.drawString(text_left, y - figure_size, figure)
                figure_width = pdf.stringWidth(figure, font, figure_size)
                pdf.setFillColorRGB(*muted)
                pdf.setFont(font, S(_u("bigNumberLabel")))
                pdf.drawString(text_left + figure_width + 14, y - figure_size, label)
                if body:
                    body_size = S(_u("bigNumberBody"))
                    pdf.setFillColorRGB(*ink)
                    pdf.setFont(font, body_size)
                    for offset, line in enumerate(_wrap(body, font, body_size, text_width)[:2]):
                        pdf.drawString(
                            text_left,
                            y - figure_size - 24 - body_size - offset * body_size * 1.5,
                            line,
                        )
            elif metrics:
                span = (text_width - 24 * (len(metrics) - 1)) / len(metrics)
                figure_size = S(_u("metric"))
                label_size = S(_u("metricLabel"))
                # labels wrap between words (≤ 2 lines), never run past the tile
                labels = [_wrap(label, font, label_size, span - 28)[:2] for _, label in metrics]
                extra = label_size * 1.25 * (max(len(lines) for lines in labels) - 1)
                box_height = figure_size * 1.1 + 6 + label_size * 1.5 + 30 + extra
                for position, (figure, _label) in enumerate(metrics):
                    left = text_left + position * (span + 24)
                    _pdf_box(
                        pdf,
                        look,
                        left=left,
                        bottom=y - 8 - box_height,
                        width=span,
                        height=box_height,
                        fill=tint,
                        line=hair,
                        bg=ground,
                    )
                    pdf.setFillColorRGB(*accent)
                    pdf.rect(left, y - 8 - 5, span, 5, stroke=0, fill=1)
                    pdf.setFillColorRGB(*accent)
                    pdf.setFont(bold, figure_size)
                    pdf.drawString(left + 14, y - 8 - 14 - figure_size, figure)
                    pdf.setFillColorRGB(*muted)
                    pdf.setFont(font, label_size)
                    for offset, line in enumerate(labels[position]):
                        pdf.drawString(
                            left + 14,
                            y - 8 - 14 - figure_size * 1.1 - 6 - label_size
                            - offset * label_size * 1.25,
                            line,
                        )
            elif rows:
                # panel's column shares; wrapped cells grow rows (≤ 2 lines)
                widths = [text_width * share for share in deck_type.column_shares(rows)]
                cell_size = S(deck_type.table_size(len(rows)) * _K)
                cell_pad = S(deck_type.table_pad(len(rows)) * _K)
                line_height = cell_size * deck_type.LEADING["table"]
                pad_x = 9 * _K
                row_top = y
                for row_index, row in enumerate(rows):
                    # one value shared by every column: one cell across them, as in the panel
                    spans = list(widths)
                    if row_index and deck_type.shared_value(row, len(widths)) is not None:
                        row, spans = row[:2], [widths[0], sum(widths[1:])]
                    wrapped = [
                        _wrap(
                            cell,
                            bold if row_index == 0 or c == 0 else font,
                            cell_size,
                            spans[c] - 2 * pad_x,
                        )[:2]
                        for c, cell in enumerate(row)
                        if c < len(spans)
                    ]
                    step = max(1, *(len(w) for w in wrapped)) * line_height + 2 * cell_pad
                    if row_top - step < _H - _BODY_BOTTOM - 2:
                        break
                    if row_index == 0:
                        pdf.setFillColorRGB(*accent)
                        pdf.rect(text_left, row_top - step, text_width, step, stroke=0, fill=1)
                    elif row_index % 2 == 0:
                        pdf.setFillColorRGB(*tint)
                        pdf.rect(text_left, row_top - step, text_width, step, stroke=0, fill=1)
                    else:
                        pdf.setStrokeColorRGB(*hair)
                        pdf.setLineWidth(0.75)
                        pdf.line(text_left, row_top - step, text_left + text_width, row_top - step)
                    pdf.setFillColorRGB(*((1.0, 1.0, 1.0) if row_index == 0 else ink))
                    x = text_left
                    for c, lines in enumerate(wrapped):
                        pdf.setFont(bold if row_index == 0 or c == 0 else font, cell_size)
                        baseline = row_top - cell_pad - cell_size * 0.85
                        for offset, line in enumerate(lines):
                            pdf.drawString(x + pad_x, baseline - offset * line_height, line)
                        x += spans[c]
                    row_top -= step
            elif bullets and layout == "agenda":
                columns = _split_columns(bullets) if len(bullets) > 4 else [bullets]
                span = (text_width - 24 * (len(columns) - 1)) / len(columns)
                per = max(len(column) for column in columns)
                step = min(66.0, room / max(per, 1))
                agenda_size = S(_u("agenda"))
                number = 0
                top = y
                for column_index, column in enumerate(columns):
                    left = text_left + column_index * (span + 24)
                    line_y = top - 10
                    for text in column:
                        number += 1
                        pdf.setFillColorRGB(*accent)
                        pdf.setFont(bold, S(_u("agendaNumber")))
                        pdf.drawString(left, line_y - agenda_size, f"{number:02d}")
                        pdf.setFillColorRGB(*ink)
                        pdf.setFont(font, agenda_size)
                        lines = _wrap(text, font, agenda_size, span - 64)[:2]
                        for offset, line in enumerate(lines):
                            pdf.drawString(
                                left + 64, line_y - agenda_size - offset * agenda_size * 1.3, line
                            )
                        # rule under entry; wraps push the next down
                        rule_y = line_y - agenda_size - (len(lines) - 1) * agenda_size * 1.3 - 12
                        pdf.setFillColorRGB(*hair)
                        pdf.rect(left, rule_y, span, 0.75, stroke=0, fill=1)
                        line_y = min(line_y - step, rule_y - 10)
            elif bullets:
                columns = _columns_of(data, bullets, layout)
                size = S(_u("bodyNarrow") if len(columns) > 1 else _u("body"))
                step = size * look.leading
                gap = size * deck_type.BULLET_GAP
                span = (text_width - 24 * (len(columns) - 1)) / len(columns)
                wrapped_columns = [
                    [_wrap(text, font, size, span - 26) for text in column] for column in columns
                ]
                top = y - size * 0.85
                for column_index, column in enumerate(wrapped_columns):
                    left = text_left + column_index * (span + 24)
                    y = top
                    for wrapped in column:
                        pdf.setFillColorRGB(*accent)
                        pdf.setFont(font, size)
                        pdf.drawString(left + 4, y, "•")
                        pdf.setFillColorRGB(*ink)
                        for offset, line in enumerate(wrapped):
                            pdf.drawString(left + 26, y - offset * step, line)
                        y -= step * len(wrapped) + gap
            elif body:
                size = S(_u("paragraph"))
                step = size * look.leading
                wrapped = _wrap(body, font, size, text_width)
                y = y - size * 0.85
                pdf.setFillColorRGB(*muted)
                pdf.setFont(font, size)
                for line in wrapped:
                    pdf.drawString(text_left, y, line)
                    y -= step

        if picture:
            image_bytes, image_caption = picture
            image_caption = _unless_title(image_caption, data)
            alone = not (bullets or rows or metrics or chart or body or pattern_words)
            box = (_W - 260, room) if alone else (picture_span, room)
            fill = str((data.get("image") or {}).get("fit") or "") == "cover"
            if fill:
                width, height, *_ = _fill(image_bytes, box=box)
                box_width, box_height = box
                box_left = (
                    (72 if picture_left else 72 + text_width + 24)
                    if not alone
                    else (_W - box_width) / 2
                )
                box_bottom = _H - body_top - room
                left = box_left - (width - box_width) / 2
                bottom = box_bottom - (height - box_height) / 2
            else:
                width, height = _fit(image_bytes, box=box)
                box_width, box_height = width, height
                box_left = (
                    (72 if picture_left else 72 + text_width + 24)
                    if not alone
                    else (_W - width) / 2
                )
                box_bottom = _H - body_top - room + max(0.0, (room - height) / 2)
                left, bottom = box_left, box_bottom
            try:
                if fill:
                    pdf.saveState()
                    clip = pdf.beginPath()
                    clip.rect(box_left, box_bottom, box_width, box_height)
                    pdf.clipPath(clip, stroke=0, fill=0)
                pdf.drawImage(
                    ImageReader(io.BytesIO(image_bytes)),
                    left,
                    bottom,
                    width=width,
                    height=height,
                    mask="auto",
                )
                if fill:
                    pdf.restoreState()
            except Exception as exc:  # noqa: BLE001 — bad picture, export continues
                if fill:
                    try:
                        pdf.restoreState()
                    except Exception:  # noqa: BLE001 — recovery only
                        pass
                log.warning("could not draw a picture into the deck pdf: %s", exc)
            else:
                if image_caption:
                    pdf.setFillColorRGB(*muted)
                    pdf.setFont(font, S(_u("caption")))
                    pdf.drawString(
                        box_left,
                        box_bottom - 6 - S(_u("caption")),
                        _wrap(image_caption, font, S(_u("caption")), box_width)[0],
                    )

        # foot: logo, title, footer left; number right
        if not cover:
            pdf.setStrokeColorRGB(*hair)
            pdf.setLineWidth(0.75)
            pdf.line(72, _FOOT_RULE, _W - 72, _FOOT_RULE)
            left = 72.0
            if mark:
                blob, mark_width, mark_height = mark
                try:
                    pdf.drawImage(
                        ImageReader(io.BytesIO(blob)),
                        left,
                        30,
                        width=mark_width,
                        height=mark_height,
                        mask="auto",
                    )
                except Exception as exc:  # noqa: BLE001 — a mark, not the deck
                    log.warning("could not draw the logo on a pdf slide: %s", exc)
                else:
                    left += mark_width + 10
            foot_size = _u("footer")
            pdf.setFillColorRGB(0.55, 0.55, 0.55)
            pdf.setFont(font, foot_size)
            foot = _wrap(title, font, foot_size, _W - 400 - (left - 72))[0] if title else ""
            pdf.drawString(left, 36, foot)
            if footer:
                pdf.drawRightString(_W - 120, 36, _wrap(footer, font, foot_size, 240)[0])
            pdf.setFillColorRGB(*accent)
            pdf.rect(_W - 108, 24, 36, 36, stroke=0, fill=1)
            pdf.setFillColorRGB(1, 1, 1)
            pdf.setFont(bold, _u("pageNumber"))
            pdf.drawCentredString(_W - 90, 24 + 18 - _u("pageNumber") * 0.35, str(index + 1))
        pdf.showPage()

    pdf.save()
    return buffer.getvalue()
