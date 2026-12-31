"""Slide geometry and inline text runs."""

from __future__ import annotations

import logging
import re
from html.parser import HTMLParser

from app.services import deck_type, slide_patterns

log = logging.getLogger(__package__)


class _InlineRuns(HTMLParser):
    """Editor's sanitised inline HTML → `(text, style)` runs."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[dict] = [{}]
        self.runs: list[tuple[str, dict]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        style = dict(self.stack[-1])
        values = dict(attrs)
        if tag in ("b", "strong"):
            style["bold"] = True
        if tag in ("i", "em"):
            style["italic"] = True
        if tag == "u":
            style["underline"] = True
        if tag == "font":
            if (size := values.get("size")) and str(size).isdigit():
                style["size"] = int(size)
            if color := values.get("color"):
                style["color"] = color
        if tag == "span" and (css := values.get("style")):
            rules = {
                key.strip().lower(): value.strip()
                for rule in css.split(";")
                if ":" in rule
                for key, value in [rule.split(":", 1)]
            }
            if re.fullmatch(r"[0-9.]+em", rules.get("font-size", "")):
                style["scale"] = float(rules["font-size"][:-2])
            if rules.get("font-weight") in ("bold", "600", "700", "800", "900"):
                style["bold"] = True
            if rules.get("font-style") == "italic":
                style["italic"] = True
            if "underline" in rules.get("text-decoration", ""):
                style["underline"] = True
            if color := rules.get("color"):
                style["color"] = color
        self.stack.append(style)

    def handle_endtag(self, _tag: str) -> None:
        if len(self.stack) > 1:
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        if data:
            self.runs.append((data, dict(self.stack[-1])))


def _inline_runs(html: str | None, fallback: str) -> list[tuple[str, dict]]:
    if not html:
        return [(fallback, {})]
    parser = _InlineRuns()
    parser.feed(html)
    return parser.runs or [(fallback, {})]


#: 16:9 in points (EMU/12700, reportlab's unit); both exporters.
_W, _H = 960.0, 540.0

#: Body geometry from `deck_type` (panel 400x225 units × `K`); body top drops per extra title line.
_K = deck_type.K
_TITLE_TOP = 24 * _K
_BODY_TOP = deck_type.BODY_TOP * _K
_BODY_BOTTOM = deck_type.BODY_BOTTOM * _K
_FOOT_RULE = 32 * _K


def _u(name: str) -> float:
    """Type-scale size in points."""
    return deck_type.TYPE[name]


#: Default width of a picture beside text.
_PICTURE_SPAN = 300.0


def _unless_title(caption: str, data: dict) -> str:
    """A picture's caption, or '' when it only repeats the slide's title (「공사 단계」 under
    「공사 단계」) or names a figure that stands alone under the title."""
    def words(text: object) -> list[str]:
        return re.findall(r"[가-힣A-Za-z]+", str(text or ""))
    if isinstance(data.get("diagram"), dict) and not _has_words(data):
        return ""  # a figure alone on its slide: the title names it
    said, title = words(caption), "".join(words(data.get("title")))
    if not said or not title:
        return caption if said else ""
    # every word in the title (「공사 단계」 under 「공사 4단계」), or the title in the caption
    return "" if all(w in title for w in said) or title in "".join(said) else caption


def _has_words(data: dict) -> bool:
    """Whether the slide has words besides title and picture."""
    return any(
        data.get(key) for key in ("bullets", "body", "rows", "metrics", "chart", *_PAIRED)
    ) or _has_pattern_words(data, slide_patterns.BY_NAME.get(str(data.get("layout") or "")))


def _picture_span(data: dict) -> float:
    """Picture width beside words; unsized pictures take the large column."""
    return {"small": 230.0, "medium": _PICTURE_SPAN, "large": 390.0}.get(
        str((data.get("image") or {}).get("size") or "large"), 390.0
    )


#: Paired layouts; see `deck.fields._PAIRED`.
_PAIRED = ("bands", "tiles", "timeline", "steps", "cards")


def _pattern_items(data: dict) -> list[tuple[str, str]]:
    """`items` as `(left, right)`; right may be empty."""
    out: list[tuple[str, str]] = []
    for item in data.get("items") or []:
        if isinstance(item, dict):
            item = list(item.values())
        if not isinstance(item, (list, tuple)) or not item:
            continue
        left = str(item[0]).strip()
        right = str(item[1]).strip() if len(item) > 1 else ""
        if left or right:
            out.append((left, right))
    return out


def _pattern_columns(data: dict) -> list[tuple[str, list[str]]]:
    """`columns` as `(title, items)`."""
    out: list[tuple[str, list[str]]] = []
    for column in data.get("columns") or []:
        if not isinstance(column, dict):
            continue
        title = str(column.get("title") or "").strip()
        items = [str(i).strip() for i in (column.get("items") or []) if str(i).strip()]
        if title or items:
            out.append((title, items))
    return out


def _has_pattern_words(data: dict, pattern) -> bool:
    """Whether the slide has its shape's field."""
    if pattern is None:
        return False
    if pattern.shape == "pairs":
        return bool(_pattern_items(data))
    if pattern.shape == "columns":
        return bool(_pattern_columns(data))
    return False
