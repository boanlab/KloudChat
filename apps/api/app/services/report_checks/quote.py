"""Quotations: items, prices, totals."""

from __future__ import annotations

import re
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from app.services import key_figures, units
from app.services.report_checks.common import _REQ_ID, cells, tables
from app.services.report_checks.durations import _OPTION_HEAD, _option_key
from app.services.verify import Doc, Finding

_QUOTE_PROMPT = """Copy the values for the quote calculation from the material below into one JSON object. Do not calculate; copy only the values written in the material.

Schema:
{{"vat_basis": "excl" 또는 "incl",
 "items": [{{"name": "PM", "mm": 1.5, "monthly_price": 7000000}},
           {{"name": "GPU 임차", "qty": 3, "unit": "개월", "unit_price": 1200000}},
           {{"name": "강사료", "qty": [4, 16], "unit": "회×시간", "unit_price": 200000}},
           {{"name": "인증 수수료", "amount": 3300000, "excluded": true, "reason": "발주기관 부담"}}],
 "budget": {{"amount": 48000000, "vat_basis": "excl" 또는 "incl" 또는 ""}},
 "per_head": {{"n": 120}} 또는 null,
 "scenarios": [{{"name": "6개월", "premise": "PM 6MM", "overrides": [{{"name": "PM", "mm": 6}}], "remove": [], "add": []}}],
 "quotes": [{{"vendor": "A사", "amount": 45650000, "vat_basis": "incl"}}]}}

Rules:
- Amounts are integers in won (「900만 원」 → 9000000). Quantities and MM exactly as the material's numbers.
- Copy staff as "mm" and "monthly_price". If the MM is per person (「퍼블리셔 2명 각 4MM」): "mm": 4, "people": 2.
  If the table's MM cell is already the sum over several people (「AI 엔지니어 2명 | 12」), write only "mm": 12 and no people.
- For excluded items, copy the material's unit price and quantity as well.
- If the material does not state the VAT basis, "". Items the client pays for or that are out of scope: "excluded": true.
- Judge for each item whether to include or exclude it against the material's requirements (RFP 요구사항·보안·제약
  조건). Items that conflict with a requirement (e.g. overseas API fees when transfer abroad is
  banned or domestic processing is required), items the material marks as 대체·제외·불가·미포함, and whichever of
  two alternatives fails a requirement get "excluded": true and a "reason" (the requirement number and why, one
  line in Korean). Do not write excluded on items that are included.
- Quotes with only a per-vendor total go in quotes; calculations where an alternative or premise changes go in scenarios. Empty lists if none.
- If there are no items for a quote, {{"items": [], "quotes": []}}.

Material:
{material}

Answer with one JSON object only."""


def _material_numbers(text: str) -> list[float]:
    out = []
    for m in re.finditer(units._TERM, text or ""):
        try:
            out.append(units._ko_number(m.group(0)))
        except ValueError:
            continue
    return out


def _grounded(value: Any, numbers: list[float]) -> bool:
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return False
    return any(abs(number - n) < 1e-6 * max(1.0, abs(n)) for n in numbers)


def _item_grounded(item: dict, numbers: list[float]) -> bool:
    keys = [k for k in ("mm", "people", "monthly_price", "unit_price", "amount") if k in item]
    qty = item.get("qty")
    factors = qty if isinstance(qty, list) else ([qty] if qty is not None else [])
    if not keys and not factors:
        return False
    return all(_grounded(item[k], numbers) for k in keys) and all(
        _grounded(f, numbers) for f in factors)


#: in-country processing requirement: 「국외로 이전하지 않으며 …」, 「외부 LLM API 사용 불가」
_DOMESTIC_ONLY = re.compile(
    r"(?:국외|해외)\S{0,4}\s{0,4}(?:이전하지|이전\s{0,2}금지|이전\s{0,2}불가|두지\s{0,2}않)|"
    r"국내에\s{0,2}(?:둔다|두어야|설치|구축)|"
    r"외부\s{0,4}(?:LLM|API|AI|클라우드)\S{0,6}\s{0,4}(?:사용|호출|이용|연동)?\s{0,2}(?:금지|불가|하지\s{0,2}않)"
)
#: item sending data abroad or to an outside model: 「외부 LLM API 사용료」
_OFFSHORE_ITEM = re.compile(r"(?:외부|해외|국외)\s{0,4}(?:LLM|API|AI|리전|클라우드)", re.I)
#: material setting an item aside: 「(대체)」, 「제외」, 「불가」; bare 「대체」 names a replacement
_SET_ASIDE = re.compile(
    r"\(\s{0,2}(?:대체|제외|불가|미포함)[^()\n]{0,20}\)|제외|불가|미포함|발주기관\s{0,2}부담|"
    r"고객\s{0,2}부담|대체\s{0,2}(?:됨|되어|되므로|대상)"
)

_CLIENT_PAYS = re.compile(
    r"(?:발주\s{0,2}기관|발주처|수요\s{0,2}기관|고객사?)\S{0,2}\s{0,4}(?:별도로?\s{0,2}|직접\s{0,2})?부담"
)


def _ruled_out(item: dict, material: str) -> str:
    """Material's reason to rule out a quote item, or ""; set-aside word must follow the item's price."""
    name = str(item.get("name") or "")
    prices = [item[k] for k in ("monthly_price", "unit_price", "amount") if k in item]
    lines = (material or "").splitlines()
    key = re.sub(r"\s+", "", name)[:20]
    for line in lines:
        if not key or key not in re.sub(r"\s+", "", line):
            continue
        for m in re.finditer(units._TERM, line):
            try:
                value = units._ko_number(m.group(0))
            except ValueError:
                continue
            tail = re.split(r"[.,;·\n]", line[m.end():m.end() + 30], maxsplit=1)[0]
            if any(_grounded(p, [value]) for p in prices) and _SET_ASIDE.search(tail):
                return f"자료: 「{line.strip()[:60]}」"
    words = [w for w in re.split(r"[\s()·/,]+", name) if len(w) >= 2][:6]
    for line in lines:
        # RFP names the item, not its price: 「※ 품질인증 심사 수수료는 발주기관이 별도 부담함」
        matched = [w for w in words if w in line]
        pays = _CLIENT_PAYS.search(line)
        if (pays and len(matched) >= min(2, len(words)) and sum(map(len, matched)) >= 4
                and line.find(matched[0]) < pays.start()):
            return f"자료: 「{line.strip()[:60]}」"
    if _OFFSHORE_ITEM.search(name):
        for line in lines:
            if _DOMESTIC_ONLY.search(line):
                rule = _REQ_ID.search(line)
                head = f"{rule.group(0)} " if rule else ""
                return f"{head}국내 처리 요건과 충돌"
    return ""


_BASIS_MARK = re.compile(r"(?:VAT|부가세|부가가치세)\s{0,2}(별도|포함|제외)", re.I)
_UNIT_PRICE_LINE = re.compile(r"단가|MM|M/M|\d\s{0,2}(?:개월|명|대|식|회)\s{0,4}[×x*]|[×x*]\s{0,2}\d")
_BUDGET_LINE = re.compile(r"예산|기초금액|사업비|추정\s{0,2}가격|사업\s{0,2}금액")


def price_basis(material: str) -> str:
    """「excl」/「incl」 if material price lines state the VAT basis, else ""; budget basis ignored."""
    marks = {
        "incl" if m.group(1) == "포함" else "excl"
        for line in (material or "").splitlines()
        if _UNIT_PRICE_LINE.search(line) and not _BUDGET_LINE.search(line)
        for m in _BASIS_MARK.finditer(line)
    }
    return marks.pop() if len(marks) == 1 else ""


def grounded_quote_input(data: dict, material: str) -> tuple[dict, list[str]]:
    """Quote input minus unstated values; ruled-out items kept as `excluded` with `reason`."""
    numbers = _material_numbers(material)
    dropped: list[str] = []
    items = []
    set_aside = []
    for item in data.get("items") or []:
        if isinstance(item, dict) and item.get("name") and _item_grounded(item, numbers):
            kept = {k: item[k] for k in ("name", "mm", "people", "monthly_price", "qty", "unit",
                                         "unit_price", "amount", "note")
                    if k in item and item[k] is not None}
            if "monthly_price" in kept and "mm" not in kept and "unit_price" not in kept:
                # 「qty: 7, unit: MM, monthly_price」 = unit price
                kept["unit_price"] = kept.pop("monthly_price")
            reason = str(item.get("reason") or "").strip()[:120] if item.get("excluded") else ""
            if item.get("excluded") and not reason:
                reason = str(item.get("note") or "").strip()[:120] or "자료에서 범위 밖"
            reason = reason or _ruled_out(kept, material)
            priced = any(k in kept for k in ("monthly_price", "unit_price", "amount"))
            if not priced:
                # priceless excluded item: set aside, not priced
                if reason:
                    set_aside.append({"name": kept["name"], "excluded": True, "reason": reason})
                else:
                    dropped.append(str(kept["name"]))
                continue
            if reason:
                kept["excluded"] = True
                kept["reason"] = reason
                kept.setdefault("note", reason)
            items.append(kept)
        elif isinstance(item, dict):
            dropped.append(str(item.get("name") or "?"))
    # stated price basis beats model's; unstated = VAT 별도 regardless of budget basis
    stated = price_basis(material)
    basis = stated or "excl"
    out: dict[str, Any] = {"vat_basis": basis, "items": items}
    if not stated:
        out["basis_assumed"] = True
    if set_aside:
        out["set_aside"] = set_aside
    budget = data.get("budget")
    if isinstance(budget, dict) and _grounded(budget.get("amount"), numbers):
        out["budget"] = {"amount": budget["amount"], "vat_basis": budget.get("vat_basis") or ""}
    per_head = data.get("per_head")
    if isinstance(per_head, dict) and _grounded(per_head.get("n"), numbers):
        out["per_head"] = {"n": per_head["n"]}
    scenarios = []
    for spec in data.get("scenarios") or []:
        if not isinstance(spec, dict):
            continue
        changes = [c for c in (spec.get("overrides") or []) + (spec.get("add") or [])
                   if isinstance(c, dict)]
        if all(_item_grounded({k: v for k, v in c.items() if k != "name"} | {"name": c.get("name")},
                              numbers) or set(c) <= {"name", "excluded", "note"} for c in changes) \
                and all(any(k in c for k in ("monthly_price", "unit_price", "amount"))
                        for c in spec.get("add") or [] if isinstance(c, dict)):
            scenarios.append({k: spec[k] for k in ("name", "premise", "overrides", "remove", "add")
                              if spec.get(k)})
        else:
            dropped.append(f"시나리오 {spec.get('name') or '?'}")
    if scenarios:
        out["scenarios"] = scenarios
    quotes = [q for q in data.get("quotes") or []
              if isinstance(q, dict) and _grounded(q.get("amount"), numbers)]
    if quotes:
        out["quotes"] = [{"vendor": q.get("vendor") or "", "amount": q["amount"],
                          "vat_basis": q.get("vat_basis") or ""} for q in quotes]
    return out, dropped


def excluded_items(data: dict | None) -> list[dict]:
    """Quote items left out of the price, with reasons."""
    data = data or {}
    return [*(i for i in data.get("items") or [] if i.get("excluded")),
            *(data.get("set_aside") or [])]


#: material mentions VAT: only then flag a quote with no basis
_VAT_WORD = re.compile(r"부가세|부가가치세|VAT", re.I)


def _quote_block(result: dict, excluded: list[dict] | None = None, assumed: bool = False,
                 material: str = "") -> str:
    lines = ["# 견적 확정 블록(코드 계산)",
             "The code calculated the amounts below from the material's unit prices and quantities (in "
             "won, VAT truncated below one won). For the quote table's 소계·공급가액(VAT 별도)·부가세·합계(VAT "
             "포함) and the amounts against the budget, use only these values; do not recalculate. Do not "
             "change unit prices. Label every amount with its basis, such as 「공급가액(VAT 별도)」 「부가세」 "
             "「합계(VAT 포함)」, never as a bare 「총액」. Do not divide VAT back out to make a different "
             "공급가액."]
    if result.get("lines"):
        lines.append(result["table_markdown"])
        lines.append(f"- 공급가액(VAT 별도): {result['supply_official']}")
        lines.append(f"- 부가세: {result['vat']:,}원")
        lines.append(f"- 합계(VAT 포함): {result['total_official']}")
        if result.get("vat_basis") == "incl":
            lines.append("- The material's unit prices include VAT, so 공급가액 was worked back from the total.")
        elif assumed:
            lines.append("- The material's unit prices state no VAT basis, so they were taken as 부가세 별도. "
                         "State this premise in the quote.")
    for item in excluded or []:
        lines.append(f"- 제외: {item['name']} ({item['reason']}) — not part of the quote amount.")
    budget = result.get("budget")
    if budget and budget.get("vat_basis") in ("excl", "incl"):
        basis = "부가세 별도" if budget["vat_basis"] == "excl" else "부가세 포함"
        word = "여유" if budget["within"] else "초과"
        lines.append(f"- 예산 {budget['amount']:,}원({basis}) 대비 같은 기준 {budget['compared']:,}원: "
                     f"{word} {abs(budget['headroom']):,}원")
    elif budget:
        lines.append(f"- 예산 {budget['amount']:,}원: the material gives no VAT basis — taken as 별도: "
                     f"{'여유' if budget['if_excl']['within'] else '초과'} {abs(budget['if_excl']['headroom']):,}원, "
                     f"taken as 포함: {'여유' if budget['if_incl']['within'] else '초과'} "
                     f"{abs(budget['if_incl']['headroom']):,}원. State which basis is the premise.")
    if head := result.get("per_head"):
        lines.append(f"- 1인당({head['n']}명): 부가세 별도 {head['excl']:,}원, 포함 {head['incl']:,}원")
    for row in result.get("scenarios") or []:
        extra = ""
        if b := row.get("budget"):
            if b.get("vat_basis") in ("excl", "incl"):
                extra = f", 예산 대비 {'여유' if b['within'] else '초과'} {abs(b['headroom']):,}원"
        lines.append(f"- 시나리오 「{row['name']}」({row['premise'] or '전제 없음'}): 공급가액 "
                     f"{row['supply']:,}원(VAT 별도), 부가세 {row['vat']:,}원, 합계(VAT 포함) "
                     f"{row['total']:,}원{extra}")
    for row in result.get("quotes") or []:
        if "incl" in row:
            ok = ""
            if "within_budget" in row:
                ok = f", 예산 {'안' if row['within_budget'] else '초과'}({row['headroom']:,}원)"
            lines.append(f"- 견적 {row['vendor']}: 부가세 별도 {row['excl']:,}원 / 포함 {row['incl']:,}원{ok}")
        elif _VAT_WORD.search(material):
            lines.append(f"- 견적 {row['vendor']}: {row['amount']:,}원(부가세 기준 불분명)")
        else:
            lines.append(f"- 견적 {row['vendor']}: {row['amount']:,}원 (as the material writes it)")
    settled = [row for row in result.get("quotes") or [] if "incl" in row]
    if len(settled) >= 2:
        # the comparison itself, by code: lowest and each gap on the same (VAT-inclusive) basis
        ranked = sorted(settled, key=lambda row: row["incl"])
        low = ranked[0]
        lines.append("- 부가세 포함 기준 낮은 순: " + " < ".join(
            f"{row['vendor']} {row['incl']:,}원" for row in ranked)
            + f" → 가장 낮은 견적: {low['vendor']}; " + ", ".join(
                f"{row['vendor']} +{row['incl'] - low['incl']:,}원" for row in ranked[1:])
            + " (settled facts: state them as given)")
    return "\n".join(lines)


def _quote_figures(result: dict) -> list[key_figures.Figure]:
    if not result.get("lines"):
        return []
    return [
        key_figures.Figure("견적 공급가액(VAT 별도)", f"{result['supply']:,}원", ["공급가액"]),
        key_figures.Figure("견적 부가세", f"{result['vat']:,}원", ["부가세"]),
        key_figures.Figure("견적 합계(VAT 포함)", f"{result['total']:,}원", ["합계(VAT 포함)", "총액"]),
    ]


#: units a thing is counted in (「4장」「40명」「3대」), not usage (「2,000시간」「15,000km」)
_COUNTED_IN = r"장|개|대|명|인|석|좌석|부|권|세트|식|계정|카드|노드|copy|units?|seats?|users?"


#: a VAT basis written right after a price: 「1,320,000원(부가세 별도)」, 「(VAT 포함)」
_VAT_AFTER = re.compile(r"^[^\n\d]{0,6}?\(?\s{0,2}(?:부가세|부가가치세|VAT)\s{0,2}(별도|미포함|제외|포함)",
                        re.I)


_DISCOUNT = re.compile(r"(?P<n>\d{1,2}(?:\.\d)?)\s?%\s?(?:할인|감면|인하)|할인(?:율)?\s?(?P<m>\d{1,2})\s?%")


# ── the price lines as written: a code reading of the cost items ──

#: an option's head: 「A안: …」, 「[견적 1] 가온정보통신」, 「견적 2: 다솜시스템」, 「### 대안 3 누리컴」
_QUOTE_HEAD = re.compile(
    r"^\s{0,3}(?:#{1,4}\s{0,2})?(?:\*\*)?\s{0,2}(?:\[\s{0,2}(?:견적|대안|옵션|업체|제안)\s{0,2}\d{1,2}\s{0,2}\]"
    r"|(?:견적|대안|옵션|업체|제안)\s{0,2}\d{1,2}\s{0,2}[:：.)])\s{0,2}(?P<name>[^\n:：(]{1,40})")
_BULLET = re.compile(r"^\s{0,6}(?:[-*·•]|\d{1,2}[.)])\s")
#: an amount in won: 「14,000원」, 「300만원」, 「1억 2천만 원」
_WON = re.compile(r"(?<![\d,.])(\d[\d,]{0,15}(?:\.\d{1,4})?\s{0,2}(?:억|천만|백만|만)?)\s{0,2}원")
#: 「× 40명」 after a price, 「40명 ×」 before it
_TIMES_AFTER = re.compile(rf"^\s{{0,3}}(?:\([^()\n]{{0,30}}\)\s{{0,3}})?[×x*]\s{{0,2}}(\d[\d,]{{0,8}})\s{{0,2}}({_COUNTED_IN})")
_TIMES_BEFORE = re.compile(rf"(\d[\d,]{{0,8}})\s{{0,2}}({_COUNTED_IN})\s{{0,2}}[×x*]\s{{0,3}}$")
_EACH = re.compile(rf"(?:1\s{{0,2}})?(?:{_COUNTED_IN})\s{{0,2}}당|/\s{{0,2}}(?:{_COUNTED_IN})(?![가-힣])")
_PER_MONTH = re.compile(r"(?:^|[\s(/])(?:월|매월|월간|월\s{0,2}요금)\s{0,2}$|/\s{0,2}월")
_PER_YEAR = re.compile(r"(?:^|[\s(/])(?:연|매년|연간|년)\s{0,2}$|/\s{0,2}(?:년|연)")
_PER_USE = re.compile(r"(?:시간|km|㎞|건|장|회|GB|분|일)\s{0,2}당|/\s{0,2}(?:시간|km|건|장|회|GB|분|일)", re.I)
#: the condition a clause is priced under: 「3년 연장 시」, 「연 단위 계약 시」, 「30대 이상 구매 시」
_WHEN = re.compile(r"((?:[^\s,，;]{1,20}\s){0,3}[^\s,，;]{1,20}\s(?:시|경우|때))(?=\s|$)")
#: a period the comparison spans: 「5년 총비용」, 「3년간」, 「연간 비용」
_SPAN = re.compile(r"(\d{1,2})\s{0,2}년\s{0,2}(?:간|동안|총비용|총액|합계|TCO|누적|기준)")
_ONE_YEAR = re.compile(r"연간\s{0,2}(?:비용|총비용|금액|합계)|첫해|이듬해|1년\s{0,2}(?:비용|기준)")
_CLAUSE = re.compile(r",\s|，|;\s")
_ITEM_NOISE = re.compile(
    rf"(?:1\s{{0,2}})?(?:{_COUNTED_IN})\s{{0,2}}당|\((?:부가세|부가가치세|VAT)[^()]{{0,8}}\)"
    r"|(?<![가-힣])(?:단가|매월|월|연간|연|1회|초기|약|부가세|별도|포함)(?![가-힣])|[\d,.]{1,20}|[×x*/]")


def _option_blocks(text: str) -> list[tuple[str, list[str]]]:
    """Option heads and the bullet lines under each (the head's own words count too)."""
    blocks: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for line in (text or "").split("\n"):
        head = None
        if m := _QUOTE_HEAD.match(line):
            head = m.group("name").strip(" *")
        elif _OPTION_HEAD.match(line.strip().lstrip("#* ")) and not _BULLET.match(line):
            head = _option_key(line.strip().lstrip("#* "))
        if head:
            current = (head, [line.split(":", 1)[1] if ":" in line else ""])
            blocks.append(current)
        elif current is not None and _BULLET.match(line):
            current[1].append(_BULLET.sub("", line, count=1))
        elif line.strip():
            current = None
    return blocks


def _won(raw: str) -> float | None:
    try:
        return units._ko_number(raw.replace(" ", ""))
    except ValueError:
        return None


def _quantity(lines: list[str], request: str) -> float | None:
    """The count a 「대당」/「1인당」 price is multiplied by: the one count the option's own
    「× 30대」 writes, else the one the request writes (「노트북 30대」, 「교직원 40명」)."""
    found = {float(m.group(1).replace(",", "")) for line in lines
             for m in re.finditer(rf"[×x*]\s{{0,2}}(\d[\d,]{{0,8}})\s{{0,2}}(?:{_COUNTED_IN})", line)}
    if not found:
        found = {float(m.group(1).replace(",", "")) for m in re.finditer(
            r"(?<![\d,.])(\d[\d,]{0,8})\s{0,2}(?:대|명|인|석|좌석|계정|카드|세트)(?![가-힣])",
            request or "")}
    return next(iter(found)) if len(found) == 1 else None


def _item_name(before: str, per: str) -> str:
    """An item's name from the words before its price: 「기존 기기 수거는 대당」 → 「기존 기기 수거」."""
    name = re.sub(r"\s{2,}", " ", _ITEM_NOISE.sub(" ", before)).strip(" ·:,-(")
    name = re.sub(r"(?<=[가-힣])(?:은|는)$", "", name).strip()
    if name:
        return name[:30]
    # never an empty or generic name: `_same_item` takes such a row for any other
    return {"month": "월 이용료", "year": "연 이용료"}.get(per, "구입가")


def price_lines_reading(request: str, material: str) -> dict | None:
    """Code cost reading of plainly written price lines, shaped as `_COST_PROMPT`; `None` unless
    every amount under every option is read. Request and material giving options must name the
    same ones."""
    found = [r for r in (_price_lines(request, request), _price_lines(material, request)) if r]
    if len(found) == 2 and ({_option_key(o["name"]) for o in found[0]["options"]}
                            != {_option_key(o["name"]) for o in found[1]["options"]}):
        return None
    return found[0] if found else None


def _price_lines(text: str, request: str) -> dict | None:
    blocks = _option_blocks(text)
    if len(blocks) < 2 or len({_option_key(n) for n, _ in blocks}) < len(blocks):
        return None
    inside = {line for _, lines in blocks for line in lines}
    for line in text.split("\n"):
        stripped = _BULLET.sub("", line, count=1)
        if (_WON.search(line) and stripped not in inside and not _QUOTE_HEAD.match(line)
                and not _OPTION_HEAD.match(line.strip().lstrip("#* "))
                and not _BUDGET_LINE.search(line)):
            return None  # an amount outside the options: whose it is, the model reads
    recurring = False
    options = []
    for name, lines in blocks:
        count_of = _quantity(lines, request)
        items: list[dict] = []
        for line in lines:
            last: dict | None = None
            for clause in _CLAUSE.split(line):
                amounts = list(_WON.finditer(clause))
                discount = _DISCOUNT.search(clause)
                if (len(amounts) > 1 or (amounts and discount) or _PER_USE.search(clause)
                        or ("%" in clause and not discount)):
                    return None  # 「매년 5% 인상」, a usage price: the model reads it
                when = next((w.group(1).strip() for w in _WHEN.finditer(clause)
                             if not amounts or w.end() <= amounts[0].start()), "")
                if discount:
                    if last is None:
                        return None  # 「총액 5% 할인」 alone: on what, the model reads
                    rate = float(discount.group("n") or discount.group("m")) / 100
                    items.append({**{k: v for k, v in last.items() if k not in ("when", "name")},
                                  "name": "할인", "rate": rate, "sign": -1,
                                  **({"when": when} if when else {})})
                    continue
                if not amounts:
                    continue
                m = amounts[0]
                price = _won(m.group(1))
                if price is None:
                    return None
                before, after = clause[:m.start()], clause[m.end():]
                per = ("month" if _PER_MONTH.search(before) or _PER_MONTH.search(after[:6])
                       else "year" if _PER_YEAR.search(before) or _PER_YEAR.search(after[:6])
                       else "once")
                recurring |= per != "once"
                count: float | None = 1
                if t := _TIMES_AFTER.match(after):
                    count = float(t.group(1).replace(",", ""))
                elif t := _TIMES_BEFORE.search(before):
                    count = float(t.group(1).replace(",", ""))
                elif _EACH.search(before):
                    count = count_of
                if count is None:
                    return None
                named = _item_name(before.replace(when, " ") if when else before, per)
                if when and named in ("월 이용료", "연 이용료", "구입가"):
                    # 「무상 보증 2년, 3년 연장 시 대당 45,000원」: the extension, named by its line
                    lead = re.sub(r"\([^()]{0,60}\)|[\d,.]{1,20}\s{0,2}(?:년|개월|주|일)?", " ",
                                  line[:line.find(clause)])
                    core = re.sub(r"\s(?:시|경우|때)$", "", when)
                    named = re.sub(r"\s{2,}", " ", f"{lead} {core}").strip(" ,")[:30]
                item = {"name": named, "unit_price": price, "count": count, "per": per}
                if vat := _VAT_AFTER.match(after):
                    item["vat"] = "incl" if vat.group(1) == "포함" else "excl"
                if when:
                    item["when"] = when
                items.append(item)
                last = item
        if not items:
            return None
        options.append({"name": name, "items": items})
    years = None
    period = ""
    if spans := {int(m.group(1)) for m in _SPAN.finditer(request or "")}:
        if len(spans) != 1:
            return None
        years = next(iter(spans))
        period = f"{years}년"
    elif recurring:
        if not _ONE_YEAR.search(request or ""):
            return None
        years, period = 1, "1년"
    data: dict = {"period": period, "options": options, "scenarios": []}
    if years is not None:
        data["years"] = years
    return data


#: a scenario name marked where its readings differ (the strong writer gets both)
_READINGS_DIFFER = " — 읽을 때마다 값이 다름"


# ── after writing: checks repaired by verify stage ──


def _amounts(text: str) -> list[float]:
    out = []
    for m in re.finditer(rf"({units._TERM})\s{{0,2}}원", text or ""):
        try:
            out.append(units._ko_number(m.group(1)))
        except ValueError:
            continue
    return out


_QUOTE_LABELS = (
    ("supply", re.compile(r"공급\s{0,2}가(?:액)?|(?:부가세|VAT)\s{0,2}(?:별도|제외)\s{0,2}(?:합계|금액|총액)?", re.I)),
    ("vat", re.compile(r"^(?:\*\*)?\s{0,2}(?:부가(?:가치)?세|VAT)(?:\s{0,2}\(?10\s{0,2}%\)?)?(?:\*\*)?$", re.I)),
    ("total", re.compile(r"총\s{0,2}액|총\s{0,2}견적|견적\s{0,2}총|합계\s{0,2}\(?\s{0,2}(?:부가세|VAT)\s{0,2}포함"
                         r"|총\s{0,2}사업비|최종\s{0,2}금액", re.I)),
    ("subtotal", re.compile(r"^(?:\*\*)?\s{0,2}소\s{0,2}계(?:\*\*)?$")),
    ("either", re.compile(r"^(?:\*\*)?\s{0,2}(?:합\s{0,2}계|계)(?:\*\*)?$")),
)
_SCENARIO_TABLE = re.compile(r"시나리오|대안|옵션|안\s{0,2}\d|전제|단계")


def _row_amount(line: str) -> float | None:
    """Last amount in a table row (bare 「47,100,000」 = won) or sentence."""
    if line.lstrip().startswith("|"):
        found = [a for c in cells(line)[1:] for a in _amounts(c if "원" in c else c + "원") if a >= 1000]
    else:
        found = [a for a in _amounts(line) if a >= 1000]
    return found[-1] if found else None


def _quote_expected(kind: str, quote: dict) -> list[int]:
    if kind == "either":
        return [quote["supply"], quote["total"], quote["subtotal"]]
    return [quote[kind]]


async def quote_totals(doc: Doc, quote: dict) -> tuple[list[Finding], dict]:
    """Quote-table rows whose 공급가액·부가세·총액 differ from quote-calc."""
    found: list[Finding] = []
    if not quote or not quote.get("lines"):
        return found, {}
    for table in tables(doc.sections):
        if _SCENARIO_TABLE.search(" ".join(table.header) + " " + table.above):
            continue
        for line, row in table.rows:
            label = next((c for c in row if c.strip()), "")
            kind = next((k for k, rx in _QUOTE_LABELS if rx.search(label.strip())), None)
            if kind is None:
                continue
            written = _row_amount(line)
            if written is None:
                continue
            expected = _quote_expected(kind, quote)
            if any(abs(written - e) < 0.5 for e in expected):
                continue
            want = f"{expected[0]:,}원" if kind != "either" else " 또는 ".join(f"{e:,}원" for e in expected[:2])
            found.append(Finding(
                table.section, line, "quote_total",
                f"「{label}」이 {written:,.0f}원인데 견적 계산(코드)은 {want}이다. 견적 확정 블록의 값으로 고쳐라.",
                evidence=quote.get("table_markdown", "")[:1200], rank=0,
                still=lambda s, e=expected: (a := _row_amount(s)) is None or not any(
                    abs(a - x) < 0.5 for x in e)))
    flagged = {f.sentence for f in found}
    bogus = _back_computed(quote)
    settled = (f"공급가액(VAT 별도) {quote['supply']:,}원, 부가세 {quote['vat']:,}원, "
               f"합계(VAT 포함) {quote['total']:,}원")
    for index, sec in enumerate(doc.sections):
        for line in str(sec.get("content") or "").split("\n"):
            text = line.strip()
            if not text or text in flagged or text.startswith(("#", "```", "!")):
                continue
            hits = _bogus_in(text, bogus)
            slips = [] if text.startswith("|") else _total_slips(text, quote)
            if not hits and not slips:
                continue
            flagged.add(text)
            why = [f"{', '.join(f'{h:,}원' for h in hits)}은 견적 확정 블록에 없는 값이다(부가세 "
                   "기준을 거꾸로 계산한 값)"] if hits else []
            why += [f"「{label}」이 {written:,}원인데 견적 계산(코드)은 {want:,}원이다"
                    for label, written, want in slips]
            found.append(Finding(
                index, text, "quote_total", "; ".join(why) + f". 견적 금액은 {settled}만 쓴다.",
                evidence=quote.get("table_markdown", "")[:1200], rank=0,
                still=lambda s, b=bogus, q=quote: bool(_bogus_in(s.strip(), b)
                                                       or _total_slips(s.strip(), q))))
    return found, {}


#: sentence quote total: 「견적 총액 85,000,000원(부가세 포함)」, 「합계(VAT 별도)는 …원」
_TOTAL_SAID = re.compile(
    r"(?P<label>(?:견적|제안)?\s{0,2}(?:총액|총\s{0,2}견적\s{0,2}금액|합계)"
    r"(?:\s{0,2}\(\s{0,2}(?P<b1>부가세|VAT)\s{0,2}(?P<k1>포함|별도)\s{0,2}\))?)"
    r"\s{0,2}(?:은|는|이|:)?\s{0,2}(?:금\s{0,2})?(?P<amount>\d{1,3}(?:,\d{3}){1,5})\s{0,2}원"
    r"(?:\s{0,2}\(\s{0,2}(?P<b2>부가세|VAT)\s{0,2}(?P<k2>포함|별도)\s{0,2}\))?", re.I)


def _total_slips(text: str, quote: dict) -> list[tuple[str, int, int]]:
    """Sentence totals differing from quote-calc (VAT 별도 vs 공급가액, else 합계); scenario totals pass."""
    if not quote.get("lines"):
        return []
    others = {int(r.get(k) or 0) for r in quote.get("scenarios") or [] for k in ("supply", "total")}
    out = []
    for m in _TOTAL_SAID.finditer(text or ""):
        written = int(m.group("amount").replace(",", ""))
        basis = m.group("k1") or m.group("k2")
        want = quote["supply"] if basis == "별도" else quote["total"]
        loose = set()
        if not basis and "합계" in m.group("label"):
            # bare 「합계」 may sum any part: 「PM 합계 35,000,000원」
            loose = {quote["supply"], quote["subtotal"],
                     *(int(line.get("amount") or 0) for line in quote["lines"])}
        if written != want and written not in others | loose:
            out.append((m.group("label").strip(), written, want))
    return out


def _back_computed(quote: dict) -> set[int]:
    """Amounts from misreading a settled amount's VAT basis (85,000,000 → 77,272,727 + 7,727,273)."""
    known = {int(quote.get(k) or 0) for k in ("subtotal", "discount", "supply", "vat", "total")}
    known |= {int(line.get("amount") or 0) for line in quote.get("lines") or []}
    for row in quote.get("scenarios") or []:
        known |= {int(row.get(k) or 0) for k in ("subtotal", "supply", "vat", "total")}
    for row in quote.get("quotes") or []:
        known |= {int(row.get(k) or 0) for k in ("amount", "excl", "incl", "headroom")}
    budget = quote.get("budget") or {}
    for part in (budget, budget.get("if_excl") or {}, budget.get("if_incl") or {}):
        known |= {int(part.get(k) or 0) for k in ("amount", "compared", "headroom")}
    out = set()
    for amount in (quote.get("supply"), quote.get("total")):
        if not amount:
            continue
        base = int((Decimal(amount) * 100 / 110).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        out |= {base, amount - base, int((Decimal(amount) / 10).quantize(Decimal(1), rounding=ROUND_FLOOR))}
    return {a for a in out if a >= 1000 and a not in known}


def _bogus_in(text: str, bogus: set[int]) -> list[int]:
    if text.startswith("|"):
        found = [a for c in cells(text) for a in _amounts(c if "원" in c else c + "원")]
    else:
        found = _amounts(text)
    return sorted({int(round(a)) for a in found if int(round(a)) in bogus})
