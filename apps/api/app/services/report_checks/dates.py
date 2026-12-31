"""Meeting dates, lead times and dues."""

from __future__ import annotations

import datetime as dt
import re

from app.services.report_checks.common import _FULL_DATE, _MEETING, cells, tables
from app.services.verify import Doc, Finding

#: yearless day with weekday: 「10/8(목)」, 「10월 8일(목)」, 「10. 8.(목)」
_DAY_WITH_WEEKDAY = re.compile(
    r"(?<![\d./])(\d{1,2})\s{0,2}(?:[/.]|월)\s{0,2}(\d{1,2})\s{0,2}(?:일|\.)?\s{0,2}\(([월화수목금토일])\)")
#: …weekday first: 「목요일(10/15)」, 「목(10월 15일)」
_WEEKDAY_WITH_DAY = re.compile(
    r"([월화수목금토일])(?:요일)?\s{0,2}\(\s{0,2}(\d{1,2})\s{0,2}(?:[/.]|월)\s{0,2}(\d{1,2})"
    r"\s{0,2}일?\s{0,2}\)")
#: a meeting still to come: 「다음 주 목요일(10/15) … 회의」
_UPCOMING = re.compile(r"다음\s{0,2}주|이번\s{0,2}주|다음\s{0,2}달|내일|모레|예정|열릴|열\s|있을")
#: yearless day without a weekday: 「10/15」, 「10월 15일」
_YEARLESS_DAY = re.compile(r"(?<![\d./])(\d{1,2})\s{0,2}(?:/|월\s{0,2})(\d{1,2})(?![\d/])\s{0,2}일?")
_WEEKDAYS = "월화수목금토일"


def _year_of(month: int, day: int, weekday: str, today: dt.date) -> dt.date | None:
    """Date this year or last (or early next year, within 60 days) matching the weekday;
    None if none or several (ask, don't guess)."""
    found = []
    for year in (today.year, today.year - 1, today.year + 1):
        try:
            date = dt.date(year, month, day)
        except ValueError:
            continue
        if year > today.year and (date - today).days > 60:
            continue
        if _WEEKDAYS[date.weekday()] == weekday:
            found.append(date)
    return found[0] if len(found) == 1 else None


def _upcoming_day(month: int, day: int, today: dt.date) -> dt.date | None:
    """A meeting still to come on a yearless day: the one from today to 120 days ahead."""
    for year in (today.year, today.year + 1):
        try:
            date = dt.date(year, month, day)
        except ValueError:
            continue
        if 0 <= (date - today).days <= 120:
            return date
    return None


#: a deadline or start day, not a meeting's: 「10/23(금)까지」, 「11/2(월)부터」
_DUE_TAIL = re.compile(r"\s{0,2}(?:\([월화수목금토일]\))?\s{0,2}(?:까지|마감|부터|이전|전에|내로)")
#: clause end in a one-line memo: 「…주간회의. 참석 …」, not 「10. 8.」
_CLAUSE_END = re.compile(r"(?<!\d)\.(?!\s{0,2}\d)|[;。]")


def _meeting_clauses(line: str) -> list[str]:
    """Clauses of a line that name a meeting, the next meeting's clause aside."""
    return [c for c in _CLAUSE_END.split(_NEXT_MEETING.sub(" ", line)) if _MEETING.search(c)]


def _own_days(pattern: re.Pattern, clause: str) -> list[re.Match]:
    """Day matches in a meeting clause, deadlines (「10/23(금)까지」) aside."""
    return [m for m in pattern.finditer(clause) if not _DUE_TAIL.match(clause, m.end())]


def _weekday_year(text: str, today: dt.date) -> int | None:
    """The one year every weekday-marked day in the text agrees on (「10/23(금)」, 「11/2(월)」)."""
    years: set[int | None] = set()
    for m in _DAY_WITH_WEEKDAY.finditer(text or ""):
        day = _year_of(int(m.group(1)), int(m.group(2)), m.group(3), today)
        years.add(day.year if day else None)
    for m in _WEEKDAY_WITH_DAY.finditer(text or ""):
        day = _year_of(int(m.group(2)), int(m.group(3)), m.group(1), today)
        years.add(day.year if day else None)
    return years.pop() if len(years) == 1 and None not in years else None


def meeting_date(request: str, material: str, today: dt.date | None = None) -> dt.date | None:
    """Meeting date from the person or material header: the day in the clause naming the meeting
    (not a deadline's or the next meeting's). Yearless days resolved by weekday, by the year other
    weekdays fix, or as the next such day for a meeting to come."""
    from app.services import source_focus

    if (named := source_focus.named_day(request)) and _MEETING.search(named[3]) and (
            source_focus.RECORD_KIND.search(named[3]) or not _UPCOMING.search(request or "")):
        year, month, day, kind = named
        found = source_focus.resolve_day(
            year, month, day, material,
            (today or dt.date.today()) if source_focus.RECORD_KIND.search(kind) else None)
        if found is not None:
            return found
    for text in (request, material):
        for line in (text or "").splitlines():
            if (m := _FULL_DATE.search(line)) and _MEETING.search(line):
                try:
                    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                except ValueError:
                    continue
    today = today or dt.date.today()
    for text in (request, material):
        year = _weekday_year(text, today)
        for line in (text or "").splitlines():
            for clause in _meeting_clauses(line):
                if days := _own_days(_DAY_WITH_WEEKDAY, clause):
                    m = days[0]
                    month, day, weekday = int(m.group(1)), int(m.group(2)), m.group(3)
                elif days := _own_days(_WEEKDAY_WITH_DAY, clause):
                    m = days[0]
                    month, day, weekday = int(m.group(2)), int(m.group(3)), m.group(1)
                elif year and (days := _own_days(_YEARLESS_DAY, clause)):
                    try:
                        return dt.date(year, int(days[0].group(1)), int(days[0].group(2)))
                    except ValueError:
                        continue
                else:
                    continue
                if found := _year_of(month, day, weekday, today):
                    return found
    for line in (request or "").splitlines():
        # 「다음 주 목요일(10/15) 14시 주간회의」: a meeting to come is this year's next one
        if _MEETING.search(line) and _UPCOMING.search(line) and (
                m := _YEARLESS_DAY.search(line)):
            if found := _upcoming_day(int(m.group(1)), int(m.group(2)), today):
                return found
    return None


#: attached file heading: 「## 녹음_연구실주간미팅_20261014_1000.mp3」
_FILE_HEADING = re.compile(r"^#{2,3}\s{1,3}(\S[^\n]{0,200}\.[A-Za-z0-9]{2,5})\s{0,3}$")
_FILE_DATE = re.compile(r"(?<!\d)(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)")


def file_date(material: str) -> dt.date | None:
    """Date in an attached file's name (20261014, 2026-10-14, 2026_10_14)."""
    for line in (material or "").splitlines():
        if not (head := _FILE_HEADING.match(line.strip())):
            continue
        for m in _FILE_DATE.finditer(head.group(1)):
            try:
                return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
    return None


#: 「오늘 회의」, 「어제 한 미팅」 — not 「오늘까지 회의록」 (due) or 「오늘 회의록」 (document)
_SAID_DAY = re.compile(
    r"(?<![가-힣])(오늘|금일|어제|어저께|그저께|그제)(?!\s{0,2}(?:까지|중|안에|내로))"
    r"(?:\s{1,3}[가-힣A-Za-z0-9]{1,10}){0,3}?\s{0,3}(?:회의|미팅|모임|간담회|세미나)(?!록)"
)
#: gap-card answer merged into request: 「- 회의 일시: 10월 7일 오후 2시」
_ANSWERED_DAY = re.compile(r"회의\s{0,2}일시\s{0,2}[:：]\s{0,4}(\d{1,2})\s{0,2}(?:월|[/.])\s{0,2}(\d{1,2})")
#: the same answer giving the year only (「- 회의 일시: 2026」): the memo's day takes it
_ANSWERED_YEAR = re.compile(
    r"회의\s{0,2}일시\s{0,2}[:：]\s{0,4}((?:19|20)\d{2})\s{0,2}년?\s{0,2}$", re.M)
_DAYS_BACK = {"오늘": 0, "금일": 0, "어제": 1, "어저께": 1, "그저께": 2, "그제": 2}


def meeting_base(request: str, material: str, today: dt.date | None,
                 nearest: bool = False) -> tuple[dt.date | None, str]:
    """Relative-date base and source: text, file name, or 'today/yesterday' (KST); never handover
    day. `nearest` (year question asked or skipped): a yearless meeting day takes the year nearest
    today when clear."""
    from app.services import weekdays

    request, material = weekdays.english_days(request), weekdays.english_days(material)
    if found := meeting_date(request, material, today):
        return found, "text"
    if found := file_date(material):
        return found, "file"
    if year := _ANSWERED_YEAR.search(request or ""):
        for text in (request, material):
            for line in (text or "").splitlines():
                if _MEETING.search(line) and (m := _YEARLESS_DAY.search(line)):
                    try:
                        return dt.date(int(year.group(1)), int(m.group(1)), int(m.group(2))), "text"
                    except ValueError:
                        break
    if today and (said := _ANSWERED_DAY.search(request or "")):
        # yearless 「회의 일시」 answer: latest such day not after today
        try:
            day = dt.date(today.year, int(said.group(1)), int(said.group(2)))
        except ValueError:
            day = None
        if day is not None:
            if day > today:
                day = day.replace(year=today.year - 1)
            return day, "text"
    if today and (said := _SAID_DAY.search(request or "")):
        return today - dt.timedelta(days=_DAYS_BACK[said.group(1)]), "said:" + said.group(1)
    if nearest and today and (day := _nearest_meeting_day(request, material, today)):
        return day, "near"
    return None, ""


#: the next meeting's clause: 「다음 회의 10/21 화 10시 3층 회의실.」
_NEXT_MEETING = re.compile(
    r"(?:(?:다음|차기)\s{0,2}(?:회의|모임|미팅)|[Nn]ext\s{1,2}(?:meeting|sync))[^\n;]*?"
    r"(?=(?<!\d)\.(?!\s{0,2}\d)|[\n;]|$)")


def _nearest_meeting_day(request: str, material: str, today: dt.date) -> dt.date | None:
    """The first yearless day on a meeting line (the next meeting's clause aside), in the year
    nearest today when that day is within `weekdays._SURE_DAYS`."""
    from app.services import weekdays

    for text in (request, material):
        for line in (text or "").splitlines():
            for clause in _meeting_clauses(line):
                if days := _own_days(_YEARLESS_DAY, clause):
                    near = weekdays._nearest(int(days[0].group(1)), int(days[0].group(2)), today)
                    return near[0] if near and near[1] else None
    return None


def _base_words(source: str) -> str:
    """Base-date source, as step and date block word it."""
    if source == "file":
        return "첨부 파일 이름의 날짜"
    if source == "near":
        return "연도 없는 회의 날짜를 대화 날짜에 가장 가까운 해로 셈"
    if source.startswith("said:"):
        return f"요청의 「{source[5:]}」을 대화 날짜(한국 시간)로 셈"
    return ""


#: date-calc reading with no meeting date: words kept, no date
_NO_BASE = "no_base"


def _undated(rows: list[dict], probe: dt.date) -> list[dict]:
    """Stand-in-base rows with relative dates turned back into words; written-out dates stay."""
    out = []
    for row in rows:
        if row.get("base_kind") == "meeting" and row.get("base_date") == probe.isoformat():
            if row.get("kind") in ("full_date", "month_day"):
                continue
            row = {"text": row["text"], "kind": row.get("kind", ""), "status": _NO_BASE,
                   "source_line": row.get("source_line", ""), "line": row.get("line", 0),
                   "base_date": "", "base_kind": ""}
        out.append(row)
    return out


_SPEAKER = re.compile(r"^\s{0,4}[^\s:|#]{1,12}\s{0,2}:\s")


def _with_context(rows: list[dict], material: str) -> None:
    """Row context: own line, plus the line before in a transcript (names the task the reply dates)."""
    lines = (material or "").splitlines()
    for row in rows:
        number = int(row.get("line") or 0)
        own = lines[number - 1] if 0 < number <= len(lines) else str(row.get("source_line") or "")
        near = [_SPEAKER.sub("", own).strip()]
        if _SPEAKER.match(own):
            before = next((ln for ln in reversed(lines[:max(0, number - 1)]) if ln.strip()), "")
            # speaker labels (「한교수:」) bind nothing
            near.insert(0, _SPEAKER.sub("", before).strip())
        row["context"] = " ".join(near)[:600]


#: date block head when meeting date unknown: nothing computed from today
_UNDATED_HEAD = (
    "회의 일자: not in the material or the request. Write the meeting date in the head field 일시 and "
    "in the body (회의 개요 etc.) as 「[회의 일자]」; do not guess it from today or the day the material "
    "arrived. Do not resolve relative deadlines (다음 주 금요일, 모레) to dates: write 「[기한]」 in the "
    "기한 cell and 「원문 「다음 주 금요일」, 회의 일자 미기재로 날짜 미확정」 in 비고."
)


def _date_block(rows: list[dict], base: str, *, undated: bool = False) -> str:
    relative = [r for r in rows if r.get("kind") not in ("full_date", "month_day", "weekday")
                or r.get("status") in ("unclear", "unresolved", _NO_BASE)]
    if not relative and not undated:
        return ""
    lines = []
    for r in relative[:40]:
        if r["status"] == _NO_BASE:
            lines.append(f"- 「{r['text']}」 → not resolved (no meeting date): 기한 「[기한]」, in 비고 "
                         f"원문 「{r['text']}」 — 출처: 「{r['source_line'][:120]}」")
            continue
        where = f" — 출처: 「{r['source_line'][:120]}」"
        if r.get("base_kind") == "mail":
            where += f"(기준 {r['base_date']}, 메일 발신일)"
        elif r.get("base_date") != base:
            # a base other than the block's head
            where += f"(기준 {r['base_date']})"
        if r["status"] == "ok":
            note = " (주말)" if r.get("weekend") else ""
            note += f" ({r['holiday']})" if r.get("holiday") else ""
            lines.append(f"- 「{r['text']}」 → {r['shown']}{note}{where}")
        elif r["status"] == "repeat":
            every = "격주" if r.get("repeat") == "biweekly" else "매주"
            lines.append(f"- 「{r['text']}」 → {every} {r['weekday']}요일({r['first_date']}부터){where}")
        elif r["status"] == "unclear":
            lines.append(f"- 「{r['text']}」 → inaudible: 기한 「[기한]」, the original wording in 비고{where}")
        else:
            lines.append(f"- 「{r['text']}」 → not one definite date: 기한 「미정」, the original wording in 비고{where}")
    head = f"기준일 {base}." if base else ""
    if undated and not any(r["status"] in ("ok", "repeat") for r in relative):
        return "# 확정 날짜(코드 계산)\n" + _UNDATED_HEAD + ("\n" + "\n".join(lines) if lines else "")
    if undated:
        head = _UNDATED_HEAD + f" Only lines that carry a date, such as mails, were resolved from that date ({base})."
    return (
        "# 확정 날짜(코드 계산)\n" + head + " The code resolved the material's relative dates. In the "
        "기한 cell write the dates below like 「2026-10-23(금)」, the date alone. "
        "Do not recalculate. Do not move a date that falls on a weekend unless the material says "
        "to.\n" + "\n".join(lines)
    )


def _lead_verdict(row: dict) -> str:
    """Lead-time date vs deadline, in words."""
    if "within" not in row:
        return ""
    slack = int(row["slack_days"])
    if row["within"]:
        return f"기한 {row['deadline']} 이내({slack}일 여유)" if slack else f"기한 {row['deadline']} 당일"
    return f"기한 {row['deadline']} 초과({-slack}일 늦음)"


# ── lead times: 「발주 후 8주」 as code-computed date ──

#: written date: 「2026. 12. 14.」 「2026-12-14」 「12월 14일」 「12. 14.」
_DAY_IN = re.compile(
    r"(20\d{2})\s{0,2}(?:[-./]|년)\s{0,2}(\d{1,2})\s{0,2}(?:[-./]|월)\s{0,2}(\d{1,2})(?!\d)"
    r"|(?<![\d.,])(\d{1,2})\s{0,2}(?:\.|월)\s{0,2}(\d{1,2})\s{0,2}[.일](?!\d)")
_DONE_WORDS = re.compile(r"납기|납품|완료|설치|도착|입고|준공|검수|인도|\d{1,3}\s{0,2}주")
#: late verdict vs deadline (「기한 2026. 12. 18. 초과」), not a risk (「초과 위험」)
_LATE_WORDS = r"초과|넘(?:어|음|김|는다|긴다)|미충족|불충족|맞추지\s{0,2}못"
_ON_TIME_WORDS = r"이내|충족|준수|맞춤|전\s{0,2}완료"
#: done date: 「완료일: 2026. 12. 14.」, 「납품 예정 12월 14일」
_DONE_DATE = re.compile(
    r"(?:완료|납품|도착|입고|준공|인도)(?:[^\n\d기마까]{0,8})(?P<day>"
    r"20\d{2}\s{0,2}(?:[-./]|년)\s{0,2}\d{1,2}\s{0,2}(?:[-./]|월)\s{0,2}\d{1,2}(?!\d)"
    r"|\d{1,2}\s{0,2}(?:\.|월)\s{0,2}\d{1,2}\s{0,2}[.일](?!\d))")
_UNTIL = re.compile(r"\.?\s{0,2}(?:\([월화수목금토일]\)\s{0,2})?까지")
_NOT_VERDICT = re.compile(r"^\s{0,2}(?:위험|우려|가능성|시\b|여부|할\s{0,2}경우|되면)")


def _days_in(text: str) -> list[tuple[int | None, int, int]]:
    out = []
    for m in _DAY_IN.finditer(text or ""):
        if m.group(1):
            out.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
        else:
            out.append((None, int(m.group(4)), int(m.group(5))))
    return out


def _lead_keys(label: str) -> list[str]:
    """Names for a lead-time row: 「A사(에이브이원)」 → A사, 에이브이원."""
    return [k for k in re.split(r"[\s()（）\[\]·,/:]+", label or "") if len(k) >= 2][:4]


def _day_matches(found: tuple[int | None, int, int], iso: str) -> bool:
    year, month, day = found
    return int(iso[5:7]) == month and int(iso[8:10]) == day and (year is None or int(iso[:4]) == year)


def _verdict_near(text: str, deadline: str, words: str) -> bool:
    """Whether `words` closely follow 「기한」 or the deadline date."""
    month, day = int(deadline[5:7]), int(deadline[8:10])
    near = rf"(?:기한|마감|{month}\s{{0,2}}[.월]\s{{0,2}}{day}\s{{0,2}}[.일]?)[^\n]{{0,16}}?(?:{words})"
    for m in re.finditer(near, text):
        if not _NOT_VERDICT.match(text[m.end():m.end() + 8]):
            return True
    return False


def _lead_problem(text: str, row: dict, allowed: list[str]) -> str:
    """A lead-time line's error: uncomputed date or inverted deadline verdict."""
    problems = []
    if _DONE_WORDS.search(text):
        wrong = [d for d in _days_in(text) if not any(_day_matches(d, iso) for iso in allowed)]
        # 「완료일:」 date is the done date even if the material has it
        wrong += [d for m in _DONE_DATE.finditer(text) if not _UNTIL.match(text[m.end():m.end() + 4])
                  for d in _days_in(m.group("day")) if not _day_matches(d, row["date"])]
        if wrong:
            problems.append(f"완료 예정일이 date-calc 계산({row['shown']})과 다르다")
    if row.get("deadline"):
        if row["within"] and _verdict_near(text, row["deadline"], _LATE_WORDS):
            problems.append(f"기한 판정이 거꾸로다 — {_lead_verdict(row)}")
        elif not row["within"] and _verdict_near(text, row["deadline"], _ON_TIME_WORDS) \
                and not _verdict_near(text, row["deadline"], _LATE_WORDS):
            problems.append(f"기한 판정이 거꾸로다 — {_lead_verdict(row)}")
    return "; ".join(problems)


def _lead_rows_in(text: str, rows: list[dict]) -> list[dict]:
    return [r for r in rows if any(k in text for k in _lead_keys(r.get("label") or ""))]


async def lead_time_dates(doc: Doc, lead: dict | None) -> tuple[list[Finding], dict]:
    """Lead-time lines whose date or verdict differs from date-calc; row-as-column tables read by column."""
    found: list[Finding] = []
    rows = [r for r in (lead or {}).get("items") or [] if r.get("status") == "ok" and r.get("label")]
    if not rows:
        return found, {}
    known = [f"{d.year:04d}-{d.month:02d}-{d.day:02d}"
             for d in (_safe_day(m) for m in _FULL_DATE.finditer(f"{doc.request}\n{doc.material}")) if d]
    allowed = {id(r): [r["date"], r["start"], *([r["deadline"]] if r.get("deadline") else []), *known]
               for r in rows}

    def still_for(row: dict):
        return lambda s, r=row: bool(_lead_problem(s, r, allowed[id(r)]))

    def finding(section: int, line: str, row: dict, why: str) -> Finding:
        return Finding(
            section, line, "lead_time_date",
            f"{why}. 이 줄의 {row['label']} 날짜와 기한 판정을 확정값으로 고쳐라: 「{row['text']}」 → "
            f"{row['shown']}" + (f", {_lead_verdict(row)}" if row.get("deadline") else "") + ".",
            evidence=f"「{row['text']}」 = {row['anchor']} {row['start']} + {row['n']}{row['unit']} → "
                     f"{row['shown']} (출처: {row['source_line'][:120]})",
            rank=1, still=still_for(row))

    for index, sec in enumerate(doc.sections):
        fenced = False
        for line in str(sec.get("content") or "").split("\n"):
            if line.lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced or line.lstrip().startswith("|") or not line.strip():
                continue
            hit = _lead_rows_in(line, rows)
            if len(hit) == 1 and (why := _lead_problem(line, hit[0], allowed[id(hit[0])])):
                found.append(finding(index, line.strip(), hit[0], why))
    for table in tables(doc.sections):
        columns = {k: hit[0] for k, h in enumerate(table.header) if len(hit := _lead_rows_in(h, rows)) == 1}
        for line, cells_ in table.rows:
            hit = _lead_rows_in(" ".join(cells_[:1]), rows)
            if len(hit) == 1 and (why := _lead_problem(line, hit[0], allowed[id(hit[0])])):
                found.append(finding(table.section, line, hit[0], why))
                continue
            label = cells_[0] if cells_ else ""
            for k, row in columns.items():
                if k < len(cells_) and k and (why := _lead_problem(f"{label} {cells_[k]}", row,
                                                                   allowed[id(row)])):
                    found.append(Finding(
                        table.section, line, "lead_time_date",
                        f"{why}. 이 행의 {row['label']} 칸을 확정값으로 고쳐라: 「{row['text']}」 → "
                        f"{row['shown']}" + (f", {_lead_verdict(row)}" if row.get("deadline") else "") + ".",
                        evidence=f"{row['anchor']} {row['start']} + {row['n']}{row['unit']} → {row['shown']}",
                        rank=1, still=lambda s, r=row, c=k: _cell_still(s, c, r, allowed[id(r)])))
                    break
    return found, {}


def _safe_day(m: re.Match[str]) -> dt.date | None:
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _cell_still(line: str, column: int, row: dict, allowed: list[str]) -> bool:
    parts = cells(line)
    if column >= len(parts):
        return False
    return bool(_lead_problem(f"{parts[0]} {parts[column]}", row, allowed))
