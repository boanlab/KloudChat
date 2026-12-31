"""What is missing is added, never rewritten."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.services import key_figures
from app.services.report_checks.common import _REQ_ID, _VALIDITY
from app.services.report_checks.compare import _shown, _status_cell, _unverified_options
from app.services.report_checks.dates import _day_matches, _days_in, _lead_verdict
from app.services.report_checks.gaejo import _ATTACHMENT, summary_lines
from app.services.report_checks.pages import _whole
from app.services.report_checks.record import Prepass


def lead_dates_missing(sections: list[dict], lead: dict | None) -> list[dict]:
    """Lead-time rows whose computed date is never written."""
    whole = _whole(sections)
    days = _days_in(whole)
    return [r for r in (lead or {}).get("items") or [] if r.get("status") == "ok"
            and not any(_day_matches(d, r["date"]) for d in days)]


# ── after writing: add missing, never rewrite ──


@dataclass(slots=True)
class Amendment:
    section: int
    code: str
    instruction: str
    missing: Callable[[list[dict]], bool]
    append: str = ""
    #: shown only; add-only edit can't fix
    report_only: bool = False


def _section_for(sections: list[dict], pattern: str, fallback: int = -1) -> int:
    rx = re.compile(pattern)
    for index, sec in enumerate(sections):
        if rx.search(str(sec.get("heading") or "")):
            return index
    return fallback if fallback >= 0 else len(sections) - 1


def _summary_instruction(lines: int) -> str:
    """Summary callout ask: 「핵심」 then `lines` lines (conclusion, decision needed)."""
    if lines == 2:
        return ("Add a callout block, opened by the line 「```callout」, at the very start of this section. Its "
                "first line is 「핵심」, the "
                "second one line of conclusion, the third one line of the decision needed (the next action "
                "if none) — plain lines, not list items. End both lines in the noun form (명사형), and use only "
                "content and numbers in the document.")
    return ("Add a callout block, opened by the line 「```callout」, at the very start of this section. Its "
            f"first line is 「핵심」, then exactly {lines} plain lines (not list items) that sum up the "
            "conclusion and what must be decided or done next. Use only content and numbers in the "
            "document.")


def amendments(pre: Prepass | None, sections: list[dict], material: str, request: str,
               conflicts: list[key_figures.Conflict], title_block: dict | None = None) -> list[Amendment]:
    """Missing required content: pipeline `amend` names and the summary callout."""
    if pre is None or not sections:
        return []
    out: list[Amendment] = []
    whole = _whole(sections)
    amend, structure = pre.settings.amend, pre.settings.structure
    if "requirement-ids" in amend:
        wanted = list(dict.fromkeys(_REQ_ID.findall(material)))
        if len(wanted) >= 2:
            missing = [i for i in wanted if i not in whole]
            if missing:
                lines = {i: next((ln.strip()[:160] for ln in material.splitlines() if i in ln), "")
                         for i in missing}
                index = _section_for(sections, r"요구\s{0,2}사항|대응", fallback=max(
                    range(len(sections)), key=lambda k: len(_REQ_ID.findall(str(sections[k].get("content") or "")))))
                out.append(Amendment(
                    index, "requirement_missing",
                    "Append the requirement-ID rows missing from the 요구사항 대응표 to the end of the table, "
                    "with the same columns. Write the 대응 방안 only as far as the material covers it; "
                    "otherwise leave 「[대응 방안]」:\n" + "\n".join(
                        f"- {i}: {lines[i]}" for i in missing[:20]),
                    lambda secs, ids=missing: any(i not in _whole(secs) for i in ids)))
    if "quote-validity" in amend:
        stated = next((m.group(1).strip() for m in _VALIDITY.finditer(f"{request}\n{material}")), "")
        values = " ".join(str(v) for _, v in (title_block or {}).get("fields") or [])
        if stated and "유효" not in whole and stated not in values:
            index = _section_for(sections, r"견적|가격|금액")
            out.append(Amendment(index, "validity_missing", "", lambda secs: "유효" not in _whole(secs),
                                 append=f"- 견적 유효기간: {stated}"))
    if pre.lead and (absent := lead_dates_missing(sections, pre.lead)):
        # span like 「8주」: computed dates and deadline standing added as one line
        index = _section_for(sections, r"검토|문제|비교|분석|일정")
        starts = ", ".join(dict.fromkeys(f"{r['anchor']} {r['start']}" for r in absent))
        said = ", ".join(f"{r['label'] or r['text']} {r['date']}"
                         + (f"({_lead_verdict(r)})" if r.get("deadline") else "") for r in absent[:8])
        out.append(Amendment(
            index, "lead_date_missing", "", lambda secs, lead=pre.lead: bool(lead_dates_missing(secs, lead)),
            append=f"- 납기 날짜({starts} 기준): {said}"))
    if want := structure.summary_lines:
        lines = summary_lines(sections)
        first = next((i for i, s in enumerate(sections)
                      if not _ATTACHMENT.match(str(s.get("heading") or ""))), 0)
        if lines is None:
            out.append(Amendment(
                first, "summary_missing", _summary_instruction(want),
                lambda secs: summary_lines(secs) is None))
        elif lines != want:
            out.append(Amendment(
                first, "summary_lines", "",
                lambda secs, n=want: summary_lines(secs) not in (None, n), report_only=True))
    if "option-status" in amend and pre.musts:
        index = _section_for(sections, r"필수|조건|상태|판정|비교")
        for option, row in pre.musts["options"].items():
            if row["status"] == "충족":
                continue
            word = row["status"]
            marked = re.compile(re.escape(option) + r"[^\n]{0,80}" + re.escape(word)
                                + "|" + re.escape(word) + r"[^\n]{0,20}" + re.escape(option))
            if marked.search(whole) or _status_cell(sections, option, word):
                continue
            reason = "; ".join(row["failed"]) if word == "탈락" else ", ".join(row["unknown"]) + " 자료 없음(확인 필요)"
            out.append(Amendment(
                index, "status_missing", "",
                lambda secs, rx=marked, o=option, w=word: not rx.search(_whole(secs))
                and not _status_cell(secs, o, w),
                append=f"- {option}: {word} — {reason}"))
    if "conflict-values" in amend:
        for conflict in conflicts:
            absent = [v for v in conflict.values if not _shown(v["value"], whole)]
            if not absent:
                continue
            index = _section_for(sections, r"충돌|상충|다른\s{0,2}값")
            listed = "\n".join(
                f"- {v['value']}" + (f" ({', '.join(x for x in (v.get('where'), v.get('when')) if x)})"
                                     if v.get("where") or v.get("when") else "")
                + (f" — 자료: 「{v['line'][:100]}」" if v.get("line") else "") for v in conflict.values)
            out.append(Amendment(
                index, "conflict_missing",
                f"The material gives different values for 「{conflict.name}」. Write the two values side by "
                f"side with their source and time, and state in one line which value you followed (in a "
                f"table, append a row):\n{listed}",
                lambda secs, c=conflict: any(not _shown(v["value"], _whole(secs)) for v in c.values)))
    if "unverified-options" in amend:
        unverified = _unverified_options(sections, list((pre.scores or {}).get("options") or {}))
        if unverified:
            index = _section_for(sections, r"확인|위험|리스크")
            body = str(sections[index].get("content") or "")
            absent = [o for o in unverified if o not in body]
            if absent:
                out.append(Amendment(
                    index, "unverified_missing",
                    "Append to this section the alternatives left as 「조건 미확인」 and what must be "
                    "checked for each: " + ", ".join(absent),
                    lambda secs, i=index, a=absent: any(o not in str(secs[i].get("content") or "") for o in a)))
    return out
