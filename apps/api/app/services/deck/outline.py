"""The outline a deck is written from."""

from __future__ import annotations

import re
from typing import Any

from app.services.deck.calls import _json_object
from app.services.deck.charts import _clean_chart, chart_from_material
from app.services.deck.cleanup import _bullets_from_notes
from app.services.deck.counts import _MAX_SLIDES
from app.services.deck.facts import _moment_in_request, _unrequested_quantity
from app.services.deck.layouts import _LAYOUTS, _STRUCTURAL
from app.services.deck.notes import _numbers_come_from
from app.services.deck.prompts import _DRAFT_CONTENT


def _split_deck_draft(
    text: str, slides: list[dict[str, Any]], facts: set[str], request_text: str = ""
) -> dict[int, dict[str, Any]]:
    """`{index: data}` matched by position then title; missing indices filled per slide."""
    data = _json_object(text)
    rows = data.get("slides") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return {}

    def key(t: Any) -> str:
        return re.sub(r"[\s:：.]+", "", str(t or "")).lower()

    by_title = {key(r.get("title")): r for r in rows if isinstance(r, dict)}
    out: dict[int, dict[str, Any]] = {}
    seen_bullets: list[list[str]] = []
    for index, slide in enumerate(slides):
        row = rows[index] if index < len(rows) and isinstance(rows[index], dict) else None
        if row is None or key(row.get("title")) != key(slide["title"]):
            row = by_title.get(key(slide["title"]), row)
        if not isinstance(row, dict):
            continue
        # copied bullets: left to per-slide pass
        bullets = [str(b).strip() for b in (row.get("bullets") or []) if str(b).strip()]
        if bullets and any(bullets == earlier for earlier in seen_bullets):
            continue
        if bullets:
            seen_bullets.append(bullets)
        # unrequested numbers in metrics/chart → bullets
        metric_rows = [m for m in (row.get("metrics") or []) if isinstance(m, list) and m]
        if row.get("metrics") and not _numbers_come_from([str(v) for v, *_ in metric_rows], facts):
            row = {k: v for k, v in row.items() if k != "metrics"}
            row["layout"] = "bullets"
        elif row.get("metrics") and len(metric_rows) == 1:
            row = {**row, "layout": "big-number"}
        if isinstance(row.get("chart"), dict) and not _numbers_come_from(
            [
                str(v)
                for series in (row["chart"].get("series") or [])
                if isinstance(series, dict)
                for v in (series.get("values") or [])
            ],
            facts,
        ):
            row = {k: v for k, v in row.items() if k != "chart"}
            row["layout"] = "bullets"
        # drop unrequested-quantity bullets when ≥ 2 remain
        if request_text and isinstance(row.get("bullets"), list):
            sure_bullets = [
                b for b in row["bullets"] if not _unrequested_quantity(str(b), request_text)
            ]
            if 2 <= len(sure_bullets) < len(row["bullets"]):
                row = {**row, "bullets": sure_bullets}
        # < 2 requested moments → bullets
        if isinstance(row.get("timeline"), list):
            steps = [t for t in row["timeline"] if isinstance(t, list) and t]
            sure = [t for t in steps if _moment_in_request(str(t[0]), request_text)]
            if len(sure) < 2:
                row = {k: v for k, v in row.items() if k != "timeline"}
                row["bullets"] = [f"{t[0]} – {t[1]}" if len(t) > 1 else str(t[0]) for t in steps]
                row["layout"] = "bullets"
            elif len(sure) < len(steps):
                row = {**row, "timeline": sure}
        # dropped/missing chart → material's own table, if any
        if slide["layout"] == "chart" and not _clean_chart(row.get("chart")):
            drawn = chart_from_material(str(slide.get("title") or ""), [request_text])
            if drawn:
                row = {**row, "layout": "chart", "chart": drawn}
        # draft may change a non-structural layout
        wanted = str(row.get("layout") or "")
        if (
            wanted
            and slide["layout"] not in _STRUCTURAL
            and wanted in _LAYOUTS
            and wanted not in _STRUCTURAL
        ):
            slide["layout"] = wanted
        if slide["layout"] not in _STRUCTURAL and not any(row.get(k) for k in _DRAFT_CONTENT):
            # emptied by validation: notes as bullets (second pass may also fail)
            if slide["layout"] in ("chart", "metrics", "big-number"):
                slide["layout"] = "bullets"
            if bullets := _bullets_from_notes(row.get("notes")):
                row = {**row, "layout": "bullets", "bullets": bullets}
                out[index] = row
            continue
        if slide["layout"] in _STRUCTURAL or any(row.get(k) for k in _DRAFT_CONTENT):
            out[index] = row
    return out


_LEAKED_PLANNING = re.compile(
    r"^(?:slides?|first slide|layout|note|rule)s?\s*[:(]|\(integrating\b|\bis fine\)|"
    r"^\"?(?:chart|metrics|bullets|table)\"?\s+(?:and|only|if)\b|\d+\s*to\s*\d+\.|"
    r"^(?:slide|장|부분)\s*\d+\s*[:.]",
    re.I,
)


def sane_outline(plan: list[dict], request: str) -> bool:
    """Rejects leaked reasoning, repeated sections, or English plans for Korean requests."""
    titles = [" ".join(str(item.get("title") or "").split()) for item in plan]
    if not titles:
        return False
    if any(_LEAKED_PLANNING.search(t) for t in titles):
        return False
    lowered = [t.lower() for t in titles if t]
    if len(lowered) - len(set(lowered)) >= 2:
        return False
    # the request as asked, not conditions the code added in Korean (「장수는 3장으로 맞춘다」)
    asked = (request or "").split("\n\n덧붙인 조건:", 1)[0]
    if re.search(r"[가-힣]", asked or request or ""):
        korean = sum(1 for t in titles if re.search(r"[가-힣]", t))
        if len(titles) >= 3 and korean * 2 < len(titles):
            return False
    return True


def _parse_outline(text: str) -> tuple[str, str, list[dict[str, str]]]:
    """`(title, subtitle, plan)` of `{title, layout}`; salvages truncated JSON and plain lists."""
    data = _json_object(text)
    title = str(data.get("title") or "").strip()
    subtitle = str(data.get("subtitle") or "").strip()

    raw_slides = data.get("slides")
    plan: list[dict[str, str]] = []
    if isinstance(raw_slides, list):
        for item in raw_slides:
            if isinstance(item, dict):
                heading = str(item.get("title") or "").strip()
                layout = str(item.get("layout") or "bullets").strip().lower()
            else:
                heading, layout = str(item).strip(), "bullets"
            if not heading:
                continue
            plan.append({"title": heading, "layout": layout if layout in _LAYOUTS else "bullets"})

    if not plan:
        # truncated JSON: objects before the cut intact
        for match in re.finditer(r"\{[^{}]*?\}", text):
            item = re.search(r'"title"\s*:\s*"([^"]+)"', match.group(0))
            if not item:
                continue
            layout_match = re.search(r'"layout"\s*:\s*"([^"]+)"', match.group(0))
            layout = (layout_match.group(1) if layout_match else "bullets").strip().lower()
            plan.append(
                {
                    "title": item.group(1).strip(),
                    "layout": layout if layout in _LAYOUTS else "bullets",
                }
            )
        if plan and not title:
            # document title precedes the slide array
            title = plan[0]["title"]

    if not plan:
        # plain bullet/numbered lines
        for line in text.splitlines():
            if re.match(r"^\s*(?:[-*+]|\d+[.)])\s+\S", line):
                heading = re.sub(r"^\s*(?:[-*+]|\d+[.)](?!\d))\s*", "", line).strip(" #").strip()
                if heading:
                    plan.append({"title": heading, "layout": "bullets"})

    plan = plan[:_MAX_SLIDES]
    if plan:
        # export and preview expect slide one as cover
        plan[0]["layout"] = "title"
        if not title:
            title = plan[0]["title"]
        else:
            plan[0]["title"] = title
    return title, subtitle, plan


_TITLE_LABELS = ("발표\\s{0,2}제목", "논문\\s{0,2}제목", "제목", "title")
_AUTHOR_LABELS = ("저자", "발표자", "발표\\s{0,2}자", "연구자", "authors?", "presenter")


def _given_line(request: str, labels: tuple[str, ...]) -> str:
    """Value of a 「제목: …」 line in the request, or `""`."""
    label = "|".join(labels)
    pattern = re.compile(
        rf"^[ \t]{{0,4}}[-*•]?[ \t]{{0,2}}(?:{label})[ \t]{{0,2}}[:：][ \t]{{0,2}}"
        r"(?P<v>\S[^\n]{0,200})$", re.I | re.M)
    m = pattern.search(request or "")
    return m.group("v").strip().strip("「」\"'") if m else ""


def given_cover(request: str, title: str, subtitle: str) -> tuple[str, str]:
    """`(title, subtitle)` from the request's 「제목:」 and 「저자:」, verbatim."""
    given_title = _given_line(request, _TITLE_LABELS)
    authors = _given_line(request, _AUTHOR_LABELS)
    if given_title:
        title = given_title
    if authors and authors not in (subtitle or ""):
        subtitle = authors
    return title, subtitle
