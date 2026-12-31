"""Values worked out from the material before writing."""

from __future__ import annotations

import re
from typing import Any

from app.services.report.dates import _NUMBER
from app.services.report.genres import _DECISION

#: a figure for the closed list: a clock time or span whole (「09:30」, 「12:00~13:00」), else `_NUMBER`
_FACT_NUMBER = re.compile(
    r"(?<![\d:])\d{1,2}:\d{2}(?:\s?[~∼〜–-]\s?\d{1,2}:\d{2})?(?![\d:])|" + _NUMBER.pattern)


def _facts_line(request: str, sources: list[dict[str, Any]], material: str = "") -> str:
    """Closed list of numbers the document may use: the request's, the attachments', the sources'."""
    found: list[str] = []
    # attachments too: figures only a meeting transcript holds are still allowed
    for text in [request, material, *[str(s.get("quote") or "") for s in sources]]:
        for match in _FACT_NUMBER.finditer(text):
            token = re.sub(r"\s+", "", match.group(0))
            if len(token) < 2 or token.isdigit() and len(token) > 4:
                continue
            if token not in found:
                found.append(token)
    if not found:
        line = (
            "쓸 수 있는 수치: none. The request and material contain no figures at all — **write "
            "no amounts, periods, head counts, percentages, measurements, component values or "
            "performance gains of any kind.** Leave each place a value would go as its name in "
            "brackets, like 「[금액]」「[측정값]」, and instead of computing or inventing a value, say "
            "what must be measured or confirmed and how. Formulas and general principles "
            "(such as f_c = 1/(2πRC)) are fine. Only when the request itself asks for an "
            "estimate (시장 규모, TAM·SAM·SOM, 손익 전망) set the inputs it needs as stated "
            "「가정」 values with their basis and compute from them."
        )
        if _DECISION.search(request):
            line += (
                " The 「비용 계산의 전제」 section lists what must be confirmed, such as quotes, "
                "the budget ceiling and the number of people covered, and the comparison table's "
                "rows are 「필요한 것」 「위험」 「되돌릴 수 있는가」 instead of costs."
            )
        return line
    line = "쓸 수 있는 수치 (every figure in the request and material): " + ", ".join(found[:60])
    if derived := derived_values(request):
        # arithmetic done here; writer copies finished figures
        line += (
            "\n계산된 값 (do not recompute; use each once, in the section that needs it such as"
            " cost or comparison, and do not repeat it in other sections; table cells hold only the"
            " value, the formula goes once in the header or a sentence): "
            + "; ".join(derived)
        )
    return line


_MONTHLY_WON = re.compile(r"월\s*(?:약\s*)?([\d,]+(?:\.\d+)?)\s*만\s*원")
_HORIZON_MONTHS = re.compile(r"(\d{1,3})\s*개월")
_HORIZON_YEARS = re.compile(r"(\d)\s*년\s*(?:TCO|총|치|간|동안|기준)")
_ANNUAL_BUDGET = re.compile(r"연\s*(?:간\s*)?예산\s*([\d,]+(?:\.\d+)?)\s*만\s*원")
_ADDED_MONTHLY = re.compile(r"추가\s{0,8}\(?\s{0,8}월\s{0,8}(?:약\s{0,8})?([\d,]{1,15}(?:\.\d{1,15})?)\s{0,8}만\s{0,8}원")


def _won(value: float) -> str:
    """만 원 figure in Korean notation (「1억 6,920만 원」)."""
    whole = round(value)
    if abs(value - whole) > 1e-6:
        return f"{value:,.1f}만 원"
    if whole >= 10000:
        eok, man = divmod(whole, 10000)
        return f"{eok}억 {man:,}만 원" if man else f"{eok}억 원"
    return f"{whole:,}만 원"


def _label_before(text: str, end: int) -> str:
    """Clause naming the amount."""
    head = text[max(0, end - 40):end]
    head = re.split(r"[,:;\n•·()]|\s(?:와|과|및)\s", head)[-1]
    return re.sub(r"\s{0,8}(?:은|는|이|가|의)?\s{0,8}월\s{0,8}(?:약\s{0,8})?$", "", head).strip(" -–—")[:24]


def derived_values(text: str) -> list[str]:
    """Finished arithmetic as 「식 = 값」 lines, or `[]`."""
    monthly: list[tuple[str, float]] = []
    for match in _MONTHLY_WON.finditer(text):
        try:
            value = float(match.group(1).replace(",", ""))
        except ValueError:
            continue
        label = _label_before(text, match.start())
        if all(abs(value - v) > 1e-9 or label != lab for lab, v in monthly):
            monthly.append((label, value))
    if not monthly:
        return []
    horizons: list[int] = []
    budget = None
    if m := _ANNUAL_BUDGET.search(text):
        budget = float(m.group(1).replace(",", ""))
    if budget is not None or re.search(r"연\s*(?:간|비용|예산)|1년|연간", text):
        horizons.append(12)
    for m in _HORIZON_MONTHS.finditer(text):
        n = int(m.group(1))
        if 2 <= n <= 120 and n not in horizons:
            horizons.append(n)
    for m in _HORIZON_YEARS.finditer(text):
        n = int(m.group(1)) * 12
        if n not in horizons:
            horizons.append(n)
    added = [float(m.group(1).replace(",", "")) for m in _ADDED_MONTHLY.finditer(text)]
    lines: list[str] = []
    for label, value in monthly[:6]:
        if any(abs(value - a) < 1e-9 for a in added):
            continue
        name = f"{label} " if label else ""
        for h in horizons:
            lines.append(f"{name}{_won(value)} × {h}개월 = {_won(value * h)}")
    if added and monthly:
        _, base = monthly[0]
        for a in added:
            for h in horizons:
                lines.append(
                    f"({_won(base).replace(' 원', '')} + {_won(a).replace(' 원', '')}) × {h}개월"
                    f" = {_won((base + a) * h)}"
                )
    if budget is not None:
        for label, value in monthly[:6]:
            if any(abs(value - a) < 1e-9 for a in added):
                continue
            annual = value * 12
            gap = annual - budget
            verdict = f"예산보다 {_won(abs(gap))} {'초과' if gap > 0 else '여유'}" if gap else "예산과 같음"
            lines.append(f"{label + ' ' if label else ''}연 {_won(annual)} vs 연 예산 {_won(budget)}: {verdict}")
    return lines[:14]


def _others_line(headings: list[str], index: int) -> str:
    """What other sections own."""
    others = [h for i, h in enumerate(headings) if i != index and h.strip()]
    if not others:
        return ""
    return (
        "Owned by other sections (do not write them here): "
        + " / ".join(others)
        + ". Conclusions, recommendations and next steps go only in the sections named for them."
    )
