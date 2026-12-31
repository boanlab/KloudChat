"""How many slides are asked for."""

from __future__ import annotations

import re

from app.services import outline as plan_rules

#: Default minimum; explicit short requests keep their count.
_MIN_SLIDES = 5
_MAX_SLIDES = 50

#: Upper bound when no count was asked for.
_DEFAULT_MAX = 12


#: what a deck's size is counted in; English asks say 「a 6-slide deck」 or 「6 slides」
_SLIDE_UNITS = ("슬라이드", "페이지", "장", "쪽", "-slide", " slides", "slides")


def requested_slides(request: str) -> int | None:
    """Explicit total; may be under the default five."""
    return plan_rules.requested_count(
        request, _SLIDE_UNITS, maximum=_MAX_SLIDES
    )


def slide_range(request: str) -> tuple[int, int] | None:
    """Stated slide range (「8~10장」) when no exact total."""
    if requested_slides(request):
        return None
    return plan_rules.requested_range(
        request, _SLIDE_UNITS, maximum=_MAX_SLIDES
    )


def about_slides(request: str) -> int | None:
    """The number an approximate count states (「5장 정도」 → 5): the outline aims at it."""
    return plan_rules.approximate_count(
        request, _SLIDE_UNITS, maximum=_MAX_SLIDES
    )


def count_note(request: str, written: int, *, english: bool = False) -> str:
    """A sentence when the deck's slide count is not the one asked: 「요청하신 6장과 달리
    8장입니다.」; `` when it is, or none was asked."""
    wanted = requested_slides(request) or about_slides(request)
    if not wanted or written == wanted:
        return ""
    if not requested_slides(request) and abs(written - wanted) <= 1:
        # 「5장 정도」 met within one
        return ""
    if (span := slide_range(request)) and span[0] <= written <= span[1]:
        # 「10장 안팎」 (8~12) met anywhere inside it
        return ""
    if english:
        return (f"You asked for {wanted} slides; this deck has {written}. Tell me which "
                "slides to add or remove.")
    return (f"요청하신 {wanted}장과 달리 {written}장입니다. 추가하거나 삭제할 슬라이드를 알려 "
            "주시면 조정하겠습니다.")


def slides_for_minutes(request: str) -> int | None:
    """Fewest slides for the stated talk length (~1 per 2 min, capped); `None` if unstated."""
    match = re.search(r"(\d{1,3})\s*분(?!기|류|석|산|리|야|할|량|배|담|위|과)", request)
    if not match:
        return None
    minutes = int(match.group(1))
    if minutes < 4:
        return None
    return max(_MIN_SLIDES, min(minutes // 2, _DEFAULT_MAX))


def fit_count(plan: list[dict], wanted: int) -> list[dict]:
    """Trims dividers then agenda to the asked count; content never dropped."""
    if len(plan) <= wanted:
        return plan
    out = list(plan)
    for layout in ("section", "agenda"):
        while len(out) > wanted:
            idx = next((i for i, item in enumerate(out) if item.get("layout") == layout), None)
            if idx is None:
                break
            del out[idx]
    return out if len(out) == wanted else plan


def merge_to_count(plan: list[dict], wanted: int) -> list[dict]:
    """Dividers and agenda dropped, then adjacent content slides merged, shortest pair first
    (the last slide, often the ask, last), until the plan is `wanted` long; cover kept.
    Too few content slides: unchanged."""
    out = list(plan)
    for layout in ("section", "agenda"):
        while len(out) > wanted:
            idx = next((i for i, item in enumerate(out) if item.get("layout") == layout), None)
            if idx is None:
                break
            del out[idx]
    while len(out) > wanted:
        pairs = [i for i in range(1, len(out) - 1)
                 if all(out[j].get("layout") not in ("title", "closing") for j in (i, i + 1))]
        if not pairs:
            return plan
        i = min(pairs, key=lambda i: (i + 1 == len(out) - 1,
                                      len(str(out[i].get("title") or ""))
                                      + len(str(out[i + 1].get("title") or ""))))
        first, second = out[i], out[i + 1]
        layout = first.get("layout") if first.get("layout") == second.get("layout") else "bullets"
        out[i:i + 2] = [{"title": f"{first.get('title') or ''} · {second.get('title') or ''}",
                         "layout": layout}]
    return out
