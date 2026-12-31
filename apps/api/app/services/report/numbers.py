"""Amounts, formulas and magnitudes checked by code."""

from __future__ import annotations

import math
import re

from app.core import logs
from app.services import units
from app.services.report.common import log
from app.services.report.dates import _line_of
from app.services.report.facts import _won, derived_values
from app.services.report.genres import _MONEY, _REFERENCE_HEADING
from app.services.report.markup import _SENTENCE


def _without_invented_money(text: str, evidence: list[str] | None = None) -> str:
    """Sums of money no source states nor derives marked 「(확인 필요)」, never blanked."""
    from app.services import value_guard

    found = list(_MONEY.finditer(text or ""))
    if not found:
        return text
    ev = value_guard.Evidence.of(list(evidence or []), answer=text)
    out, at = [], 0
    for m in found:
        line, base = _line_of(text, m.start())
        out.append(text[at:m.end()])
        at = m.end()
        if text[at:at + len(value_guard.MARK) + 1].lstrip().startswith(value_guard.MARK):
            continue
        if not value_guard.supported(m.group(0), line, m.start() - base, ev, 0):
            out.append(value_guard.MARK)
    out.append(text[at:])
    return "".join(out)


def _without_invented_percents(text: str, evidence: list[str] | None = None,
                               worked: str = "") -> str:
    """Mark 「(확인 필요)」 on percentages no source gives or derives; never blanks. A share of two
    given figures (71억 of 128억 → 55.5%) and a formula result on given figures (`worked`: the
    rest of the document) stay."""
    from app.services import value_guard

    if not value_guard.percents_in(text or ""):
        return text
    return value_guard.mark_unbacked_percents(
        text, value_guard.percent_basis(list(evidence or [])), worked)[0]


#: a count of whole things written with a fraction: 「14.8건」, 「2.5곳」 (not 「3.5개월」)
_FRACTION_COUNT = re.compile(
    r"(?<![\d,.])\d{1,6}\.\d{1,3}\s?(?:가지|건|개|곳|명|팀|장|대|회)(?!월|년|국|소|사|체|화|선|수)")
#: a rate or average, where a fraction of a count stands: 「일평균 14.8건」, 「1인당 2.5개」
_RATE = re.compile(r"평균|(?:인|건|명|개|회|곳|대|일|시간)\s?당|마다|하루|매일|매주|매월|per\b|"
                   r"average|/\s?(?:[일주월년명인]|건(?!수))|÷", re.I)


def _without_fractional_counts(text: str, evidence: list[str] | None = None) -> str:
    """Counts of whole things with a fraction no source states (「잔여 14.8건」 of 37건 × 40%)
    marked 「(확인 필요)」; an average or rate (「일평균 2.5건」) stays."""
    from app.services import value_guard

    found = list(_FRACTION_COUNT.finditer(text or ""))
    if not found:
        return text
    given = re.sub(r"\s+", "", "\n".join(evidence or [])).replace(",", "")
    out, at = [], 0
    for m in found:
        line, base = _line_of(text, m.start())
        out.append(text[at:m.end()])
        at = m.end()
        if text[at:at + len(value_guard.MARK) + 1].lstrip().startswith(value_guard.MARK):
            continue
        clause = re.split(r"[,.;|]\s", line[:m.start() - base])[-1]
        # a list of rates shares the word of its first item: 「7월은 1인당 59.2건, 8월은 64.8건」
        sentence = re.split(r"(?<=[.!?])\s", line[:m.start() - base])[-1]
        if re.sub(r"\s+", "", m.group(0)) in given or _RATE.search(clause) \
                or (_RATE.search(sentence) and "," in sentence[-60:]) \
                or _RATE.search(line[m.end() - base:m.end() - base + 4]):
            continue
        out.append(value_guard.MARK)
    out.append(text[at:])
    return "".join(out)


def unmark_worked(sections: list[dict], evidence: list[str]) -> list[dict]:
    """Money marked unsupported in one section, unmarked where another section works it out
    from the material (「(1,480,000 × 30 × 0.95 + 5,000 × 30) × 1.1 = 46,563,000원」)."""
    from app.services import value_guard

    mark = value_guard.MARK
    whole = "\n".join(str(sec.get("content") or "") for sec in sections)
    if mark not in whole:
        return sections
    out = []
    for sec in sections:
        text = str(sec.get("content") or "")
        if mark not in text:
            out.append(sec)
            continue
        ev = value_guard.Evidence.of(list(evidence), answer=text, worked=whole)
        pieces, at = [], 0
        for m in _MONEY.finditer(text):
            if not text.startswith(mark, m.end()):
                continue
            line, base = _line_of(text, m.start())
            if value_guard.supported(m.group(0), line, m.start() - base, ev, 0):
                pieces.append(text[at:m.end()])
                at = m.end() + len(mark)
        pieces.append(text[at:])
        fixed = "".join(pieces)
        out.append({**sec, "content": fixed} if fixed != text else sec)
    return out


#: a bound a sentence sets: 「월 100건 이하」, 「3.8점 이상」
_BOUND = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s?(?:[가-힣%]{1,3})?\s?(?:이하|이상|미만|초과)")


def _own_bound(sentence: str, given: str) -> bool:
    """Whether `sentence` sets a bound whose number `given` never writes: a value-guard's
    rounding (「약 500건」 for 538) is no backing for a target."""
    for m in _BOUND.finditer(sentence):
        number = m.group(1).replace(",", "")
        if not re.search(rf"(?<![\d.]){re.escape(number)}(?![\d]|\.\d)", given):
            return True
    return False


def grounded_addition(before: str, after: str, evidence: list[str], *, request: str = "",
                      worked: str = "") -> tuple[str, list[str]]:
    """`(after, cut)`: a lengthened section minus added sentences whose values the evidence
    does not back (`value_guard.supported`), plus sentences leaning on a cut one (「이는 …」).
    `before` and tables/figure lines are untouched."""
    from app.services import value_guard

    def norm(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()

    old = norm(before)
    ev = value_guard.Evidence.of(evidence, answer=after, request=request, worked=worked or after)
    given = re.sub(r"(?<=\d),(?=\d{3})", "", " ".join([*evidence, request, before]))
    out: list[str] = []
    cut: list[str] = []
    # the previous added sentence was cut: a following one leaning on it goes too
    gone = False
    for line in after.split("\n"):
        text = line.strip()
        if not text:
            out.append(line)
            continue
        if text.startswith(("|", "#", "!", "```", "<")) or norm(line) in old:
            out.append(line)
            gone = False
            continue
        sentences = [x for x in _SPACED_SENTENCE_END.split(line) if x.strip()]
        kept: list[str] = []
        for sentence in sentences:
            words = sentence.strip()
            if norm(words) in old:
                kept.append(sentence)
                gone = False
                continue
            body = _LIST_LEAD.sub("", words, count=1)
            if (gone and _LEANS_BACK.match(body)) or _own_bound(body, given) or not \
                    value_guard.supported(body, body, 0, ev, 0):
                cut.append(words)
                gone = True
                continue
            kept.append(sentence)
            gone = False
        if len(kept) == len(sentences):
            out.append(line)
        elif kept:
            lead = _LIST_LEAD.match(line).group(0) if kept[0] is sentences[0] else \
                _LINE_LEAD.match(line).group(0)
            out.append(lead + " ".join(k.strip() for k in kept))
    if not cut:
        return after, []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n", cut


#: the judge's own reasoning after a model finding's claim: 「… 수 있다(판정: …). 확인 필요.」
_JUDGE_WHY = re.compile(r"(수 있다)\(.*$", re.S)


_AMOUNT = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(조|억|만)?\s?(원|명|박스|회|개|건|%)?")
_SCALE = {"조": 1e12, "억": 1e8, "만": 1e4, None: 1.0, "": 1.0}


def _amount(text: str) -> float | None:
    """Korean amount as a number, or None."""
    found = _AMOUNT.findall(text or "")
    if len(found) != 1:
        return None
    number, scale, _unit = found[0]
    return float(number.replace(",", "")) * _SCALE[scale or None]


def _won_like(value: float, like: str) -> str:
    """Amount formatted like `like`."""
    tail = re.sub(r"^.*?(?:조|억|만)?\s?원", "", like, count=1) if "원" in like else ""
    if value >= 1e8:
        body = f"{value / 1e8:,.4f}".rstrip("0").rstrip(".") + "억 원"
    elif value >= 1e4:
        body = f"{value / 1e4:,.2f}".rstrip("0").rstrip(".") + "만 원"
    else:
        body = f"{value:,.0f}원"
    return body + tail


_KO_AMOUNT = re.compile(
    r"(?<![\d.,])(?:\d[\d,]*(?:\.\d+)?\s?조(?:\s?\d[\d,]*\s?억)?(?:\s?\d[\d,]*\s?만)?"
    r"|\d[\d,]*(?:\.\d+)?\s?억(?:\s?\d[\d,]*\s?만)?"
    r"|\d[\d,]*(?:\.\d+)?\s?만"
    r"|\d{1,3}(?:,\d{3})+)(?![\d.])"
)


def _ko_value(raw: str) -> float:
    total, rest = 0.0, raw.replace(" ", "")
    for unit, scale in (("조", 1e12), ("억", 1e8), ("만", 1e4)):
        if unit in rest:
            head, rest = rest.split(unit, 1)
            total += float(head.replace(",", "") or 0) * scale
    if rest:
        total += float(rest.replace(",", ""))
    return total


def _ko_amount(value: float) -> str:
    if value >= 1e8:
        whole, rest = divmod(round(value), int(1e8))
        return f"{whole:,}억" + (f" {rest / 1e4:,.0f}만" if rest >= 1e4 else "")
    if value >= 1e4 and value % 1e4 == 0:
        return f"{value / 1e4:,.0f}만"
    return f"{value:,.0f}"


def fix_restated_amounts(text: str, given: str) -> str:
    """Power-of-ten slip against a material calculation corrected (2+ exact amounts required)."""
    lines = [
        {round(_ko_value(m.group(0)), 2) for m in _KO_AMOUNT.finditer(line)}
        for line in (given or "").split("\n")
    ]
    lines = [values for values in lines if len(values) >= 3]
    if not lines or not text:
        return text

    def mend(sentence: str) -> str:
        spans = list(_KO_AMOUNT.finditer(sentence))
        found = [(m.group(0), round(_ko_value(m.group(0)), 2)) for m in spans]
        swaps: list[tuple[int, int, str]] = []
        for m, (raw, value) in zip(spans, found, strict=True):
            # bare digits are in the writer's unit (「4,200 ÷ 12,000」 in 만) unless 원 follows
            if not re.search(r"[조억만]", raw) and not re.match(r"\s?원", sentence[m.end():]):
                continue
            for values in lines:
                if value in values or not value:
                    continue
                others = {v for r, v in found if r != raw and v in values}
                if len(others) < 2:
                    continue
                match = next(
                    (g for g in values for k in (-4, -3, -2, -1, 1, 2, 3, 4)
                     if g and abs(value * 10**k - g) < 0.5),
                    None,
                )
                if match is not None:
                    swaps.append((m.start(), m.end(), _ko_amount(match)))
                    break
        # in place: the same digits elsewhere (「4,200만 원」) untouched
        for start, end, amount in reversed(swaps):
            sentence = sentence[:start] + amount + sentence[end:]
        return sentence

    return _SENTENCE.sub(lambda m: mend(m.group(0)), text)


def fix_table_formulas(body: str) -> str:
    """Table amount off its shown product by a power of ten corrected."""
    out = []
    corrected: dict[str, str] = {}
    for line in (body or "").split("\n"):
        if not line.strip().startswith("|") or "×" not in line:
            out.append(line)
            continue
        cells = line.strip().strip("|").split("|")
        formula = next((c for c in cells if "×" in c and "=" not in c), None)
        if formula is None:
            out.append(line)
            continue
        # 「475만 명 × 2% × 118,800원」: a rate is a hundredth
        factors = [None if (a := _amount(part)) is None else a / 100 if "%" in part else a
                   for part in formula.split("×")]
        if not factors or any(f is None for f in factors):
            out.append(line)
            continue
        product = 1.0
        for factor in factors:
            product *= factor
        fixed = list(cells)
        for k, cell in enumerate(cells):
            if cell is formula or "원" not in cell or "×" in cell:
                continue
            stated = _amount(cell)
            if not stated or not product:
                continue
            ratio = stated / product
            power = round(__import__("math").log10(ratio)) if ratio > 0 else 0
            if power != 0 and abs(ratio / 10 ** power - 1) < 0.01:
                fixed[k] = f" {_won_like(product, cell.strip())} "
                old = re.search(r"\d[\d,.]{0,20}\s?(?:조|억|만)", cell)
                new = re.search(r"\d[\d,.]{0,20}\s?(?:조|억|만)", fixed[k])
                if old and new:
                    corrected[old.group(0)] = new.group(0)
        out.append("|" + "|".join(fixed) + "|" if fixed != cells else line)
    text = "\n".join(out)
    # wrong figure repeated elsewhere fixed too
    for old, new in corrected.items():
        text = re.sub(rf"(?<![\d.,]){re.escape(old)}", new, text)
    return text


#: a won amount as written: 「11,286,000,000원」, 「113억 원」, 「29조 2,000억 원」
_WON_AMOUNT = re.compile(
    r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?\s?(?:조|억|만)?(?:\s?\d[\d,]*(?:\.\d+)?\s?(?:억|만))?)\s?원")
#: a worked result in prose: 「= 11,286,000,000원」
_WORKED = re.compile(r"[=≈]\s{0,2}(\d[\d,]*(?:\.\d+)?\s?(?:조|억|만)?(?:\s?\d[\d,]*\s?(?:억|만))?)"
                     r"\s?원")


def _won_value(text: str) -> float | None:
    try:
        return units._ko_number(text.replace(" ", ""))
    except ValueError:
        return None


_WORDS = re.compile(r"[가-힣A-Za-z][가-힣A-Za-z]+|\d[\d,]{2,}(?:원|명)?")


def _power_slip(value: float, against: dict[float, str], near: str) -> int:
    """`k` when `value` is 10^k (100 to 10,000 times either way) a worked amount whose
    sentence shares a word with `near` (the row, its header, the caption), else 0."""
    words = set(_WORDS.findall(near))
    for worked, sentence in against.items():
        if not worked or not value or not words & set(_WORDS.findall(sentence)):
            continue
        power = round(math.log10(value / worked))
        if 2 <= abs(power) <= 4 and abs(value / worked / 10 ** power - 1) < 0.002:
            return power
    return 0


def fix_table_magnitudes(sections: list[dict]) -> list[dict]:
    """A table or KPI amount a power of ten off an amount the prose works out (「= N원」)
    scaled back, with the column it totals (prose 「= 11,286,000,000원 ≈ 113억 원」, table
    「11,286억 원」). An amount the prose also states as written is left alone."""
    prose = [line for sec in sections for line in str(sec.get("content") or "").split("\n")
             if not line.lstrip().startswith("|")]
    worked = {v: line for line in prose for m in _WORKED.finditer(line) if (v := _won_value(m.group(1)))}
    stated = {v for line in prose for m in _WON_AMOUNT.finditer(line) if (v := _won_value(m.group(1)))}
    if not worked:
        return sections
    out = []
    for sec in sections:
        lines = str(sec.get("content") or "").split("\n")
        changed = False
        start = 0
        while start < len(lines):
            if not lines[start].lstrip().startswith("|"):
                start += 1
                continue
            end = start
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            rows = [lines[i].strip().strip("|").split("|") for i in range(start, end)]
            caption = lines[start - 1] if start and lines[start - 1].strip() else (
                lines[start - 2] if start > 1 else "")
            for col in range(max(len(r) for r in rows)):
                # body cells holding one won amount (no header, rule or working)
                cells = [(i, r[col]) for i, r in enumerate(rows)
                         if i and col < len(r) and "원" in r[col] and "×" not in r[col]
                         and not re.match(r"\s*:?-{2,}", r[col])
                         and len(_WON_AMOUNT.findall(r[col])) == 1]
                values = {i: _won_value(_WON_AMOUNT.search(c).group(1)) for i, c in cells}
                for i, cell in cells:
                    value = values[i]
                    if not value or any(abs(value - s) <= 1e-6 * s for s in stated):
                        continue
                    header = rows[0][col] if col < len(rows[0]) else ""
                    near = " ".join([caption, header, *rows[i][:col], *rows[i][col + 1:]])
                    power = _power_slip(value, worked, near)
                    if not power:
                        continue
                    others = [v for j, v in values.items() if j != i and v]
                    # rows that add up to the slipped total slipped with it
                    column = [i, *([j for j in values if j != i and values[j]]
                                   if others and abs(sum(others) - value) <= 1e-3 * value else [])]
                    for j in column:
                        cell_j = rows[j][col]
                        written = _WON_AMOUNT.search(cell_j)
                        fixed = _won_like(values[j] / 10 ** power, written.group(0))
                        rows[j][col] = cell_j[: written.start()] + fixed + cell_j[written.end():]
                    log.info("table amounts scaled by 10^%d to the prose's working: %s",
                             -power, logs.safe(cell.strip()))
                    changed = True
                    break
            for k, i in enumerate(range(start, end)):
                lead = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
                rebuilt = lead + "|" + "|".join(rows[k]) + "|"
                if rows[k] != lines[i].strip().strip("|").split("|"):
                    lines[i] = rebuilt
            start = end
        out.append({**sec, "content": "\n".join(lines)} if changed else sec)
    return out


_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})\s?년")



def relabel_unit_columns(sections: list[dict]) -> list[dict]:
    """「CAC(천 원)」-style header relabelled in won when prose uses won."""
    from app.services import quality_gate

    whole = "\n".join(str(sec.get("content") or "") for sec in sections)
    wrong = {header for header, _ in quality_gate.mislabelled_columns(whole)}
    if not wrong:
        return sections
    out = []
    for sec in sections:
        body = str(sec.get("content") or "")
        lines = body.split("\n")
        for i, line in enumerate(lines):
            if line.lstrip().startswith("|"):
                cells = line.split("|")
                fixed = [re.sub(r"\((?:천|만|백만|억)\s?원\)", "(원)", c) if c.strip() in wrong
                         else c for c in cells]
                if fixed != cells:
                    log.info("column unit set to won: %s", logs.safe([c.strip() for c in cells if c.strip() in wrong]))
                    lines[i] = "|".join(fixed)
        out.append({**sec, "content": "\n".join(lines)})
    return out



def _amount_or_none(written: str) -> float | None:
    """「3,200만」 as a number; None if not one amount, so checks skip it."""
    try:
        if "천만" in written:
            return units._ko_number(written.replace("천만", "")) * 1e7
        return units._ko_number(written)
    except ValueError:
        return None


def numeric_issues(sections: list[dict]) -> list[tuple[int, str, str]]:
    """Sentences whose own figures disagree, as (section, sentence, problem, rewrite hint)."""
    found: list[tuple[int, str, str]] = []
    for index, sec in enumerate(sections):
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            continue
        for line in str(sec.get("content") or "").split("\n"):
            if line.lstrip().startswith(("!", "```", "#")):
                continue
            # table row read as one sentence
            pieces = [line.strip()] if line.lstrip().startswith("|") else [
                m.group(0).strip() for m in _SENTENCE.finditer(line)
            ]
            for sentence in pieces:
                weekly = re.search(r"주\s?(\d{1,2})\s?회", sentence)
                monthly = re.search(r"월\s?(\d{1,2})\s?회", sentence)
                yearly = re.search(r"(?:연간?|1년에?)\s?(\d{1,3})\s?회", sentence)
                if yearly:
                    per_year = int(yearly.group(1))
                    if weekly and abs(int(weekly.group(1)) * 52 - per_year) > 0.15 * per_year:
                        found.append((index, sentence, f"주 {weekly.group(1)}회는 연 "
                                      f"{int(weekly.group(1)) * 52}회다(연 {per_year}회와 맞지 않음)"))
                    elif monthly and abs(int(monthly.group(1)) * 12 - per_year) > 0.15 * per_year:
                        found.append((index, sentence, f"월 {monthly.group(1)}회는 연 "
                                      f"{int(monthly.group(1)) * 12}회다(연 {per_year}회와 맞지 않음)"))
                rate = re.search(r"(?:CAGR|연평균\s?성장률|연평균)[^\d%]{0,12}(\d{1,3}(?:\.\d+)?)\s?%", sentence)
                years = [int(y) for y in _YEAR.findall(sentence)]
                amounts = [
                    _amount_or_none(a)
                    for a in re.findall(
                        r"\d[\d,]{0,20}(?:\.\d{1,15})?\s?(?:천만|조|억|만)\s?(?:\d[\d,]{0,20}\s?(?:억|만))?", sentence
                    )
                ]
                if rate and len(set(years)) == 2 and len(amounts) == 2 and all(amounts):
                    span = abs(years[1] - years[0])
                    start, end = (amounts if years[0] < years[1] else amounts[::-1])
                    if span and start > 0:
                        implied = ((end / start) ** (1 / span) - 1) * 100
                        stated = float(rate.group(1))
                        # >300%/yr: not one market's start and end
                        if abs(implied - stated) > 1.5 and -50 < implied < 300:
                            found.append((index, sentence, f"{start:,.0f}에서 {end:,.0f}로 "
                                          f"{span}년이면 연평균 {implied:.1f}%다(적힌 {stated}%와 맞지 "
                                          "않음) — 출처를 다시 확인해 맞는 값만 남겨라"))
    return found





def _named_amount(text: str, names: str) -> float | None:
    """The one settled amount under `names`, or None."""
    values = set()
    for m in re.finditer(
        rf"(?:{names})[^\d\n|]{{0,12}}\|?\s?(\d[\d,]*(?:\.\d+)?\s?(?:조|억|만)?"
        rf"(?:\s?\d[\d,]*\s?만)?)\s?(?:\|\s?)?(만\s?)?원",
        text,
    ):
        value = _amount_or_none(m.group(1))
        if value is None:
            continue
        values.add(round(value * 1e4 if m.group(2) and value < 1e4 else value, 2))
    return values.pop() if len(values) == 1 else None


def fix_pnl_tables(sections: list[dict]) -> list[dict]:
    """Monthly P&L table recomputed when price, unit cost and fixed cost are all stated."""
    whole = "\n".join(str(sec.get("content") or "") for sec in sections)
    price = _named_amount(whole, r"판매가|객단가|박스\s?가격|단가")
    unit_cost = _named_amount(whole, r"변동비|단위\s?원가|박스당\s?원가")
    fixed = _named_amount(whole, r"월\s?고정비|고정비")
    if not (price and unit_cost and fixed) or unit_cost >= price:
        return sections
    out = []
    for sec in sections:
        lines = str(sec.get("content") or "").split("\n")
        changed = False
        i = 0
        while i < len(lines) - 1:
            head = lines[i]
            if not (head.strip().startswith("|") and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1])):
                i += 1
                continue
            cols = [c.strip() for c in head.strip().strip("|").split("|")]
            def col(pattern: str, cols: list[str] = cols) -> int | None:
                return next(
                    (k for k, c in enumerate(cols) if re.search(pattern, c) and "누적" not in c), None
                )
            volume, revenue = col(r"판매량|박스|수량"), col(r"매출")
            contribution, profit = col(r"공헌이익|기여이익"), col(r"영업이익|영업손익|손익")
            j = i + 2
            end = j
            while end < len(lines) and lines[end].strip().startswith("|"):
                end += 1
            # inputs must match some row exactly
            def agrees(row: str, volume=volume, revenue=revenue, cols=cols) -> bool:
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                try:
                    boxes = units._ko_number(re.sub(r"[^\d.,]", "", cells[volume]))
                    stated = units._ko_number(re.sub(r"^[-−△▲]", "", cells[revenue].strip()))
                except (ValueError, IndexError, TypeError):
                    return False
                if "만" not in cells[revenue] and "억" not in cells[revenue] and (
                    "만 원" in cols[revenue] or "(만" in cols[revenue]
                ):
                    stated *= 1e4
                return bool(boxes) and abs(stated - boxes * price) <= max(1.0, boxes * price * 0.005)
            if revenue is None or not any(agrees(row) for row in lines[i + 2:end]):
                i = end
                continue
            if volume is not None and (revenue is not None or profit is not None):
                while j < len(lines) and lines[j].strip().startswith("|"):
                    cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                    try:
                        boxes = units._ko_number(re.sub(r"[^\d.,]", "", cells[volume]))
                    except (ValueError, IndexError):
                        j += 1
                        continue
                    if not boxes:
                        j += 1
                        continue
                    want = {revenue: boxes * price, contribution: boxes * (price - unit_cost),
                            profit: boxes * (price - unit_cost) - fixed}
                    for k, right in want.items():
                        if k is None or k >= len(cells) or not re.search(r"\d", cells[k]):
                            continue
                        negative = cells[k].lstrip().startswith(("-", "−", "△", "▲"))
                        try:
                            stated = units._ko_number(re.sub(r"^[-−△▲]", "", cells[k].strip()))
                        except ValueError:
                            continue
                        stated = -stated if negative else stated
                        if "만" in cells[k] or "억" in cells[k]:
                            pass
                        elif "만 원" in cols[k] or "(만" in cols[k]:
                            stated *= 1e4
                        if abs(stated - right) > max(1.0, abs(right) * 0.005):
                            shown = units._ko_written(abs(right), "만") + " 원"
                            if "만 원" in cols[k] or "(만" in cols[k]:
                                shown = f"{abs(right) / 1e4:,.0f}"
                            cells[k] = ("-" if right < 0 else "") + shown
                            changed = True
                    lines[j] = "| " + " | ".join(cells) + " |"
                    j += 1
            i = j
        out.append({**sec, "content": "\n".join(lines)} if changed else sec)
    return out


_PRODUCT = re.compile(
    r"(?P<a>\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(?P<ua>만|억|천)?\s{0,8}(?P<unit>원|명|건|개|대|시간|분)?\s{0,8}"
    r"[×x\*]\s{0,8}(?P<b>\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(?P<ub>개월|년|개|명|대|회|일|주|배|시간)?\s{0,8}=\s{0,8}"
    r"(?P<c>\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(?P<uc>만|억|천)?\s{0,8}(?P<unitc>원|명|건|개|대|시간|분)?"
)


def _as_number(text: str) -> float:
    return float(text.replace(",", ""))


#: total written before its formula
_VALUE_THEN_PRODUCT = re.compile(
    r"(?P<c>\d[\d,]*(?:\.\d+)?\s*억(?:\s*\d[\d,]*\s*만)?|\d[\d,]*(?:\.\d+)?\s*만)\s*원?\s*"
    r"\(\s*(?P<a>\d[\d,]*(?:\.\d+)?)\s*만\s*원?\s*[×x\*]\s*(?P<b>\d[\d,]*)\s*(?:개월|년|개|명|대|회)\s*\)"
)


_AMOUNT_WON = re.compile(
    r"(?<![\d,.])((?:\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}억\s{0,8})?(?:\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}만)|\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}억)\s{0,8}원"
)


def fix_ledger_magnitudes(text: str, request: str) -> str:
    """Power-of-ten slip against a ledger result restored."""
    results: list[float] = []
    for line in derived_values(request or ""):
        if " = " not in line:
            continue
        right = line.rsplit(" = ", 1)[1]
        match = _AMOUNT_WON.search(right)
        value = _to_man(match.group(1)) if match else None
        if value:
            results.append(value)
    if not results:
        return text
    # an amount the request itself states is never a slip (operands like 「월 15만 원 × 10개월」),
    # with or without 원
    stated = {v for m in _AMOUNT_MAN.finditer(request or "")
              if (v := _to_man(m.group(1))) is not None}

    def fix(m: re.Match) -> str:
        value = _to_man(m.group(1))
        if value is None or any(abs(value - r) < 0.5 for r in results) or any(
                abs(value - v) < 0.5 for v in stated) or _worked_beside(text, m, value):
            return m.group(0)
        for r in results:
            for factor in (10, 100, 0.1, 0.01):
                if abs(value - r * factor) < 0.5:
                    return _won(r)
        return m.group(0)

    return _AMOUNT_WON.sub(fix, text)


#: a 만/억 amount, 원 after it or not
_AMOUNT_MAN = re.compile(
    r"(?<![\d,.])((?:\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}억\s{0,8})?(?:\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}만)|\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}억)(?!\d)"
)
#: one operand of a written product: 「300대」, 「12만 원」, 「1억」
_OPERAND = r"(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,4}(억|만)?\s{0,4}(?:원|대|명|개월|개|건|회|년|일|주|시간)?"
_WRITTEN_PRODUCT = re.compile(_OPERAND + r"\s{0,4}[×x\*]\s{0,4}" + _OPERAND)


def _worked_beside(text: str, m: re.Match, value: float) -> bool:
    """Whether the amount's own product stands right beside it (「3,600만 원(300대 × 12만 원)」,
    「300대 × 12만 원 = 3,600만 원」): a worked figure, not a slip of some ledger result."""
    def man(number: str, unit: str | None) -> float:
        n = float(number.replace(",", ""))
        return n * 10000 if unit == "억" else n if unit == "만" else n / 10000

    window = text[max(0, m.start() - 40):m.start()] + " " + text[m.end():m.end() + 40]
    for p in _WRITTEN_PRODUCT.finditer(window):
        a, ua, b, ub = p.groups()
        if bool(ua) == bool(ub):
            continue  # an amount times a count: exactly one side carries 만/억
        try:
            product = man(a, ua) * float(b.replace(",", "")) if ua else float(a.replace(",", "")) * man(b, ub)
        except ValueError:
            continue
        if abs(product - value) < 0.5:
            return True
    return False


def _to_man(text: str) -> float | None:
    """Korean amount in 만, or `None`."""
    plain = text.replace(",", "").replace(" ", "")
    match = re.fullmatch(r"(?:(\d{1,15}(?:\.\d{1,15})?)억)?(?:(\d{1,15}(?:\.\d{1,15})?)만)?", plain)
    if not match or not (match.group(1) or match.group(2)):
        return None
    return float(match.group(1) or 0) * 10000 + float(match.group(2) or 0)


_POINT_UNIT = re.compile(r"(?<![\d.])(\d{1,15}(?:\.\d{1,15})?)\s{0,8}(?:%p|퍼센트\s{0,8}포인트|포인트)(?![\w가-힣])")
_BARE_RATIO = re.compile(r"(?<![\d.%])0\.\d{1,15}(?![\d.%])")


def fix_point_units(text: str) -> str:
    """「%p」 after a ratio difference dropped."""
    # separators kept so breaks and fences survive
    parts = re.split(r"((?<=[.!?。])" + units.NO_NUMBER_DOT_BREAK + r"\s{1,8})", text)
    for i in range(0, len(parts), 2):
        sentence = parts[i]
        if _POINT_UNIT.search(sentence) and len(_BARE_RATIO.findall(sentence)) >= 2 and "%" not in (
            _POINT_UNIT.sub(r"\1", sentence)
        ):
            parts[i] = _POINT_UNIT.sub(r"\1", sentence)
    return "".join(parts)


_PERCENT_FORMULA = re.compile(
    r"\(?\s{0,8}(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(?:-|−|–)\s{0,8}(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}\)?\s{0,8}(?:÷|/)\s{0,8}"
    r"(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(?:×|x|\*)\s{0,8}100\s{0,8}=\s{0,8}(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}%"
)
_RATIO_FORMULA = re.compile(
    r"(?<![\d.)])(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(?:÷|/)\s{0,8}(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(?:×|x|\*)\s{0,8}100"
    r"\s{0,8}=\s{0,8}(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}%"
)


def _num(text: str) -> float:
    return float(text.replace(",", ""))


def _pct(value: float) -> str:
    rounded = round(value, 1)
    return f"{rounded:.1f}".rstrip("0").rstrip(".") + "%"


def fix_percent_formulas(text: str) -> str:
    """Percentage formula results recomputed; wrong figures fixed everywhere."""
    wrong: dict[str, str] = {}

    def diff(m: re.Match) -> str:
        a, b, c, shown = _num(m.group(1)), _num(m.group(2)), _num(m.group(3)), m.group(4)
        if c == 0:
            return m.group(0)
        right = _pct((a - b) / c * 100)
        if right != _pct(_num(shown)):
            wrong[shown + "%"] = right
            return m.group(0)[: m.start(4) - m.start()] + right
        return m.group(0)

    def ratio(m: re.Match) -> str:
        a, b, shown = _num(m.group(1)), _num(m.group(2)), m.group(3)
        if b == 0:
            return m.group(0)
        right = _pct(a / b * 100)
        if right != _pct(_num(shown)):
            wrong[shown + "%"] = right
            return m.group(0)[: m.start(3) - m.start()] + right
        return m.group(0)

    out = _PERCENT_FORMULA.sub(diff, text)
    out = _RATIO_FORMULA.sub(ratio, out)
    for bad, good in wrong.items():
        out = out.replace(bad, good)
    return out


def fix_value_then_product(text: str) -> str:
    """Total before its formula recomputed and fixed everywhere."""
    out = text or ""
    corrections: list[tuple[str, str]] = []
    for match in reversed(list(_VALUE_THEN_PRODUCT.finditer(out))):
        written = _to_man(match.group("c"))
        try:
            product = _as_number(match.group("a")) * _as_number(match.group("b"))
        except ValueError:
            continue
        if written is None or product <= 0 or abs(product - written) <= max(0.5, product * 0.005):
            continue
        right = _won(product).replace(" 원", "")
        out = out[: match.start("c")] + right + out[match.end("c") :]
        corrections.append((match.group("c").strip(), right))
    for wrong, right in corrections:
        out = re.sub(rf"(?<![\d,.]){re.escape(wrong)}(?![\d,.])", right, out)
    return out


def _format_like(value: float, sample: str) -> str:
    """`value` formatted like `sample`."""
    rounded = round(value, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        rounded = int(round(rounded))
    text = f"{rounded:,}" if "," in sample or (isinstance(rounded, int) and rounded >= 1000) else f"{rounded}"
    return text


def fix_products(text: str) -> str:
    """「A × B = C」 recomputed; same-scale products only."""
    out = text or ""
    corrections: list[tuple[str, str, str, str]] = []
    # right to left keeps offsets valid
    for match in reversed(list(_PRODUCT.finditer(out))):
        if (match.group("ua") or "") != (match.group("uc") or ""):
            continue
        if units.inside_longer_expression(out, match.start()):
            # 「1,320,000원 × 30 × 1.1 = 43,560,000원」: 「30 × 1.1」 is no product of its own
            continue
        try:
            a = _as_number(match.group("a"))
            b = _as_number(match.group("b"))
            c = _as_number(match.group("c"))
        except ValueError:
            continue
        product = a * b
        if product <= 0 or abs(product - c) <= max(0.5, abs(product) * 0.005):
            continue
        right = _format_like(product, match.group("c"))
        out = out[: match.start("c")] + right + out[match.end("c") :]
        corrections.append(
            (match.group("c"), right, match.group("uc") or "", match.group("unitc") or "")
        )
    # repeats fixed as whole numbers with scale and unit only
    for wrong, right, scale, unit in corrections:
        tail = (rf"\s*{re.escape(scale)}" if scale else "") + (rf"\s*{re.escape(unit)}" if unit else "")
        pattern = re.compile(rf"(?<![\d,.]){re.escape(wrong)}(?![\d,.]){tail}" if (scale or unit)
                             else rf"(?<![\d,.]){re.escape(wrong)}(?![\d,.])")
        def _swap(m: re.Match[str], wrong: str = wrong, right: str = right) -> str:
            return m.group(0).replace(wrong, right, 1)

        out = pattern.sub(_swap, out)
    return out
_SPACED_SENTENCE_END = units.SENTENCE_BREAK
_LINE_LEAD = re.compile(r"^\s{0,24}")
_LIST_LEAD = re.compile(r"^\s{0,24}(?:(?:[-*+]|\d{1,3}[.)]|[□■○◦ㅇㆍ·∙※])\s{1,4})?")


#: sentence leaning on the one before: 「이 요건은」, 「이는」, 「따라서」, 「둘째,」
_LEANS_BACK = re.compile(
    r"^(?:[-*+]\s+)?(?:이|그|저|이런|이러한|이와|그런|그러한|그와|두|세|네|이때|그때|이에|이로써|"
    r"이는|이를|이로|이처럼|이같이|이같은|이것[은이을]|그는|그로|그로써|그\s?결과|"
    r"따라서|그러므로|그래서|그러나|하지만|다만|또한|즉|한편|반면|둘째|셋째|넷째|다섯째|"
    r"마지막으로|나머지)(?=[\s,])"
)
