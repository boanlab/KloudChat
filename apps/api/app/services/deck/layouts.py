"""Layouts and patterns a deck may use."""

from __future__ import annotations

import re
from typing import Any

from app.services import diagrams, slide_patterns

#: Layouts every renderer (preview, .pptx, .pdf) can draw.
_LAYOUTS = (
    "title",
    "section",
    "agenda",
    "bullets",
    "quote",
    "statement",
    "two-column",
    "table",
    "metrics",
    "big-number",
    "chart",
    "bands",
    "tiles",
    "timeline",
    "steps",
    "cards",
    "closing",
    # patterns (`slide_patterns`)
    *slide_patterns.NAMES,
)

#: Filled from the outline, no model call.
_STRUCTURAL = ("title", "section", "agenda")

#: Argument-carrying layouts; variety check judged on these.
_BODY_LAYOUTS = tuple(layout for layout in _LAYOUTS if layout not in (*_STRUCTURAL, "closing"))


#: Slide table bounds (readable on 16:9); five columns keep a given table's figure column
#: (a cap of four drops it)
_MAX_COLUMNS = 5
_MAX_ROWS = 6
_MAX_CELL = 24


_MAX_CATEGORIES = 8
_MAX_SERIES = 2


#: Figure-only layouts.
_NUMERIC_LAYOUTS = ("chart", "metrics", "big-number", *sorted(slide_patterns.NUMERIC))


def _offered_layouts(request: str, context: list[str]) -> list[str]:
    """Variety-check layouts; numeric only with figures, patterns never for variety."""
    classic = [layout for layout in _BODY_LAYOUTS if layout not in slide_patterns.BY_NAME]
    body = [layout for layout in classic if layout not in _NUMERIC_LAYOUTS]
    return classic if has_numbers(request, context) else body


#: Request about the user's own work (needs material).
_OWN_WORK = re.compile(
    r"학위논문|연구계획|과제 신청|사업 신청|신청 발표|녹취|캡스톤|산학|과제 제안|제안 발표"
)

#: Citable figure (decimal, 3+ digits non-year, number+unit); bounded quantifiers (user input).
_FIGURE = re.compile(
    r"(?<!\d)(?:"
    r"\d{1,12}[.,]\d"
    r"|\d{3,12}(?!\d)(?!\s{0,4}년)"
    r"|\d{1,12}\s{0,4}(?:%|퍼센트|원|명|건|배|억|만|천|시간|분|초|주|개월|점|개|회|위)"
    r")"
)


def has_numbers(request: str, context: list[str]) -> bool:
    """Whether request or context has a citable figure."""
    return bool(_FIGURE.search(request)) or any(_FIGURE.search(block) for block in context)


#: Title → pattern; first match wins (specific first).
_TITLE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(?<![A-Za-z])swot(?![A-Za-z])|강점\s{0,3}[·,]?\s{0,3}약점", "swot"),
    (r"장단점|장점과\s{0,3}단점|장점\s{0,3}[·/]\s{0,3}단점|pros", "pros-cons"),
    (r"문제\s{0,3}(?:와|과|-|·|/|및)\s{0,3}해결|문제점과\s{0,3}(?:개선|대책)", "problem-solution"),
    (r"전후\s{0,3}비교|도입\s{0,3}전후|before|개선\s{0,3}전후|변화\s{0,3}비교", "before-after"),
    (r"오해와\s{0,3}(?:사실|진실)|오해\s{0,3}[·/]\s{0,3}사실|통념", "myth-fact"),
    (r"(?:해야|할)\s{0,3}것(?:과|와)\s{0,3}(?:하지|말)|do\s{0,3}&?\s{0,3}don", "do-dont"),
    (
        r"예상\s{0,3}질문|자주\s{0,3}묻는|"
        r"(?<![A-Za-z])faq(?![A-Za-z])|질의\s{0,3}응답|Q\s{0,2}&\s{0,2}A",
        "faq",
    ),
    (r"용어\s{0,3}(?:정리|풀이|설명)?$|핵심\s{0,3}(?:용어|개념)|개념\s{0,3}정리", "glossary"),
    (r"참고\s{0,3}문헌|참고\s{0,3}자료|출처|references", "references"),
    (r"역할\s{0,3}분담|팀\s{0,3}(?:구성|소개)|구성원|담당자", "team"),
    (r"체크\s{0,3}리스트|점검\s{0,3}(?:항목|목록)|준비물|확인\s{0,3}사항", "checklist"),
    (r"로드\s{0,3}맵|추진\s{0,3}일정|개발\s{0,3}일정|주차별|마일스톤|향후\s{0,3}계획", "roadmap"),
    (r"연혁|이정표|진행\s{0,3}경과", "milestones"),
    (
        r"프로세스|처리\s{0,3}(?:흐름|절차)|"
        r"업무\s{0,3}흐름|데이터\s{0,3}흐름|분석\s{0,3}절차",
        "process",
    ),
    (r"순환|선순환|사이클|pdca", "cycle"),
    (r"주요\s{0,3}기능|핵심\s{0,3}기능|기능\s{0,3}(?:구성|목록|소개)", "feature-grid"),
    (r"목표$|^목적$|(?:실험|연구|과제|조사)\s{0,3}목적$|기대\s{0,3}성과|성과\s{0,3}지표",
     "objectives"),
    (r"핵심\s{0,3}(?:요약|정리|메시지)|시사점|요약$|정리$|결론$|마무리$", "takeaways"),
    (r"연구\s{0,3}질문|토론\s{0,3}질문|문제\s{0,3}제기|던지는\s{0,3}질문", "question"),
    (r"가설", "hypothesis"),
    (r"(?:이란|란\s{0,3}무엇|의\s{0,3}정의|정의$)", "definition"),
    (
        r"(?:A안|B안|두\s{0,3}안|방안)\s{0,3}비교|"
        r"비교\s{0,3}분석|대안\s{0,3}비교|\bvs\b|대비",
        "compare-2",
    ),
)
_TITLE_PATTERN_RES = [(re.compile(p, re.I), name) for p, name in _TITLE_PATTERNS]
#: Generic layouts a titled pattern may replace.
_GENERIC_LAYOUTS = ("bullets", "two-column", "cards", "bands", "statement", "quote")


def suggest_patterns(
    plan: list[dict[str, str]], request: str, context: list[str]
) -> list[dict[str, str]]:
    """Title-named patterns replace generic layouts (once each; numeric need figures)."""
    from app.services.context import instruction_part

    # only the user's own words name a layout
    asked = requested_layout(instruction_part(request or ""))
    figures = has_numbers(request, context)
    used: set[str] = {str(item.get("layout") or "") for item in plan}
    out = []
    for item in plan:
        layout = str(item.get("layout") or "")
        title = str(item.get("title") or "")
        if layout in _GENERIC_LAYOUTS and not asked:
            for pattern, name in _TITLE_PATTERN_RES:
                if pattern.search(title) and name not in used:
                    if name in slide_patterns.NUMERIC and not figures:
                        break
                    item = {**item, "layout": name}
                    used.add(name)
                    break
        out.append(item)
    return out


#: 「정확도: 매칭 92%」: short head, separator, line.
_HEAD_LINE = re.compile(
    # a colon before a digit is a clock time (「12:00 점심」), not a label's end
    r"^(?P<head>[^:：|–—]{2,14}?)\s{0,2}(?:[:：](?!\d)|\||\s[–—-]\s)\s{0,2}(?P<body>.{4,200})$"
)


def pad_to_floor(plan: list[dict[str, str]], floor: int) -> list[dict[str, str]]:
    """Adds 「핵심 정리」 then 「질의응답」 when short of the minimum (max two)."""
    if not plan or len(plan) >= floor or floor - len(plan) > 2:
        return plan
    out = list(plan)
    titles = " ".join(str(item.get("title") or "") for item in out)
    closing_at = next(
        (i for i, item in enumerate(out) if item.get("layout") == "closing"), len(out)
    )
    if len(out) < floor and not re.search(
        r"정리(?:\s|$)|요약|시사점|결론|마무리|takeaway", titles, re.I
    ):
        out.insert(closing_at, {"title": "핵심 정리", "layout": "takeaways"})
    if len(out) < floor and not re.search(r"질의|Q\s{0,2}&\s{0,2}A|질문", titles, re.I):
        out.append({"title": "질의응답", "layout": "question"})
    return out


def shape_patterns(slides: list[dict[str, Any]], request: str) -> list[int]:
    """「head: line」 bullet slides → cards (3) or feature grid (4–6); max two per deck."""
    from app.services.context import instruction_part

    if requested_layout(instruction_part(request or "")):
        return []
    used = {str(s.get("layout") or "") for s in slides}
    changed: list[int] = []
    for index, slide in enumerate(slides):
        if len(changed) >= 2:
            break
        bullets = slide.get("bullets")
        if slide.get("layout") != "bullets" or not isinstance(bullets, list):
            continue
        # figured slide: lines are words under the figure
        if slide.get("diagram") or (slide.get("image") or {}).get("src"):
            continue
        matches = [_HEAD_LINE.match(str(b).strip()) for b in bullets]
        if len(bullets) < 3 or not all(matches):
            continue
        name = "cards-3" if len(bullets) == 3 else "feature-grid"
        if name in used:
            continue
        pairs = [[m.group("head").strip(), m.group("body").strip()] for m in matches if m]
        items = slide_patterns.clean_pairs(name, pairs)
        # cut by limits: stays bullets
        if items != pairs:
            continue
        slide["layout"] = name
        slide["items"] = items
        slide.pop("bullets", None)
        used.add(name)
        changed.append(index)
    return changed


_GRAPH_TITLE = re.compile(r"그래프|차트|추이|도표|\bgraph\b|\bchart\b|plot", re.I)


def _grounded_layouts(
    plan: list[dict[str, str]], request: str, context: list[str]
) -> list[dict[str, str]]:
    """Numeric layouts → `bullets` without figures; graph-titled slides → chart with figures."""
    if has_numbers(request, context):
        return [
            {**item, "layout": "chart"}
            if _GRAPH_TITLE.search(str(item.get("title") or ""))
            and item.get("layout") not in (*_STRUCTURAL, "closing", "chart")
            and not str(item.get("layout") or "").startswith("chart-")
            else item
            for item in plan
        ]
    return [
        {**item, "layout": "bullets"} if item.get("layout") in _NUMERIC_LAYOUTS else item
        for item in plan
    ]


_MAX_QUOTES = 2


def _rationed_quotes(plan: list[dict[str, str]]) -> list[dict[str, str]]:
    """Quotes beyond `_MAX_QUOTES` → bullets."""
    out: list[dict[str, str]] = []
    spent = 0
    for item in plan:
        if item.get("layout") != "quote":
            out.append(item)
            continue
        spent += 1
        out.append(item if spent <= _MAX_QUOTES else {**item, "layout": "bullets"})
    return out


#: Layout words in 「…로」 requests.
_LAYOUT_WORDS: tuple[tuple[str, str], ...] = (
    (r"(?<![A-Za-z])swot(?![A-Za-z])", "swot"),
    (r"장단점|장점과\s{0,3}단점|pros\s{0,3}(?:and|&)?\s{0,3}cons", "pros-cons"),
    (r"체크\s{0,3}리스트|점검표|(?<![A-Za-z])checklist(?![A-Za-z])", "checklist"),
    (r"번호\s{0,3}(?:목록|리스트)|번호를?\s{0,3}매긴\s{0,3}목록"
     r"|(?<![A-Za-z])numbered\s{1,3}(?:list|points|items)(?![A-Za-z])", "numbered"),
    (r"글머리\s{0,3}(?:기호|표)?|목록|리스트|(?<![A-Za-z])bullet(?:ed)?s?(?:\s{1,3}(?:list|points))?"
     r"(?![A-Za-z])|(?<![A-Za-z])list(?![A-Za-z])", "bullets"),
    (r"(?<![A-Za-z])faq(?![A-Za-z])|질의\s{0,3}응답|문답|Q\s{0,2}&\s{0,2}A", "faq"),
    (r"용어\s{0,3}(?:정리|풀이|사전)|(?<![A-Za-z])glossary(?![A-Za-z])", "glossary"),
    (r"피라미드|(?<![A-Za-z])pyramid(?![A-Za-z])", "pyramid"),
    (r"깔때기|퍼널|(?<![A-Za-z])funnel(?![A-Za-z])", "funnel"),
    (r"순환|사이클|(?<![A-Za-z])cycle(?![A-Za-z])|(?<![A-Za-z])pdca(?![A-Za-z])", "cycle"),
    (r"로드\s{0,3}맵|(?<![A-Za-z])roadmap(?![A-Za-z])", "roadmap"),
    (r"마일\s{0,3}스톤|이정표|(?<![A-Za-z])milestones?(?![A-Za-z])", "milestones"),
    (r"매트릭스|2\s{0,2}[x×]\s{0,2}2|사분면", "matrix"),
    (r"전후\s{0,3}비교|before\s{0,3}(?:and|&|/)?\s{0,3}after", "before-after"),
    (r"문제\s{0,3}(?:와|-|·|/)?\s{0,3}해결", "problem-solution"),
    (
        r"원형\s{0,3}(?:차트|그래프)|파이\s{0,3}(?:차트|그래프)|(?<![A-Za-z])pie(?![A-Za-z])",
        "chart-pie",
    ),
    (r"도넛", "chart-donut"),
    (r"가로\s{0,3}막대", "chart-hbar"),
    (r"누적\s{0,3}막대", "chart-stacked"),
    (r"프로세스|(?<![A-Za-z])process(?![A-Za-z])", "process"),
    (r"연표|타임\s*라인|\btimeline\b", "timeline"),
    (r"단계(?:별)?|스텝|\bsteps?\b", "steps"),
    (r"차트|그래프|막대|\bchart\b|\bgraph\b", "chart"),
    (r"큰\s*숫자|\bbig\s*number\b", "big-number"),
    (r"지표|\bmetrics?\b|\bkpi\b", "metrics"),
    (r"두\s*단|2\s*단|\btwo[- ]column\b", "two-column"),
    (r"카드|\bcards?\b", "cards"),
    (r"띠|\bbands?\b", "bands"),
    (r"타일|\btiles?\b", "tiles"),
    (r"인용|\bquote\b", "quote"),
    (r"한\s*문장|핵심\s*메시지|\bstatement\b", "statement"),
    (r"(?<![연도])표|\btable\b", "table"),
)
_LAYOUT_ASK = re.compile(
    r"(?:로|으로)\s{0,8}(?:바꿔|바꾸|만들|보여|해\s{0,8}줘|해줘|정리|세워|고쳐|써|다시|하나)|"
    r"\b(?:as|into|to)\s{1,8}an?\b",
    re.I,
)


#: 「as a numbered list」, 「into a table」, 「to a timeline」: the ask in front of the word
_LAYOUT_ASK_BEFORE = re.compile(
    r"(?:\b(?:(?:as|into)\s{1,4}(?:an?\s{1,4}|the\s{1,4})?|to\s{1,4}an?\s{1,4})"
    # 「Make slide 3 a table」, 「turn it into a chart」, 「show slide 4 as bullets」
    r"|\b(?:make|turn|change|convert|show|redo|recast|rewrite|reformat|present|display|put)"
    r"(?:\s{1,4}[A-Za-z0-9-]{1,15}){0,4}\s{1,4}(?:in\s{1,4})?an?\s{1,4})"
    r"(?:[A-Za-z0-9-]{1,15}\s{1,4}){0,2}$", re.I)


def requested_layout(text: str) -> str | None:
    """Layout the words ask for (「연표로 바꿔 줘」), or None; requires a 「…로」 construction."""
    text = text or ""
    for pattern, layout in _LAYOUT_WORDS:
        for match in re.finditer(pattern, text, re.I):
            tail = text[match.end() : match.end() + 12]
            asked = re.match(r"\s{0,8}(?:로|으로)(?:\b|[\s,.]|$)", tail) or _LAYOUT_ASK.match(tail)
            # English puts the ask before the word: 「as a numbered list」, 「into a table」
            asked = asked or _LAYOUT_ASK_BEFORE.search(text[max(0, match.start() - 60):
                                                            match.start()])
            if asked:
                return layout
    return None

#: Layout whose runs get every other slide re-planned.
_MONOTONE = "bullets"


def structure_as_drawable(plan: list[dict], request: str = "") -> list[dict]:
    """Structure and relation slides (their titles, or a structure the request names that the
    title covers) on `_NOT_FOR_STRUCTURE` layouts → `bullets` (drawable)."""
    out = []
    for slide in plan:
        if slide.get("layout") in _NOT_FOR_STRUCTURE and diagrams.wanted_figure(
                str(slide.get("title") or ""), request) in ("method", "relation"):
            slide = {**slide, "layout": "bullets"}
        out.append(slide)
    return out


#: Layouts an architecture or relation slide can't be: sequences read as order, numbers as data.
_NOT_FOR_STRUCTURE = ("steps", "process", "chart", "table", "metrics", "big-number", "timeline")


def vary_layouts(plan: list[dict]) -> list[dict]:
    """Breaks 3+ bullet runs: every other → bands or cards."""
    run: list[int] = []

    def close() -> None:
        if len(run) >= 3:
            for position, index in enumerate(run):
                if position % 2 == 1:
                    plan[index]["layout"] = "bands" if position % 4 == 1 else "cards"
        run.clear()

    for index, item in enumerate(plan):
        if item.get("layout") == _MONOTONE:
            run.append(index)
        else:
            close()
    close()
    return plan
