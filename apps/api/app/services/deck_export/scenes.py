"""Pattern slides: one scene per arrangement, painted to .pptx or .pdf."""

from __future__ import annotations

import re

from reportlab.pdfbase import pdfmetrics

from app.services import deck_type
from app.services.deck_export.common import _pattern_columns, _pattern_items, _u
from app.services.deck_export.layout import _card_words, _chart_of, _column_rows
from app.services.deck_export.looks import Look, _card_style, _mix_floats, _wrap
from app.services.deck_export.shades import (
    _DARK_F,
    _NEGATIVE,
    _NEGATIVE_WORDS,
    _POSITIVE,
    _SWOT,
    _WHITE_F,
    _Colour,
    _fit_text,
    _List,
    _overflowed,
    _Text,
)


class _Scene:
    """Shapes and fitted text in page points (top-down) for either exporter."""

    def __init__(self, *, font: str, bold: str, scale: float, look: Look, ground: _Colour):
        self.font, self.bold_face, self.scale = font, bold, scale
        self.look, self.ground = look, ground
        self.items: list[tuple] = []

    def rect(self, x, y, w, h, *, fill=None, line=None, width=0.75, radius=0.0) -> None:
        self.items.append(("rect", x, y, w, h, fill, line, width, radius))

    def oval(self, x, y, w, h, *, fill=None, line=None, width=0.75) -> None:
        self.items.append(("oval", x, y, w, h, fill, line, width))

    def poly(self, points, *, fill=None, line=None, width=0.75, closed=True) -> None:
        self.items.append(("poly", [tuple(p) for p in points], fill, line, width, closed))

    def panel(self, x, y, w, h, *, fill, line) -> None:
        """Card per the look: filled or outlined."""
        radius = self.look.radius * 1.2 if self.look.radius else 0.0
        if self.look.card == "outlined":
            self.rect(x, y, w, h, fill=self.ground, line=line, radius=radius)
        else:
            self.rect(x, y, w, h, fill=fill, radius=radius)

    def badge(self, x, y, side, *, fill) -> None:
        """Look's mark: disc or square."""
        if self.look.badge == "circle":
            self.oval(x, y, side, side, fill=fill)
        else:
            self.rect(x, y, side, side, fill=fill)

    def size(self, size: float) -> float:
        """Type-scale size at the slide scale, floored."""
        return max(float(deck_type.FLOOR_PT), size * self.scale)

    def text(
        self,
        text: str,
        x: float,
        y: float,
        w: float,
        h: float,
        size: float,
        *,
        colour: _Colour,
        bold: bool = False,
        align: str = "left",
        valign: str = "top",
        leading: float = 1.3,
        fixed: bool = False,
        floor: float | None = None,
    ) -> float:
        """Fitted text; returns its height. `fixed` skips the slide scale."""
        text = str(text or "").strip()
        if not text or w <= 4 or h <= 4:
            return 0.0
        start = size if fixed else self.size(size)
        least = min(start, float(deck_type.FLOOR_PT) if floor is None else floor)
        face = self.bold_face if bold else self.font
        fitted, lines, cut = _fit_text(text, face, start, w, h, leading, least)
        if cut:
            _overflowed(text)
        # the ellipsis is the `.pdf`'s, in `lines`; the text itself stays whole
        self.items.append(
            (
                "text",
                _Text(x, y, w, h, text, lines, fitted, bold, colour, align, valign, leading, cut),
            )
        )
        return len(lines) * fitted * leading

    def bullets(
        self,
        items: list[str],
        x: float,
        y: float,
        w: float,
        h: float,
        size: float,
        *,
        colour: _Colour,
        dot: _Colour,
        leading: float = 1.35,
    ) -> None:
        """Dotted short items, shrunk together to fit."""
        current = self.size(size)
        least = min(current, float(deck_type.FLOOR_PT))
        while True:
            wrapped = [_wrap(item, self.font, current, (w - 18) * 0.94) or [""] for item in items]
            total = sum(len(lines) for lines in wrapped) * current * leading
            total += max(0, len(items) - 1) * current * 0.55
            if total <= h + 0.5 or current <= least:
                break
            current = max(least, current - (2 if current > 16 else 1))
        whole = total <= h + 0.5
        if not whole:
            _overflowed("\n".join(items))
            # the `.pptx` writes them all (`_List`); what follows is the `.pdf`'s alone
            self.items.append(
                ("list", _List(x, y, w, h, list(items), current, colour, dot, leading))
            )
        start = len(self.items)
        cursor = y
        for item, lines in zip(items, wrapped, strict=True):
            line_height = current * leading
            if cursor + line_height > y + h + 0.5:
                break
            need = min(len(lines) * line_height, y + h - cursor)
            self.oval(x + 2, cursor + line_height / 2 - 3, 6, 6, fill=dot)
            self.text(
                item,
                x + 18,
                cursor,
                w - 18,
                need,
                current,
                colour=colour,
                leading=leading,
                fixed=True,
                floor=current,
            )
            cursor += len(lines) * line_height + current * 0.55
        if not whole:
            self.items[start:] = [("pdf", item) for item in self.items[start:]]

    def arrow(self, x1, y, x2, *, colour, head=9.0, width=2.5) -> None:
        """Horizontal arrow `x1` → `x2` at `y`."""
        self.poly([(x1, y), (x2 - head, y)], line=colour, width=width, closed=False)
        self.poly(
            [(x2 - head - 1, y - head * 0.7), (x2, y), (x2 - head - 1, y + head * 0.7)], fill=colour
        )


def _pattern_metrics(data: dict) -> list[tuple[str, str]]:
    return [
        (str(pair[0]), str(pair[1]))
        for pair in (data.get("metrics") or [])
        if isinstance(pair, (list, tuple)) and len(pair) >= 2
    ]


#: Chart kinds beyond `bar` and `line`.
_MORE_CHARTS = ("pie", "donut", "hbar", "stacked")


def _pattern_chart_of(data: dict, pattern) -> dict | None:
    """`_chart_of` keeping the chart's own kind, else the pattern's."""
    chart = _chart_of(data)
    if chart is None:
        return None
    raw = str((data.get("chart") or {}).get("kind") or "")
    kind = raw if raw in (*_MORE_CHARTS, "bar", "line") else str(pattern.params.get("kind"))
    chart["kind"] = kind if kind in (*_MORE_CHARTS, "bar", "line") else "bar"
    return chart


def _percent(value: str) -> float:
    """`"72%"` → 72; bare >1 is a percentage, ≤1 a fraction."""
    found = re.search(r"-?\d+(?:[.,]\d+)?", value.replace(",", ""))
    if not found:
        return 0.0
    number = float(found.group().replace(",", "."))
    if "%" not in value and 0 < number <= 1:
        number *= 100
    return max(0.0, min(100.0, number))


def _star(cx: float, cy: float, radius: float) -> list[tuple[float, float]]:
    import math

    points = []
    for index in range(10):
        r = radius if index % 2 == 0 else radius * 0.45
        angle = -math.pi / 2 + index * math.pi / 5
        points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def _pattern_scene(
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
) -> _Scene | None:
    """Pattern body laid out in the body box, or None when empty."""
    import math

    sc = _Scene(font=font, bold=bold, scale=scale, look=look, ground=ground)
    render, params = pattern.render, pattern.params
    L, T, W, R = left, top, width, room
    white = _WHITE_F

    if pattern.shape == "text":
        body = str(data.get("body") or "").strip()
        if not body:
            return None
        mode = params.get("mode")
        if mode == "definition":
            term = str(data.get("title") or "").strip()
            sc.rect(L, T + 8, 6, R - 24, fill=accent)
            used = sc.text(
                term, L + 28, T + 8, W - 28, 44, _u("bodyNarrow") + 4, colour=accent, bold=True
            )
            sc.text(
                body,
                L + 28,
                T + 8 + used + 14,
                W - 28,
                R - used - 46,
                _u("quote"),
                colour=ink,
                leading=1.45,
            )
        elif mode == "hypothesis":
            height = min(R - 16, 210.0)
            sc.panel(L, T + 8, W, height, fill=tint, line=hair)
            sc.rect(L + 28, T + 34, 84, 40, fill=accent, radius=6 if look.radius else 0)
            sc.text(
                "가설",
                L + 28,
                T + 34,
                84,
                40,
                18,
                colour=white,
                bold=True,
                align="center",
                valign="middle",
                fixed=True,
            )
            sc.text(
                body,
                L + 136,
                T + 30,
                W - 164,
                height - 44,
                _u("quote"),
                colour=ink,
                bold=True,
                valign="middle",
                leading=1.4,
                floor=14,
            )
        else:  # question
            mark = T + R * 0.12
            sc.rect(L + (W - 62) / 2, mark, 62, 5, fill=accent)
            sc.text(
                body,
                L + 40,
                mark + 22,
                W - 80,
                R * 0.72,
                _u("statement"),
                colour=ink,
                bold=True,
                align="center",
                valign="middle",
                leading=1.35,
                floor=16,
            )
        return sc

    if pattern.shape == "metrics":
        metrics = _pattern_metrics(data)
        if not metrics:
            return None
        mode = params.get("mode")
        if mode == "compare" and len(metrics) >= 2:
            gap = 110.0
            span = (W - gap) / 2
            height = min(R - 16, 220.0)
            for position, (figure, label) in enumerate(metrics[:2]):
                x = L + position * (span + gap)
                colour = muted if position == 0 else accent
                sc.panel(x, T + 8, span, height, fill=tint if position else ground, line=hair)
                sc.rect(x, T + 8, span, 5, fill=colour)
                sc.text(
                    figure,
                    x + 20,
                    T + 30,
                    span - 40,
                    height * 0.5,
                    _u("bigNumber"),
                    colour=colour,
                    bold=True,
                    align="center",
                    valign="middle",
                    leading=1.15,
                    floor=24,
                )
                sc.text(
                    label,
                    x + 20,
                    T + 30 + height * 0.5 + 6,
                    span - 40,
                    height * 0.5 - 50,
                    _u("metricLabel") + 2,
                    colour=muted,
                    align="center",
                )
            sc.arrow(
                L + span + 24,
                T + 8 + height / 2,
                L + span + gap - 24,
                colour=accent,
                head=14,
                width=4,
            )
            return sc
        if mode == "bars":
            count = len(metrics)
            step = min(R / count, 66.0)
            label_w = W * 0.3
            value_size = sc.size(_u("cardName") + 4)
            widest = max(pdfmetrics.stringWidth(f, bold, value_size) for f, _ in metrics)
            value_w = min(max(96.0, widest / 0.92 + 4), W * 0.25)
            track_x = L + label_w + 18
            track_w = W - label_w - 18 - value_w - 14
            for position, (figure, label) in enumerate(metrics):
                y = T + position * step
                bar = 18.0
                mid = y + (step - 8) / 2
                sc.text(
                    label,
                    L,
                    y,
                    label_w,
                    step - 8,
                    _u("cardName"),
                    colour=ink,
                    bold=True,
                    valign="middle",
                )
                sc.rect(
                    track_x, mid - bar / 2, track_w, bar, fill=_mix_floats(accent, 14, onto=ground)
                )
                share = _percent(figure) / 100
                if share > 0:
                    sc.rect(track_x, mid - bar / 2, max(2.0, track_w * share), bar, fill=accent)
                sc.text(
                    figure,
                    track_x + track_w + 14,
                    y,
                    value_w,
                    step - 8,
                    _u("cardName") + 4,
                    colour=accent,
                    bold=True,
                    valign="middle",
                )
            return sc
        # grid
        count = len(metrics)
        cols = count if count <= 3 else 2 if count == 4 else 3
        rows = math.ceil(count / cols)
        gap = 18.0
        span = (W - gap * (cols - 1)) / cols
        height = min((R - 8 - gap * (rows - 1)) / rows, 150.0)
        for position, (figure, label) in enumerate(metrics):
            row, col = divmod(position, cols)
            x = L + col * (span + gap)
            y = T + 8 + row * (height + gap)
            sc.panel(x, y, span, height, fill=tint, line=hair)
            sc.rect(x, y, span, 5, fill=accent)
            used = sc.text(
                figure,
                x + 16,
                y + 16,
                span - 32,
                height * 0.55,
                _u("metric"),
                colour=accent,
                bold=True,
                leading=1.15,
                floor=20,
            )
            sc.text(
                label,
                x + 16,
                y + 16 + used + 4,
                span - 32,
                height - used - 28,
                _u("metricLabel"),
                colour=muted,
            )
        return sc

    if pattern.shape == "columns":
        columns = _pattern_columns(data)
        if not columns:
            return None
        tone = params.get("tone")
        count = len(columns)
        gap = {"vs": 84.0, "beforeafter": 76.0}.get(tone, 20.0) if count == 2 else 20.0
        span = (W - gap * (count - 1)) / count
        height = R - 10
        head = 48.0
        most = max(len(items) for _, items in columns)
        # pros and cons are not point-for-point, so they keep the list
        rows = 0.0
        if tone != "posneg":
            rows = _column_rows(columns, sc.font, scale, span, height - head - 6)
        for position, (name, items) in enumerate(columns):
            x = L + position * (span + gap)
            if tone == "posneg":
                # negative panel: title-marked (오해·단점·하지 말 것), else the second
                negative = any(word in name for word in _NEGATIVE_WORDS) or (
                    position == 1 and not any(word in columns[0][0] for word in _NEGATIVE_WORDS)
                )
                colour = _NEGATIVE if negative else _POSITIVE
            elif tone == "beforeafter":
                colour = muted if position == 0 else accent
            elif tone == "vs":
                colour = accent if position == 0 else _mix_floats(accent, 60, onto=_DARK_F)
            else:
                colour = accent
            radius = look.radius * 1.2 if look.radius else 0.0
            sc.rect(x, T + 6, span, head, fill=colour, radius=radius)
            sc.text(
                name,
                x + 12,
                T + 6,
                span - 24,
                head,
                _u("cardName"),
                colour=white,
                bold=True,
                align="center",
                valign="middle",
                leading=1.2,
            )
            body_fill = _mix_floats(colour, max(look.tint, 7), onto=ground)
            sc.panel(x, T + 6 + head + 6, span, height - head - 6, fill=body_fill, line=hair)
            if rows:
                # one row per item: the same point sits at the same height in every column
                inner = T + 6 + head + 6
                each = (height - head - 6) / most
                for index, item in enumerate(items):
                    y = inner + index * each
                    if index:
                        sc.rect(x + 18, y, span - 36, 0.75, fill=hair)
                    sc.oval(x + 20, y + each / 2 - 3, 6, 6, fill=colour)
                    sc.text(
                        item,
                        x + 36,
                        y,
                        span - 54,
                        each,
                        rows,
                        colour=ink,
                        valign="middle",
                        leading=1.3,
                        fixed=True,
                        floor=rows,
                    )
                continue
            sc.bullets(
                items,
                x + 18,
                T + 6 + head + 22,
                span - 36,
                height - head - 40,
                _u("cardText") + 2,
                colour=ink,
                dot=colour,
            )
        if count == 2 and tone == "vs":
            side = 56.0
            cx = L + span + gap / 2
            cy = T + 6 + height / 2
            sc.oval(cx - side / 2, cy - side / 2, side, side, fill=accent, line=ground, width=3)
            sc.text(
                "VS",
                cx - side / 2,
                cy - side / 2,
                side,
                side,
                18,
                colour=white,
                bold=True,
                align="center",
                valign="middle",
                fixed=True,
            )
        elif count == 2 and tone == "beforeafter":
            sc.arrow(
                L + span + 16,
                T + 6 + height / 2,
                L + span + gap - 16,
                colour=accent,
                head=14,
                width=4,
            )
        return sc

    # pairs
    pairs = _pattern_items(data)
    if not pairs:
        return None
    count = len(pairs)

    if render == "grid":
        style = params.get("style") or "card"
        cols = max(1, min(int(params.get("cols") or 3), count))
        rows = math.ceil(count / cols)
        gap = 18.0
        span = (W - gap * (cols - 1)) / cols
        cap = {"card": 200.0, "feature": 150.0, "person": 170.0}.get(style, 200.0)
        height = min((R - 8 - gap * (rows - 1)) / rows, cap)
        # one row with little to say: larger words, numbered when short, the card the body tall
        fill = (_card_style(pairs, font, scale, span - 4, height)
                if rows == 1 and style == "card" else "")
        if fill == "marked":
            height = R - 24
        for position, (name, text) in enumerate(pairs):
            row, col = divmod(position, cols)
            in_row = min(cols, count - row * cols)
            x = L + (cols - in_row) * (span + gap) / 2 + col * (span + gap)
            y = T + 8 + row * (height + gap)
            sc.panel(x, y, span, height, fill=tint, line=hair)
            if style == "person":
                side = min(60.0, height * 0.4)
                sc.oval(x + (span - side) / 2, y + 14, side, side, fill=accent)
                sc.text(
                    name[:1],
                    x + (span - side) / 2,
                    y + 14,
                    side,
                    side,
                    side * 0.45,
                    colour=white,
                    bold=True,
                    align="center",
                    valign="middle",
                    fixed=True,
                )
                below = y + 14 + side + 10
                used = sc.text(
                    name,
                    x + 10,
                    below,
                    span - 20,
                    30,
                    _u("cardName"),
                    colour=ink,
                    bold=True,
                    align="center",
                )
                sc.text(
                    text,
                    x + 10,
                    below + used + 4,
                    span - 20,
                    y + height - below - used - 10,
                    _u("cardText"),
                    colour=muted,
                    align="center",
                )
            elif style == "feature":
                side = 34.0
                sc.badge(x + 16, y + 16, side, fill=accent)
                sc.text(
                    f"{position + 1:02d}",
                    x + 16,
                    y + 16,
                    side,
                    side,
                    14,
                    colour=white,
                    bold=True,
                    align="center",
                    valign="middle",
                    fixed=True,
                )
                sc.text(
                    name,
                    x + 16 + side + 12,
                    y + 16,
                    span - 44 - side,
                    side,
                    _u("cardName"),
                    colour=ink,
                    bold=True,
                    valign="middle",
                    leading=1.2,
                )
                sc.text(
                    text,
                    x + 16,
                    y + 16 + side + 12,
                    span - 32,
                    height - side - 40,
                    _u("cardText"),
                    colour=muted,
                    leading=1.45,
                )
            else:
                sc.rect(x, y, span, 5, fill=accent)
                words = y + 20
                if fill == "marked":
                    # number at the top, name and text at the foot of the card
                    sc.text(f"{position + 1:02d}", x + 16, y + 20, span - 32, 60, _u("cardMark"),
                            colour=_mix_floats(accent, 45, onto=tint), bold=True)
                    words = y + height - 16 - max(
                        _card_words(n, t, font, bold, scale, span - 32) for n, t in pairs)
                used = sc.text(
                    name,
                    x + 16,
                    words,
                    span - 32,
                    min(64.0, height * 0.4),
                    _u("cardNameShort") if fill else _u("cardName") + (4 if cols == 2 else 0),
                    colour=accent,
                    bold=True,
                )
                sc.text(
                    text,
                    x + 16,
                    words + used + 8,
                    span - 32,
                    y + height - (words + used + 8) - 12,
                    _u("cardTextShort") if fill else _u("cardText") + (2 if cols == 2 else 0),
                    colour=ink,
                    leading=1.5,
                )
        return sc

    if render == "list":
        marker = params.get("marker") or "number"
        stacked = marker in ("qa", "ref")
        step = min(R / count, 92.0 if stacked else 66.0)
        column = 48.0
        for position, (name, text) in enumerate(pairs):
            y = T + position * step
            inner = step - 10
            mark = 28.0
            mark_y = y + 4 if stacked else y + (inner - mark) / 2
            if marker == "number":
                sc.badge(L, mark_y, mark, fill=accent)
                sc.text(
                    str(position + 1),
                    L,
                    mark_y,
                    mark,
                    mark,
                    14,
                    colour=white,
                    bold=True,
                    align="center",
                    valign="middle",
                    fixed=True,
                )
            elif marker == "check":
                sc.rect(
                    L + 2,
                    mark_y + 2,
                    mark - 4,
                    mark - 4,
                    line=accent,
                    width=1.75,
                    radius=4 if look.radius else 0,
                )
                sc.poly(
                    [(L + 8, mark_y + 14), (L + 12.5, mark_y + 19), (L + 21, mark_y + 9)],
                    line=accent,
                    width=2.5,
                    closed=False,
                )
            elif marker == "qa":
                sc.badge(L, mark_y, mark, fill=accent)
                sc.text(
                    "Q",
                    L,
                    mark_y,
                    mark,
                    mark,
                    14,
                    colour=white,
                    bold=True,
                    align="center",
                    valign="middle",
                    fixed=True,
                )
            elif marker == "term":
                sc.rect(L + 10, y + 6, 5, inner - 12, fill=accent)
            elif marker == "star":
                sc.poly(_star(L + mark / 2, mark_y + mark / 2, mark / 2), fill=accent)
            elif marker == "target":
                sc.oval(L + 1, mark_y + 1, mark - 2, mark - 2, line=accent, width=2)
                sc.oval(L + 8, mark_y + 8, mark - 16, mark - 16, line=accent, width=2)
                sc.oval(L + mark / 2 - 2.5, mark_y + mark / 2 - 2.5, 5, 5, fill=accent)
            else:  # ref
                sc.text(
                    f"[{position + 1}]",
                    L,
                    mark_y,
                    column - 6,
                    mark,
                    14,
                    colour=accent,
                    bold=True,
                    valign="middle",
                    fixed=True,
                )
            x = L + column
            if stacked:
                used = sc.text(
                    name, x, y + 4, W - column, inner * 0.5, _u("cardName"), colour=ink, bold=True
                )
                answer_x = x
                if marker == "qa" and text:
                    sc.text(
                        "A", x, y + 4 + used + 4, 20, 24, 14, colour=accent, bold=True, fixed=True
                    )
                    answer_x = x + 22
                sc.text(
                    text,
                    answer_x,
                    y + 4 + used + 4,
                    W - (answer_x - L),
                    inner - used - 8,
                    _u("cardText"),
                    colour=muted,
                )
            elif text:
                split = (W - column) * 0.36
                sc.text(
                    name, x, y, split, inner, _u("cardName"), colour=ink, bold=True, valign="middle"
                )
                sc.text(
                    text,
                    x + split + 16,
                    y,
                    W - column - split - 16,
                    inner,
                    _u("cardText"),
                    colour=muted,
                    valign="middle",
                )
            else:
                sc.text(
                    name,
                    x,
                    y,
                    W - column,
                    inner,
                    _u("cardName"),
                    colour=ink,
                    bold=True,
                    valign="middle",
                )
            if position < count - 1:
                # halfway between this row's text (ends at `inner`) and the next row's
                sc.rect(L, y + step - 5, W, 0.75, fill=hair)
        return sc

    if render == "flow":
        style = params.get("style") or "arrow"
        if style == "chevron":
            depth, gap, height = 24.0, 4.0, 70.0
            span = (W + (count - 1) * (depth - gap)) / count
            for position, (name, text) in enumerate(pairs):
                x = L + position * (span - depth + gap)
                y = T + 14
                points = [
                    (x, y),
                    (x + span - depth, y),
                    (x + span, y + height / 2),
                    (x + span - depth, y + height),
                    (x, y + height),
                ]
                if position:
                    points.append((x + depth, y + height / 2))
                shade = _mix_floats(accent, 100 - 35 * position / max(1, count - 1), onto=ground)
                sc.poly(points, fill=shade)
                inset = depth + 4 if position else 14
                sc.text(
                    name,
                    x + inset,
                    y,
                    span - depth - inset - 2,
                    height,
                    _u("stepName"),
                    colour=white,
                    bold=True,
                    align="center",
                    valign="middle",
                    leading=1.2,
                )
                sc.text(
                    text,
                    x + (depth if position else 0),
                    y + height + 16,
                    span - depth,
                    R - height - 34,
                    _u("stepText"),
                    colour=ink,
                    align="center",
                    leading=1.45,
                )
            return sc
        if style == "phase":
            gap = 12.0
            span = (W - gap * (count - 1)) / count
            label_h = 38.0
            band_y = T + 6 + label_h + 8
            for position, (when, text) in enumerate(pairs):
                x = L + position * (span + gap)
                shade = _mix_floats(accent, 100 - 40 * position / max(1, count - 1), onto=ground)
                sc.text(
                    when,
                    x,
                    T + 6,
                    span,
                    label_h,
                    _u("stepName") + 2,
                    colour=accent,
                    bold=True,
                    valign="bottom",
                    leading=1.2,
                )
                sc.rect(x, band_y, span, 12, fill=shade)
                sc.oval(x - 2, band_y - 5, 22, 22, fill=shade, line=ground, width=3)
                card_y = band_y + 30
                sc.panel(x, card_y, span, T + R - card_y - 6, fill=tint, line=hair)
                sc.text(
                    text,
                    x + 14,
                    card_y + 14,
                    span - 28,
                    T + R - card_y - 34,
                    _u("stepText"),
                    colour=ink,
                    leading=1.45,
                )
            return sc
        # arrow
        gap = 46.0
        span = (W - gap * (count - 1)) / count
        height = min(R - 20, 200.0)
        y = T + 10
        for position, (name, text) in enumerate(pairs):
            x = L + position * (span + gap)
            sc.panel(x, y, span, height, fill=tint, line=hair)
            sc.rect(x, y, span, 5, fill=accent)
            used = sc.text(
                name,
                x + 14,
                y + 20,
                span - 28,
                56,
                _u("stepName"),
                colour=accent,
                bold=True,
                align="center",
                leading=1.2,
            )
            sc.text(
                text,
                x + 14,
                y + 20 + used + 10,
                span - 28,
                height - used - 44,
                _u("stepText"),
                colour=ink,
                align="center",
                leading=1.45,
            )
            if position < count - 1:
                sc.arrow(x + span + 8, y + height / 2, x + span + gap - 8, colour=accent)
        return sc

    if render == "vflow":
        axis = min(170.0, W * 0.22)
        step = min(R / count, 70.0)
        size = 18.0
        centre = 12.0
        if count > 1:
            sc.rect(L + axis - 1, T + centre, 2, step * (count - 1), fill=tint)
        for position, (when, what) in enumerate(pairs):
            y = T + position * step
            sc.text(
                when,
                L,
                y,
                axis - 24,
                step - 6,
                size,
                colour=accent,
                bold=True,
                align="right",
                leading=1.3,
            )
            sc.oval(L + axis - 8, y + centre - 8, 16, 16, fill=accent, line=ground, width=3)
            sc.text(what, L + axis + 24, y, W - axis - 24, step - 6, size, colour=ink, leading=1.3)
        return sc

    if render == "stack":
        funnel = params.get("shape") == "funnel"
        figure = min(W * 0.52, 440.0)
        gap = 6.0
        height = min(66.0, (R - 8 - gap * (count - 1)) / count)
        total = count * height + gap * (count - 1)
        y0 = T + 6
        cx = L + figure / 2

        def span_at(offset: float) -> float:
            t = offset / total
            return figure * ((1 - 0.6 * t) if funnel else (0.24 + 0.76 * t))

        text_x = L + figure + 36
        for position, (name, text) in enumerate(pairs):
            y = y0 + position * (height + gap)
            upper = span_at(y - y0)
            lower = span_at(y - y0 + height)
            sc.poly(
                [
                    (cx - upper / 2, y),
                    (cx + upper / 2, y),
                    (cx + lower / 2, y + height),
                    (cx - lower / 2, y + height),
                ],
                fill=_mix_floats(accent, 100 - 45 * position / max(1, count - 1), onto=ground),
            )
            narrow = min(upper, lower)
            sc.text(
                name,
                cx - narrow / 2 + 8,
                y,
                narrow - 16,
                height,
                _u("cardName"),
                colour=white,
                bold=True,
                align="center",
                valign="middle",
                leading=1.15,
            )
            edge = cx + max(upper, lower) / 2
            sc.rect(edge + 6, y + height / 2, text_x - edge - 14, 0.75, fill=hair)
            sc.text(
                text,
                text_x,
                y,
                L + W - text_x,
                height,
                _u("cardText"),
                colour=ink,
                valign="middle",
                leading=1.35,
            )
        return sc

    if render == "cycle":
        node_w = 190.0 if count <= 4 else 160.0
        node_h = 76.0
        cx, cy = L + W / 2, T + R / 2
        ry = max(40.0, R / 2 - node_h / 2 - 4)
        rx = min(W / 2 - node_w / 2 - 4, ry * 2.1)
        sc.oval(
            cx - rx, cy - ry, rx * 2, ry * 2, line=_mix_floats(accent, 40, onto=ground), width=3
        )
        for position in range(count):
            angle = -math.pi / 2 + 2 * math.pi * (position + 0.5) / count
            px, py = cx + rx * math.cos(angle), cy + ry * math.sin(angle)
            dx, dy = -rx * math.sin(angle), ry * math.cos(angle)
            norm = math.hypot(dx, dy) or 1.0
            dx, dy = dx / norm, dy / norm
            sc.poly(
                [
                    (px + dx * 9, py + dy * 9),
                    (px - dx * 6 - dy * 8, py - dy * 6 + dx * 8),
                    (px - dx * 6 + dy * 8, py - dy * 6 - dx * 8),
                ],
                fill=accent,
            )
        for position, (name, text) in enumerate(pairs):
            angle = -math.pi / 2 + 2 * math.pi * position / count
            px, py = cx + rx * math.cos(angle), cy + ry * math.sin(angle)
            x, y = px - node_w / 2, py - node_h / 2
            # opaque even when outlined: ring passes behind
            sc.rect(
                x,
                y,
                node_w,
                node_h,
                fill=tint,
                line=hair,
                radius=look.radius * 1.2 if look.radius else 0.0,
            )
            sc.rect(x, y, 5, node_h, fill=accent)
            used = sc.text(
                name,
                x + 14,
                y + 8,
                node_w - 22,
                28,
                _u("cardName") - 2,
                colour=accent,
                bold=True,
                align="center",
                leading=1.2,
            )
            sc.text(
                text,
                x + 14,
                y + 10 + used,
                node_w - 22,
                node_h - used - 16,
                _u("cardText") - 2,
                colour=ink,
                align="center",
                leading=1.3,
            )
        return sc

    if render == "quad":
        swot = params.get("mode") == "swot"
        gap = 14.0
        span = (W - gap) / 2
        height = (R - 6 - gap) / 2
        for position, (name, text) in enumerate(pairs[:4]):
            row, col = divmod(position, 2)
            x = L + col * (span + gap)
            y = T + 6 + row * (height + gap)
            if swot:
                letter, colour = _SWOT[position]
                sc.panel(
                    x,
                    y,
                    span,
                    height,
                    fill=_mix_floats(colour, 11, onto=ground),
                    line=_mix_floats(colour, 45, onto=ground),
                )
                side = 34.0
                sc.badge(x + 14, y + 14, side, fill=colour)
                sc.text(
                    letter,
                    x + 14,
                    y + 14,
                    side,
                    side,
                    18,
                    colour=white,
                    bold=True,
                    align="center",
                    valign="middle",
                    fixed=True,
                )
                sc.text(
                    name,
                    x + 14 + side + 12,
                    y + 14,
                    span - side - 40,
                    side,
                    _u("cardName"),
                    colour=colour,
                    bold=True,
                    valign="middle",
                )
                sc.text(
                    text,
                    x + 16,
                    y + 14 + side + 10,
                    span - 32,
                    height - side - 34,
                    _u("cardText"),
                    colour=ink,
                    leading=1.45,
                )
            else:
                sc.panel(x, y, span, height, fill=tint, line=hair)
                sc.rect(x, y, 5, height, fill=accent)
                used = sc.text(
                    name, x + 22, y + 14, span - 38, 32, _u("cardName"), colour=accent, bold=True
                )
                sc.text(
                    text,
                    x + 22,
                    y + 14 + used + 6,
                    span - 38,
                    height - used - 32,
                    _u("cardText"),
                    colour=ink,
                    leading=1.45,
                )
        return sc

    return None
