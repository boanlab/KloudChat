"""Fonts, inline marks and paragraphs the formats share."""

from __future__ import annotations

import itertools
import logging
import re
import unicodedata
from typing import Any

from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import Paragraph as _Paragraph

from app.services import fonts

log = logging.getLogger(__package__)

_MARKUP = re.compile(r"(<[^>]*>)")


def _glyphs(font: str) -> frozenset[int] | None:
    """Code points a registered TTF draws; `None` for a CID or built-in face."""
    try:
        face = pdfmetrics.getFont(font).face
    except Exception:  # noqa: BLE001 — an unknown name has nothing to say
        return None
    return frozenset(face.charToGlyph) if hasattr(face, "charToGlyph") else None


_GLYPHS: dict[str, frozenset[int] | None] = {}


#: sub/superscript letters the faces lack (digits ¹²³ excluded)
_SCRIPT_LETTER = re.compile("[\u1d62-\u1d6a\u2090-\u209c\u2080-\u208e\u2071\u207f\u2c7c\u1d43-\u1d5b]")


def _script_markup(character: str) -> str:
    """`ᵢ` → `<sub>i</sub>`, `ⁿ` → `<super>n</super>`; empty for any other character."""
    tag, _, code = unicodedata.decomposition(character).partition(" ")
    if tag not in ("<sub>", "<super>") or not code:
        return ""
    base = _escape(chr(int(code.split()[0], 16)))
    return f"<sub>{base}</sub>" if tag == "<sub>" else f"<super>{base}</super>"


def _with_fallback(markup: str, font: str) -> str:
    """`markup` with runs `font` cannot draw (e.g. Hanja in NanumMyeongjo) set in the gothic face."""
    if _SCRIPT_LETTER.search(markup):
        markup = "".join(
            part if part.startswith("<") else _SCRIPT_LETTER.sub(
                lambda m: _script_markup(m.group(0)) or m.group(0), part
            )
            for part in _MARKUP.split(markup)
        )
    if font not in _GLYPHS:
        _GLYPHS[font] = _glyphs(font)
    have = _GLYPHS[font]
    if not have or markup.isascii():
        return markup
    bold = font.endswith("-bold")
    fallback = fonts.korean("gothic", bold=bold)
    # faces tried in turn: the gothic one (Hanja, é), then accented Latin (ş, ğ)
    faces = [f for f in (fallback, fonts.latin(bold=bold)) if f and f != font]
    for face in faces:
        if face not in _GLYPHS:
            _GLYPHS[face] = _glyphs(face)

    def drawn_by(character: str) -> str | None:
        code = ord(character)
        if code < 0x80 or code in have:
            return None
        return next((f for f in faces if code in (_GLYPHS[f] or ())), None)

    def swap(text: str) -> str:
        out: list[str] = []
        for face, run in itertools.groupby(text, drawn_by):
            piece = "".join(run)
            if face is not None:
                out.append(f'<font name="{face}">{piece}</font>')
                continue
            # no face draws it: an accented letter as its base letter, never a gap
            out.append("".join(
                base if ord(ch) >= 0x80 and ord(ch) not in have
                and (base := _base_letter(ch)) else ch for ch in piece))
        return "".join(out)

    return "".join(part if part.startswith("<") else swap(part) for part in _MARKUP.split(markup))


def _base_letter(character: str) -> str:
    """「ş」 → 「s」: a Latin letter without its marks, or ''."""
    base = "".join(c for c in unicodedata.normalize("NFKD", character)
                   if not unicodedata.combining(c))
    return base if base.isascii() and base.isalpha() else ""


class Paragraph(_Paragraph):
    """reportlab `Paragraph` with per-glyph face fallback."""

    def __init__(self, text, style=None, *args, **kwargs) -> None:
        if isinstance(text, str) and style is not None:
            text = _with_fallback(text, style.fontName)
        super().__init__(text, style, *args, **kwargs)


def citation_text(source: dict[str, Any], style: str = "APA") -> str:
    """One source as a reference entry (APA, IEEE, MLA, Chicago)."""
    title = str(source.get("title") or "제목 없음").strip()
    # 「… et al.」 ends in its own period: the entry adds one
    author = str(source.get("author") or "").strip().rstrip(".")
    publisher = str(source.get("publisher") or "").strip()
    year = str(source.get("year") or "").strip()
    url = str(source.get("url") or "").strip()
    doi = str(source.get("doi") or "").strip()
    if doi:
        url = f"https://doi.org/{doi}"
    style = style.upper()

    if style == "IEEE":
        ordinal = source.get("ordinal") or 1
        lead = f"[{ordinal}] " + (f"{author}, " if author else "")
        details = ", ".join(part for part in (publisher, year) if part)
        return (
            lead
            + f"“{title}.”"
            + (f" {details}." if details else "")
            + (f" [온라인]. {url}" if url else "")
        )
    if style == "MLA":
        parts = [f"{author}." if author else "", f"“{title}.”", publisher, year, url]
        return " ".join(part for part in parts if part).rstrip(".") + "."
    if style == "CHICAGO":
        lead = f"{author}. " if author else ""
        details = ", ".join(part for part in (publisher, year) if part)
        return (
            lead + f"“{title}.”" + (f" {details}." if details else "") + (f" {url}" if url else "")
        )

    # APA fallback; title replaces a missing author
    dated = f"({year}). " if year else ""
    tail = ". ".join(part for part in (publisher, url) if part)
    if author:
        return f"{author}. {dated}{title}" + (f". {tail}" if tail else "")
    return (f"{title}. {dated}" + tail).rstrip() if tail or dated else title


def _strip_inline(text: str) -> str:
    """Inline markers and Markdown escapes stripped; code spans may not open/close on a space."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<![\w\\])\*(.+?)(?<!\\)\*(?!\w)", r"\1", text)
    text = re.sub(r"~~(.+?)~~", r"\1", text)
    text = re.sub(r"`(\S(?:[^`]*\S)?)`", r"\1", text)
    return _UNESCAPE.sub(r"\1", text)


#: a Markdown backslash escape (「\*」, 「\[」), which the editor writes before literal markup
_UNESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
#: `**bold**`, `*italic*`, `~~strike~~`, one level deep
_EMPHASIS = re.compile(
    r"\*\*(?P<bold>.+?)\*\*|~~(?P<strike>.+?)~~|(?<![\w*\\])\*(?P<italic>[^*\s](?:.*?[^*\s])?)\*(?![\w*])"
)
_EMPHASIS_STYLE = {
    "bold": {"font-weight": "bold"},
    "italic": {"font-style": "italic"},
    "strike": {"text-decoration": "line-through"},
}


def _escape(text: str) -> str:
    """reportlab Paragraph markup escape."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
