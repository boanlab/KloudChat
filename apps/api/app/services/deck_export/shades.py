"""Colours and fitted text of pattern slides."""

from __future__ import annotations

import contextvars
from dataclasses import dataclass

from pptx.dml.color import RGBColor
from pptx.oxml.ns import qn

from app.services.deck_export.looks import _mix_floats, _wrap

# ── Pattern slides: one scene per arrangement, painted to .pptx or .pdf ──

_Colour = tuple[float, float, float]

_WHITE_F: _Colour = (1.0, 1.0, 1.0)
_DARK_F: _Colour = (0.1, 0.1, 0.1)

#: SWOT colours: S, W, O, T.
_SWOT = (
    ("S", (0.18, 0.62, 0.42)),
    ("W", (0.86, 0.58, 0.16)),
    ("O", (0.23, 0.51, 0.96)),
    ("T", (0.85, 0.30, 0.30)),
)
#: `posneg` panel colours.
_POSITIVE: _Colour = (0.18, 0.62, 0.42)
_NEGATIVE: _Colour = (0.85, 0.33, 0.31)
#: Column titles marking the negative `posneg` side.
_NEGATIVE_WORDS = (
    "오해",
    "단점",
    "하지",
    "문제",
    "위험",
    "약점",
    "나쁜",
    "금지",
    "Don",
    "Myth",
    "Con",
)

#: Shade steps: (percent of accent, toward dark?).
_SHADES = ((100, False), (55, False), (68, True), (30, False), (45, True), (78, False))


def _shade(accent: _Colour, index: int) -> _Colour:
    """`index`-th distinct accent shade."""
    percent, dark = _SHADES[index % len(_SHADES)]
    return _mix_floats(accent, percent, onto=_DARK_F if dark else _WHITE_F)


def _floats(colour) -> _Colour:
    """RGBColor (0–255) → reportlab floats."""
    return (colour[0] / 255, colour[1] / 255, colour[2] / 255)


def _rgb_of(colour: _Colour) -> RGBColor:
    return RGBColor(*(max(0, min(255, round(c * 255))) for c in colour))


def _fit_text(
    text: str, face: str, size: float, width: float, height: float, leading: float, floor: float
) -> tuple[float, list[str], bool]:
    """`(size, lines, cut)`: largest size ≥ `floor` fitting `height`; ellipsis at the floor."""
    measure = max(1.0, width * 0.94)
    current = size
    while True:
        lines = _wrap(text, face, current, measure) or [""]
        if len(lines) * current * leading <= height + 0.5 or current <= floor:
            break
        current = max(floor, current - (2 if current > 16 else 1))
    fits = max(1, int((height + 0.5) // (current * leading)))
    if len(lines) <= fits:
        return current, lines, False
    kept = lines[:fits]
    kept[-1] = kept[-1][: max(1, len(kept[-1]) - 1)].rstrip() + "…"
    return current, kept, True


@dataclass
class _Text:
    x: float
    y: float
    w: float
    h: float
    text: str
    lines: list[str]
    size: float
    bold: bool
    colour: _Colour
    align: str
    valign: str
    leading: float
    #: `lines` end in a display ellipsis: `.pptx` writes `text` whole and shrinks it to fit
    cut: bool = False


@dataclass
class _List:
    """Bulleted items that did not fit their box at the floor size: the `.pdf` draws what
    fits (the scene's `pdf` items), the `.pptx` writes every item whole, shrunk to fit."""

    x: float
    y: float
    w: float
    h: float
    items: list[str]
    size: float
    colour: _Colour
    dot: _Colour
    leading: float


def _autofit(frame) -> None:
    """`a:normAutofit` on the frame: text written whole at its floor that still overflows
    its box is shrunk by PowerPoint as a last resort (the deck reports it,
    `to_pptx(overflow=)`)."""
    body = frame._txBody.find(qn("a:bodyPr"))
    for child in list(body):
        if child.tag in (qn("a:noAutofit"), qn("a:spAutoFit"), qn("a:normAutofit")):
            body.remove(child)
    fit = body.makeelement(qn("a:normAutofit"), {})
    # schema: prstTxWarp, then the autofit, then scene3d / sp3d / flatTx / extLst
    later = next((c for c in body if c.tag in (
        qn("a:scene3d"), qn("a:sp3d"), qn("a:flatTx"), qn("a:extLst"))), None)
    if later is not None:
        later.addprevious(fit)
    else:
        body.append(fit)


#: per export, each scene's text that did not fit at its floor (`to_pptx(overflow=)`)
_OVERFLOW: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar(
    "deck_export_overflow", default=None
)


def _overflowed(text: str) -> None:
    found = _OVERFLOW.get()
    if found is not None:
        found.append(text)
