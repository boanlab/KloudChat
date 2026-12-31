"""The outline: how many sections, and what each holds."""

from __future__ import annotations

import json
import re
from typing import Any

from app.services import outline as plan_rules
from app.services.context import instruction_part
from app.services.report.markup import _fold_alternatives

_MIN_SECTIONS = 3
_MAX_SECTIONS = 12


#: sections an each-item plan may run to (one per project file, plus opening and closing)
_EACH_MOST_SECTIONS = 30


def most_sections(each_items: int = 0) -> int:
    """The 목차's ceiling: the usual one, or room for every file of an each-item request."""
    return max(_MAX_SECTIONS, min(each_items + 3, _EACH_MOST_SECTIONS))


def outline_tokens(most: int) -> int:
    """Answer room for a 목차 of `most` headings (12 took ~330 tokens)."""
    return 400 + 30 * max(0, most - _MAX_SECTIONS)


def each_item_rule(count: int, most: int) -> str:
    """Planner rule for a request about every one of `count` project files."""
    return (
        f"\n- The request asks about every one of the {count} files in 「자료 목록」. The 목차 "
        f"must reach all {count}, in their order: one section per file when the request asks "
        "for one per file (「주차별로」, 「강마다」) and that fits in the section limit, "
        "otherwise neighbouring files grouped under one heading named by their range "
        "(「1~3장 기초」). Never stop before the last file."
    ) if count >= 2 else ""


def requested_sections(request: str) -> int | None:
    """Explicit section count; page counts imply none."""
    return plan_rules.requested_count(request, ("섹션", "절"), maximum=_MAX_SECTIONS)


#: Korean label → renderer style name
_STYLES = {"편집형": "editorial", "포스터형": "poster", "미니멀": "minimal"}


def _outline_style(text: str) -> str:
    """Outline's style, or `""`; regex so partial answers keep it."""
    match = re.search(r'"style"\s*:\s*"([^"]+)"', text)
    return _STYLES.get((match.group(1).strip() if match else ""), "")


_FOLLOW_OUTLINE = re.compile(
    r"개요\s{0,3}(?:로|대로|에\s{0,3}따라|를\s{0,3}따라)|이\s{0,3}(?:구성|목차)\s{0,3}(?:으로|로|대로)|"
    r"아래\s{0,3}(?:구성|목차)\s{0,3}(?:으로|로|대로)"
)
#: pasted-outline section line (서론·본론·결론, 「1.」, 「Ⅱ.」, 「제2장」)
_OUTLINE_LINE = re.compile(
    r"^\s{0,3}(?:#{1,4}\s{1,3}|\*\*)?\s{0,2}((?:서론|본론|결론|맺음말|들어가며|나가며)[^\n*]{0,70}|"
    r"(?:[1-9][0-9]?|[IVX]{1,4}|[ⅠⅡⅢⅣⅤⅥⅦⅧ])[.)]\s{0,2}[^\n*]{2,70}|제\s{0,2}\d{1,2}\s{0,2}[장절][^\n*]{0,60})"
    r"\s{0,2}(?:\*\*)?\s{0,3}$"
)


def given_outline(request: str) -> list[str]:
    """Sections of a pasted outline the instruction says to follow (3+), else `[]`."""
    if not _FOLLOW_OUTLINE.search(instruction_part(request)):
        return []
    material = request[len(instruction_part(request)) :]
    # runs split at restarted numbering or a new pasted block
    runs: list[list[str]] = [[]]
    last_number = 0
    for line in material.splitlines():
        if re.match(r"^\s{0,3}\[\d{1,2}\]\s{0,3}$", line) or re.match(r"^\s{0,3}-{3,8}\s{0,3}$", line):
            runs.append([])
            last_number = 0
            continue
        m = _OUTLINE_LINE.match(line)
        if not m:
            continue
        heading = " ".join(m.group(1).replace("**", "").split()).rstrip(":：")
        number = re.match(r"(\d{1,2})[.)]", heading)
        if number and int(number.group(1)) <= last_number and runs[-1]:
            runs.append([])
        last_number = int(number.group(1)) if number else last_number
        if heading and heading not in runs[-1]:
            runs[-1].append(heading[:80])
    runs = [run for run in runs if len(run) >= 3]
    if not runs:
        return []
    # run naming the instruction's parts, else the last (latest agreed)
    parts = re.findall(r"서론|본론|결론|맺음말|들어가며|나가며", instruction_part(request))
    for run in reversed(runs):
        if parts and any(part in heading for part in parts for heading in run):
            return run
    return runs[-1]


#: 「금주 실적, 이슈, 차주 계획 순서」: an order an agent's 지시 gives its documents
_ORDER_TAIL = re.compile(
    r"\s{0,2}(?:의\s{0,2})?(?:순서|순|차례)(?:로|대로|으로)?"
    r"(?:\s{0,2}(?:쓴다|씁니다|적는다|작성한다|작성|구성한다|구성|정리한다|정리|나눈다))?\s{0,2}$")
_ORDER_LEAD = re.compile(r"^\s{0,3}(?:목차|구성|절|순서|본문)\s{0,2}(?:는|은|:|：)\s{0,3}")


def instructed_sections(text: str) -> list[str]:
    """Sections a standing instruction lists in order (two to twelve short items), else `[]`."""
    for sentence in re.split(r"[.。\n]", text or ""):
        tail = _ORDER_TAIL.search(sentence)
        if not tail:
            continue
        body = _ORDER_LEAD.sub("", sentence[: tail.start()]).strip()
        joint = r"[,，]|→|->|>" if re.search(r"[,，]|→|->|>", body) else r"[·ㆍ/]"
        items = [" ".join(part.split()).strip(" ·") for part in re.split(joint, body)]
        if 2 <= len(items) <= 12 and all(2 <= len(item) <= 20 for item in items):
            return items
    return []


_LISTED = re.compile(r"구성(?:은|:|：)\s{0,3}([^.。\n]{6,300})")


def without_instruction_aside(heading: str, request: str) -> str:
    """Planner-copied parenthetical stripped from a heading."""
    m = re.fullmatch(r"\s{0,3}(.{2,40}?)\s{0,3}[(（]([^()（）]{6,80})[)）]\s{0,3}", heading or "")
    if m and m.group(2).strip() in instruction_part(request):
        return m.group(1).strip()
    return heading


#: press-release parts the title block or the opening paragraph already are
_PRESS_PARTS = re.compile(r"(?:제목|부제|부제목|헤드라인|리드|리드문|전문)")


def press_headings(headings: list[str]) -> list[str]:
    """보도자료 outline: 제목·부제 sections dropped (the title block holds them), 리드 folded into
    the first body section; at least one section kept."""
    kept = [h for h in headings if not _PRESS_PARTS.fullmatch(re.sub(r"\s{1,8}", "", h))]
    return kept or ["본문"]


def with_listed_sections(headings: list[str], request: str) -> list[str]:
    """Planned headings plus instruction-named missing ones; 참고문헌 last."""
    instruction = instruction_part(request)
    named: list[str] = []
    if m := _LISTED.search(instruction):
        named = [p.strip(" ·") for p in re.split(r"[,，]", m.group(1)) if p.strip()]
    if re.search(r"참고\s{0,3}문헌", instruction) and not any("참고" in n for n in named):
        named.append("참고문헌")

    def where(name: str, among: list[str]) -> int | None:
        core = re.sub(r"\s{1,8}", "", name)[:4]
        return next(
            (i for i, h in enumerate(among) if core and core in re.sub(r"\s{1,8}", "", h)), None
        )

    out = list(headings)
    for index, name in enumerate(named):
        if not (2 <= len(name) <= 30) or where(name, out) is not None:
            continue
        if "참고" in name:
            out.append(name)
            continue
        anchor = next(
            (pos for prev in reversed(named[:index]) if (pos := where(prev, out)) is not None),
            None,
        )
        out.insert(0 if anchor is None else anchor + 1, name)
    return out


def _heading_of(item: Any) -> str:
    """Outline item as a heading; slipped-in questions excluded."""
    if isinstance(item, dict):
        item = item.get("heading") or item.get("title") or ""
    elif not isinstance(item, (str, int, float)):
        return ""
    text = str(item).strip()
    if text.startswith("{"):
        return ""
    # English gloss dropped
    if re.search(r"[가-힣]", text):
        text = re.sub(r"\s{0,3}[(（][A-Za-z][A-Za-z0-9 ,:;&/'.-]{1,80}[)）]\s{0,3}$", "", text).strip()
    return text


def _parse_outline(text: str, most: int = _MAX_SECTIONS) -> tuple[str, list[str]]:
    """`(title, headings)` from wrapped JSON, at most `most`; title may be empty."""
    title = ""
    obj = re.search(r"\{.*\}", text, re.S)
    if obj:
        try:
            data = json.loads(obj.group(0))
            if isinstance(data, dict):
                title = str(data.get("title") or "").strip()
                items = data.get("sections") or []
                headings = [h for h in map(_heading_of, items) if h]
                alternatives = [
                    str(x).strip() for x in (data.get("alternatives") or []) if str(x).strip()
                ]
                headings = _fold_alternatives(headings, alternatives)
                if headings:
                    return title, headings[:most]
        except json.JSONDecodeError:
            pass
    match = re.search(r"\[.*\]", text, re.S)
    if match:
        try:
            items = json.loads(match.group(0))
            headings = [h for h in map(_heading_of, items) if h]
            if headings:
                return title, headings[:most]
        except json.JSONDecodeError:
            pass
    # truncated reply: partial `sections` array counts
    cut = re.search(r'"sections"\s*:\s*\[(?P<body>.*)', text, re.S)
    if cut:
        body = cut.group("body").split("]", 1)[0]
        found = re.findall(r'(?:"heading"\s*:\s*)?"((?:[^"\\]|\\.){1,120})"(?=\s*[,}\]]|\s*$)', body)
        headings = [
            h for h in map(_heading_of, found)
            if h and h not in ("heading", "title", "question", "options")
        ]
        if headings:
            if not title and (named := re.search(r'"title"\s*:\s*"((?:[^"\\]|\\.){1,120})"', text)):
                title = named.group(1).strip()
            return title, headings[:most]
    # format ignored: list under the last header counts
    raw = text.splitlines()
    start = 0
    for i, line in enumerate(raw):
        if _OUTLINE_LIST_HEADER.match(line):
            start = i + 1
    lines = [
        re.sub(r"^\s*(?:[-*+]|\d+[.)](?!\d))\s*", "", line).strip(" #").strip()
        for line in raw[start:]
        if re.match(r"^\s*(?:[-*+]|\d+[.)])\s+\S", line)
    ]
    headings = []
    for line in lines:
        if not line or _OUTLINE_NOTE.search(line):
            continue
        # bracketed gloss dropped
        line = re.sub(r"\s{0,3}[(（][^()（）]{1,40}[)）]\s*$", "", line).strip()
        if line and len(line) <= 40:
            headings.append(line)
    return title, headings[:most]


_OUTLINE_LIST_HEADER = re.compile(
    r"^\s*(?:[-*+]|\d+[.)])?\s*\**\s*(?:sections?|구조|목차|섹션|outline)\s*\**\s*[:：]\s*\**\s*$", re.I
)
_OUTLINE_NOTE = re.compile(
    r"\*\*[^*]{1,30}\*\*\s*[:：]|[:：]\s*$|^(?:title|subject|style|alternatives|제목|주제|스타일|"
    r"요청된 항목|요청 항목|대안)\s*[:：]",
    re.I,
)


def outline_is_json(text: str) -> bool:
    """Outline came as the requested JSON object."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return bool(re.search(r'"sections"\s*:\s*\[', text or ""))
    try:
        return isinstance(json.loads(match.group(0)), dict)
    except json.JSONDecodeError:
        return bool(re.search(r'"sections"\s*:\s*\[', text or ""))
