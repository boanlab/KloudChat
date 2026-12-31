"""Items a request enumerates, each kept."""

from __future__ import annotations

import re

from app.services import output_language
from app.services.deck.common import log
from app.services.deck.counts import fit_count
from app.services.deck.facts import _covers, enumerated_items
from app.services.deck.layouts import _STRUCTURAL

#: a quiz asked for, not a count of items in the material (「QA 세트(1,200문항)」)
_ASKS_QUIZ = re.compile(
    r"퀴즈|확인\s?문(?:제|항)|형성\s?평가|(?:연습|평가|객관식|주관식|O\s?/?\s?X)\s?문(?:제|항)"
    r"|(?<![\d,])\d{1,2}\s?(?:개\s?)?문(?:제|항)\s?(?:을|를)?\s?(?:넣|내|포함|추가|출제|만들|구성)")


#: Table-of-contents titles.
_AGENDA_TITLE = re.compile(r"목차|발표\s*순서|차례|순서|agenda|contents|overview", re.I)
_FILLER_LAYOUTS = {"statement", "quote", "big-number", "section", "agenda"}
#: Merge/shorten instruction, not a part's own words (「결과 병합」).
_MERGE_ASK = re.compile(
    r"한\s{0,8}장(?:으로|에)\s{0,8}(?:합|묶|넣|정리)|합쳐\s{0,8}(?:줘|서|라|주)|합치고|묶어\s{0,8}(?:줘|서|라)|"
    r"줄여\s{0,8}(?:줘|서|라|주)|줄이고|\d{1,15}\s{0,8}장으로\s{0,8}줄"
)


#: a slide that holds the quiz
_QUIZ_TITLE = re.compile(r"퀴즈|문항|확인\s?문제|형성\s?평가|평가\s?문제|quiz", re.I)


def keep_asked_quiz(plan: list[dict], request: str, most: int | None) -> list[dict]:
    """A quiz the request asks for (「마지막에 퀴즈 한 장」) gets its slide: before a closing
    slide, else last. Within `most` (the exact count or the range's top) by dropping a divider
    or the agenda first; left as planned when only content would have to go."""
    from app.services.context import lead_instruction

    if not plan or not _ASKS_QUIZ.search(lead_instruction(request or "")):
        return plan
    if any(_QUIZ_TITLE.search(str(slide.get("title") or "")) for slide in plan):
        return plan
    quiz = {"title": "퀴즈" if re.search(r"[가-힣]", request) else "Quiz", "layout": "bullets"}
    at = len(plan) - 1 if len(plan) > 1 and plan[-1].get("layout") == "closing" else len(plan)
    out = [*plan[:at], quiz, *plan[at:]]
    if most and len(out) > most:
        out = fit_count(out, most)
    return out if not most or len(out) <= most else plan


def keep_enumerated(plan: list[dict], request: str, wanted: int | None) -> list[dict]:
    """Keeps every listed part on its own slide (split merges, add missing, trim filler)."""
    items = enumerated_items(request)
    if not plan or not items:
        return plan
    # merge asks or too-small counts: planner's call
    if _MERGE_ASK.search(request) or (wanted and len(items) + 2 > wanted):
        return plan
    # 「한 줄 요약」: statement slide, not split or renamed
    one_liners = {i for i in items if re.search(r"한\s*줄|요약|메시지|핵심\s*문장", i)}
    if one_liners and any(s.get("layout") in ("statement", "quote") for s in plan):
        items = [i for i in items if i not in one_liners]
    out: list[dict] = []
    for slide in plan:
        title = str(slide.get("title") or "")
        covered = [item for item in items if _covers(title, item)]
        first_seen = (
            any(_covers(str(o.get("title") or ""), covered[0]) for o in out) if covered else True
        )
        if len(covered) >= 2 and not first_seen:
            out.append({**slide, "title": covered[0]})
            for item in covered[1:]:
                out.append({"title": item, "layout": "bullets"})
        else:
            out.append(slide)
    # requested agenda isn't filler
    asked_agenda = bool(re.search(r"목차|차례|agenda", request, re.I))
    fillers = _FILLER_LAYOUTS - ({"agenda"} if asked_agenda else set())
    # unrequested closing yields to listed parts
    if not re.search(r"마무리|맺음|끝인사|클로징|closing|감사\s*인사", request, re.I):
        fillers = fillers | {"closing"}
    for item in items:
        if any(_covers(str(o.get("title") or ""), item) for o in out):
            continue
        # renamed part: orphan body slide takes the user's name
        orphan = next(
            (
                o for o in out
                if o.get("layout") not in (*_STRUCTURAL, "closing", "statement", "quote")
                and not any(_covers(str(o.get("title") or ""), i) for i in items)
            ),
            None,
        )
        if orphan is not None:
            orphan["title"] = item
            continue
        droppable = sum(
            1 for o in out
            if o.get("layout") in fillers
            and not any(_covers(str(o.get("title") or ""), i) for i in items)
        )
        if wanted and len(out) + 1 > wanted and not droppable:
            # no room: part stays merged
            log.info("deck outline: no room for listed part %r", item)
            continue
        at = len(out) - 1 if out and out[-1].get("layout") == "closing" else len(out)
        out.insert(at, {"title": item, "layout": "bullets"})
    if wanted and len(out) > wanted:
        for index in range(len(out) - 1, -1, -1):
            if len(out) <= wanted:
                break
            slide = out[index]
            title = str(slide.get("title") or "")
            if slide.get("layout") in fillers and not any(_covers(title, i) for i in items):
                del out[index]
    if [o.get("title") for o in out] != [o.get("title") for o in plan]:
        log.info(
            "deck outline realigned to the listed parts: %s",
            " · ".join(str(o.get("title") or "") for o in out),
        )
    return out


def ensure_agenda(plan: list[dict]) -> list[dict]:
    """Decks over six slides get an `agenda` after the cover (or an agenda-titled early slide)."""
    if len(plan) <= 6 or any(item.get("layout") == "agenda" for item in plan):
        return plan
    for item in plan[1:4]:
        if _AGENDA_TITLE.search(str(item.get("title") or "")):
            item["layout"] = "agenda"
            return plan
    # an English deck's agenda reads 「Agenda」 (its titles say the deck's language)
    english = output_language.reads_english(" ".join(str(item.get("title") or "")
                                                      for item in plan))
    plan.insert(1, {"title": "Agenda" if english else "발표 순서", "layout": "agenda"})
    return plan
