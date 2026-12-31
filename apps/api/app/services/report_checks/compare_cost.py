"""Cost comparison before writing."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from app.core import logs
from app.services import thinking
from app.services.report_checks.calls import DELIBERATE_SEC, DELIBERATE_TOKENS, _failure, _json
from app.services.report_checks.common import _WEIGHTS, log
from app.services.report_checks.compare import _must_block, must_status
from app.services.report_checks.costs import (
    _COST_PROMPT,
    _calendar,
    _factor_text,
    counted_as_written,
    option_costs,
    scenario_budgets,
    year_lines,
)
from app.services.report_checks.durations import _option_key, _option_text
from app.services.report_checks.quote import (
    _DISCOUNT,
    _READINGS_DIFFER,
    _amounts,
    _grounded,
    _material_numbers,
    price_lines_reading,
)
from app.services.report_checks.record import Prepass, PrepassJob
from app.services.report_checks.scores import _SCORE_PROMPT, _score_block, scores


def _cost_block(result: dict, *, data: bool = False) -> str:
    """The code's totals for the writer. `data`: a strong writer gets them as figures to use, with
    no verdict, so which condition applies and what to recommend stay its judgment."""
    if data:
        return _cost_data(result)
    period = result["period"] or "비교 기간"
    rows = ["| 대안 | 항목 | 계산 | 금액(원) |", "|---|---|---|---:|"]
    for option, entry in result["options"].items():
        for row in entry["rows"]:
            rows.append(f"| {option} | {row['name']} | {_factor_text(row)} | {row['amount']:,} |")
        rows.append(f"| {option} | 합계 |  | {entry['total']:,} |")
    # VAT basis or budget known: the comparison itself is settled here too
    settled = bool(result.get("vat_basis") or result.get("budget"))
    basis = {"incl": "부가세 포함", "excl": "부가세 별도"}.get(result.get("vat_basis") or "", "")
    lines = [f"# 총비용 계산(코드)\nThe code calculated the {period} total costs from the material's unit prices "
             "and quantities. Use only these values for the total cost table and the amounts in comparison "
             "sentences; do not recalculate."
             + (" The comparisons below (lowest, differences, budget) are settled facts: state them "
                "as given, do not judge them again." if settled else "")
             + (f" Every amount is on one basis, {basis}"
                + (" (VAT-exclusive prices had their 10% VAT added)" if any(
                    r.get("vat_added") for e in result["options"].values() for r in e["rows"])
                   else "") + "; label totals with it." if basis else ""),
             "\n".join(rows)]
    totals = result["options"]
    ranked = sorted(totals, key=lambda n: totals[n]["total"])
    lines.append("- " + ", ".join(f"{o} {e['total']:,}원" for o, e in totals.items())
                 + f" → 가장 적은 대안: {result['lowest']}"
                 + (f" ({basis} 기준)" if basis else ""))
    if settled and len(ranked) > 2:
        lines.append("- 적은 순: " + " < ".join(f"{o} {totals[o]['total']:,}원" for o in ranked))
    lines += year_lines("", result["options"])
    if budget := result.get("budget"):
        said = {"incl": "부가세 포함", "excl": "부가세 별도"}.get(budget["vat"], "")
        within = [o for o, room in budget["room"].items() if room >= 0]
        lines.append(f"- 예산 {budget['amount']:,}원" + (f"({said})" if said else "") + " 대비: "
                     + ", ".join(f"{o} {budget['compared'][o]:,}원 → "
                                 + (f"예산 안(잔액 {room:,}원)" if room >= 0
                                    else f"예산 초과({-room:,}원)")
                                 for o, room in budget["room"].items())
                     + " → " + (f"예산 안: {', '.join(within)}" if within else "예산 안의 대안 없음"))
    lines += _applied_lines(result)
    for spec in result["scenarios"]:
        totals = spec["options"]
        lines.append(f"- 시나리오 「{spec['name']}」: " + ", ".join(
            f"{o} {e['total']:,}원" for o, e in totals.items())
                     + f" → 가장 적은 대안: {min(totals, key=lambda n: totals[n]['total'])}")
        lines += year_lines(f"「{spec['name']}」 ", totals)
    if result["dropped"]:
        lines.append("- Left out of the calculation (values not in the material): " + ", ".join(result["dropped"][:6]))
    return "\n".join(lines)


def _applied_lines(result: dict) -> list[str]:
    """The material's conditions its own figures meet, applied in the totals above."""
    if not result.get("applied"):
        return []
    return ["- 자료의 조건 중 자료의 수량·기간으로 충족되어 위 합계에 넣은 것: "
            + ", ".join(f"「{a}」" for a in result["applied"][:4])]


def _cost_data(result: dict) -> str:
    period = result["period"] or "비교 기간"
    rows = ["| 대안 | 항목 | 계산 | 금액(원) |", "|---|---|---|---:|"]
    for option, entry in result["options"].items():
        for row in entry["rows"]:
            rows.append(f"| {option} | {row['name']} | {_factor_text(row)} | {row['amount']:,} |")
        rows.append(f"| {option} | 합계 |  | {entry['total']:,} |")
    basis = {"incl": "부가세 포함", "excl": "부가세 별도"}.get(result.get("vat_basis") or "", "")
    conditional = bool(result["scenarios"])
    lines = [f"# 총비용 계산(코드)\nThe code worked out the {period} totals from the material's unit "
             "prices and quantities. Use these amounts where you state totals rather than "
             "recalculating them."
             + (" The first table leaves out the material's conditional terms; each scenario "
                "below applies one. Which applies, and what to recommend, is your judgment from "
                "the request: state the condition with the figure." if conditional else
                " What to recommend is your judgment from the request and the material.")
             + (f" Every amount is on one basis, {basis}; label totals with it." if basis else ""),
             "\n".join(rows)]
    totals = result["options"]
    ranked = sorted(totals, key=lambda n: totals[n]["total"])
    lines.append(("- 조건 없이: " if conditional else "- ")
                 + " < ".join(f"{o} {totals[o]['total']:,}원" for o in ranked))
    lines += [line for line in year_lines("", totals) if "더 적은 대안" not in line]
    if budget := result.get("budget"):
        said = {"incl": "부가세 포함", "excl": "부가세 별도"}.get(budget["vat"], "")
        lines.append(f"- 예산 {budget['amount']:,}원" + (f"({said})" if said else "") + " 대비: "
                     + ", ".join(f"{o} {budget['compared'][o]:,}원 → "
                                 + (f"잔액 {room:,}원" if room >= 0 else f"초과 {-room:,}원")
                                 for o, room in budget["room"].items()))
    lines += _applied_lines(result)
    for spec in result["scenarios"]:
        totals = spec["options"]
        ranked = sorted(totals, key=lambda n: totals[n]["total"])
        lines.append(f"- 「{spec['name']}」 적용: "
                     + " < ".join(f"{o} {totals[o]['total']:,}원" for o in ranked))
        lines += [line for line in year_lines(f"「{spec['name']}」 ", totals)
                  if "더 적은 대안" not in line]
    if result["dropped"]:
        lines.append("- Left out of the calculation (values not in the material): "
                     + ", ".join(result["dropped"][:6]))
    return "\n".join(lines)


#: split vote: no totals, placeholders marked
_COST_SPLIT = "총비용 계산 불일치 — 직접 확인 필요"
_COST_WITHHELD = (
    "# 총비용 계산(코드): 확정 못 함\nThe cost items read from the material differed on every reading, so the "
    "code settled no total cost per alternative. Work each total out yourself from the unit prices, "
    "quantities, periods, discounts and one-off costs the material writes, and show the formula beside it "
    "(「14,000원 × 40명 × 12개월 × 0.85 + 3,000,000원 = 8,712,000원」); where the material lacks a figure a "
    "total needs, leave that total as 「[금액]」.")
#: what the writer does with an option the readings did not settle
_UNSETTLED = ("its cost items read differently each time, so the code settled no total for it. Work "
              "its total and yearly totals out yourself from the unit prices, quantities, periods, "
              "discounts and one-off costs the material writes, showing the formula beside each; "
              "leave a total as 「[금액]」 only where the material lacks a figure it needs.")


def _missing_discount(options: dict[str, dict], scenarios: list[dict], material: str) -> list[str]:
    """Options whose material names a percent discount no reading priced: neither a row nor a
    condition scenario applies it (「연 단위 계약 시 15% 할인」), so the undiscounted total is
    not settled."""
    names = list(options)
    out = []
    for name in names:
        said = _option_text(name, names, material)
        if not _DISCOUNT.search(said):
            continue
        rows = options[name].get("rows") or []
        priced = any("할인" in str(r.get("name") or "") or int(r.get("amount") or 0) < 0
                     or any(_rate_factor(f) for f in r.get("factors") or [])
                     for r in rows)
        scenario = any(name in (sc.get("options") or {}) and sc["options"][name]["total"]
                       != options[name]["total"] for sc in scenarios)
        if not priced and not scenario:
            out.append(name)
    return out


def _rate_factor(factor: Any) -> bool:
    try:
        value = float(str(factor).replace(",", "").rstrip("%"))
    except ValueError:
        return False
    return 0 < value < 1 or str(factor).strip().endswith("%")


def _same_totals(a: dict[str, dict], b: dict[str, dict]) -> bool:
    """Same options, same totals; names may carry extra words (「법인 카셰어링」 ~ 「카셰어링」)."""
    if len(a) != len(b):
        return False
    left = list(b.items())
    for name, entry in a.items():
        key = _option_key(name)
        match = next((k for k, (other, e) in enumerate(left) if e["total"] == entry["total"]
                      and (key in _option_key(other) or _option_key(other) in key)), None)
        if match is None:
            return False
        left.pop(match)
    return True


def settled_options(readings: list[dict]) -> tuple[dict[str, dict], list[str]]:
    """Options two differing readings price alike, plus the rest's names; one split option doesn't blank all."""
    kept: dict[str, dict] = {}
    unsettled: list[str] = []
    first = readings[0]["options"] if readings else {}
    names = list(dict.fromkeys(n for r in readings for n in r["options"]))
    for name in names:
        key = _option_key(name)
        if any(_option_key(k) == key for k in kept) or any(
                _option_key(u) == key for u in unsettled):
            continue
        seen = [e for r in readings for n, e in r["options"].items()
                if _option_key(n) == key]
        agreed = next((e for i, e in enumerate(seen) for other in seen[i + 1:]
                       if e["total"] == other["total"]), None)
        if agreed is not None:
            kept[next((n for n in first if _option_key(n) == key), name)] = agreed
        else:
            unsettled.append(name)
    return kept, unsettled


def _partial_cost_block(kept: dict[str, dict], unsettled: list[str], period: str) -> str:
    rows = ["| 대안 | 항목 | 계산 | 금액(원) |", "|---|---|---|---:|"]
    for option, entry in kept.items():
        for row in entry["rows"]:
            rows.append(f"| {option} | {row['name']} | {_factor_text(row)} | {row['amount']:,} |")
        rows.append(f"| {option} | 합계 |  | {entry['total']:,} |")
    lines = [f"# 총비용 계산(코드): 일부만 확정\nThe code settled the {period or '비교 기간'} total "
             "costs of the alternatives below (two readings of the material agreed on them). "
             "Use these values as they are; do not recalculate.", "\n".join(rows),
             "- " + ", ".join(f"{o} {e['total']:,}원" for o, e in kept.items())]
    if all("first_year" in e for e in kept.values()):
        lines.append("- 첫해(1회 비용 포함): " + ", ".join(
            f"{o} {e['first_year']:,}원" for o, e in kept.items()) + " / 이듬해(반복 비용만): "
            + ", ".join(f"{o} {e['next_year']:,}원" for o, e in kept.items()))
    if unsettled:
        lines.append(f"- Not settled: {', '.join(unsettled)} — {_UNSETTLED}")
    return "\n".join(lines)


def _partial_budget(kept: dict[str, dict], readings: list[dict]) -> dict | None:
    """`kept` options' budget comparison from a reading that agrees on them."""
    for reading in readings:
        budget = reading.get("budget") or {}
        compared = budget.get("compared") or {}
        if not compared:
            continue
        same = {n: compared[n] for n in kept if n in compared
                and (reading["options"].get(n) or {}).get("total") == kept[n]["total"]}
        if same:
            return {"options": kept, "budget": {**budget, "compared": same,
                                                "room": {n: budget["room"][n] for n in same
                                                         if n in (budget.get("room") or {})}}}
    return None


def _costs_agree(a: dict, b: dict) -> bool:
    """Readings agree: same options, same totals."""
    return _same_totals(a["options"], b["options"])


def _quote_key(result: dict) -> tuple:
    return (result.get("supply"), result.get("total"), tuple(sorted(
        (q.get("amount") or 0, str(q.get("vat_basis") or "")) for q in result.get("quotes") or [])))


async def _vote(extract: Callable[[str], Any], agree: Callable[[Any, Any], bool],
                tiebreak: str, settle: Callable[[], Any] | None = None) -> tuple[Any, str, list]:
    """Two readings, a third (`settle` first, else `tiebreak`) on disagreement; returns `(result, how, outcomes)`."""
    async def read(model: str) -> Any:
        try:
            return await extract(model)
        except Exception as exc:  # noqa: BLE001 — one failed reading is a missing vote
            log.info("pre-pass reading failed: %s", logs.safe(repr(exc)))
            return exc

    outcomes = list(await asyncio.gather(read(""), read("")))

    def found(outcome: Any) -> Any:
        return None if isinstance(outcome, BaseException) else outcome[0]

    def same(i: int, j: int) -> bool:
        a, b = found(outcomes[i]), found(outcomes[j])
        return a is not None and b is not None and agree(a, b)

    if same(0, 1):
        return outcomes[0][0], "agreed", outcomes
    third: Any = None
    if settle is not None:
        try:
            third = await settle()
        except Exception as exc:  # noqa: BLE001 — a timed-out or failed settling reading
            log.info("pre-pass settling reading failed: %s", logs.safe(repr(exc)))
            third = None
        if third is not None and third[0] is None:
            third = None
    outcomes.append(third if third is not None else await read(tiebreak))
    plain = [o for o in outcomes if not isinstance(o, BaseException)]
    for i, j in ((0, 2), (1, 2)):
        if same(i, j):
            return outcomes[j][0], "voted", plain
    if not plain:
        raise outcomes[0]
    return None, "split" if any(found(o) is not None for o in outcomes) else "empty", plain


def _split_scenarios(costs: dict, others: list[dict], *,
                     strong: bool) -> tuple[dict, list[str]]:
    """`costs` with the scenarios another agreeing reading prices alike. A strong writer gets
    each differing scenario with every reading's totals, marked; for a small writer a differing
    scenario that lowers an option's total leaves that option unsettled (names returned), and
    any other is listed as left out."""
    agreed = [sc for sc in costs["scenarios"] if any(
        _same_totals(sc["options"], other["options"])
        for o in others for other in o["scenarios"])]
    differing = [sc for sc in costs["scenarios"] if sc not in agreed]
    if not differing:
        return costs, []
    if strong:
        readings = [*differing]
        for sc in differing:
            readings += [{**other, "name": f"{other['name']} (다른 읽기)"} for o in others
                         for other in o["scenarios"] if other["name"] == sc["name"]
                         and not _same_totals(other["options"], sc["options"])]
        marked = [{**sc, "name": sc["name"] + _READINGS_DIFFER} for sc in readings]
        out = {**costs, "scenarios": [*agreed, *marked][:6]}
        if budget := costs.get("budget"):
            out["budget"] = dict(budget)
            scenario_budgets(out, {"amount": budget["amount"], "vat": budget["vat"]})
        return out, []
    lowered = [name for name, entry in costs["options"].items() if any(
        (sc["options"].get(name) or {}).get("total", entry["total"]) < entry["total"]
        for sc in differing)]
    if lowered:
        return costs, lowered
    return {**costs, "scenarios": agreed,
            "dropped": [*costs["dropped"], "시나리오(읽을 때마다 다름) " + ", ".join(
                sc["name"] for sc in differing)]}, []


async def _compare_cost(pre: Prepass, job: PrepassJob) -> None:
    """Each option's period total: read twice, computed by code."""
    request, material, api_key = job.request, job.material, job.api_key
    complete, model, tiebreak_model, count = job.complete, job.model, job.tiebreak_model, job.count
    if len(_amounts(material)) >= 2:
        # part-priced options (unit × count × years) settle totals even without quote-calc
        given = f"{request}\n{material}"
        numbers = _material_numbers(given) + _calendar(given)

        prompt = [{"role": "user", "content": _COST_PROMPT.format(
            request=request[:3000], material=material[:10000])}]

        async def read_costs(override: str) -> tuple[dict | None, str]:
            text, more = await complete(override or model, prompt, api_key, 2500)
            count(more)
            why: list[str] = []
            return option_costs(counted_as_written(_json(text), given), numbers, why,
                                material=given), (
                why[0] if why else "")

        # split settled by the outline model with thinking; a plain third reading past the cap
        thinker = next((m for m in (model, tiebreak_model)
                        if m and thinking.thinks_by_default(m)), "")
        deliberated = False

        async def think_costs() -> tuple[dict | None, str]:
            nonlocal deliberated
            async with asyncio.timeout(DELIBERATE_SEC):
                text, more = await job.deliberate(thinker, prompt, api_key, DELIBERATE_TOKENS)
            count(more)
            why: list[str] = []
            found = option_costs(counted_as_written(_json(text), given), numbers, why,
                                 material=given)
            deliberated = found is not None
            return found, (why[0] if why else "")

        # the price lines as written, read by code: the third reading when the model's two
        # differ, in place of a slow thinking read, and the totals when no two readings agree
        code_why: list[str] = []
        code_read = price_lines_reading(request, material)
        code_costs = (option_costs(counted_as_written(code_read, given), numbers, code_why,
                                   material=given) if code_read else None)
        if code_costs is not None and code_costs["dropped"]:
            code_costs = None

        async def code_settle() -> tuple[dict | None, str]:
            return code_costs, ""

        by_code = False
        try:
            costs, how, outcomes = await _vote(
                read_costs, _costs_agree, tiebreak_model or model,
                code_settle if code_costs is not None else
                think_costs if job.deliberate is not None and thinker else None)
            if code_costs is not None:
                if costs is None:
                    # no two readings agree: the code's reading of the price lines stands
                    costs, how, by_code = code_costs, "code", True
                elif costs is code_costs or _costs_agree(costs, code_costs):
                    # a reading agrees with the code's: its scenarios are the code's too
                    costs, by_code = code_costs, True
                else:
                    log.info("cost pre-pass: two readings agree against the price lines")
            if costs is not None and (unpriced := _missing_discount(
                    costs["options"], costs["scenarios"], f"{request}\n{material}")):
                # a discount the material names that no reading applied: those options are
                # not settled, the others are
                pre.costs_withheld = True
                kept = {n: e for n, e in costs["options"].items() if n not in unpriced}
                pre.blocks.append(_partial_cost_block(kept, unpriced, costs["period"]) if kept
                                  else _COST_WITHHELD)
                pre.runs.append({"skill": "compare-cost", "error": True, "summary": (
                    "총비용 일부 보류 — 자료의 할인을 반영하지 않은 읽기: " + ", ".join(unpriced))})
            elif costs is not None:
                # scenario kept only if another agreeing reading has same totals; the code's
                # scenarios are priced from the lines as written
                others = [o[0] for o in outcomes if o[0] is not None and o[0] is not costs
                          and _costs_agree(o[0], costs)]
                costs, unsettled = ((costs, []) if by_code else
                                    _split_scenarios(costs, others, strong=job.strong))
                if unsettled:
                    # a discount scenario the readings price differently: the option's total
                    # without it is not settled either (「30대 이상 구매 시」)
                    pre.costs_withheld = True
                    kept = {n: e for n, e in costs["options"].items() if n not in unsettled}
                    pre.blocks.append(_partial_cost_block(kept, unsettled, costs["period"])
                                      if kept else _COST_WITHHELD)
                    pre.costs_partial = _partial_budget(
                        kept, [o[0] for o in outcomes if o[0] is not None])
                    pre.runs.append({"skill": "compare-cost", "error": True, "summary": (
                        "총비용 일부 보류 — 읽을 때마다 다른 할인 조건: " + ", ".join(unsettled))})
                    return
                pre.costs = costs
                pre.blocks.append(_cost_block(costs, data=job.strong))
                summary = (f"총비용 {len(costs['options'])}개 대안"
                           + (f"({costs['period']})" if costs["period"] else "") + ": "
                           + ", ".join(f"{o} {e['total']:,}원" for o, e in costs["options"].items()))
                if costs.get("applied"):
                    summary += " · 자료로 충족된 조건 적용: " + ", ".join(costs["applied"][:3])
                if costs["scenarios"]:
                    summary += f" · 시나리오 {len(costs['scenarios'])}개"
                if costs["dropped"]:
                    summary += f" (자료에 없는 값이라 뺀 것: {', '.join(costs['dropped'][:4])})"
                if how == "voted":
                    summary += " · 세 번 읽어 둘이 같은 값" + (
                        " (세 번째는 생각을 켜고 읽음)" if deliberated else
                        " (세 번째는 자료의 가격 줄을 코드가 읽음)" if by_code else "")
                elif how == "code":
                    summary += " · 읽을 때마다 값이 달라 자료의 가격 줄을 코드가 읽어 계산"
                pre.runs.append({"skill": "compare-cost", "summary": summary})
            elif how == "split":
                pre.costs_withheld = True
                kept, unsettled = settled_options([o[0] for o in outcomes if o[0] is not None])
                for name in _missing_discount(kept, [], f"{request}\n{material}"):
                    kept.pop(name)
                    unsettled.append(name)
                period = next((o[0]["period"] for o in outcomes if o[0] is not None), "")
                pre.blocks.append(_partial_cost_block(kept, unsettled, period) if kept
                                  else _COST_WITHHELD)
                # an option every reading priced alike is still judged against the budget
                # (no 「예산 자료 없음」 when all three readings agree)
                pre.costs_partial = _partial_budget(
                    kept, [o[0] for o in outcomes if o[0] is not None])
                readings = " / ".join(", ".join(f"{n} {e['total']:,}원" for n, e in o[0]["options"].items())
                                      for o in outcomes if o[0] is not None)
                pre.runs.append({"skill": "compare-cost", "error": True,
                                 "summary": f"{_COST_SPLIT} ({readings[:600]})"})
            else:
                why = next((o[1] for o in outcomes if o[1]), "")
                pre.runs.append({"skill": "compare-cost", "error": True, "summary": "총비용 계산 못 함 ("
                                 + (why or "응답에서 대안별 비용 항목을 읽지 못함") + ")"})
        except Exception as exc:  # noqa: BLE001 — written without the block; said in the step
            log.info("cost pre-pass failed: %s", logs.safe(repr(exc)))
            pre.runs.append({"skill": "compare-cost", "summary": f"총비용 계산 실패 ({_failure(exc)})",
                             "error": True})
    else:
        pre.runs.append({"skill": "compare-cost", "skipped": True,
                         "summary": "자료의 금액이 2개 미만이라 총비용 계산 안 함"})


async def _compare_check(pre: Prepass, job: PrepassJob) -> None:
    """Must-haves per option; weighted scores if weights given."""
    request, material, api_key = job.request, job.material, job.api_key
    complete, model, count = job.complete, job.model, job.count
    try:
        text, more = await complete(
            model, [{"role": "user", "content": _SCORE_PROMPT.format(
                request=request[:3000], material=material[:10000])}], api_key, 1500,
        )
        count(more)
        data = _json(text)
        numbers = _material_numbers(f"{request}\n{material}")
        if musts := must_status(data, numbers, f"{request}\n{material}",
                                pre.costs or pre.costs_partial, today=job.today):
            pre.musts = musts
            pre.blocks.append(_must_block(musts, data=job.strong))
            pre.runs.append({"skill": "compare-check", "summary": "필수 조건 " + ", ".join(
                f"{o} {r['status']}" for o, r in musts["options"].items()) + (
                f" (판정 안 함: {', '.join(musts['unjudged'])})" if musts.get("unjudged") else "")})
        if not _WEIGHTS.search(f"{request}\n{material}") or any(
                not _grounded(c.get("weight"), numbers) for c in data.get("criteria") or []
                if isinstance(c, dict)):
            data = {}
        if result := scores(data):
            pre.scores = result
            pre.blocks.append(_score_block(result))
            pre.runs.append({"skill": "compare-check", "summary":
                             f"점수 {len(result['options'])}개 대안 × {len(result['criteria'])}기준"
                             + (" (동점)" if result["tie"] else "")})
        if not musts and not result:
            pre.runs.append({"skill": "compare-check", "skipped": True, "summary": (
                "응답을 읽지 못해 판정·점수 계산 안 함" if not _json(text) else
                "요청·자료에 필수 조건과 가중치가 없어 판정·점수 계산 안 함")})
    except Exception as exc:  # noqa: BLE001
        log.info("score pre-pass failed: %s", logs.safe(repr(exc)))
        pre.runs.append({"skill": "compare-check", "summary": f"점수 계산 실패 ({_failure(exc)})",
                         "error": True})
