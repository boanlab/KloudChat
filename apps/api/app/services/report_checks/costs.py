"""Costs of each option worked out by code."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.core import logs
from app.services import units
from app.services.report_checks.common import log
from app.services.report_checks.durations import _plain
from app.services.report_checks.quote import _COUNTED_IN, _VAT_AFTER, _grounded

_COST_PROMPT = """From the request and the material below, copy into one JSON object the values for computing each alternative's total cost. Do not calculate; copy only the material's numbers.

Schema (the example comes from other material; take names and numbers from the material below):
{{"period": "3년", "years": 3,
 "options": [
   {{"name": "<대안 1>", "items": [
     {{"name": "구입가", "unit_price": 2500000, "count": 3, "per": "once"}},
     {{"name": "지원금", "unit_price": 500000, "count": 1, "per": "once", "sign": -1}},
     {{"name": "매각액", "unit_price": 2500000, "count": 3, "per": "once", "rate": 0.2, "sign": -1}},
     {{"name": "유지비", "unit_price": 40000, "count": 3, "per": "month", "years": 3}},
     {{"name": "보험", "unit_price": 150000, "count": 3, "per": "year", "years": 3}}]}},
   {{"name": "<대안 2>", "items": [
     {{"name": "임대료", "unit_price": 90000, "count": 3, "per": "month", "months": 36}},
     {{"name": "출력 요금", "unit_price": 10, "count": 3, "per": "장", "usage": 2000, "years": 3}},
     {{"name": "초과 사용료", "unit_price": 15, "count": 3, "per": "장", "usage": 2000,
      "threshold": 1500, "years": 3}}]}}],
 "scenarios": [{{"name": "연 3,000장", "replace": [{{"from": 2000, "to": 3000}}]}}]}}

Fields (the code does the multiplication; do not multiply or add anything yourself):
- unit_price: the unit price exactly as written in the material (won). count: the number of units, people or items the price applies to — only when the material prices each one (「대당」「1인당」「/명」); a price for the whole setup (「A100 4장, 시간당 12,000원」) has count 1.
- per: the unit of the price. "once" (one time), "year" (each year), "month" (each month), otherwise the usage unit
  ("km", "시간", "장", "건" …).
- years: the number of years compared. For a monthly price, "months" if the material gives the number of months, otherwise only years.
- usage: the yearly usage per unit (per person) for a price per usage unit. threshold: when only the usage above this value
  is charged, that threshold (「연 20,000km 초과 시」). Leave it out when there is none.
- rate: only when the price is a ratio of the unit price (35% → 0.35). sign: -1 for items that reduce the cost (보조금·지원금·잔존가치·매각액·환급).
- A discount is its own item with sign -1: the discounted price as unit_price, the same count and per, and the percentage as rate
  (「월 14,000원, 15% 할인」 → {{"name": "할인", "unit_price": 14000, "count": 40, "per": "month", "rate": 0.15, "sign": -1}}).
- from_year: when an item starts in a later year (「2년 차부터 10% 할인」 → 2). Leave it out when it applies from the first year.
- when: when an item applies only under a condition the material states (「연 단위 계약 시」, 「3년 약정 시」), that condition
  in the material's words. The code prices the alternatives with and without it.

Rules:
- Put every alternative in the material in options, none left out, each with its cost items (items).
- A 「연간」 comparison is years 1.
- Do not add separately a cost already included in another item (「보험·정비 포함」). Add costs stated as separate (별도).
- If sources give different values, use the more recent official source's value and its conditions (such as a cap on the number of subsidized units).
- scenarios: write the premise changes the request asks about (mileage, people or period going up) as the numbers that change. [] if none.
- If there are no cost items per alternative, {{"options": []}}.

Request:
{request}

Material:
{material}

Answer with one JSON object only."""


def _count_alternatives(unit: str) -> str:
    return "명|인" if unit in ("명", "인") else re.escape(unit)


def priced_per_unit(count: Any, text: str) -> bool:
    """Whether a price is multiplied by `count`: a count of things (「4장」) only with a per-unit
    price (「대당」「1인」「× 40명」); counts of usage (「2,000시간」) or unwritten counts stand."""
    plain = _plain(count)
    try:
        number = float(plain) if plain is not None else 1.0
    except ValueError:
        return True
    if number <= 1 or number != int(number):
        return True
    shown = "|".join(re.escape(f) for f in dict.fromkeys((f"{int(number):,}", str(int(number)))))
    units = {m.group(1) for m in re.finditer(
        rf"(?<![\d.,])(?:{shown})\s{{0,2}}({_COUNTED_IN})(?![가-힣A-Za-z])", text or "")}
    if not units:
        return True
    for unit in units:
        alt = _count_alternatives(unit)
        if re.search(rf"(?:{alt})\s{{0,2}}당|(?<![\d.,])1\s{{0,2}}(?:{alt})(?![가-힣\d])"
                     rf"|/\s{{0,2}}(?:{alt})(?![가-힣])|[×x*]\s{{0,2}}(?:{shown})\s{{0,2}}(?:{alt})"
                     rf"|(?:{shown})\s{{0,2}}(?:{alt})\s{{0,2}}[×x*]", text or ""):
            return True
    return False


def counted_as_written(data: dict, text: str) -> dict:
    """The cost reading with a count the material does not price per unit set to 1."""
    for option in data.get("options") or []:
        for item in (option.get("items") or []) if isinstance(option, dict) else []:
            if isinstance(item, dict) and "count" in item and not priced_per_unit(
                    item.get("count"), text):
                log.info("cost item %r: count %s is not priced per unit in the material",
                         logs.safe(str(item.get("name"))), logs.safe(str(item.get("count"))))
                item["count"] = 1
    return data


_ONCE = ("once", "한 번", "1회", "일시")
_YEAR = ("year", "연", "년", "annual")
_MONTH = ("month", "월", "개월")


def explicit_factors(item: dict, years: Any) -> dict | None:
    """Named fields → factors and `over` for code to multiply; `None` if a needed field is missing."""
    price = _plain(item.get("unit_price"))
    if price is None:
        return None
    count = _plain(item.get("count")) or 1
    per = str(item.get("per") or "").strip().lower()
    span = _plain(item.get("years")) or _plain(years)
    rate = _plain(item.get("rate"))
    tail = [rate] if rate is not None else []
    calendar = False
    if per in _ONCE:
        factors = [count, price, *tail]
        over = None
    elif per in _YEAR:
        if span is None:
            return None
        factors, over = [count, price, span, *tail], None
    elif per in _MONTH:
        months = _plain(item.get("months"))
        if months is None and span is None:
            return None
        factors, over = ([count, price, months, *tail] if months is not None
                         else [count, price, span, 12, *tail]), None
        calendar = months is None
    else:
        usage = _plain(item.get("usage"))
        if usage is None or span is None:
            return None
        threshold = _plain(item.get("threshold"))
        if threshold is None:
            factors, over = [count, price, usage, span], None
        else:
            factors, over = [count, price, span], [usage, threshold]
    start = _plain(item.get("from_year"))
    code: list[float] = []
    if start is not None and float(start) > 1 and per not in _ONCE:
        # 「2년 차부터」: remaining years by code (3년 → 2)
        first = int(float(start))
        if per in _MONTH and _plain(item.get("months")) is not None:
            left = float(_plain(item.get("months"))) - 12 * (first - 1)
            factors = [count, price, left, *tail]
        else:
            if span is None:
                return None
            left = float(span) - (first - 1)
            # span is the third factor for yearly, monthly (× 12) or usage prices
            at = 3 if per not in _YEAR and per not in _MONTH and over is None else 2
            factors = [*factors[:at], left, *factors[at + 1:]]
        if left <= 0:
            return None
        code.append(left)
    out = {"name": item.get("name"), "factors": factors}
    if calendar:
        out["calendar"] = True
    if code:
        out["code"] = code
    if over:
        out["over"] = over
    if item.get("sign") in (-1, "-1"):
        out["sign"] = -1
    if str(item.get("when") or "").strip():
        out["when"] = str(item["when"]).strip()[:40]
    if (vat := str(item.get("vat") or "").strip().lower()) in ("incl", "excl"):
        out["vat"] = vat
    out["raw"] = {k: item.get(k) for k in ("unit_price", "count", "per", "months", "usage",
                                           "threshold", "rate", "from_year", "years", "vat")}
    return out


def _vat_added(amount: int) -> int:
    """A VAT-exclusive amount with its 10% VAT (truncated below one won), sign kept."""
    return amount + (abs(amount) // 10) * (1 if amount >= 0 else -1)
#: the budget the request states: 「예산 4,800만원(부가세 포함)」
_BUDGET = re.compile(r"예산\s{0,2}(?:은|는|:|：)?\s{0,2}(\d[\d,.]*\s{0,2}(?:억|천만|백만|만)?)\s{0,2}원"
                     r"(?:\s{0,2}\(?\s{0,2}(?:부가세|부가가치세|VAT)\s{0,2}(별도|미포함|제외|포함))?",
                     re.I)


def _vat_written(price: Any, material: str) -> str:
    """「incl」/「excl」 when the material writes that basis right after this price, else ''."""
    value = _plain(price)
    if value is None or not material:
        return ""
    number = float(value)
    seen = set()
    for m in re.finditer(r"(?<![\d,.])(\d[\d,]*(?:\.\d+)?)\s{0,2}(억|천만|백만|만)?\s{0,2}원", material):
        try:
            written = units._ko_number(m.group(1) + (m.group(2) or ""))
        except ValueError:
            continue
        if abs(written - number) > 1e-6 * max(1.0, number):
            continue
        if said := _VAT_AFTER.match(material[m.end():m.end() + 24]):
            seen.add("incl" if said.group(1) == "포함" else "excl")
    return next(iter(seen)) if len(seen) == 1 else ""


def _budget_of(data: dict, numbers: list[float], material: str = "") -> dict | None:
    """The stated budget `{"amount", "vat"}`: read from the material by code, else the
    reading's when the material gives that amount."""
    if m := _BUDGET.search(material or ""):
        try:
            amount = units._ko_number(m.group(1).replace(" ", ""))
        except ValueError:
            amount = None
        if amount:
            return {"amount": int(amount),
                    "vat": "" if not m.group(2) else "incl" if m.group(2) == "포함" else "excl"}
    budget = data.get("budget")
    if not isinstance(budget, dict):
        return None
    amount = _plain(budget.get("amount"))
    if amount is None or not _grounded(amount, numbers):
        return None
    vat = str(budget.get("vat") or "").strip().lower()
    return {"amount": int(float(amount)), "vat": vat if vat in ("incl", "excl") else ""}


def _judged_against(budget: dict | None, totals: dict[str, dict], basis: str) -> dict | None:
    """Each option's room under the budget on the budget's VAT basis (negative = over)."""
    if not budget:
        return None
    if budget["vat"] == basis:
        compared = {name: e["total"] for name, e in totals.items()}
    elif budget["vat"] == "incl" and basis == "excl":
        compared = {name: _vat_added(e["total"]) for name, e in totals.items()}
    else:
        return None  # one side's VAT basis unknown, or a VAT-exclusive budget: not judged
    return {"amount": budget["amount"], "vat": budget["vat"],
            "room": {name: budget["amount"] - total for name, total in compared.items()},
            "compared": compared}


def year_amount(item: dict, year: int) -> Decimal | None:
    """Cost of `item` in comparison year `year` (1-based); None if no fields to price a year."""
    raw = item.get("raw")
    if not raw:
        return None
    price = _plain(raw.get("unit_price"))
    if price is None:
        return None
    count = Decimal(str(_plain(raw.get("count")) or 1))
    per = str(raw.get("per") or "").strip().lower()
    rate = _plain(raw.get("rate"))
    amount = count * Decimal(str(price)) * (Decimal(str(rate)) if rate is not None else 1)
    start = int(float(_plain(raw.get("from_year")) or 1))
    if per in _ONCE:
        amount = amount if year == 1 else Decimal(0)
    elif year < start:
        amount = Decimal(0)
    elif per in _MONTH:
        months = _plain(raw.get("months"))
        if months is not None and Decimal(str(months)) <= 12:
            # monthly fee over the comparison's 12 months: recurs the next year too
            left = Decimal(str(months))
        else:
            left = Decimal(12) if months is None else max(
                Decimal(0), min(Decimal(12), Decimal(str(months)) - 12 * (year - 1)))
        amount *= left
    elif per not in _YEAR:
        usage = _plain(raw.get("usage"))
        if usage is None:
            return None
        threshold = _plain(raw.get("threshold"))
        amount *= max(Decimal(0), Decimal(str(usage)) - Decimal(str(threshold or 0)))
    amount = amount.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return -amount if item.get("sign") == -1 else amount


def _cost_item(item: dict, swap: dict[float, Decimal]) -> Decimal:
    def value(raw: Any) -> Decimal:
        number = Decimal(str(raw).replace(",", ""))
        return swap.get(float(number), number)

    amount = Decimal(1)
    for factor in item["factors"]:
        amount *= value(factor)
    if over := item.get("over"):
        amount *= max(Decimal(0), value(over[0]) - value(over[1]))
    return amount.quantize(Decimal(1), rounding=ROUND_HALF_UP) * (-1 if item.get("sign") == -1 else 1)


#: monthly price over years: ×12 is a factor no material writes
_MONTHLY = re.compile(r"월\s{0,2}(?:[\d,]|요금|사용료|임대료|관리비|구독료|이용료)|/\s{0,2}월|매월")
_YEARLY = re.compile(r"\d\s{0,2}년|연간|연\s{0,2}(?:비용|기준|단위|총액)")


def _calendar(text: str) -> list[float]:
    """Allowed calendar factors: 12 when monthly prices meet years."""
    return [12.0] if _MONTHLY.search(text or "") and _YEARLY.search(text or "") else []


def _percent(value: Any, numbers: list[float]) -> bool:
    """「35%」 → 0.35; 「15% 할인」 → 0.85."""
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return False
    return 0 < number < 1 and (_grounded(round(number * 100, 6), numbers)
                               or _grounded(round((1 - number) * 100, 6), numbers))


def option_costs(data: dict, numbers: list[float], why: list[str] | None = None, *,
                 material: str = "") -> dict | None:
    """Each option's total from material-stated factors; `None` (reason in `why`) if < 2 options left.
    `material`: where each price's VAT basis and the budget are read by code."""
    def grounded(item: Any) -> bool:
        if not isinstance(item, dict) or not item.get("name"):
            return False
        factors = item.get("factors")
        over = item.get("over")
        if not isinstance(factors, list) or not factors or len(factors) > 8:
            return False
        if over is not None and not (isinstance(over, list) and len(over) == 2):
            return False
        # factor 1 (unwritten 「1대」) allowed
        allowed = [*numbers, 1.0, *([12.0] if item.get("calendar") else []),
                   *(float(c) for c in item.get("code") or [])]
        return all(_grounded(f, allowed) or _percent(f, numbers) for f in factors) and all(
            _grounded(f, numbers) for f in over or [])

    dropped: list[str] = []
    options = []
    for option in data.get("options") or []:
        if not isinstance(option, dict) or not option.get("name"):
            continue
        items = []
        for item in option.get("items") or []:
            if isinstance(item, dict) and "factors" not in item and "unit_price" in item:
                item = explicit_factors(item, data.get("years")) or {"name": item.get("name")}
            if grounded(item):
                # the basis the material writes beside this price wins over the reading's
                if said := _vat_written((item.get("raw") or {}).get("unit_price"), material):
                    item = {**item, "vat": said}
                items.append(item)
            elif isinstance(item, dict):
                dropped.append(f"{option['name']} {item.get('name') or '?'}")
        if items:
            options.append({"name": str(option["name"])[:40], "items": items})
    if len(options) < 2:
        if why is not None:
            why.append(f"비용을 셀 수 있는 대안 {len(options)}개"
                       + (f" (자료에 없는 값이라 뺀 것: {', '.join(dropped[:4])})" if dropped else ""))
        return None

    conditions = sorted({i["when"] for o in options for i in o["items"] if i.get("when")})
    # a condition the material's own figures meet (「30대 이상 구매 시 5% 할인」 for 30 units)
    # is applied, not offered as a scenario (a dropped scenario leaves the undiscounted total)
    applied: list[str] = []
    for option in options:
        met = [c for c in conditions if any(i.get("when") == c for i in option["items"])
               and condition_met(c, option["items"], data.get("years"))]
        current = [i for i in option["items"] if not i.get("when")]
        for condition in met:
            _, by = conditional_items(
                [*current, *(i for i in option["items"] if i.get("when") == condition)],
                [condition], data.get("years"))
            current = [{k: v for k, v in i.items() if k != "when"} for i in by[condition]]
        option["rest"] = [*current, *(i for i in option["items"]
                                      if i.get("when") and i["when"] not in met)]
        applied += [f"{c} ({option['name']})" for c in met]
    conditions = [c for c in conditions
                  if any(any(i.get("when") == c for i in o["rest"]) for o in options)]
    for option in options:
        option["base"], option["by"] = conditional_items(option.pop("rest"), conditions,
                                                         data.get("years"))

    # VAT-exclusive and VAT-inclusive prices side by side: all put on the inclusive basis
    stated = {i.get("vat") for o in options for i in o["items"]} - {None}
    to_incl = stated == {"incl", "excl"}
    basis = "incl" if to_incl else (next(iter(stated)) if len(stated) == 1 and all(
        i.get("vat") for o in options for i in o["items"]) else "")

    def priced(item: dict, amount: int) -> int:
        return _vat_added(amount) if to_incl and item.get("vat") == "excl" else amount

    def run(swap: dict[float, Decimal], conditions: frozenset[str] = frozenset()) -> dict[str, dict]:
        out = {}
        for option in options:
            # condition scenario (「연 단위 계약 시」) priced with the condition; base without
            items = (option["by"][next(iter(conditions))] if conditions else option["base"])
            rows = [{"name": str(i["name"])[:40], "amount": priced(i, int(_cost_item(i, swap))),
                     "factors": i["factors"], "over": i.get("over"),
                     **({"vat_added": True} if to_incl and i.get("vat") == "excl" else {})}
                    for i in items]
            entry = {"rows": rows, "total": sum(r["amount"] for r in rows)}
            if not swap:
                years = [[year_amount(i, y) for i in items] for y in (1, 2)]
                if all(a is not None for row in years for a in row):
                    first, later = (zip(items, row, strict=True) for row in years)
                    entry["first_year"] = sum(priced(i, int(a)) for i, a in first)
                    entry["next_year"] = sum(priced(i, int(a)) for i, a in later)
            out[option["name"]] = entry
        return out

    scenarios = []
    for spec in data.get("scenarios") or []:
        if not isinstance(spec, dict) or not spec.get("name"):
            continue
        pairs = [r for r in spec.get("replace") or [] if isinstance(r, dict)]
        if not pairs or not all(_grounded(r.get("from"), numbers) and _grounded(r.get("to"), numbers)
                                for r in pairs):
            dropped.append(f"시나리오 {spec['name']}")
            continue
        swap = {float(str(r["from"]).replace(",", "")): Decimal(str(r["to"]).replace(",", ""))
                for r in pairs}
        scenarios.append({"name": str(spec["name"])[:40], "options": run(swap)})
    for condition in conditions:
        scenarios.insert(0, {"name": condition, "options": run({}, frozenset({condition}))})
    base = run({})
    lowest = min(base, key=lambda name: base[name]["total"])
    out = {"period": str(data.get("period") or "")[:20], "options": base, "lowest": lowest,
           "scenarios": scenarios[:4], "dropped": dropped}
    if applied:
        out["applied"] = applied
    if basis:
        out["vat_basis"] = basis
    budget = _budget_of(data, numbers, material)
    if judged := _judged_against(budget, base, basis):
        out["budget"] = judged
        scenario_budgets(out, budget)
    return out


def scenario_budgets(costs: dict, budget: dict | None) -> None:
    """Each scenario's totals on the budget's basis, beside the base's: an option over the
    budget only without a condition is not out (`must_status`)."""
    if not budget or "budget" not in costs:
        return
    costs["budget"]["scenarios"] = {
        sc["name"]: j["compared"] for sc in costs.get("scenarios") or []
        if (j := _judged_against(budget, sc["options"], costs.get("vat_basis") or ""))}


#: a quantity threshold in a condition: 「30대 이상 구매 시」, 「50명 이상」
_AT_LEAST = re.compile(r"(\d[\d,]*)\s{0,2}(?:" + _COUNTED_IN + r")\s{0,2}이상")
#: a period threshold: 「3년 이상 계약 시」
_YEARS_AT_LEAST = re.compile(r"(\d{1,2})\s{0,2}년\s{0,2}이상")


def condition_met(condition: str, items: list[dict], years: Any) -> bool:
    """Whether the material's own figures meet `condition`: a count threshold the option's
    counted units reach, or a period threshold the compared years reach. A condition only the
    buyer decides (「연 단위 계약 시」) is never met by code."""
    if m := _AT_LEAST.search(condition or ""):
        need = float(m.group(1).replace(",", ""))
        counts = []
        for item in items:
            try:
                counts.append(float(_plain((item.get("raw") or {}).get("count")) or 0))
            except ValueError:
                continue
        return bool(counts) and max(counts) >= need
    if m := _YEARS_AT_LEAST.search(condition or ""):
        try:
            return float(_plain(years) or 0) >= float(m.group(1))
        except ValueError:
            return False
    return False


#: words of a name that say nothing of what is priced
_NAME_NOISE = re.compile(r"\([^()\n]{0,40}\)|[^가-힣A-Za-z]|비용|요금|금액|가격|단가|할인|시|연장|계약|기본|추가|조건")


def _same_item(a: dict, b: dict) -> bool:
    """Whether two items name the same thing: 「구독료」 and 「구독료(연 계약)」 do, 「노트북」 and
    「3년 보증 연장」 do not."""
    words = [set(re.findall(r"[가-힣]{2,}|[A-Za-z]{2,}", _NAME_NOISE.sub(" ", str(i.get("name") or ""))))
             for i in (a, b)]
    raw_a, raw_b = a.get("raw") or {}, b.get("raw") or {}
    same_price = _plain(raw_a.get("unit_price")) is not None and (
        _plain(raw_a.get("unit_price")) == _plain(raw_b.get("unit_price")))
    return same_price or bool(words[0] & words[1]) or not (words[0] and words[1])


def _same_base(a: dict, b: dict) -> bool:
    ra, rb = a.get("raw") or {}, b.get("raw") or {}
    return (str(ra.get("per") or "").strip().lower() == str(rb.get("per") or "").strip().lower()
            and _plain(ra.get("count")) == _plain(rb.get("count")) and _same_item(a, b))


def conditional_items(items: list[dict], conditions: list[str],
                      years: Any) -> tuple[list[dict], dict[str, list[dict]]]:
    """Option items unconditioned and per condition; only discounts withheld from base, tagged costs replace matching untagged ones."""
    base = [i for i in items if not i.get("when")]
    by: dict[str, list[dict]] = {}
    for condition in conditions:
        chosen = list(base)
        for item in items:
            if item.get("when") != condition:
                continue
            if item.get("sign") != -1:
                twin = next((b for b in chosen if not b.get("when") and b.get("sign") != -1
                             and _same_base(b, item)), None)
                if twin is not None:
                    chosen.remove(twin)
            chosen.append(item)
        by[condition] = chosen
    for item in items:
        if not item.get("when") or item.get("sign") == -1:
            continue
        if any(_same_base(b, item) and b.get("sign") != -1 for b in base):
            continue
        raw = dict(item.get("raw") or {})
        rate = _plain(raw.get("rate"))
        if rate is not None and float(rate) < 1:
            # 「연 계약 시 85%」 without a full-price line: full price goes to base
            raw["rate"] = None
            full = explicit_factors({**raw, "name": item.get("name")}, years)
            if full is None:
                continue
            item = full
        base.append({k: v for k, v in item.items() if k != "when"})
    return base, by


def _factor_text(row: dict) -> str:
    parts = [f"{float(str(f).replace(',', '')):,.10g}" for f in row["factors"]]
    if row.get("over"):
        a, b = row["over"]
        parts.append(f"({float(str(a).replace(',', '')):,g} − {float(str(b).replace(',', '')):,g}, 0 이상)")
    return " × ".join(parts) + (" + 부가세 10%" if row.get("vat_added") else "")


def year_lines(label: str, totals: dict[str, dict]) -> list[str]:
    """First-year/next-year amounts per option and total gaps, precomputed for the writer and trace."""
    lines = []
    if all("first_year" in e for e in totals.values()):
        lines.append(f"- {label}첫해(1회 비용 포함): " + ", ".join(
            f"{o} {e['first_year']:,}원" for o, e in totals.items())
            + " / 이듬해(반복 비용만): " + ", ".join(
            f"{o} {e['next_year']:,}원" for o, e in totals.items()))
        first = min(totals, key=lambda n: totals[n]["first_year"])
        later = min(totals, key=lambda n: totals[n]["next_year"])
        # makes 「2년 연속 더 적다」 a block-stated figure
        lines.append(f"- {label}더 적은 대안: 첫해 {first}, 이듬해 {later}"
                     + (f" (첫해·이듬해 2년 연속 {first})" if first == later else ""))
    names = list(totals)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            lines.append(f"- {label}{a}와 {b}의 합계 차이: "
                         f"{abs(totals[a]['total'] - totals[b]['total']):,}원")
    return lines
