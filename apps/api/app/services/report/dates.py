"""Dates, owners and dues against the material."""

from __future__ import annotations

import calendar
import datetime as dt
import re
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.services import placeholders, report_checks

_NUMBER = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*(?:억|만|천|백)?\s*(?:원|%|퍼센트|시간|분|초|일|주|개월|년|회|건|명|대|장|쪽|GB|TB|MB|kg|km|m|건수)?",
)


def _line_of(text: str, pos: int) -> tuple[str, int]:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return text[start:end if end >= 0 else len(text)], start


_OWNER_HEADER = re.compile(r"담당|책임|owner", re.I)
_DUE_HEADER = re.compile(r"기한|마감|완료일|납기|due|deadline", re.I)
_MONTH_DAY = re.compile(r"(\d{1,2})\s*[/.월]\s*(\d{1,2})\s*일?")
_ISO_DAY = re.compile(r"\d{4}-(\d{2})-(\d{2})")
_BLANK_CELLS = {"", "미정", "(미정)", "-", "—", "tbd", "n/a", "없음"}


#: an English month-day: 「Oct 28」, 「October 28th」, 「28 Oct」
_EN_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]{0,6}\.?"
_EN_DAY = re.compile(rf"\b{_EN_MONTH}\s{{0,2}}(\d{{1,2}})(?:st|nd|rd|th)?\b"
                     rf"|\b(\d{{1,2}})(?:st|nd|rd|th)?\s{{0,2}}{_EN_MONTH}\b")
_EN_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _english_days(text: str) -> list[tuple[int, int]]:
    """(month, day) of each English month-day in `text`."""
    out = []
    for m in _EN_DAY.finditer((text or "").lower()):
        month, day = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        out.append((_EN_MONTHS.index(month[:3]) + 1, int(day)))
    return out


def _row_words(row: str) -> set[str]:
    """The words of a table row that tie it to a source line: names and task words."""
    return {w for w in (x.strip("*_`()[]") for x in re.split(r"[\s,·/()|:]+", row or ""))
            if len(w) >= 2 and not w.isdigit()}


def _on_row_line(spellings: tuple[str, ...], row: str, lines: list[str]) -> bool | None:
    """Whether a source line carries the day (any spelling) beside a word of the row; None when
    no source line names the row at all (nothing to tie it by: the loose check stands)."""
    words = {re.sub(r"\s+", "", w) for w in _row_words(row)
             if w.lower() not in _BLANK_CELLS and not placeholders.is_blank(w)}
    named = False
    for line in lines:
        flat = re.sub(r"\s+", "", line)
        if not any(w in flat for w in words):
            continue
        named = True
        if any(sp in flat for sp in spellings):
            return True
    return False if named else None


def _cell_sourced(
    cell: str, compact: str, row: str = "", dates: list[dict] | None = None,
    lines: list[str] | None = None,
) -> bool:
    """Owner or due-date cell names something in the request or material. With `lines`, a day
    counts only on a source line that also names the row (owner or task)."""
    flat = re.sub(r"\s+", "", cell)
    days = [(int(m), int(d)) for m, d in _MONTH_DAY.findall(flat)] + [
        (int(m), int(d)) for m, d in _ISO_DAY.findall(flat)
    ] + _english_days(cell)
    if placeholders.is_blank(cell) or flat.lower().strip("*_`") in _BLANK_CELLS or (
        flat in compact and dates is None and not (days and lines is not None)
    ):
        return True
    if dates is not None and days:
        entries = report_checks.minutes_head.bound_rows(row, dates)
        if entries:
            written = report_checks.minutes_head._cell_dates(cell)
            if any(report_checks.minutes.date_matches(w, e) for w in written for e in entries):
                return True
            if lines is None:
                return False
            # bound to another line (a file of another meeting): the day as the row's own
            # source line writes it still counts
    elif dates is not None and flat in compact:
        return True
    for month, day in days:
        if not (1 <= month <= 12 and 1 <= day <= 31):
            continue
        spellings = (
            f"{month}/{day}",
            f"{month:02d}/{day:02d}",
            f"{month}월{day}일",
            f"{month:02d}월{day:02d}일",
            f"{month}.{day}",
            f"-{month:02d}-{day:02d}",
        )
        # an English memo's 「Oct 28」, 「October 28th」, 「28 Oct」
        names = (calendar.month_abbr[month].lower(), calendar.month_name[month].lower())
        lowered = compact.lower()
        if lines is not None and any(sp in compact for sp in spellings):
            tied = _on_row_line(spellings, row, lines)
            if tied is not False:
                return True
            continue
        if any(sp in compact for sp in spellings) or any(
                re.search(rf"{n}\.?{day}(?!\d)|(?<!\d){day}(?:st|nd|rd|th)?{n}", lowered)
                for n in names):
            return True
    if days:
        return False
    words = [w.strip("*_`()") for w in re.split(r"[\s,·/()]+", cell)]
    return any(len(w) >= 2 and w in compact for w in words)


#: a cell that names a time: digits or relative-time words (「다음 회의 때」, 「이번 주」)
_TIME_WORDS = re.compile(r"\d|다음|이번|지난|내일|모레|글피|주|월|요일|회의|때|까지|분기|반기|초|말|중순|순")


_SOURCE_DAY = re.compile(r"(?<![\d./-])(?:20\d{2}\s{0,2}[-./년]\s{0,2})?\d{1,2}\s{0,2}(?:/|월\s{0,2}|\.\s?)"
                         r"\d{1,2}(?![\d/])(?:\s{0,2}일)?(?:\s{0,2}[(（][월화수목금토일][)）])?")
#: a day given as a deadline on its line: 「11/17까지」, 「기한 11/20」
_DUE_AT = re.compile(r"\s{0,2}(?:까지|마감|완료|제출|전까지|내(?:로|에)?(?![가-힣]))")


def _source_due(owner: str, row: str, lines: list[str]) -> str:
    """The single deadline the source gives for this row's owner and task, as written; "" if none or several."""
    owner = re.sub(r"\s+", "", owner.strip("*_` "))
    if len(owner) < 2 or placeholders.is_blank(owner):
        return ""
    words = {w for w in _row_words(row) if re.sub(r"\s+", "", w) != owner}
    found: dict[tuple[int, int], str] = {}
    for line in lines:
        flat = re.sub(r"\s+", "", line)
        if owner not in flat or not any(re.sub(r"\s+", "", w) in flat for w in words):
            continue
        days = [m for m in _SOURCE_DAY.finditer(line)
                if _DUE_AT.match(line, m.end()) or re.search(r"기한|마감|due", line, re.I)]
        if len(days) != 1:
            if days:
                return ""
            continue
        nums = [int(x) for x in re.findall(r"\d+", days[0].group(0))]
        key = (nums[-2], nums[-1]) if len(nums) >= 2 else (0, 0)
        found.setdefault(key, days[0].group(0).strip())
    return next(iter(found.values())) if len(found) == 1 else ""


def _unsourced_owner_dates(text: str, source: str, dates: list[dict] | None = None) -> str:
    """Unmentioned 담당/기한 cells become 「[담당자]」/「[기한]」 blanks; a blank or invented 기한 takes
    the one deadline the source gives the row's owner."""
    compact = re.sub(r"\s+", "", source)
    if not compact or "|" not in text:
        return text
    source_lines = [ln for ln in source.split("\n") if ln.strip()]
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("|") and i + 1 < len(lines) and _TABLE_RULE.match(lines[i + 1]):
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            # one combined 「담당·기한」 column holds sentences: not a blank-able value
            guarded = [
                k for k, h in enumerate(header)
                if bool(_OWNER_HEADER.search(h)) != bool(_DUE_HEADER.search(h))
            ]
            out.extend((line, lines[i + 1]))
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                if guarded:
                    cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    row = " ".join(c for k, c in enumerate(cells) if k not in guarded or
                                   _OWNER_HEADER.search(header[k] if k < len(header) else ""))
                    for k in guarded:
                        if k < len(cells) and _DUE_HEADER.search(header[k] if k < len(header) else "") \
                                and not _TIME_WORDS.search(cells[k]):
                            # 「기준」, 「동일」: words about a due, not a day the writer made up
                            continue
                        if k < len(cells) and _OWNER_HEADER.search(
                                header[k] if k < len(header) else "") \
                                and report_checks.minutes._ANY_OWNER.search(cells[k].strip()):
                            # 「전원」 「각 담당자」: everyone, no one invented
                            continue
                        if k < len(cells) and not _cell_sourced(cells[k], compact, row, dates,
                                                                source_lines):
                            cells[k] = placeholders.for_header(header[k] if k < len(header) else "")
                    owner_at = next((j for j in guarded if j < len(header)
                                     and _OWNER_HEADER.search(header[j])), None)
                    for k in guarded:
                        if not (k < len(cells) and k < len(header)
                                and _DUE_HEADER.search(header[k])
                                and placeholders.is_blank(cells[k]) and owner_at is not None
                                and owner_at < len(cells)):
                            continue
                        # source deadline for this row's owner and task
                        task = " ".join(c for j, c in enumerate(cells) if j not in guarded)
                        if due := _source_due(cells[owner_at], task, source_lines):
                            cells[k] = due
                    out.append("| " + " | ".join(cells) + " |")
                else:
                    out.append(lines[i])
                i += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


#: Written day (「10월 11일(일)」, 「10/11(일)」, 「2026-10-11」) with its trailing particle.
_DAY_WRITTEN = re.compile(
    r"(?<![\d./-])(?:(?P<y>20\d{2})\s{0,2}(?:[-./]|년)\s{0,2})?(?P<m>\d{1,2})\s{0,2}(?:월\s{0,2}|/|[-.]\s{0,2})"
    r"(?P<d>\d{1,2})(?![\d/])\s{0,2}일?\.?(?:\s{0,2}[(（][월화수목금토일][)）])?"
    r"(?P<josa>과|와|을|를|이|가|은|는)?")
_AFTER_VOWEL = {"과": "와", "을": "를", "이": "가", "은": "는"}


def blank_today(text: str, source: str, today: dt.date) -> str:
    """Today's date the source never gives (the writer's clock, not the meeting's) → 「[일자]」."""
    given = {(int(m.group("m")), int(m.group("d"))) for m in _DAY_WRITTEN.finditer(source or "")}
    if (today.month, today.day) in given:
        return text

    def one(m: re.Match) -> str:
        if (int(m.group("m")), int(m.group("d"))) != (today.month, today.day) or (
                m.group("y") and int(m.group("y")) != today.year):
            return m.group(0)
        josa = m.group("josa") or ""
        return "[일자]" + _AFTER_VOWEL.get(josa, josa)

    return _DAY_WRITTEN.sub(one, text or "")


def local_today() -> dt.date:
    """Today in `settings.timezone` (the writer's 「Today is …」)."""
    try:
        zone = ZoneInfo(settings.timezone)
    except Exception:  # noqa: BLE001 — misconfigured tz must not break writing
        zone = dt.UTC
    return dt.datetime.now(zone).date()


_TABLE_RULE = re.compile(r"^\s{0,8}\|?\s{0,8}:?-{3,}:?\s{0,8}(?:\|\s{0,8}:?-{3,}:?\s{0,8}){0,40}\|?\s*$")
