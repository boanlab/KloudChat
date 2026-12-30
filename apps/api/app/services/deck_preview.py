"""Deck seed sizes from the deck type scale (`deck_type`)."""

from __future__ import annotations

from app.services import deck_type

_K = deck_type.K
#: title top in slide units (`SlideView` padding)
TITLE_TOP = 24
GUT = deck_type.PAD_X * _K
PAD_TOP = TITLE_TOP * _K
BODY_TOP = deck_type.BODY_TOP * _K
PAD_BOTTOM = (225 - deck_type.BODY_BOTTOM) * _K
#: custom property → `deck_type.TYPE` key
_SIZES = {
    "title": "title",
    "cover": "cover",
    "body": "body",
    "paragraph": "paragraph",
    "cover-body": "coverBody",
    "card-name": "cardName",
    "quote": "quote",
    "quote-by": "quoteBy",
    "big-number": "bigNumber",
    "big-number-body": "bigNumberBody",
    "caption": "caption",
    "table": "tableMax",
    "table-min": "tableMin",
    "page-number": "pageNumber",
}

def type_declarations() -> str:
    """Seed size and geometry properties from `deck_type`."""
    lines = [f"    --deck-{name}: {deck_type.TYPE[key]:g}pt;" for name, key in _SIZES.items()]
    lines += [
        f"    --deck-floor: {deck_type.FLOOR_PT}pt;",
        f"    --deck-leading: {deck_type.LEADING['body']};",
        f"    --deck-bullet-gap: {deck_type.BULLET_GAP}em;",
        f"    --gut: {GUT:g}pt;",
        f"    --pad-y: {PAD_TOP:g}pt;",
        f"    --pad-bottom: {PAD_BOTTOM:g}pt;",
        f"    --body-top: {BODY_TOP:g}pt;",
    ]
    return "\n".join(lines)


__all__ = ["type_declarations"]
