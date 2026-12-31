"""Lengths of time a requirement names."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any


def _plain(raw: Any) -> Any:
    """Model's number field: 「15,000」 or 「15,000km」 → 15000."""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return raw
    m = re.match(r"\s{0,4}(\d[\d,]{0,20}(?:\.\d{1,10})?)", str(raw or ""))
    return m.group(1).replace(",", "") if m else None

#: an option's head label: 「A안: 사내 메신저 유지 + …」, 「제2안」, 「안 1」, 「견적 2」
_OPTION_HEAD = re.compile(
    r"^\s*(?:제\s?)?(?:(?P<x>[A-Za-z]|\d{1,2}|[가-하])\s?안|안\s?(?P<y>\d{1,2}))"
    r"(?=$|[\s:：(\-—·,])")


def _option_key(name: str) -> str:
    """Option name for comparison: 「팀링크 (엔터프라이즈)」 → 「팀링크」; a labelled option by its
    label, 「A안: 지금 쓰는 사내 메신저 유지 + …」 → 「A안」, so two wordings are one option."""
    if m := _OPTION_HEAD.match(str(name)):
        return (m.group("x") or "").upper() + "안" if m.group("x") else m.group("y") + "안"
    return re.sub(r"\s+|\(.*?\)|（.*?）", "", str(name))


def _names_option(line: str, name: str) -> bool:
    """Whether a material line opens `name`'s part: its label (「A안:」) or its name."""
    head = line.strip()
    key = _option_key(name)
    if _OPTION_HEAD.match(head):
        return _option_key(head) == key
    plain = re.sub(r"\s+", "", head)
    return bool(key) and (key in plain or re.sub(r"\s+", "", name) in plain)


def _option_text(name: str, names: list[str], material: str) -> str:
    """What the material writes under an option: from the line naming it to the line naming
    another (「[견적 2] 다솜시스템」 and the lines under it)."""
    out: list[str] = []
    inside = False
    for line in (material or "").split("\n"):
        if _names_option(line, name):
            inside = True
        elif any(n != name and _names_option(line, n) for n in names):
            inside = False
        if inside:
            out.append(line)
    return "\n".join(out) or _described(name, names, material)


def _described(option: str, options: list[str], text: str) -> str:
    """What the material says of `option`: its name and the words after it up to the next
    option's name or the line's end (「A안: 클라우드 GPU(A100 80GB 4장) 시간당 …」)."""
    out = [option]
    for m in re.finditer(re.escape(option), text or ""):
        end = text.find("\n", m.end())
        end = len(text) if end < 0 else end
        for other in options:
            if other != option and (at := text.find(other, m.end(), end)) >= 0:
                end = min(end, at)
        out.append(text[m.end():end])
    return " ".join(out)


# ── lead times and periods a must-have names (「납기 4주 이내」, 「보증 3년 필수」) ──

#: a duration as written: 「3주」, 「1~4주」, 「6개월」, 「2달」, 「10일」, 「15영업일」, 「1년」
_DURATION = re.compile(
    r"(?<![\d.,~∼\-–])(?P<lo>\d{1,3})(?:\s{0,2}(?P<lo_unit>영업일|주일?|개월|달|일|년))?"
    r"(?:\s{0,2}[~∼\-–]\s{0,2}(?P<hi>\d{1,3}))?\s{0,2}(?P<unit>영업일|주일?|개월|달|일|년)"
    r"(?![가-힣]{0,1}차)")
#: days in a unit; months and years are calendar approximations
_UNIT_DAYS = {"일": 1.0, "영업일": 7 / 5, "주": 7.0, "주일": 7.0, "개월": 30.0, "달": 30.0,
              "년": 365.0}
_ROUGH = ("개월", "달", "년")
#: a must-have's unit that is a duration
_DURATION_UNITS = {"일", "영업일", "주", "주일", "개월", "달", "년", "day", "days", "week",
                   "weeks", "month", "months", "year", "years"}
_EN_UNIT = {"day": "일", "days": "일", "week": "주", "weeks": "주", "month": "개월",
            "months": "개월", "year": "년", "years": "년"}
#: what a delivery-time must is called, in the request or under an option
_LEAD_WORDS = re.compile(r"납기|납품|배송|인도|설치|구축|도입|소요|리드\s{0,2}타임|공급|일정|지급|완료|기한|마감")
_LEAD_STEMS = ("납기", "납품", "배송", "인도", "설치", "구축", "소요", "공급")
#: stems too general to find a must's own line (「보증 기간」 → 「보증」, not 「기간」)
_GENERIC_STEMS = ("필수", "조건", "여부", "기간", "기한", "이내", "이상", "이하", "최대", "최소")
#: a duration written beside these words is an extension the option sells, not its own
_EXTENSION = re.compile(r"^\s{0,2}(?:으로\s{0,2}|로\s{0,2})?(?:연장|추가|확대|업그레이드|옵션)")
_MONTH_DAY = r"(?:(?P<y>20\d{2})\s{0,2}년\s{0,2})?(?P<m>\d{1,2})\s{0,2}월\s{0,2}(?P<d>\d{1,2})\s{0,2}일"
#: the day a lead time counts from: 「오늘 10월 12일 계약 가정」, 「10월 12일 계약」
_BASE_DAYS = (
    re.compile(rf"(?:오늘|금일|계약일?|발주일?|착수일?|기준일|체결일?)\s{{0,3}}(?:은|는|이|:|：)?"
               rf"\s{{0,3}}{_MONTH_DAY}"),
    re.compile(rf"{_MONTH_DAY}\s{{0,2}}(?:에\s{{0,2}})?(?:계약|발주|착수|체결)"))
_DEADLINE_DAY = re.compile(rf"{_MONTH_DAY}\s{{0,2}}(?:까지|이전|전까지|안에|내)")
_WITHIN = re.compile(r"^\s{0,2}(?:이내|안에|내|까지|이하|미만|안쪽)")


def _duration(m: re.Match) -> tuple[float, float, bool]:
    """A duration match in days: `(low, high, rough)`; a range keeps both ends."""
    unit = m.group("unit")
    lo_unit = m.group("lo_unit") or unit
    lo = float(m.group("lo")) * _UNIT_DAYS[lo_unit]
    hi = float(m.group("hi")) * _UNIT_DAYS[unit] if m.group("hi") else lo
    return min(lo, hi), max(lo, hi), unit in _ROUGH or lo_unit in _ROUGH


def _months(n: str, unit: str) -> float:
    return float(n) * (12 if unit == "년" else 1)


def durations(text: str) -> list[dict]:
    """Every duration in `text`, in days: 「1~4주」 → 7~28, 「2달」 → 60; a day of a month
    (「11월 30일」) is a date, not a duration."""
    out = []
    for m in _DURATION.finditer(text or ""):
        if m.group("unit") == "일" and re.search(r"월\s{0,2}$", text[max(0, m.start() - 3):m.start()]):
            continue
        lo, hi, rough = _duration(m)
        row = {"text": m.group(0).strip(), "lo": lo, "hi": hi, "rough": rough,
               "unit": m.group("unit"), "start": m.start(), "end": m.end()}
        lo_unit = m.group("lo_unit") or m.group("unit")
        if m.group("unit") in _ROUGH and lo_unit in _ROUGH:
            # months and years compare among themselves in months (3년 = 36개월)
            ends = sorted([_months(m.group("lo"), lo_unit),
                           _months(m.group("hi") or m.group("lo"),
                                   m.group("unit") if m.group("hi") else lo_unit)])
            row["months"] = (ends[0], ends[1])
        out.append(row)
    return out


def duration_must(must: dict) -> bool:
    """Whether a max/min must-have is a duration: a duration unit, or a lead-time name."""
    if must.get("kind") not in ("max", "min"):
        return False
    unit = str(must.get("unit") or "").strip().lower()
    if unit in _DURATION_UNITS:
        return True
    return not unit and bool(_LEAD_WORDS.search(str(must.get("name") or "")))


def _must_stems(must: dict) -> list[str]:
    name = str(must.get("name") or "")
    stems = [w[:2] for w in re.findall(r"[가-힣]{2,}", name) if w[:2] not in _GENERIC_STEMS]
    if _LEAD_WORDS.search(name):
        stems += [s for s in _LEAD_STEMS if s not in stems]
    return list(dict.fromkeys(stems))


def option_duration(option: str, names: list[str], must: dict, material: str) -> dict | None:
    """The duration the material writes for `option` under `must`'s word: the first one after
    the word on its line (「납기 계약 후 3주」 → 21일), plus a longer one the option sells as an
    extension (「무상 보증 2년, 3년 연장 시 …」 → `extended` 3년). `None` when it writes none."""
    said = _option_text(option, names, material)
    for stem in _must_stems(must):
        for line in said.split("\n"):
            at = line.find(stem)
            if at < 0:
                continue
            found = [d for d in durations(line[at:at + 40])
                     if not _EXTENSION.match(line[at + d["end"]:at + d["end"] + 8])]
            if not found:
                continue
            row = dict(found[0])
            longer = [d for d in durations(line)
                      if _EXTENSION.match(line[d["end"]:d["end"] + 8]) and d["lo"] > row["hi"]]
            if longer:
                row["extended"] = longer[0]
            return row
    return None


def _day_of(m: re.Match, year: int) -> dt.date | None:
    try:
        return dt.date(int(m.group("y") or year), int(m.group("m")), int(m.group("d")))
    except ValueError:
        return None


def duration_limit(must: dict, text: str, today: dt.date | None = None) -> dict | None:
    """A duration must's limit in days, by code from the request and material (「4주 이내」, a
    deadline from a written contract day); `None` when the text settles none. The reading's own
    number is never the limit."""
    unit = str(must.get("unit") or "").strip().lower()
    unit = _EN_UNIT.get(unit, unit)
    limit = _plain(must.get("limit"))
    found = durations(text)
    if limit is not None and unit in _UNIT_DAYS:
        for d in found:
            if (d["text"].endswith(unit) and abs(float(re.match(r"\d+", d["text"]).group(0))
                                                 - float(limit)) < 1e-9 and d["lo"] == d["hi"]):
                return {"days": d["hi"], "rough": d["rough"], "unit": d["unit"], "text": d["text"],
                        **({"months": d["months"][1]} if "months" in d else {})}
    if must.get("kind") == "max":
        stems = _must_stems(must)
        written = [d for d in found if _WITHIN.match(text[d["end"]:d["end"] + 6])
                   and any(s in text[max(0, d["start"] - 30):d["start"]] for s in stems)]
        if len({d["hi"] for d in written}) == 1:
            d = written[0]
            return {"days": d["hi"], "rough": d["rough"], "unit": d["unit"],
                    "text": d["text"] + " 이내",
                    **({"months": d["months"][1]} if "months" in d else {})}
        year = (today or dt.date.today()).year
        bases = {day for pattern in _BASE_DAYS for m in pattern.finditer(text or "")
                 if (day := _day_of(m, year))}
        if len(bases) == 1:
            base = next(iter(bases))
            ends = {day for m in _DEADLINE_DAY.finditer(text or "")
                    if (day := _day_of(m, base.year)) and day != base}
            ends = {d if d >= base else d.replace(year=d.year + 1) for d in ends}
            if len(ends) == 1:
                end = next(iter(ends))
                return {"days": float((end - base).days), "rough": False, "unit": "일",
                        "text": f"{(end - base).days}일({base.month}월 {base.day}일~"
                                f"{end.month}월 {end.day}일)"}
    return None


def _days_text(d: dict, limit: dict) -> str:
    """A duration as written, with its days when the limit counts in another unit."""
    if d.get("unit") == limit.get("unit"):
        return d["text"]
    days = f"{d['lo']:g}" if d["lo"] == d["hi"] else f"{d['lo']:g}~{d['hi']:g}"
    return f"{d['text']}({days}일)"


def duration_verdict(value: dict, limit: dict, kind: str) -> str:
    """「met」 / 「failed」 / 「open」 for a duration against its limit; a range across the limit,
    or months against days within a day a month of it, is open; months and years compare
    exactly among themselves (「3년」 meets 「3년 이상」 and 「36개월」)."""
    if "months" in value and "months" in limit:
        (lo, hi), bound, slack = value["months"], limit["months"], 0.0
    else:
        lo, hi, bound = value["lo"], value["hi"], limit["days"]
        slack = (1.0 + bound / 30) if value["rough"] or limit["rough"] else 0.0
    if kind == "max":
        return "met" if hi <= bound - slack else "failed" if lo > bound + slack else "open"
    return "met" if lo >= bound + slack else "failed" if hi < bound - slack else "open"
