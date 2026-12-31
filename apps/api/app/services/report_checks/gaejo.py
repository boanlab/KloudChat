"""개조식: no prose, noun endings, two-line summary."""

from __future__ import annotations

import re

from app.services.verify import Doc, Finding

# ── page count ──


#: excluded from the page limit: 붙임 (개조식), 부록·별지·가격 제안서 (제안서, E7)
_ATTACHMENT = re.compile(r"^\s{0,4}\[?(?:붙임|첨부|별첨|부록|별지|가격\s{0,2}제안)")


# ── 개조식: no prose, noun endings, two-line 핵심 ──

GAEJO_PROSE_CHARS = 60
_LIST_LINE = re.compile(r"^\s{0,12}(?:[-*+]\s|\d{1,2}[.)]\s|[□■○◦ㅇ·ㆍ∙-]\s)")
_NOT_PROSE = re.compile(r"^\s{0,4}(?:\||#|※|>|표\s{0,2}[:：]|붙\s{0,2}임|\(?끝\.?\)?$|!\[|<)")
#: sentence endings; noun endings (「…필요」 「…예정」 「…함」) pass
_VERB_ENDING = re.compile(r"(?:니다|세요|어요|아요|해요|에요|예요|네요|[가-힣]다)[.!]?$")
_TRAILING = re.compile(r"(?:\s{0,2}\[\d{1,3}(?:[,\s]{1,3}\d{1,3}){0,5}\]|\s{0,2}\([^()\n]{0,60}\)|[*_\s])+$")


def _gaejo_lines(sections: list[dict]):
    """`(section, line)` of body outside fences, 붙임 and references."""
    for index, sec in enumerate(sections):
        if _ATTACHMENT.match(str(sec.get("heading") or "")):
            continue
        fenced = False
        for line in str(sec.get("content") or "").split("\n"):
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if not fenced and line.strip():
                yield index, line


def _prose(line: str) -> bool:
    return (not _LIST_LINE.match(line) and not _NOT_PROSE.match(line)
            and len(line.strip()) > GAEJO_PROSE_CHARS)


def _verb_ended(line: str) -> bool:
    if line.lstrip().startswith(("|", "#", ">")) or _NOT_PROSE.match(line):
        return False
    text = _TRAILING.sub("", re.sub(_LIST_LINE, "", line, count=1)).strip()
    return bool(text) and bool(_VERB_ENDING.search(text)) and not text.endswith(("과다", "최다"))


async def gaejo_style(doc: Doc) -> tuple[list[Finding], dict]:
    """Prose paragraphs and sentence-ended items (「…합니다」) in the body."""
    found: list[Finding] = []
    for index, line in _gaejo_lines(doc.sections):
        if _prose(line):
            found.append(Finding(
                index, line.strip(), "gaejo_prose",
                "개조식 본문에 줄글 문단이 있다. 한 줄짜리 목록 항목(- )으로 줄이고 명사형(…함, …임, …예정, "
                "…필요)으로 끝내라. 숫자와 사실은 그대로 둔다.",
                rank=2, still=lambda s: _prose(s) or _verb_ended(s)))
        elif _verb_ended(line):
            found.append(Finding(
                index, line.strip(), "gaejo_ending",
                "개조식 항목은 명사형(…함, …임, …예정, …필요)으로 끝낸다. 「…합니다」「…이다」로 끝내지 마라. "
                "목록 기호와 숫자는 그대로 둔다.",
                rank=3, still=_verb_ended))
    return found, {}


_CALLOUT_OPEN = re.compile(r"^\s{0,3}```\s{0,2}callout\s*$")


def summary_lines(sections: list[dict]) -> int | None:
    """Lines under 「핵심」 in the first section's callout; None if absent."""
    body = [s for s in sections if not _ATTACHMENT.match(str(s.get("heading") or ""))]
    if not body:
        return None
    lines = str(body[0].get("content") or "").split("\n")
    for i, line in enumerate(lines):
        if not _CALLOUT_OPEN.match(line):
            continue
        inside = []
        for later in lines[i + 1:]:
            if later.lstrip().startswith("```"):
                break
            if later.strip():
                inside.append(later.strip())
        if inside and re.sub(r"[*_\s:：]", "", inside[0]) == "핵심":
            return len(inside) - 1
    return None
