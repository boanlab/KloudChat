"""Career periods."""

from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal

from app.services import skill_scripts
from app.services.report_checks.common import log
from app.services.report_checks.pages import _tokens
from app.services.verify import Doc, Finding

# career periods: 「2019.04 ~ 2021.01」, 「2023.03~ 현재」, 「2019년 4월 – 2021년 1월」
_YM = r"(?:20|19)?\d{2}\s{0,2}(?:[./-]|년)\s{0,2}\d{1,2}\s{0,2}월?"
_PERIOD = re.compile(
    rf"(?P<start>{_YM})\s{{0,3}}[~∼〜–—-]\s{{0,3}}(?P<end>{_YM}|현재|재직\s{{0,2}}중|진행\s{{0,2}}중)?"
)
_VAGUE_PERIOD = re.compile(r"(?<!\d)\d{2,4}\s{0,2}년\s{0,2}(?:봄|여름|가을|겨울|초|중반|말|쯤)")
_SIDE_WORK = re.compile(r"프리랜서|병행|겸업|부업|사이드|외주")
_AS_OF = re.compile(r"(20\d{2})\s{0,2}(?:년\s{0,2}|[./-])(\d{1,2})\s{0,2}월?\s{0,2}(?:기준|현재)|오늘\s{0,2}\((20\d{2})년\s{0,2}(\d{1,2})월\)")


def career_periods(material: str, request: str, today: dt.date | None = None) -> dict | None:
    dates = skill_scripts.dates()
    periods, vague = [], []
    for line in (material or "").splitlines():
        if _VAGUE_PERIOD.search(line):
            vague.append(line.strip()[:120])
        m = _PERIOD.search(line)
        if not m:
            continue
        label = (line[:m.start()] + " " + line[m.end():]).strip(" -·:|*()[]")
        label = re.sub(r"\s+", " ", label)[:60] or f"기간 {len(periods) + 1}"
        end = m.group("end") or "현재"
        periods.append({"label": label, "start": m.group("start"), "end": end,
                        "side": bool(_SIDE_WORK.search(line))})
    if not periods:
        return None
    as_of = None
    if m := _AS_OF.search(request or ""):
        as_of = f"{m.group(1) or m.group(3)}-{int(m.group(2) or m.group(4)):02d}"
    elif today:
        as_of = f"{today.year}-{today.month:02d}"
    try:
        result = dates.span([
            {"label": p["label"], "start": p["start"], "end": p["end"], "counted": not p["side"]}
            for p in periods
        ], as_of)
    except (ValueError, KeyError) as exc:
        log.info("career periods not counted: %s", exc)
        return None
    result["vague"] = vague
    return result


def _career_block(span: dict) -> str:
    lines = ["# 기간 계산(코드)",
             f"Month counts with both the first and the last month counted (to {span['as_of']} for a current "
             "job). Use only these values for each period and the total career; do not recalculate. Write "
             "periods as 「2019.04 ~ 2021.01」, or 「2023.03 ~ 현재」 for a current job."]
    for p in span["periods"]:
        side = "" if p["counted"] else " — concurrent with another job: not added to the total career"
        years, months = p["years_months"]
        shown = f"{years}년 {months}개월" if years and months else f"{years}년" if years else f"{months}개월"
        lines.append(f"- {p['label']}: {p['start'].replace('-', '.')} ~ "
                     f"{'현재' if p['ongoing'] else p['end'].replace('-', '.')} = {p['months']}개월({shown}){side}")
    if span.get("vague"):
        lines.append("- Some periods are not fixed to the month: " + " / ".join(span["vague"][:3])
                     + " — for the total career, state the assumption (e.g. 4월) or ask for confirmation.")
    else:
        lines.append(f"- 총 경력(겹침 제외): {span['total_months']}개월 = {span['total_text']}")
    for gap in span.get("gaps") or []:
        lines.append(f"- 공백: {gap['start'].replace('-', '.')} ~ {gap['end'].replace('-', '.')} "
                     f"({gap['months']}개월) — do not hide it or stretch periods over it")
    return "\n".join(lines)


def _derived(numbers: list[float]) -> set[float]:
    """Values derived from material numbers (difference, % change, small multiple), rounded half up; counts < 10 skipped."""
    pool = sorted({n for n in numbers if n >= 10 or n != int(n)})[:80]
    out: set[float] = set()

    def rounded(value: float, places: tuple[int, ...]) -> set[float]:
        exact = Decimal(str(value))
        return {float(exact.quantize(Decimal(1).scaleb(-p), rounding=ROUND_HALF_UP)) for p in places}

    for a in pool:
        for b in pool:
            if a == b:
                continue
            out.add(round(abs(b - a), 6))
            out |= rounded(abs(b - a) / a * 100, (0, 1, 2))
            if b / a < 10:
                out |= rounded(b / a, (0, 1))
    return out


_DATE_LIKE = re.compile(
    r"(?<![\d.])(?:19|20)\d{2}\s{0,2}(?:[./-]|년)\s{0,2}\d{1,2}(?:\s{0,2}(?:[./-]|월)\s{0,2}\d{1,2})?\s{0,2}[월일]?"
    r"|(?<![\d.])\d{2}\s{0,2}년\s{0,2}\d{1,2}\s{0,2}월"
    r"|(?<![\d.,])(?:19|20)\d{2}(?![\d.,])(?!\s{0,2}(?:원|명|만|개|건|%|kg|시간|자|바이트))"
    r"|\d{1,2}\s{0,2}월\s{0,2}\d{1,2}\s{0,2}일|(?<![\d./])\d{1,2}/\d{1,2}(?![\d/])"
)


def figure_tokens(text: str) -> list[float]:
    return _tokens(_DATE_LIKE.sub(" ", text or ""))


def _known(value: float, known: set[float]) -> bool:
    return any(abs(value - k) < 1e-6 for k in known)


async def career_numbers(doc: Doc, periods: dict | None) -> tuple[list[Finding], dict]:
    """Numbers not in or derived from material, and a total career differing from date-calc's."""
    material_numbers = figure_tokens(doc.material)
    known = set(material_numbers) | _derived(material_numbers)
    if periods:
        for p in periods["periods"]:
            known.update({float(p["months"]), *map(float, p["years_months"])})
        known.update({float(periods["total_months"]), *map(float, periods["total"])})
        for gap in periods.get("gaps") or []:
            known.add(float(gap["months"]))
    found: list[Finding] = []
    for index, sec in enumerate(doc.sections):
        body = str(sec.get("content") or "")
        for line in body.split("\n"):
            stripped = line.strip()
            if not stripped or stripped.startswith(("```", "!")):
                continue
            strays = [n for n in figure_tokens(stripped) if n >= 2 and not _known(n, known)]
            if strays:
                found.append(Finding(
                    index, stripped, "career_number",
                    "자료에 없는 숫자(" + ", ".join(f"{n:g}" for n in strays[:4]) + ")가 있다. 자료의 값으로 "
                    "고치거나 그 숫자를 빼라. 성과를 지어내지 마라.",
                    rank=0, still=lambda s, k=known: any(
                        n >= 2 and not _known(n, k) for n in figure_tokens(s))))
    if periods and not periods.get("vague"):
        total, (years, months) = periods["total_months"], periods["total"]
        claim = re.compile(
            r"총\s{0,2}경력[^\n.\d]{0,12}(?:(\d{1,2})\s{0,2}년\s{0,2})?(?:(\d{1,3})\s{0,2}개월)?")
        for index, sec in enumerate(doc.sections):
            for line in str(sec.get("content") or "").split("\n"):
                m = claim.search(line)
                if not m or not (m.group(1) or m.group(2)):
                    continue
                y, mo = int(m.group(1) or 0), int(m.group(2) or 0)
                if (m.group(1) and (y, mo) != (years, months)) or (not m.group(1) and mo != total):
                    found.append(Finding(
                        index, line.strip(), "career_total",
                        f"총 경력이 date-calc 계산({periods['total_text']}, {total}개월)과 다르다.",
                        evidence=_career_block(periods)[:1200], rank=0,
                        still=lambda s, c=claim, t=(years, months), tm=total: _total_still(s, c, t, tm)))
    return found, {}


def _total_still(line: str, claim: re.Pattern[str], total: tuple[int, int], months: int) -> bool:
    m = claim.search(line)
    if not m or not (m.group(1) or m.group(2)):
        return False
    y, mo = int(m.group(1) or 0), int(m.group(2) or 0)
    return (bool(m.group(1)) and (y, mo) != total) or (not m.group(1) and mo != months)


_PERIOD_TEXT = re.compile(
    r"(?P<y1>(?:19|20)\d{2})[ \t]{0,2}(?:[./-]|년)[ \t]{0,2}(?P<m1>\d{1,2})[ \t]{0,2}월?[ \t]{0,3}[~∼〜–—-][ \t]{0,3}"
    r"(?:(?P<y2>(?:19|20)\d{2})[ \t]{0,2}(?:[./-]|년)[ \t]{0,2}(?P<m2>\d{1,2})(?!\d)[ \t]{0,2}월?"
    r"|(?P<now>현재(?:[ \t]{0,2}\(?재직[ \t]{0,2}중\)?)?|재직[ \t]{0,2}중))"
)


def tidy_periods(sections: list[dict]) -> tuple[list[dict], int]:
    """One period style: 「2019.04 ~ 2021.01」, 「2023.03 ~ 현재」."""
    changed = 0

    def one(m: re.Match[str]) -> str:
        nonlocal changed
        if not (1 <= int(m.group("m1")) <= 12) or (m.group("m2") and not 1 <= int(m.group("m2")) <= 12):
            return m.group(0)
        end = f"{m.group('y2')}.{int(m.group('m2')):02d}" if m.group("y2") else "현재"
        shown = f"{m.group('y1')}.{int(m.group('m1')):02d} ~ {end}"
        if shown != m.group(0):
            changed += 1
        return shown

    out = [{**sec, "content": _PERIOD_TEXT.sub(one, str(sec.get("content") or ""))} for sec in sections]
    return out, changed
