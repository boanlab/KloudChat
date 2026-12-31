"""Bullets: cleaned, fitted, never cut mid-sentence."""

from __future__ import annotations

import re
from typing import Any

from app.services import units
from app.services.deck.layouts import _STRUCTURAL

#: Keys describing a slide, not content.
_NOT_CONTENT = frozenset({"notes", "layout", "title", "heading", "id", "index", "n"})


_SENTENCE_OR_DROPPED_STOP = re.compile(
    r"(?<=[.!?。])" + units.NO_NUMBER_DOT_BREAK + r"\s+|\n+|(?<=습니다|입니다|합니다|됩니다)\s+"
)


def _salvaged_bullets(data: dict) -> list[str]:
    """Bullets from any non-metadata string/list field, whatever its name."""
    found: list[str] = []
    for key, value in data.items():
        if key.lower() in _NOT_CONTENT:
            continue
        if isinstance(value, str):
            # split on sentence ends, incl. dropped-period Korean endings
            found.extend(
                part
                for part in re.split(_SENTENCE_OR_DROPPED_STOP, value)
                if part.strip()
            )
        elif isinstance(value, list):
            found.extend(item for item in value if isinstance(item, str))
    return _clean_bullets(found)


def _clean_bullets(value: Any) -> list[str]:
    """Bullets as short single lines, however formatted."""
    items = value if isinstance(value, list) else []
    out: list[str] = []
    for item in items:
        if isinstance(item, dict):
            item = " – ".join(str(v).strip() for v in item.values() if str(v).strip())
        elif isinstance(item, list):
            item = " – ".join(str(v).strip() for v in item if str(v).strip())
        text = re.sub(r"^\s*(?:[-*+]|\d+[.)](?!\d))\s*", "", str(item)).strip()
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text).replace("`", "").strip()
        text = text.splitlines()[0].strip() if text else ""
        # table row (2+ bars) is no line; card 「제목 | 설명」 has one
        if text.count("|") >= 2:
            continue
        if text:
            out.append(_within_sentences(text, _BULLET_HARD))
    return out[:6]


#: Bullet length past two slide rows (lint bound): rewritten.
LONG_BULLET = 45
#: Max bullet length before rewrite; cut between words.
_BULLET_HARD = 160


def _cut_at_word(text: str, limit: int) -> str:
    """`text` cut at the last space within `limit`; spaceless lines kept whole."""
    if len(text) <= limit:
        return text
    at = text.rfind(" ", 0, limit + 1)
    if at <= 0:
        return text
    return text[:at].rstrip(" ,，;:·—–-(")


def _within_sentences(text: str, limit: int) -> str:
    """`text` within `limit` ending at a sentence's end, else at a word."""
    if len(text) <= limit:
        return text
    ends = [m.end() for m in re.finditer(r"[.!?。](?=\s|$)", text[: limit + 1])]
    if ends and ends[-1] >= limit // 3:
        return text[: ends[-1]].strip()
    return _cut_at_word(text, limit)


#: Long-bullet cut points: comma, dash, colon.
_BULLET_CLAUSE = re.compile(r",\s|，|\s[—–-]\s|;\s|:\s")


def long_bullets(slides: list[dict[str, Any]]) -> dict[int, list[str]]:
    """`{slide index: bullets over LONG_BULLET}` for body slides."""
    out: dict[int, list[str]] = {}
    for index, slide in enumerate(slides):
        if str(slide.get("layout") or "") in (*_STRUCTURAL, "agenda"):
            continue
        if lines := [str(b) for b in slide.get("bullets") or [] if len(str(b)) > LONG_BULLET]:
            out[index] = lines
    return out


def fit_long_bullets(slides: list[dict[str, Any]]) -> list[int]:
    """Still-long bullets cut at a clause break; full line moved to notes."""
    touched = []
    for index, lines in long_bullets(slides).items():
        slide = slides[index]
        notes = str(slide.get("notes") or "")
        bullets = []
        for bullet in slide.get("bullets") or []:
            text = str(bullet)
            heads = [m.start() for m in _BULLET_CLAUSE.finditer(text)
                     if 12 <= m.start() <= LONG_BULLET]
            if text not in lines or not heads:
                bullets.append(bullet)
                continue
            bullets.append(text[: heads[-1]].rstrip(" ,，;:—–-"))
            if re.sub(r"\s", "", text) not in re.sub(r"\s", "", notes):
                notes = (notes.rstrip() + " " if notes.strip() else "") + text.rstrip(".") + "."
        if bullets != list(slide.get("bullets") or []):
            slide["bullets"] = bullets
            slide["notes"] = notes[:1200]
            touched.append(index)
    return touched
