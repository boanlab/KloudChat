"""How long a report and its sections are."""

from __future__ import annotations

import re

from app.services.context import instruction_part, lead_instruction, pasted_material
from app.services.report.outline import _LISTED

_PAGES = re.compile(r"(?<!\d)(\d{1,4})\s{0,3}(?:장|쪽|페이지|p)\s{0,3}(?:이상|분량|짜리|내외|정도)")
#: a page count the request sets for the document: 「A4 2~3쪽」, 「3페이지 이내」, 「5쪽 분량」,
#: 「A4 2장」 — 「학위논문 2장」 is a chapter, so a bare 「장」 needs the A4 or a length word
_PAGE_SPAN = re.compile(
    r"(?P<a4>A4\s{0,2}(?:용지\s{0,2})?(?:로\s{0,2}|기준\s{0,2})?)?(?<![\d.])(?P<lo>\d{1,2})"
    r"(?:\s{0,2}[~∼〜\-–]\s{0,2}(?P<hi>\d{1,2}))?\s{0,2}(?P<unit>쪽|페이지|장|매)"
    r"(?P<tail>\s{0,2}(?:이내|내외|정도|분량|짜리|안팎|가량|이하|이상|넘게|으로|로|$))?", re.I)
#: body characters of a Korean A4 page with headings and the odd table: 1,500–1,700
PAGE_CHARS = (1_400, 1_700)


def requested_pages(request: str) -> tuple[int, int] | None:
    """(fewest, most) A4 pages the request sets for the document, or None."""
    for m in _PAGE_SPAN.finditer(lead_instruction(request) or request or ""):
        tail = (m.group("tail") or "").strip()
        if tail in ("이상", "넘게"):
            # a floor, not a length to hold to (`_long_form` writes it section by section)
            return None
        if m.group("unit") in ("장", "매") and not m.group("a4") and tail in ("으로", "로", ""):
            # 「학위논문 2장」, 「사진 3장으로」: a chapter or a count, no length
            continue
        lo = int(m.group("lo"))
        hi = int(m.group("hi") or lo)
        if 1 <= lo <= hi <= 60:
            if (m.group("tail") or "").strip() in ("이내", "이하"):
                lo = max(1, hi - 1) if hi > 1 else hi
            return lo, hi
    return None


def page_length_rule(request: str) -> str:
    """A rule holding the document to the pages the request sets, or ""."""
    pages = requested_pages(request)
    if pages is None:
        return ""
    lo, hi = pages
    least, most = lo * PAGE_CHARS[0], hi * PAGE_CHARS[1]
    span = f"{lo}–{hi}" if lo != hi else f"{hi}"
    return (f"Length: the request sets about {span} A4 pages for the whole document — about "
            f"{least:,}–{most:,} Korean characters of body text across all sections together "
            "(a table counts as the space it takes). Plan the sections and write to that length, "
            "aiming at the middle of it: fewer, fuller sections rather than many. Falling short "
            "of the pages fails the request as much as running past them (「A4 2~3쪽」 is "
            "neither one nor five).")


#: sections written short whatever the length: the summary up front
_SHORT_SECTION = re.compile(r"^\s*(?:\d+[.)]\s*)?(?:요약|개요\s?요약|핵심\s?요약|Summary|Executive)",
                            re.I)
#: characters a short section is held to
SUMMARY_CHARS = 300
#: the least a full section of a page-set document is written to
_LEAST_SECTION = 600


def section_targets(request: str, headings: list[str]) -> dict[int, int]:
    """Characters of body text each section is written to when the request sets the pages:
    the middle of the pages' length (`PAGE_CHARS`) shared by the sections, a 요약 held short.
    Empty when the request sets no pages."""
    pages = requested_pages(request)
    if pages is None or not headings:
        return {}
    lo, hi = pages
    total = round((lo + hi) / 2 * PAGE_CHARS[1])
    short = [i for i, h in enumerate(headings) if _SHORT_SECTION.search(str(h or ""))]
    full = [i for i in range(len(headings)) if i not in short]
    if not full:
        return {i: max(SUMMARY_CHARS, total // len(headings)) for i in range(len(headings))}
    share = max(_LEAST_SECTION, (total - SUMMARY_CHARS * len(short)) // len(full))
    # rounded to fifty: the prompt reads 「about 1,300자」, not 「1,283자」
    share = int(round(share / 50) * 50)
    return {i: (SUMMARY_CHARS if i in short else share) for i in range(len(headings))}


def length_line(target: int) -> str:
    """The prompt line holding one section to `target` characters."""
    return (f"Length: write this section to about {target:,} Korean characters of body text "
            f"(between {int(target * 0.85):,} and {int(target * 1.25):,}; a table counts as "
            "the space it takes). Reach it by unfolding what the material and the request give "
            "— what each fact means for the reader, the reasons and conditions it states, how "
            "the items compare, what to do and in what order — never by repeating yourself or "
            "adding figures, names, dates or causes the material does not have.")


def length_block(targets: dict[int, int], headings: list[str]) -> str:
    """The draft prompt's per-section lengths."""
    if not targets:
        return ""
    rows = "\n".join(f"- {headings[i]}: about {n:,}자" for i, n in sorted(targets.items())
                     if i < len(headings))
    return ("\n\nLength of each section (Korean characters of body text, tables included; "
            "within 15% either way). Reach it from the material, never by repeating:\n" + rows)


def body_chars(content: str) -> int:
    """A section's body length as the page shows it: pictures and table rules left out."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", content or "")
    text = re.sub(r"^\s*\|?[\s:|-]+\|?\s*$", "", text, flags=re.M)
    return len(re.sub(r"[ \t]+", " ", text).strip())


def short_sections(sections: list[dict], targets: dict[int, int]) -> list[int]:
    """Sections written well under their length when the document as a whole falls short of
    the pages asked, shortest against its length first."""
    if not targets:
        return []
    have = {i: body_chars(str(sections[i].get("content") or ""))
            for i in targets if i < len(sections)}
    if sum(have.values()) >= 0.9 * sum(targets[i] for i in have):
        return []
    short = [i for i, n in have.items() if targets[i] > SUMMARY_CHARS and n < 0.8 * targets[i]
             and str(sections[i].get("content") or "").strip()]
    return sorted(short, key=lambda i: have[i] / targets[i])


_LENGTHEN_PROMPT = """Below is the "{heading}" section of a report. It has about {have:,}
characters; the request's pages need about {want:,} for this section. Add to it until it
reaches that length.

Full outline (other sections own their parts; do not write them here):
{outline}

Material and request:
{material}

Rules:
- Do not change or delete a single character of the existing sentences, tables and figure
  lines. Only add: new paragraphs, or sentences at the end of a paragraph.
- Add substance from the material and the request only: what each given fact means for the
  reader, the reasons and conditions the material states, how the items compare on the
  criteria the section is about, what to do and in what order, what to watch for.
- Never add a figure, name, date, amount, place, cause or event the material does not give.
  A value worked out from given figures shows its formula (「1,716만 ÷ 2,000만 = 85.8%」).
- Never set a target, deadline, threshold, criterion or rule of your own (「월 100건 이하」,
  「10월 24일까지 제출」, 「1건 1유형 원칙」): a proposed step names what is done, not a number
  or a day the material does not give.
- Add to this section's own subject; do not retell the figures and causes the other
  sections of the outline cover.
- Each added paragraph names its subject in its first sentence: never open a paragraph with
  「이는」 「이러한」 「이로 인해」 pointing at something outside it.
- No bracket blanks such as 「[담당자]」; an owner is the department or role by what it does
  (「IT 담당 부서」, 「고객센터」).
- Keep the section's register (「~합니다」) and write in Korean.
- Answer with the whole section body only (no heading, no explanation).

절:
{content}"""


def lengthen_prompt(*, heading: str, content: str, have: int, want: int, outline: str,
                    material: str) -> str:
    return _LENGTHEN_PROMPT.format(heading=heading, content=content, have=have, want=want,
                                   outline=outline, material=material[:6000] or "(없음)")


def _long_form(request: str) -> bool:
    """Per-section calls: 8+ pages, or substantial material with 5+ parts."""
    m = _PAGES.search(request)
    if m and int(m.group(1)) >= 8:
        return True
    listed = _LISTED.search(instruction_part(request))
    parts = len([p for p in re.split(r"[,，]", listed.group(1)) if p.strip()]) if listed else 0
    return parts >= 5 and len(pasted_material(request)) >= 3000
