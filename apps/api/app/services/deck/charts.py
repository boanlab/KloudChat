"""Charts from pasted tables and model output."""

from __future__ import annotations

import re
from typing import Any

from app.services.deck.common import log
from app.services.deck.layouts import _MAX_CATEGORIES, _MAX_SERIES, _STRUCTURAL

#: Number-only divider title (`01`, `Part 3`); multi-letter Roman only (I/V/X may be words).
_NUMBER_ONLY = re.compile(r"^\s*(?:part|섹션|section|장)?\s*(?:[0-9]+|[IVX]{2,})\s*[.)]?\s*$", re.I)


def _named_dividers(plan: list[dict[str, str]]) -> list[dict[str, str]]:
    """Drops number-only dividers (renderer draws the number)."""
    return [
        item
        for item in plan
        if item.get("layout") != "section" or not _NUMBER_ONLY.match(item.get("title") or "")
    ]


#: chart category label length: two lines of a category's slot (renderers wrap at spaces)
_CATEGORY_CHARS = 32


def _short_category(label: str) -> str:
    """A category label kept whole: the renderers wrap it at its spaces. Past two lines' room,
    a bracket's aside goes first (its number stays: 퀀텀 2 / 퀀텀 4 tell rows apart), then
    whole trailing words; never a cut inside a word."""
    label = " ".join(label.split())
    if len(label) <= _CATEGORY_CHARS:
        return label
    m = re.match(r"^(?P<head>[^(（]+?)\s?[(（](?P<inner>[^()（）]+)[)）]\s?(?P<tail>.*)$", label)
    if m:
        inner = m.group("inner")
        numbers = re.findall(r"\d+(?:\.\d+)?", inner) if len(inner) <= 12 else []
        kept = f"({','.join(numbers)})" if numbers else ""
        bare = " ".join(f"{m.group('head')}{kept} {m.group('tail')}".split())
        if len(bare) <= _CATEGORY_CHARS:
            return bare
        label = bare
    words = label.split(" ")
    while len(words) > 1 and len(" ".join(words)) > _CATEGORY_CHARS:
        words.pop()
    return " ".join(words)


#: chart unit length: an axis label's room
_UNIT_CHARS = 24


def _chart_unit(unit: str) -> str:
    """A chart's unit whole (「$ per 1,000 docs」); past its room only its first word (「$」),
    never a cut inside it (「$ per 1,」)."""
    unit = " ".join(unit.split())
    if len(unit) <= _UNIT_CHARS:
        return unit
    head = unit.split(" ")[0]
    return head if len(head) <= _UNIT_CHARS else ""


def _clean_chart(value: Any, max_series: int = _MAX_SERIES) -> dict[str, Any] | None:
    """Drawable chart or `None`; series cut to the shortest paired length."""
    if not isinstance(value, dict):
        return None
    kind = str(value.get("kind") or "bar").strip().lower()
    if kind not in ("bar", "line"):
        kind = "bar"
    categories = [_short_category(str(c)) for c in (value.get("categories") or [])]
    categories = [c for c in categories if c][:_MAX_CATEGORIES]

    series: list[dict[str, Any]] = []
    for item in (value.get("series") or [])[:max_series]:
        if not isinstance(item, dict):
            continue
        numbers: list[float] = []
        for raw in item.get("values") or []:
            try:
                numbers.append(float(raw))
            except (TypeError, ValueError):
                break
        if numbers:
            series.append({"name": str(item.get("name") or "").strip()[:16], "values": numbers})
    if not categories or not series:
        return None

    width = min(len(categories), min(len(s["values"]) for s in series))
    if width < 2:
        return None
    # A row of zeros draws nothing: a value the writer did not have (SRTF 0, 0, 0, …).
    drawn = [s for s in series if any(v for v in s["values"][:width])]
    if len(drawn) < len(series):
        log.warning("chart series with only zeros dropped: %s",
                    [s["name"] for s in series if s not in drawn])
    series = drawn
    if not series:
        return None
    return {
        "kind": kind,
        "unit": _chart_unit(str(value.get("unit") or "")),
        "categories": categories[:width],
        "series": [{"name": s["name"], "values": s["values"][:width]} for s in series],
    }


#: what a chart title may name as its measure (「매출 및 영업이익 추이」)
_MEASURES = re.compile(
    r"영업\s?이익률|순이익률|이익률|영업\s?이익|순이익|매출\s?총이익|매출액?|원가율?|비용|예산|점유율|비중"
    r"|성장률|증가율|감소율|전환율|이탈률|만족도|인원|건수|처리량|대기\s?시간|지연|수익률?")


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"[(（][^()（）]*[)）]", "", text or ""))


def chart_title_mismatch(slide: dict) -> bool:
    """Whether a chart slide's title names a measure none of its series or categories plot
    (「매출 및 영업이익 추이」 over a series of 이익률)."""
    chart = slide.get("chart")
    if not isinstance(chart, dict):
        return False
    title = _compact(str(slide.get("title") or ""))
    named = {_compact(m.group(0)) for m in _MEASURES.finditer(title)}
    plotted = [_compact(str(s.get("name") or "")) for s in chart.get("series") or []
               if isinstance(s, dict)] + [_compact(str(c)) for c in chart.get("categories") or []]
    plotted = [p for p in plotted if len(p) >= 2]
    if not named or not plotted:
        return False
    return not any(n in p or p in title for n in named for p in plotted)


#: a category axis of periods (「2026 2분기」, 「3월」, 「2025년」)
_PERIOD = re.compile(r"분기|반기|\d\s?월|\d{4}|Q[1-4]|\d\s?년|주차")


def plotted_title(slide: dict) -> str:
    """A title naming what the chart plots: its series over periods (「이익률 추이」) or by item."""
    chart = slide.get("chart") or {}
    names = [str(s.get("name") or "").strip() for s in chart.get("series") or []
             if isinstance(s, dict) and str(s.get("name") or "").strip()]
    if not names:
        return str(slide.get("title") or "")
    periods = all(_PERIOD.search(str(c)) for c in chart.get("categories") or [])
    return f"{' · '.join(names)} {'추이' if periods else '비교'}"


def _number(cell: str) -> float | None:
    """Table cell as a number (「-3.09」, 「1,590」, 「0.7 V」), or None."""
    match = re.fullmatch(
        r"\s{0,4}([-+−]?\d[\d,]{0,15}(?:\.\d{1,10})?)\s{0,2}[A-Za-z%°Ωμ]{0,6}\s{0,4}", cell
    )
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", "").replace("−", "-"))
    except ValueError:
        return None


def chart_from_material(title: str, material: list[str]) -> dict[str, Any] | None:
    """Chart from the material's best-matching numeric table (cells only); `None` when none fits."""
    title_words = set(re.findall(r"[가-힣A-Za-z]{2,}", title))
    best: tuple[int, dict[str, Any]] | None = None
    for text in material:
        block: list[list[str]] = []
        lines = (text or "").splitlines() + [""]
        for line in lines:
            line = line.strip()
            if line.startswith("|") and line.endswith("|"):
                cells = [c.strip() for c in line.strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    block.append(cells)
                continue
            if len(block) >= 3:
                header, body = block[0], [r for r in block[1:] if len(r) == len(block[0])]
                numeric = [
                    j for j in range(1, len(header))
                    if len(body) >= 2 and all(_number(r[j]) is not None for r in body)
                ]
                if numeric and len(body) >= 2:
                    def overlap(j: int, head: list[str] = header) -> int:
                        return -len(title_words & set(re.findall(r"[가-힣A-Za-z]{2,}", head[j])))

                    named = sorted(numeric, key=overlap)[:_MAX_SERIES]
                    named.sort()
                    unit = re.search(r"[(（]([^()（）]{1,8})[)）]", header[named[0]])
                    first_numeric = all(_number(r[0]) is not None for r in body)
                    chart = _clean_chart({
                        "kind": "line" if first_numeric else "bar",
                        "unit": unit.group(1) if unit else "",
                        "categories": [r[0] for r in body],
                        "series": [
                            {"name": re.sub(r"\s{0,2}[(（][^()（）]*[)）]", "", header[j]),
                             "values": [_number(r[j]) for r in body]}
                            for j in named
                        ],
                    })
                    words = set(re.findall(r"[가-힣A-Za-z]{2,}", " ".join(header)))
                    score = len(title_words & words)
                    if chart and (best is None or score > best[0]):
                        best = (score, chart)
            block = []
    return best[1] if best else None


# --- charts built by code from a pasted table ---------------------------------------------------

#: series a chart read from a table may plot (a model-written chart keeps `_MAX_SERIES`)
_CODE_SERIES = 4
#: a line of prose that has commas, not a comma-separated row: it ends a sentence, or its
#: commas are thousands separators (a row of a pasted CSV has neither)
_PROSE_LINE = re.compile(r"[.。!?]\s*$|(?<![\d,])\d{1,3},\d{3}(?![\d,])")
_TOTAL_HEADER = re.compile(r"^(?:합계|총계|총합|계|total|sum)$", re.I)
_UNIT_LINE = re.compile(r"단위\s?[:：]\s?([^,)）(（]{1,10})")
_OWN_UNIT = re.compile(r"[(（]\s?([^()（）]{1,6})\s?[)）]\s*$")


def _stem_overlap(left: str, right: str) -> bool:
    """Two words share a stem of two characters or more (「분기별」 and 「분기」)."""
    left, right = re.sub(r"\s", "", left), re.sub(r"\s", "", right)
    return len(left) >= 2 and len(right) >= 2 and (left in right or right in left)


def material_tables(texts: list[str]) -> list[dict[str, Any]]:
    """Tables in the material as `{title, unit, header, rows}`: pipe tables and comma-separated
    runs (a pasted CSV), the line above a table as its title. Cells stay text."""
    found: list[dict[str, Any]] = []
    for text in texts:
        lines = (text or "").splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            piped = line.startswith("|") and line.endswith("|")
            commas = line.count(",")
            if not piped and (commas < 2 or _PROSE_LINE.search(line)):
                i += 1
                continue
            mark = line.count("|") if piped else commas
            j = i
            block: list[str] = []
            while j < len(lines):
                cur = lines[j].strip()
                same = (cur.startswith("|") and cur.endswith("|") and cur.count("|") == mark) \
                    if piped else (cur.count(",") == mark and not cur.startswith("|")
                                   and not _PROSE_LINE.search(cur))
                if not same:
                    break
                block.append(cur)
                j += 1
            if len(block) >= 3:
                if piped:
                    rows = [[c.strip() for c in b.strip("|").split("|")] for b in block
                            if not all(re.fullmatch(r":?-{2,}:?", c.strip())
                                       for c in b.strip("|").split("|") if c.strip())]
                else:
                    rows = [[c.strip() for c in b.split(",")] for b in block]
                above = lines[i - 1].strip() if i else ""
                unit = (_UNIT_LINE.search(above)
                        or _UNIT_LINE.search(" ".join(lines[max(0, i - 3):i])))
                found.append({"title": above, "unit": unit.group(1).strip() if unit else "",
                              "header": rows[0], "rows": rows[1:]})
            i = max(j, i + 1)
    return found


def _components(columns: dict[int, list[float | None]], total: int) -> list[int]:
    """Columns whose values add up to `total`'s in every row they are all given (at least two
    such rows), the most columns first; empty when none do."""
    others = [j for j in columns if j != total]
    best: list[int] = []
    for size in range(len(others), 1, -1):
        for combo in _combinations(others, size):
            rows = [r for r in range(len(columns[total]))
                    if columns[total][r] is not None
                    and all(columns[j][r] is not None for j in combo)]
            if len(rows) >= 2 and all(
                    abs(sum(columns[j][r] for j in combo) - columns[total][r]) < 0.5
                    for r in rows):
                return list(combo)
        if best:
            break
    return best


def _combinations(items: list[int], size: int) -> list[tuple[int, ...]]:
    from itertools import combinations

    return list(combinations(items, size))


def code_chart(title: str, material: list[str]) -> dict[str, Any] | None:
    """Chart read by code from a material table for a slide titled `title`; None when none fits.

    Categories: first column. Series: columns naming the title's measure, else the total's parts,
    else every numeric column in the table's unit; never a total or another unit. A gap ends its
    series."""
    words = re.findall(r"[가-힣A-Za-z]{2,}", title or "")
    best: tuple[int, dict[str, Any]] | None = None
    for table in material_tables(material):
        header, rows = table["header"], table["rows"]
        width = len(header)
        rows = [r for r in rows if len(r) == width]
        columns = {j: [_number(r[j]) for r in rows] for j in range(1, width)}
        numeric = [j for j, values in columns.items() if sum(v is not None for v in values) >= 2]
        if len(rows) < 2 or not numeric:
            continue
        totals = [j for j in numeric if _TOTAL_HEADER.match(re.sub(r"\s", "", header[j]))]
        total = totals[0] if totals else None
        if total is None:
            for j in numeric:
                if _components({k: columns[k] for k in numeric}, j):
                    total = j
                    break
        own = {j for j in numeric if _OWN_UNIT.search(header[j])
               and _OWN_UNIT.search(header[j]).group(1).strip() != table["unit"]}
        usable = [j for j in numeric if j != total and j not in own]
        named = [j for j in usable if any(_stem_overlap(w, header[j]) for w in words)]
        if named:
            picked = named
        elif total is not None and (parts := _components(
                {j: columns[j] for j in numeric}, total)):
            picked = [j for j in parts if j in usable]
        else:
            picked = []
        categories_in = [r[0] for r in rows]
        score = sum(any(_stem_overlap(w, h) for h in [*header, table["title"], *categories_in])
                    for w in words)
        if not picked or score == 0:
            continue
        picked = picked[:_CODE_SERIES]
        unit = table["unit"] or ""
        if not unit and (m := _OWN_UNIT.search(header[picked[0]])):
            unit = m.group(1)
        chart = _clean_chart({
            "kind": "line" if all(re.search(r"분기|월|\d{4}|Q[1-4]|주차", c) for c in categories_in
                                  if c) else "bar",
            "unit": unit,
            "categories": [r[0] for r in rows if r[0]],
            "series": [{"name": re.sub(r"\s{0,2}[(（][^()（）]*[)）]\s*$", "", header[j]),
                        "values": [v if v is not None else None for v in columns[j]]}
                       for j in picked],
        }, _CODE_SERIES)
        if chart and (best is None or score > best[0]):
            best = (score, chart)
    return best[1] if best else None


def place_code_charts(slides: list[dict[str, Any]], request: str,
                      material: list[str]) -> list[int]:
    """The charts of a deck, from the material's tables: a chart slide's figures are replaced by
    the table's, and a requested chart with none drawn turns the slide whose title shares the most
    stems with that table into one. Indices of slides changed."""
    changed: list[int] = []
    for index, slide in enumerate(slides):
        if slide.get("layout") != "chart":
            continue
        drawn = code_chart(str(slide.get("title") or ""), material)
        if drawn and drawn != slide.get("chart"):
            slide["chart"] = drawn
            changed.append(index)
    if changed or any(s.get("layout") == "chart" for s in slides):
        return changed
    if not _CHART_WORDS.search(request or ""):
        return changed
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for index, slide in enumerate(slides):
        if str(slide.get("layout")) in _STRUCTURAL or index == 0:
            continue
        title = str(slide.get("title") or "")
        drawn = code_chart(title, material)
        if drawn:
            hits = sum(_stem_overlap(w, t) for w in re.findall(r"[가-힣A-Za-z]{2,}", title)
                       for t in re.findall(r"[가-힣A-Za-z]{2,}", request))
            scored.append((hits, -index, {"index": index, "chart": drawn}))
    if scored:
        pick = max(scored, key=lambda x: (x[0], x[1]))[2]
        slide = slides[pick["index"]]
        for key in ("bullets", "body", "rows", "metrics", "bands", "steps", "cards", "timeline"):
            slide.pop(key, None)
        slide["layout"], slide["chart"] = "chart", pick["chart"]
        changed.append(pick["index"])
    return changed


#: a speaker-note sentence about a chart the slide no longer has
_CHART_WORDS = re.compile(r"차트|그래프|chart|graph", re.I)
