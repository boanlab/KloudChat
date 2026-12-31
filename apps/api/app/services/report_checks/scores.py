"""Weighted scores."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_SCORE_PROMPT = """From the material and the request below, copy into one JSON object the values for scoring the alternatives and checking the must-have conditions. Do not calculate.

Schema:
{{"criteria": [{{"name": "비용", "weight": 50, "kind": "cost"}},
              {{"name": "앱", "weight": 30, "kind": "yesno"}},
              {{"name": "성능", "weight": 20, "kind": "benefit"}}],
 "musts": [{{"name": "SSO", "kind": "yesno"}},
           {{"name": "화상회의 인원", "kind": "min", "limit": 60, "unit": "명"}},
           {{"name": "1대 가격", "kind": "max", "limit": 4000000, "unit": "원", "vat_basis": "incl"}}],
 "options": [{{"name": "런큐브", "values": {{"비용": 18000000, "앱": "있음", "성능": null}},
              "musts": {{"SSO": "있음", "화상회의 인원": 100, "1대 가격": {{"value": 4200000, "vat_basis": "excl"}}}}}}]}}

- kind: cost (lower is better), benefit (higher is better), yesno (있음/없음). weight exactly as the number in the request or material.
- musts: only the conditions the request says must be met (필수, 꼭, 안 된다, 이내, 이상). max is 이하·이내, min is 이상. [] if none.
- null when the material has no value. If there are no weights at all, {{"criteria": []}}.
- If an amount's VAT basis differs from the condition's, do not convert it; leave it as {{"value": 값, "vat_basis": "excl" 또는 "incl"}}.

Request:
{request}

Material:
{material}

Answer with one JSON object only."""


def _q(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def scores(data: dict) -> dict | None:
    """Weighted scores, rules S1–S4.
    S1 cost: lowest ÷ own × w. S2 benefit: own ÷ highest × w; 있음/없음: w or 0.
    S3 missing value: (a) dropped and rescaled to 100, (b) scored 0 — both shown. S4 ties reported."""
    criteria = [c for c in data.get("criteria") or [] if isinstance(c, dict) and c.get("name")]
    options = [o for o in data.get("options") or [] if isinstance(o, dict) and o.get("name")]
    if not criteria or len(options) < 2:
        return None
    weights = {c["name"]: Decimal(str(c.get("weight") or 0)) for c in criteria}
    total_weight = sum(weights.values())
    table: dict[str, dict[str, float | None]] = {o["name"]: {} for o in options}
    missing: set[str] = set()
    for c in criteria:
        name, kind, weight = c["name"], str(c.get("kind") or "benefit"), weights[c["name"]]
        raw = {o["name"]: (o.get("values") or {}).get(name) for o in options}
        if kind == "yesno":
            for option, value in raw.items():
                if value is None:
                    missing.add(name)
                    table[option][name] = None
                else:
                    yes = str(value).strip() in ("있음", "예", "O", "o", "true", "True", "1", "충족")
                    table[option][name] = _q(weight if yes else Decimal(0))
            continue
        numbers = {}
        for option, value in raw.items():
            try:
                numbers[option] = Decimal(str(value).replace(",", "")) if value is not None else None
            except ArithmeticError:
                numbers[option] = None
        present = [v for v in numbers.values() if v is not None and v > 0]
        if not present:
            missing.add(name)
            for option in table:
                table[option][name] = None
            continue
        best = min(present) if kind == "cost" else max(present)
        for option, value in numbers.items():
            if value is None or value <= 0:
                missing.add(name)
                table[option][name] = None
            else:
                ratio = best / value if kind == "cost" else value / best
                table[option][name] = _q(ratio * weight)
    out_rows = {}
    for option, row in table.items():
        zero = sum(Decimal(str(v)) for v in row.values() if v is not None)
        kept_weight = sum(w for n, w in weights.items() if n not in missing)
        kept = sum(Decimal(str(v)) for n, v in row.items() if v is not None and n not in missing)
        out_rows[option] = {
            "parts": row,
            "total": _q(zero),
            "renormalized": _q(kept / kept_weight * 100) if kept_weight else None,
        }
    best_total = max(r["total"] for r in out_rows.values())
    leaders = [o for o, r in out_rows.items() if r["total"] == best_total]
    return {"criteria": [{"name": c["name"], "weight": float(weights[c["name"]]),
                          "kind": c.get("kind") or "benefit"} for c in criteria],
            "weight_sum": float(total_weight), "missing": sorted(missing),
            "options": out_rows, "leaders": leaders, "tie": len(leaders) > 1}


def _score_block(result: dict) -> str:
    names = [c["name"] for c in result["criteria"]]
    head = "| 대안 | " + " | ".join(f"{c['name']}({c['weight']:g})" for c in result["criteria"]) + " | 합계 |"
    if result["missing"]:
        head += " 자료 없음 제외 환산 |"
    rows = [head, "|" + "---|" * (len(names) + 2 + bool(result["missing"]))]
    for option, row in result["options"].items():
        parts = " | ".join("자료 없음" if row["parts"].get(n) is None else f"{row['parts'][n]:g}"
                           for n in names)
        line = f"| {option} | {parts} | {row['total']:g} |"
        if result["missing"]:
            line += f" {row['renormalized']:g} |"
        rows.append(line)
    notes = [f"가중치 합 {result['weight_sum']:g}"
             + ("" if abs(result["weight_sum"] - 100) < 1e-9 else " — not 100. State that the request's weights were used as given")]
    if result["missing"]:
        notes.append("자료 없는 기준(" + ", ".join(result["missing"]) + "): show both the total with it scored 0 "
                     "and the value rescaled to 100 without that criterion")
    if result["tie"]:
        notes.append("동점: " + ", ".join(result["leaders"]) + " — do not break the tie by order; write that it is a tie")
    return ("# 점수 계산(코드)\nCost: lowest cost ÷ that alternative's cost × weight; higher-is-better values: "
            "the value ÷ the highest value × weight; 있음/없음: weight or 0. Use only these values in the "
            "score table.\n" + "\n".join(rows) + "\n- "
            + "\n- ".join(notes))
