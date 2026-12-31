"""Date and place of minutes."""

from __future__ import annotations

import datetime as dt
import re

from app.services import doc_formats, placeholders
from app.services.report_checks.common import _FULL_DATE, _column, _owner_due, _words, tables
from app.services.report_checks.dates import _NO_BASE
from app.services.report_checks.record import Prepass

_ISO_IN = re.compile(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})|(?<!\d)(\d{1,2})\s{0,2}(?:[/.]|월\s{0,2})(\d{1,2})(?!\d)")


def _cell_dates(cell: str) -> list[tuple[int | None, int, int]]:
    out = []
    for m in _ISO_IN.finditer(cell or ""):
        if m.group(1):
            out.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
        else:
            out.append((None, int(m.group(4)), int(m.group(5))))
    return out


def bound_rows(row_text: str, dates: list[dict]) -> list[dict]:
    """Resolved dates whose source line is this row's (most shared words)."""
    words = _words(row_text)
    if not words:
        return []
    scored = []
    for d in dates:
        overlap = len(words & _words(d.get("source_line", "")))
        if overlap:
            scored.append((overlap, d))
    if not scored:
        return []
    best = max(s for s, _ in scored)
    return [d for s, d in scored if s == best]


_REPEAT_CELL = re.compile(r"(?:매주|격주)\s{0,2}[월화수목금토일]요일")


# ── minutes with no meeting date ──

_WD = "월화수목금토일"
#: written day: 「2026년 10월 8일(목)」, 「10월 8일」, 「2026-10-08」, optional time
_SOME_DAY = (r"(?:(?:20\d{2}\s{0,2}년\s{0,2})?\d{1,2}\s{0,2}월\s{0,2}\d{1,2}\s{0,2}일"
             r"|20\d{2}\s{0,2}[-./]\s{0,2}\d{1,2}\s{0,2}[-./]\s{0,2}\d{1,2}\.?)"
             rf"(?:\s{{0,2}}\([{_WD}]\))?"
             r"(?:\s{0,2}(?:오전|오후|저녁|밤)?\s{0,2}\d{1,2}\s{0,2}(?:시|:\d{2})(?:\s{0,2}\d{1,2}\s{0,2}분)?)?")
#: day stated as the meeting's: 「10월 8일에 열린 … 회의」
_MEETING_DAY = re.compile(
    rf"(?P<day>{_SOME_DAY})(?P<tail>\s{{0,2}}(?:에\s{{0,2}})?(?:열린|열렸던|개최된|진행된|진행한|있었던|가진|한)"
    r"\s{1,3}(?:[^\s.\n]{1,14}\s{1,3}){0,4}?[^\s.\n]{0,14}(?:회의|미팅|모임|간담회))"
    rf"|(?P<lead>(?:회의\s{{0,2}}(?:일시|일자|날짜|일)|개최\s{{0,2}}일시?)\s{{0,2}}(?:[:：]|은|는)?\s{{0,2}})(?P<day2>{_SOME_DAY})"
)
_RELATIVE_DUE = re.compile(
    rf"다음\s{{0,2}}주|이번\s{{0,2}}주|다다음\s{{0,2}}주|모레|내일|글피|이번\s{{0,2}}달|다음\s{{0,2}}달|\d\s{{0,2}}주\s{{0,2}}(?:뒤|후)"
    rf"|[{_WD}]요일"
)
UNDATED_NOTE = "회의 일자 미기재로 날짜 미확정"


def _day_known(day: str, known: str) -> bool:
    """Whether material or request writes this month and day (「Oct 28」 too)."""
    from app.services import weekdays

    found = _cell_dates(weekdays.english_days(day))
    if not found:
        return False
    _, month, date = found[0]
    flat = re.sub(r"\s+", "", weekdays.english_days(known or ""))
    return any(sp in flat for sp in (f"{month}월{date}일", f"{month}/{date}", f"{month}.{date}",
                                     f"-{month:02d}-{date:02d}", f"{month:02d}.{date:02d}"))


#: a body line giving the meeting day as a blank: 「| 일시 | [회의 일자] |」, 「일시: [회의 일자]」
#: the English head label of a field, for a body row written in English (`doc_formats.EN_LABELS`)
_EN_DAY, _EN_PLACE = (re.escape(doc_formats.EN_LABELS[k]) for k in ("일시", "장소"))
_BLANK_DAY_ROW = re.compile(
    r"^(?P<lead>\s{0,4}(?:\|\s{0,3}|[-*>]\s{0,3})?(?:\*\*)?"
    rf"(?:(?:회의\s{{0,2}})?(?:일시|일자|날짜)|(?:Meeting\s{{1,2}})?{_EN_DAY})(?:\*\*)?"
    r"\s{0,3}(?:\||[:：])\s{0,3})(?P<blank>\[[^\[\]\n]{0,12}\])(?P<tail>\s{0,3}\|?\s{0,3})$", re.M)


#: a body line giving the meeting place as nothing: 「- 장소: 미정」, 「| 장소 | [장소] |」
_BLANK_PLACE_ROW = re.compile(
    r"^(?P<lead>\s{0,4}(?:\|\s{0,3}|[-*>]\s{0,3})?(?:\*\*)?"
    rf"(?:(?:회의\s{{0,2}})?장소|(?:Meeting\s{{1,2}})?{_EN_PLACE})(?:\*\*)?"
    r"\s{0,3}(?:\||[:：])\s{0,3})(?P<blank>미정|TBD|\[[^\[\]\n]{0,12}\]|-|—)"
    r"(?P<tail>\s{0,3}\|?\s{0,3})$",
    re.M)
#: a section about the next meeting, whose place is another one
_NEXT_HEADING = re.compile(r"다음|차기|향후|[Nn]ext")


#: head labels of the meeting's day
_DAY_FIELDS = ("일시", "회의 일시", "일자")


def minutes_head_place(sections: list[dict], head: dict | None) -> list[dict]:
    """The body's blank meeting place agrees with the head: the head's place, or, with the
    head blank too, the line goes (「[장소]」 in the head and 「미정」 in the overview read as two
    answers; the head is where the person fills it)."""
    place = next((str(f[1] if len(f) > 1 else "").strip() for f in (head or {}).get("fields") or []
                  if f and doc_formats.head_key(f[0]) in ("장소", "회의 장소")), None)
    if place is None:
        return sections
    known = place if place and not placeholders.is_blank(place) else ""

    def settle(m: re.Match) -> str:
        return m.group("lead") + known + m.group("tail") if known else "\x00"

    out = []
    for sec in sections:
        content = str(sec.get("content") or "")
        if _NEXT_HEADING.search(str(sec.get("heading") or "")) or not _BLANK_PLACE_ROW.search(content):
            out.append(sec)
            continue
        lines = _BLANK_PLACE_ROW.sub(settle, content).split("\n")
        out.append({**sec, "content": "\n".join(ln for ln in lines if ln != "\x00")})
    return out


def minutes_head_day(sections: list[dict], head: dict | None, pre: Prepass | None) -> list[dict]:
    """A blank meeting day in the body (the overview table's 일시) takes the head's, when code
    resolved that day; else it stays. A blank place takes the head's (`minutes_head_place`)."""
    sections = minutes_head_place(sections, head)
    if not head or pre is None or not pre.base_date:
        return sections
    day = next((str(f[1]) for f in head.get("fields") or []
                if len(f) >= 2 and doc_formats.head_key(f[0]) in _DAY_FIELDS), "")
    if not day.startswith(pre.base_date):
        return sections
    return [{**sec, "content": _BLANK_DAY_ROW.sub(
        lambda m: m.group("lead") + day + m.group("tail")
        if placeholders.is_blank(m.group("blank")) else m.group(0), str(sec.get("content") or ""))}
        for sec in sections]


def minutes_undated(sections: list[dict], dates: list[dict], known: str) -> tuple[list[dict], list[str]]:
    """No meeting date known: meeting day → 「[회의 일자]」, word/invented deadlines → 「[기한]」 + 비고."""
    words = [d for d in dates if d.get("status") == _NO_BASE]
    out = [dict(s) for s in sections]
    codes: list[str] = []

    def meeting_day(m: re.Match) -> str:
        if m.group("day"):
            if _day_known(m.group("day"), known):
                return m.group(0)
            codes.append("minutes_meeting_day")
            return "[회의 일자]" + m.group("tail")
        if _day_known(m.group("day2"), known):
            return m.group(0)
        codes.append("minutes_meeting_day")
        return m.group("lead") + "[회의 일자]"

    for k, sec in enumerate(out):
        lines = str(sec.get("content") or "").split("\n")
        for i, line in enumerate(lines):
            if not line.lstrip().startswith(("|", "```", "#", "!")):
                lines[i] = _MEETING_DAY.sub(meeting_day, line)
        out[k] = {**sec, "content": "\n".join(lines)}
    for table in tables(out):
        owner, due = _owner_due(table.header)
        if owner is None or due is None:
            continue
        note = _column(table.header, r"비고|사유|메모|원문")
        content = str(out[table.section].get("content") or "")
        for line, row in table.rows:
            if len(row) <= due:
                continue
            when = row[due].strip(" *")
            if not when or placeholders.is_blank(when) or re.fullmatch(
                    r"\(?(?:미정|확인\s{0,2}필요|해당\s{0,2}없음|완료|-|—)\)?", when):
                continue
            dated = bool(_cell_dates(when))
            value = "[기한]"
            if repeat := _REPEAT_CELL.search(when):
                if not dated or _day_known(when, known):
                    continue
                value, said = repeat.group(0), ""
            elif _RELATIVE_DUE.search(when) and not dated:
                said = re.sub(r"\s{0,2}까지\s{0,2}$", "", when)
            elif dated and not _day_known(when, known):
                hits = bound_rows(" ".join(c for j, c in enumerate(row) if j != due), words)
                said = hits[0]["text"] if hits else ""
            else:
                continue
            row = list(row)
            row[due] = value
            if value == "[기한]" and note is not None and len(row) > note:
                why = (f"원문 「{said}」, " if said and said not in row[note] else "") + UNDATED_NOTE
                kept = row[note].strip(" -—")
                row[note] = f"{kept}, {why}" if kept and UNDATED_NOTE not in kept else (kept or why)
            content = content.replace(line, "| " + " | ".join(row) + " |", 1)
            codes.append("minutes_undated_due")
        out[table.section] = {**out[table.section], "content": content}
    return out, codes


#: a yearless day written in the head: 「10/14」, 「10월 14일 (화) 10시」
_HEAD_DAY = re.compile(
    rf"^(?P<m>\d{{1,2}})\s{{0,2}}(?:/|월\s{{0,2}})(?P<d>\d{{1,2}})(?![\d/])(?:\s{{0,2}}일)?"
    rf"(?:\s{{0,2}}\(\s{{0,2}}(?P<wd>[{_WD}])(?:요일)?\s{{0,2}}\)|\s{{1,2}}(?P<wd2>[{_WD}])(?:요일)?(?![가-힣]))?")


#: weekday names of an English head, Monday first as `_WD`
_WD_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_EN_WEEKDAY = re.compile(r"\(?(mon|tue|wed|thu|fri|sat|sun)[a-z]{0,6}\.?\)?(?![A-Za-z])", re.I)


def _head_day(day: dt.date, english: bool) -> str:
    """「2026-10-14(수)」, in an English head 「2026-10-14 (Wed)」."""
    return (f"{day.isoformat()} ({_WD_EN[day.weekday()]})" if english
            else f"{day.isoformat()}({_WD[day.weekday()]})")


def _head_year(written: str, pre: Prepass, today: dt.date | None, english: bool = False) -> str:
    """「10/14」 to 「2026-10-14(수)」: the read meeting date, else the year nearest today when
    clear, else 「[연도]」; a weekday the person wrote is kept, flagged if the calendar differs."""
    from app.services import weekdays

    # 「2026년 10/14」: the year the person gave, the day in one form
    year = re.match(r"(20\d{2})\s{0,2}(?:년|[.-])\s{0,2}(?=\d{1,2}\s{0,2}(?:/|월))", written)
    if year:
        written = written[year.end():]
    m = _HEAD_DAY.match(written)
    if not m or _FULL_DATE.search(written):
        return year.group(0) + written if year else written
    month, dom = int(m.group("m")), int(m.group("d"))
    day = None
    if year:
        try:
            day = dt.date(int(year.group(1)), month, dom)
        except ValueError:
            return year.group(0) + written
    elif pre.base_date:
        try:
            base = dt.date.fromisoformat(pre.base_date)
            day = base if (base.month, base.day) == (month, dom) else None
        except ValueError:
            day = None
    if day is None and not year and today is not None and (
            near := weekdays._nearest(month, dom, today)):
        day = near[0] if near[1] else None
    rest = written[m.end():].strip()
    said = m.group("wd") or m.group("wd2")
    if day is None:
        if english:
            return " ".join(filter(None, [f"[Year] {month}/{dom}", rest]))
        return " ".join(filter(None, [f"[연도] {month}월 {dom}일" + (f"({said})" if said else ""), rest]))
    real = _WD[day.weekday()]
    if english:
        # 「10/14 Tue 10am」: the weekday the person wrote, in English
        if said is None and (w := _EN_WEEKDAY.match(rest)):
            said, rest = _WD[_WD_EN.index(w.group(1).title())], rest[w.end():].strip()
        mark = "" if not said or said == real else (
            f" (needs checking: the calendar gives {_WD_EN[day.weekday()]})")
        return " ".join(filter(None, [_head_day(day, True) + mark, rest]))
    mark = real if not said or said == real else f"{said}, 확인 필요: 달력상 {real}요일"
    return " ".join(filter(None, [f"{day.isoformat()}({mark})", rest]))


def minutes_head(block: dict | None, pre: Prepass | None,
                 today: dt.date | None = None) -> dict | None:
    """Head 일시: code-read meeting date, else 「[회의 일자]」, never guessed from today; a
    yearless written day gets its year."""
    if not block or pre is None or "meeting-date" not in pre.settings.head:
        return None
    fields = [list(f) for f in block.get("fields") or []]
    at = next((i for i, f in enumerate(fields) if f and doc_formats.head_key(f[0]) in _DAY_FIELDS),
              None)
    if at is None or len(fields[at]) < 2:
        return None
    written = str(fields[at][1] or "").strip()
    english = block.get("language") == "en"
    if written and not placeholders.is_blank(written):
        dated = _head_year(written, pre, today, english)
        if dated == written:
            return None
        fields[at][1] = dated
        return {**block, "fields": fields}
    if pre.base_source and pre.base_date:
        try:
            fields[at][1] = _head_day(dt.date.fromisoformat(pre.base_date), english)
        except ValueError:
            return None
    elif not pre.base_source:
        fields[at][1] = placeholders.blank(str(fields[at][0])) if english else "[회의 일자]"
    return {**block, "fields": fields}
