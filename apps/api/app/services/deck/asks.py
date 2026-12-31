"""What a change to one slide asks for."""

from __future__ import annotations

import re

from app.services import revise, slide_patterns
from app.services.deck.charts import _CHART_WORDS
from app.services.deck.fields import (
    _CONTENT_FIELDS,
    _PAIRED,
    _clean_pairs,
    _clean_rows,
    has_content,
)
from app.services.deck.fit import auto_fit
from app.services.deck.layouts import _HEAD_LINE, _LAYOUT_WORDS, requested_layout
from app.services.deck.losses import (
    _NOT_SHOWN,
    _chart_value,
    _strings,
    chart_of,
    lost_figures,
    picture_of,
)

#: layouts whose screen a Gantt table replaces without losing a point
_NUMBERS_LAYOUTS = ("metrics", "big-number", "table", "chart")



def shown_layout(slide: dict) -> str:
    """The shape the renderers draw a slide as: their order of fields, not its `layout` name
    (a table whose old tiles stayed is drawn as tiles)."""
    layout = str(slide.get("layout") or "bullets")
    pattern = slide_patterns.BY_NAME.get(layout)
    if pattern is not None and has_content(slide):
        return layout
    if layout in _PAIRED and slide.get(layout):
        return layout
    if isinstance(slide.get("chart"), dict) and slide["chart"].get("series"):
        return layout if layout.startswith("chart") else "chart"
    if slide.get("metrics"):
        return "big-number" if layout == "big-number" else "metrics"
    if slide.get("rows"):
        return "table"
    return layout if layout not in _NUMBERS_LAYOUTS else "bullets"


#: what an unmet shape is called in the reply
_SHAPE_WORDS = {"table": "표", "chart": "차트", "metrics": "지표", "big-number": "큰 숫자",
                "bullets": "글머리표", "timeline": "연표", "steps": "단계", "cards": "카드",
                "numbered": "번호 목록"}
#: drawn shapes that show an asked one (a numbered list is a list)
_SHOWS = {"bullets": {"numbered", "checklist", "takeaways", "objectives"},
          "numbered": {"steps", "process"}}


def unmet_asks(slide: dict, words: str) -> list[str]:
    """What `words` asked of a slide that the slide as drawn does not show."""
    out = []
    asked = requested_layout(words)
    drawn = shown_layout(slide)
    if asked and drawn != asked and drawn not in _SHOWS.get(asked, ()) and not (
            asked == "chart" and drawn.startswith("chart")):
        shape = _SHAPE_WORDS.get(asked, asked)
        out.append(f"{shape}{revise._particle(shape, '으로', '로')} 바꾸기")
    if revise.removes_picture(words) and picture_of(slide):
        out.append("이미지 제거")
    if revise.removes_chart(words) and chart_of(slide):
        out.append("차트 제거")
    return out


#: words an ask for another shape is made of, beside the shape and the slide it names
_FORM_WORD = re.compile(
    r"(?:바꾸|바꿔|바꿀|바꾼|만들|만드|만든|보여|정리|고쳐|고치|변경|전환|해|하|주|줘|줄|수|있|좀|"
    r"다시|이|그|을|를|은|는|가|로|으로|형태|형식|모양|식|슬라이드|장|번째|게|요|래|까|"
    r"할|돼|되|싶)[가-힣]{0,6}|can|could|would|will|you|please|pls|make|turn|change|convert|"
    r"show|shows|redo|recast|rewrite|reformat|present|display|put|it|its|this|that|so|as|"
    r"a|an|the|into|in|to|of|slide|slides|instead|format|form|layout|shape|me|just|now|"
    r"again|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|one|same|"
    r"[a-z]{1,2}", re.I)
#: the slide an ask names: 「4장」, 「slide 4」, 「4번째 장」
_SLIDE_NAMED = re.compile(r"\d{1,3}\s?(?:번째\s?)?(?:장|슬라이드)|\bslide\s{0,3}\d{1,3}\b"
                          r"|#\d{1,3}", re.I)


def form_only(text: str) -> bool:
    """Whether `text` asks only for another shape (「4장을 번호 목록으로 바꿔줘」, 「Can you make
    slide 3 a table?」), no new content (「… the three routing rules as a numbered list」)."""
    if not requested_layout(text):
        return False
    rest = _SLIDE_NAMED.sub(" ", text[:400])
    for pattern, _layout in _LAYOUT_WORDS:
        rest = re.sub(pattern, " ", rest, flags=re.I)
    return all(_FORM_WORD.fullmatch(w) for w in re.findall(r"[가-힣]+|[A-Za-z]+", rest))


#: separators of a bullet's fields, most telling first
_FIELD_SEPARATORS = (" | ", " – ", " — ", " - ", "; ")
#: two values set side by side in one field: 「$4 vs $38」
_VERSUS = re.compile(r"\s(?:vs\.?|versus|대)\s", re.I)


def _bullet_points(slide: dict) -> list[str]:
    return [" ".join(str(b).split()) for b in slide.get("bullets") or [] if str(b).strip()]


def _bullet_grid(bullets: list[str]) -> tuple[list[list[str]], list[str]] | None:
    """`(rows, left over)`: bullets whose fields line up (「Local 27B – $4 – 9s」, 「Cost: $4
    vs $38」), one bullet that does not left over; None when they do not line up."""
    for split in (*(lambda b, sep=sep: b.split(sep) for sep in _FIELD_SEPARATORS),
                  lambda b: [m.group("head"), *_VERSUS.split(m.group("body"))]
                  if (m := _HEAD_LINE.match(b)) else [b]):
        fields = [[f.strip() for f in split(b)] for b in bullets]
        widths = [len(f) for f in fields if len(f) >= 2]
        if not widths:
            continue
        width = max(set(widths), key=widths.count)
        lined = [f for f in fields if len(f) == width and all(f)]
        rest = [b for b, f in zip(bullets, fields, strict=True) if not (len(f) == width and all(f))]
        if len(lined) >= 2 and len(rest) <= 1:
            return lined, rest
    return None


#: a cell that is a value: 「$4」, 「9s」, 「82%」, 「114억」
_VALUE_CELL = re.compile(r"[$€₩£]?\s?\d[\d,.]{0,12}\s?[^\s\d]{0,4}")


def _own_grid(slide: dict, english: bool, *, unnamed: bool
              ) -> tuple[list[list[str]], list[str]] | None:
    """The slide's own content as table rows, header first, and points left over; None when
    it has no fields to set side by side, or columns no line names unless `unnamed`."""
    item, detail = ("Item", "Detail") if english else ("항목", "내용")
    if chart_of(slide):
        chart = slide["chart"]
        unit = str(chart.get("unit") or "")
        series = [s for s in chart.get("series") or [] if isinstance(s, dict)]
        head = [item, *(f"{s.get('name') or ''}{f' ({unit})' if unit else ''}".strip()
                        for s in series)]
        rows = []
        for i, category in enumerate(chart.get("categories") or []):
            values = [(s.get("values") or [])[i] if i < len(s.get("values") or []) else None
                      for s in series]
            rows.append([str(category), *("" if v is None else _chart_value(v, "")
                                          for v in values)])
        return [head, *rows], []
    if slide.get("metrics"):
        return [[item, detail], *[[str(m[1]), str(m[0])] for m in slide["metrics"]]], []
    if isinstance(slide.get("items"), list) and slide["items"]:
        return [[item, detail], *[[str(p[0]), str(p[1]) if len(p) > 1 else ""]
                                  for p in slide["items"] if isinstance(p, list) and p]], []
    found = _bullet_grid(_bullet_points(slide))
    if found is None:
        return None
    rows, rest = found
    width = len(rows[0])
    if not any(_VALUE_CELL.fullmatch(c) for c in rows[0]) and all(
            any(_VALUE_CELL.fullmatch(c) for c in r) for r in rows[1:]):
        return rows, rest  # the first line names the columns
    if width > 2 and not unnamed:
        return None  # the value columns would have no names
    return [[item, *([detail] if width == 2 else [""] * (width - 1))], *rows], rest


def _own_pairs(slide: dict) -> list[list[str]]:
    """The slide's own content as `[point, detail]` items: a chart's points, a table's rows,
    metrics, pattern items or bullets."""
    if chart_of(slide):
        chart = slide["chart"]
        unit = str(chart.get("unit") or "")
        series = [s for s in chart.get("series") or [] if isinstance(s, dict)]
        out = []
        for i, category in enumerate(chart.get("categories") or []):
            said = [(str(s.get("name") or ""), (s.get("values") or [])[i]) for s in series
                    if i < len(s.get("values") or []) and (s.get("values") or [])[i] is not None]
            if said:
                out.append([str(category), ", ".join(
                    f"{name} {_chart_value(value, unit)}".strip() if len(series) > 1
                    else _chart_value(value, unit) for name, value in said)])
        return out
    rows = [r for r in slide.get("rows") or [] if isinstance(r, list) and r]
    if len(rows) >= 2:
        head = [str(c).strip() for c in rows[0]]
        return [[str(r[0]), ", ".join(f"{h}: {c}" if h else str(c) for h, c in zip(
            head[1:], map(str, r[1:]), strict=False) if str(c).strip())] for r in rows[1:]]
    if slide.get("metrics"):
        return [[str(m[1]), str(m[0])] for m in slide["metrics"]]
    if isinstance(slide.get("items"), list):
        return [[str(p[0]), str(p[1]) if len(p) > 1 else ""] for p in slide["items"]
                if isinstance(p, list) and p]
    out = []
    for bullet in _bullet_points(slide):
        if m := _HEAD_LINE.match(bullet):
            out.append([m.group("head").strip(), m.group("body").strip()])
        elif len(dashed := bullet.split(" – ", 1)) == 2:
            out.append([dashed[0].strip().rstrip("."), dashed[1].strip()])
        else:
            out.append([bullet, ""])
    return out


def _listed(name: str, pairs: list[list[str]]) -> list[list[str]] | None:
    """`pairs` as the pattern's items with nothing cut: a point too long for its side starts
    its detail; None when an item would lose words or the count does not fit."""
    pattern = slide_patterns.BY_NAME[name]
    if not 2 <= len(pairs) <= pattern.count[1]:
        return None
    out = []
    for point, detail in pairs:
        if slide_patterns.fit(point, pattern.left_max) != point:
            head = _outside_brackets(slide_patterns.fit(point, pattern.left_max))
            if not head:
                return None
            rest = point[len(head):].strip(" ,;:–—-")
            # a bracket moved whole reads as the detail's aside: 「9.6억 (이익률 7.5%, …)」
            point, detail = head, (f"{detail} {rest}" if rest[:1] in _OPENERS
                                   else f"{rest} — {detail}") if detail else rest
        out.append([point, detail])
    items = slide_patterns.clean_pairs(name, out)
    return items if items == out else None


#: brackets a point's cut may not fall inside, opener to closer
_BRACKETS = {"(": ")", "[": "]", "「": "」", "『": "』", "“": "”", "（": "）"}
_OPENERS = tuple(_BRACKETS)


def _outside_brackets(head: str) -> str:
    """`head` cut back before the first bracket it opens and does not close (「영업이익 (이익률
    7.5%, 전분기」 → 「영업이익」)."""
    stack: list[int] = []
    for i, ch in enumerate(head):
        if ch in _BRACKETS:
            stack.append(i)
        elif stack and ch == _BRACKETS[head[stack[-1]]]:
            stack.pop()
    return head[:stack[0]].rstrip(" ,;:–—-") if stack else head


#: list patterns a slide's own points go into one to one
_LIST_LAYOUTS = frozenset(
    p.name for p in slide_patterns.PATTERNS
    if p.shape == "pairs" and p.render == "list" and p.params.get("marker") in (
        "check", "target", "number", "star"))


def reshaped(slide: dict, layout: str, *, unnamed: bool = False) -> dict | None:
    """`slide` in `layout` from its own content by code (a change of form, nothing rewritten):
    aligned bullets, a chart, metrics or items as a table; a chart's points, a table's rows or
    bullets as a numbered list. Title and figures kept; None when the content does not fit that
    shape whole. A table whose value columns no line names is made only when `unnamed`."""
    english = not re.search(r"[가-힣]", " ".join(_strings(
        {k: v for k, v in slide.items() if k not in _NOT_SHOWN})))
    out = {k: v for k, v in slide.items()
           if k not in (*_CONTENT_FIELDS, "factCheck", "textScale")}
    rest: list[str] = []
    if layout == "table":
        grid = _own_grid(slide, english, unnamed=unnamed)
        if grid is None:
            return None
        rows, rest = grid
        cleaned, width = _clean_rows(rows), max(len(r) for r in rows)
        if not cleaned or cleaned != [r + [""] * (width - len(r)) for r in rows]:
            return None  # a cell cut, a column or row over the slide's room
        out["rows"] = cleaned
    elif layout in _LIST_LAYOUTS:
        items = _listed(layout, _own_pairs(slide))
        if items is None:
            return None
        out["items"] = items
    else:
        return None
    out["layout"] = layout
    notes = str(slide.get("notes") or "")
    if chart_of(slide) and _CHART_WORDS.search(notes):
        notes = " ".join(s for s in re.split(r"(?<=[.!?。])\s+", notes)
                         if s.strip() and not _CHART_WORDS.search(s))
    if rest:
        # a point outside the table's fields: said, not shown
        said = " ".join(p if re.search(r"[.!?]$", p) else f"{p}." for p in rest)
        notes = f"{said} {notes}".strip()[:800]
    out["notes"] = notes
    if lost_figures(slide, out):
        return None
    return auto_fit(out)


#: an item count asked of a slide: 「항목을 하나로」, 「두 개로」, 「two bullets」
_ITEMS_ASK = re.compile(
    r"(?P<n>하나|한\s?개|두\s?개|세\s?개|네\s?개|\d{1,2}\s?개)\s?(?:의\s?)?(?:항목|요점|글머리)?\s?"
    r"(?:로|으로)\s?(?:줄|합|묶|정리|나눠|나누|분리|쪼개|만들|해|(?=[\s.!~]{0,3}$))"
    r"|\b(?P<m>one|two|three|four|\d{1,2})\s{1,3}(?:items?|points?|bullets?)\b"
    # 「Merge the items on slide 4 into one」
    r"|\binto\s{1,3}(?P<k>one|two|three|four|a\s{1,3}single)\b", re.I)
_ITEM_WORDS = {"하나": 1, "한개": 1, "두개": 2, "세개": 3, "네개": 4,
               "one": 1, "two": 2, "three": 3, "four": 4}


def items_asked(text: str) -> int:
    """Items the ask leaves a slide with (「9장 항목을 하나로 줄여줘」 → 1), else 0."""
    m = _ITEMS_ASK.search(text or "")
    if not m:
        return 0
    if (k := (m.group("k") or "").lower()).startswith("a"):
        return 1
    word = re.sub(r"\s|개", "", m.group("n") or m.group("m") or k).lower() or "x"
    if word.isdigit():
        return int(word)
    return _ITEM_WORDS.get(word, _ITEM_WORDS.get(word + "개", 0))


def _points(slide: dict) -> list[str]:
    """The slide's items as lines: bullets, pattern items (「head: detail」), metrics."""
    if slide.get("bullets"):
        return _bullet_points(slide)
    if isinstance(slide.get("items"), list) and slide["items"]:
        return [": ".join(str(c) for c in p if str(c).strip()) for p in slide["items"]
                if isinstance(p, list) and p]
    return [f"{m[1]} {m[0]}" for m in slide.get("metrics") or [] if len(m) > 1]


def points_of(slide: dict) -> list[str]:
    """The slide's items as lines (bullets, pattern items, metrics)."""
    return _points(slide)


def joined_items(slide: dict, count: int) -> dict | None:
    """`slide` with its items joined or split into `count` (「2장 항목을 하나로 합쳐줘」,
    「3장 항목을 두 개로 나눠줘」): every point kept, nothing rewritten; None when it has that
    many already or its points do not come apart into that many."""
    paired = _paired_of(slide)
    if paired and count and not slide.get("bullets"):
        return _regrouped(slide, paired, count)
    rest = {k: v for k, v in slide.items() if k not in ("bullets", "items", "metrics")}
    points = _points(slide)
    if count and 0 < len(points) < count:
        return _split_points(rest, points, count)
    if count and len(points) > count and chart_of(slide) and not slide.get("rows"):
        # the chart is not one of the items: the points beside it joined, the chart kept
        return _joined_points(rest, points, count)
    return merged_points(slide, rest, count)


#: where one joined point ends and the next begins: 「매출 128억 · 영업이익 9.6억」
_POINT_JOINS = re.compile(r"\s(?:·|•|\||/)\s|;\s")


def _split_points(rest: dict, points: list[str], count: int) -> dict | None:
    """`rest` with `points` taken apart where they were joined and laid out as `count`
    bullets in order; None when they do not come apart into that many."""
    pieces = [p.strip() for point in points for p in _POINT_JOINS.split(point) if p.strip()]
    if len(pieces) < count:
        return None
    size, extra = divmod(len(pieces), count)
    bullets, at = [], 0
    for i in range(count):
        take = size + (1 if i < extra else 0)
        bullets.append(" · ".join(pieces[at:at + take]))
        at += take
    out = dict(rest)
    if out.get("layout") in slide_patterns.BY_NAME or out.get("layout") in (
            "metrics", "big-number"):
        out["layout"] = "bullets"
    out["bullets"] = bullets
    return out


def _paired_of(slide: dict) -> str:
    """The paired field the slide lays its items out in (「steps」, 「cards」), else empty."""
    return next((k for k in _PAIRED if isinstance(slide.get(k), list) and any(
        isinstance(p, list) and len(p) >= 2 for p in slide[k])), "")


def items_held(slide: dict) -> int:
    """Items the slide holds as a list: bullets, pattern items, metrics or paired entries."""
    if paired := _paired_of(slide):
        return sum(isinstance(p, list) and len(p) >= 2 for p in slide[paired])
    return len(_points(slide))


def _regrouped(slide: dict, key: str, count: int) -> dict | None:
    """`slide` with its paired entries (steps, cards) put in order into `count` groups, each
    group's names and contents joined: the same layout when the groups fit it, else bullets;
    every entry kept, none written anew. Fewer entries than asked come apart where they were
    joined; None when they do not, or the slide has that many already."""
    pairs = [[str(p[0]).strip(), str(p[1]).strip()] for p in slide[key]
             if isinstance(p, list) and len(p) >= 2]
    rest = {k: v for k, v in slide.items() if k != key}
    lines = [f"{name}: {body}" if name else body for name, body in pairs]
    if count == len(pairs) or not count:
        return None
    if count > len(pairs):
        out = _split_points(rest, lines, count)
        if out is not None:
            out["layout"] = "bullets"
        return out
    size, extra = divmod(len(pairs), count)
    groups, at = [], 0
    for i in range(count):
        take = size + (1 if i < extra else 0)
        groups.append(pairs[at:at + take])
        at += take
    joined = [[" · ".join(n for n, _ in g if n), " · ".join(b for _, b in g)] for g in groups]
    if count >= 2 and slide.get("layout") == key and _clean_pairs(joined, key) == joined:
        return {**rest, key: joined}
    out = {**rest, "layout": "bullets"}
    out["bullets"] = [" · ".join(f"{n}: {b}" if n else b for n, b in g) for g in groups]
    return out


def merged_points(old: dict, new: dict, count: int) -> dict | None:
    """`new` with `old`'s items joined into the `count` items asked when the rewrite left
    fewer (「하나로」 answered with none); None when nothing needs joining."""
    have = len(_points(new)) + len(new.get("rows") or []) + int(chart_of(new))
    points = _points(old)
    if not count or have >= count or len(points) <= count:
        return None
    return _joined_points(new, points, count)


def _joined_points(new: dict, points: list[str], count: int) -> dict:
    """`new` with `points` joined in order into `count` bullets."""
    size = -(-len(points) // count)
    merged = [" · ".join(points[i:i + size]) for i in range(0, len(points), size)]
    out = {k: v for k, v in new.items() if k not in ("items", "metrics")}
    if out.get("layout") in slide_patterns.BY_NAME:
        out["layout"] = "bullets"
    out["bullets"] = merged
    return out
