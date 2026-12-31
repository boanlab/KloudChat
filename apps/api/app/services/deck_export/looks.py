"""Colours, faces and card styles of each look."""

from __future__ import annotations

import re
from dataclasses import dataclass

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Emu
from reportlab.pdfbase import pdfmetrics

from app.services import deck_type
from app.services.deck_export.common import _u

_EMU_PER_PT = 12700


class _Drawn(Exception):
    """Figure drawn as shapes; picture not placed."""


#: (latin, East Asian) faces by `design.FONTS`; see `_font`.
_FACES = {
    "gothic": ("Segoe UI", "맑은 고딕"),
    "serif": ("Georgia", "바탕"),
}

_INK = RGBColor(0x1A, 0x1A, 0x1A)
_MUTED = RGBColor(0x66, 0x66, 0x66)

#: Dark-template ground and neutrals (not design tokens).
_DARK_BG = RGBColor(0x0E, 0x11, 0x16)
_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
_DARK_INK = RGBColor(0xF5, 0xF6, 0xF7)
_DARK_MUTED = RGBColor(0x9A, 0xA0, 0xA6)

#: PDF fallbacks without a design system.
_PDF_INK = (0.1, 0.1, 0.1)
_PDF_MUTED = (0.4, 0.4, 0.4)


def _rgb(value: str | None) -> RGBColor:
    """`#rrggbb`/`#rgb` → RGBColor; default accent otherwise."""
    text = (value or "").strip().lstrip("#")
    if len(text) == 3 and re.fullmatch(r"[0-9a-fA-F]{3}", text):
        text = "".join(c * 2 for c in text)
    if len(text) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", text):
        return RGBColor(int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    return RGBColor(0x5B, 0x5B, 0xD6)


def _mix(
    colour: RGBColor, percent: float, *, onto: RGBColor = RGBColor(0xFF, 0xFF, 0xFF)
) -> RGBColor:
    """`percent`% of `colour` over `onto`, as CSS `color-mix`."""
    weight = max(0.0, min(1.0, percent / 100))
    return RGBColor(*(round(colour[i] * weight + onto[i] * (1 - weight)) for i in range(3)))


def _block(slide, *, left: float, top: float, width: float, height: float, colour: RGBColor):
    """Filled rectangle, no line, no shadow."""
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Emu(int(left * _EMU_PER_PT)),
        Emu(int(top * _EMU_PER_PT)),
        Emu(int(width * _EMU_PER_PT)),
        Emu(int(height * _EMU_PER_PT)),
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = colour
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _hex_floats(value: str | None) -> tuple[float, float, float]:
    colour = _rgb(value)
    return colour[0] / 255, colour[1] / 255, colour[2] / 255


@dataclass(frozen=True)
class Look:
    """Visual style matching the panel's `LOOKS`."""

    bg: str
    ink: str
    muted: str
    hair: str
    #: Accent share in a tint.
    tint: int
    card: str  # filled | outlined
    radius: float
    badge: str  # square | circle
    cover: str  # gradient | wash | glow | split | paper | brackets
    #: top-band | left-bar | corner-circle | bottom-rule | gutter | frame | bottom-band
    ornament: str
    #: Neutrals above replace the design system's.
    own_neutrals: bool = False
    #: Body line height (panel `leading`).
    leading: float = 1.6


_LOOKS: dict[str, Look] = {
    "editorial": Look(
        bg="#ffffff",
        ink="#1a1a1a",
        muted="#666666",
        hair="#e6e6e6",
        tint=7,
        card="filled",
        radius=0,
        badge="square",
        cover="gradient",
        ornament="top-band",
        own_neutrals=False,
    ),
    "poster": Look(
        bg="#f7f3ed",
        ink="#1a1a1a",
        muted="#666666",
        hair="#e2ddd4",
        tint=9,
        card="filled",
        radius=0,
        badge="square",
        cover="gradient",
        ornament="left-bar",
        own_neutrals=False,
        leading=1.55,
    ),
    "minimal": Look(
        bg="#ffffff",
        ink="#1a1a1a",
        muted="#666666",
        hair="#ececec",
        tint=5,
        card="outlined",
        radius=0,
        badge="square",
        cover="wash",
        ornament="corner-circle",
        own_neutrals=False,
        leading=1.7,
    ),
    "dark": Look(
        bg="#0f172a",
        ink="#f1f5f9",
        muted="#a3b1c6",
        hair="#273449",
        tint=22,
        card="filled",
        radius=6,
        badge="circle",
        cover="glow",
        ornament="bottom-rule",
        own_neutrals=True,
    ),
    "split": Look(
        bg="#ffffff",
        ink="#111827",
        muted="#5b6472",
        hair="#e5e7eb",
        tint=6,
        card="outlined",
        radius=0,
        badge="square",
        cover="split",
        ornament="gutter",
        own_neutrals=True,
    ),
    "warm": Look(
        bg="#f6f1e8",
        ink="#3f3328",
        muted="#7a6a5a",
        hair="#e2d8c8",
        tint=12,
        card="filled",
        radius=10,
        badge="circle",
        cover="paper",
        ornament="bottom-band",
        own_neutrals=True,
        leading=1.7,
    ),
    "mono": Look(
        bg="#ffffff",
        ink="#111111",
        muted="#555555",
        hair="#111111",
        tint=0,
        card="outlined",
        radius=0,
        badge="square",
        cover="brackets",
        ornament="frame",
        own_neutrals=True,
    ),
    "pastel": Look(
        bg="#f3f0fa",
        ink="#2b2540",
        muted="#6b6480",
        hair="#e3ddf0",
        tint=14,
        card="filled",
        radius=12,
        badge="circle",
        cover="wash",
        ornament="corner-circle",
        own_neutrals=True,
        leading=1.65,
    ),
    "forest": Look(
        bg="#f1f5f0",
        ink="#1f2d22",
        muted="#5c6b5e",
        hair="#d9e2da",
        tint=10,
        card="filled",
        radius=6,
        badge="square",
        cover="gradient",
        ornament="left-bar",
        own_neutrals=True,
    ),
    "slate": Look(
        bg="#eef1f5",
        ink="#1c2431",
        muted="#55617a",
        hair="#d5dbe6",
        tint=8,
        card="outlined",
        radius=2,
        badge="square",
        cover="split",
        ornament="bottom-rule",
        own_neutrals=True,
    ),
    "paper": Look(
        bg="#fbfaf6",
        ink="#2a2622",
        muted="#6b655c",
        hair="#e6e1d6",
        tint=6,
        card="outlined",
        radius=0,
        badge="square",
        cover="paper",
        ornament="frame",
        own_neutrals=True,
        leading=1.7,
    ),
}


#: the bare look a deck takes when it is drawn on a PowerPoint form (`pptx_form`): no ground,
#: ornament or cover of its own, which the form's master gives
_FORM_LOOK = Look(bg="#ffffff", ink="#1a1a1a", muted="#666666", hair="#e6e6e6", tint=7,
                  card="filled", radius=0, badge="square", cover="none", ornament="none")


def _look_of(visual_style: str) -> Look:
    if visual_style == "form":
        return _FORM_LOOK
    return _LOOKS.get(visual_style) or _LOOKS["editorial"]


def _mix_floats(
    colour: tuple[float, float, float],
    percent: float,
    *,
    onto: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> tuple[float, float, float]:
    """`_mix` in reportlab 0–1 floats."""
    weight = max(0.0, min(1.0, percent / 100))
    return tuple(colour[i] * weight + onto[i] * (1 - weight) for i in range(3))  # type: ignore[return-value]


def _card_style(
    pairs: list[tuple[str, str]], font: str | None, scale: float, span: float, height: float
) -> str:
    """How a card row fills its cards: 'marked' (number, then larger name and text) when every
    text is three lines or fewer, 'large' (larger name and text) when they still fit the card,
    else '' (the regular sizes)."""
    if not font or not pairs:
        return ""
    name_pt, text_pt = _u("cardNameShort") * scale, _u("cardTextShort") * scale
    if any(len(_wrap(name, font, name_pt, span - 28)) > 1 for name, _ in pairs):
        return ""
    most = max(len(_wrap(text, font, text_pt, span - 28)) for _, text in pairs)
    if most <= 3:
        return "marked"
    need = 16 + name_pt * 1.4 + 8 + most * text_pt * deck_type.LEADING["cardText"] + 14
    return "large" if need <= height else ""


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Greedy wrap by measured width, between characters (Korean)."""
    lines: list[str] = []
    current = ""
    for char in text:
        if char == "\n":
            lines.append(current)
            current = ""
            continue
        candidate = current + char
        if pdfmetrics.stringWidth(candidate, font, size) > width and current:
            # prefer last space for Latin words
            cut = current.rfind(" ")
            if cut > len(current) * 0.6:
                lines.append(current[:cut])
                current = (current[cut + 1 :] + char).lstrip(" ")
            else:
                lines.append(current.rstrip(" "))
                current = char.lstrip(" ")
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines
