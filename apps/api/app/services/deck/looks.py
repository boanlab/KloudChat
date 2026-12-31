"""Themes, styles and accents."""

from __future__ import annotations

import re

from app.services import design

#: Default accent, stored on every slide.
_ACCENT = "#5b5bd6"

#: Only when no design system fixes the accent.
_THEME_RULE = """- theme is one colour name that suits the topic. Pick only from:
  {themes}
- style is the impression that suits the occasion where this deck is read. Pick exactly one
  of seven:
  · 편집형 — occasions for reading and judging: reports, reviews, plans. Lines and wide margins.
  · 포스터형 — occasions that must catch the eye first: promotion, info sessions, showcases.
    Strong colour fields.
  · 미니멀 — occasions where restraint is courtesy: academic talks, examinations. Pale colours
    and small titles.
  · 다크 — occasions watched on a darkened screen: technology, products, demos. A dark ground
    with a glowing accent.
  · 분할형 — business reports, proposals, institutional talks. A colour field on the left, large
    numbers, boxes drawn in line.
  · 따뜻한 — education, culture, welfare, everyday topics. A cream paper ground and rounded boxes.
  · 흑백 — design, architecture, research, exhibitions. Black lines and large titles; no colour.
  If the request states an impression, follow it; otherwise pick from the topic. The same topic
  on a different occasion is a different impression — do not always fall back to 편집형.
- For this request, theme "{theme}" and style "{style}" fit. Use both as given unless the
  request names another colour or impression.
"""

#: Stored `visualStyle` → prompt label (outline suggestion).
_STYLE_LABELS = {
    "editorial": "편집형",
    "poster": "포스터형",
    "minimal": "미니멀",
    "dark": "다크",
    "split": "분할형",
    "warm": "따뜻한",
    "mono": "흑백",
    "pastel": "파스텔",
    "forest": "숲",
    "slate": "강철",
    "paper": "학술",
}

#: (accent names, topic words); first topic wins, colour picked by request digest.
_TOPIC_THEMES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("남색", "먹", "청록"), ("보안", "금융", "법", "정책", "경영진", "이사회", "투자", "은행")),
    (
        ("파랑", "청록", "남색", "자주"),
        (
            "기술",
            "시스템",
            "소프트웨어",
            "개발",
            "데이터",
            "인공지능",
            "ai",
            "클라우드",
            "네트워크",
        ),
    ),
    (("초록", "청록"), ("환경", "에너지", "농업", "생태", "탄소", "지속가능", "친환경")),
    (("청록", "초록", "파랑"), ("의료", "건강", "병원", "바이오", "제약", "간호")),
    (
        ("주황", "초록", "자주"),
        ("교육", "수업", "강의", "학생", "청소년", "학습", "온보딩", "입사"),
    ),
    (("자주", "빨강", "주황"), ("문화", "예술", "디자인", "패션", "공연", "미디어")),
    (("빨강", "주황", "자주"), ("홍보", "행사", "축제", "캠페인", "모집", "마케팅", "소개")),
)
#: No-topic rotation; app purple excluded (deck ≠ app chrome).
_ROTATION = ("파랑", "청록", "남색", "초록", "주황", "자주")


def suggest_look(request: str) -> tuple[str, str]:
    """`(theme name, style label)` default for the outline (venue → style, subject → colour)."""
    style = design.visual_style_for(request)
    if style == "editorial":
        style = design.venue_style_for(request) or "editorial"
    return topic_theme(request), _STYLE_LABELS[style]


def topic_theme(request: str) -> str:
    """Colour name for the request: subject colour by digest (stable per request), else rotation."""
    text = (request or "").lower()
    digest = sum(ord(ch) for ch in re.sub(r"\s+", "", text)[:200])
    for names, words in _TOPIC_THEMES:
        if any(w in text for w in words):
            return names[digest % len(names)]
    return _ROTATION[digest % len(_ROTATION)]


def topic_accent(request: str) -> str:
    """Hex accent for `topic_theme`."""
    return _THEMES.get(topic_theme(request), _THEMES["파랑"])


#: Prompt label → stored `visualStyle`.
_STYLES = {
    "편집형": "editorial",
    "포스터형": "poster",
    "미니멀": "minimal",
    "다크": "dark",
    "분할형": "split",
    "따뜻한": "warm",
    "흑백": "mono",
    "파스텔": "pastel",
    "숲": "forest",
    "강철": "slate",
    "학술": "paper",
}

#: Accent palette by name; each carries white text.
_THEMES = {
    "보라": "#5b5bd6",
    "파랑": "#1f6feb",
    "청록": "#0f766e",
    "초록": "#15803d",
    "주황": "#c2410c",
    "빨강": "#b91c1c",
    "자주": "#a21caf",
    "남색": "#1e3a8a",
    "먹": "#334155",
}


def _theme_style(text: str) -> str:
    """Outline's `style` or `""` (regex: survives salvage)."""
    match = re.search(r'"style"\s*:\s*"([^"]+)"', text)
    return _STYLES.get((match.group(1).strip() if match else ""), "")


def _theme_accent(text: str, default: str = _ACCENT) -> str:
    """Outline's accent or `default` (regex: survives salvage)."""
    match = re.search(r'"theme"\s*:\s*"([^"]+)"', text)
    return _THEMES.get((match.group(1).strip() if match else ""), default)
