"""Comparisons: requirements, verdicts, recommendation."""

from __future__ import annotations

import datetime as dt
import math
import re
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from app.services import key_figures, units
from app.services.report_checks.common import _TABLE_RULE, _words, cells, tables
from app.services.report_checks.durations import (
    _EN_UNIT,
    _GENERIC_STEMS,
    _ROUGH,
    _UNIT_DAYS,
    _days_text,
    _described,
    _option_key,
    _option_text,
    _plain,
    duration_limit,
    duration_must,
    duration_verdict,
    durations,
    option_duration,
)
from app.services.report_checks.pages import _whole
from app.services.report_checks.quote import _grounded
from app.services.report_checks.scores import _score_block
from app.services.verify import Doc, Finding

_BLANK = {"", "-", "—", "–", "?", "n/a", "N/A"}


async def comparison_cells(doc: Doc, scored: dict | None) -> tuple[list[Finding], dict]:
    """Comparison tables: no blank cell; weighted scores match code's."""
    found: list[Finding] = []
    options = list((scored or {}).get("options") or {})
    for table in tables(doc.sections):
        heading = str(doc.sections[table.section].get("heading") or "")
        is_comparison = "비교" in heading or sum(any(o and o in h for h in table.header) for o in options) >= 2
        if not is_comparison:
            continue
        for line, row in table.rows:
            if any(c.strip(" *") in _BLANK for c in row[1:]):
                found.append(Finding(
                    table.section, line, "comparison_blank",
                    "비교표에 빈칸이 있다. 값이 자료에 없으면 「자료 없음」, 측정 조건이 다르면 「조건 다름」으로 채워라.",
                    rank=2, still=lambda s: any(c.strip(" *") in _BLANK for c in cells(s)[1:])))
        if not scored:
            continue
        for line, row in table.rows:
            label = row[0] if row else ""
            if not re.search(r"총점|합계|점수|가중", label):
                continue
            for k, head in enumerate(table.header):
                option = next((o for o in options if o and o in head), None)
                if option is None or k >= len(row):
                    continue
                try:
                    written = float(re.sub(r"[^\d.]", "", row[k]) or "nan")
                except ValueError:
                    continue
                want = scored["options"][option]
                allowed = [v for v in (want["total"], want["renormalized"]) if v is not None]
                if not math.isnan(written) and allowed and all(abs(written - a) > 0.051 for a in allowed):
                    found.append(Finding(
                        table.section, line, "comparison_score",
                        f"「{option}」 점수가 {written:g}인데 코드 계산은 {allowed[0]:g}"
                        + (f"(자료 없음 제외 환산 {allowed[1]:g})" if len(allowed) > 1 else "") + "이다.",
                        evidence=_score_block(scored)[:1200], rank=0,
                        still=lambda s, k=k, a=allowed: _score_still(s, k, a)))
                    break
    return found, {}


def _score_still(line: str, column: int, allowed: list[float]) -> bool:
    row = cells(line)
    if column >= len(row):
        return True
    try:
        written = float(re.sub(r"[^\d.]", "", row[column]) or "nan")
    except ValueError:
        return True
    return math.isnan(written) or all(abs(written - a) > 0.051 for a in allowed)


def _status_cell(sections: list[dict], option: str, word: str) -> bool:
    """Whether a table marks `option` with `word` (status row or column)."""
    for table in tables(sections):
        column = next((k for k, h in enumerate(table.header) if option in h), None)
        for _, row in table.rows:
            if column is not None and column < len(row) and word in row[column]:
                return True
            if row and option in row[0] and any(word in c for c in row[1:]):
                return True
    return False


def _shown(value: str, text: str) -> bool:
    numbers = key_figures._loose(value)
    if numbers:
        unit, number = numbers[0]
        return any(u == unit and abs(v - number) < 1e-6 * max(1.0, number)
                   for u, v in key_figures._loose(text))
    return re.sub(r"\s+", "", value) in re.sub(r"\s+", "", text)


def _unverified_options(sections: list[dict], options: list[str]) -> list[str]:
    found = []
    for table in tables(sections):
        for _, row in table.rows:
            for k, cell in enumerate(row):
                if "조건 미확인" in cell and k < len(table.header):
                    head = table.header[k].strip(" *")
                    label = row[0].strip(" *")
                    found.append(head if head and not re.search(r"상태|판정|구분|기준", head) else label)
    for line in _whole(sections).split("\n"):
        if "조건 미확인" in line:
            found.extend(o for o in options if o in line)
    return [o for o in dict.fromkeys(found) if o and len(o) <= 30]


# ── comparison ──

_YES = ("있음", "예", "O", "o", "true", "True", "1", "충족", "지원", "가능")


def _must_value(value: Any, must: dict) -> float | bool | None:
    if value is None:
        return None
    basis = None
    if isinstance(value, dict):
        basis, value = value.get("vat_basis"), value.get("value")
        if value is None:
            return None
    if must.get("kind") == "yesno":
        return str(value).strip() in _YES
    try:
        number = Decimal(str(value).replace(",", ""))
    except ArithmeticError:
        return None
    want = must.get("vat_basis")
    if want == "incl" and basis == "excl":
        number = (number * Decimal("1.1")).to_integral_value(rounding=ROUND_FLOOR)
    elif want == "excl" and basis == "incl":
        number = (number / Decimal("1.1")).to_integral_value(rounding=ROUND_HALF_UP)
    return float(number)


_PIPE_ROW = re.compile(r"^\s{0,8}\|(?:[^|\n]{0,200}\|){2,16}[^|\n]{0,200}$")
_NO_WORDS = ("없음", "아니오", "X", "x", "false", "False", "0", "미지원", "불가", "미충족")


def material_tables(material: str) -> list[dict[str, dict[str, str]]]:
    """Material pipe tables as `{row name: {header: cell}}`; rule line optional."""
    found: list[dict[str, dict[str, str]]] = []
    block: list[list[str]] = []

    def close() -> None:
        if len(block) >= 3:
            header, rows = block[0], block[1:]
            table = {}
            for row in rows:
                if len(row) >= 2 and row[0]:
                    table[row[0][:60]] = {h: c for h, c in zip(header[1:], row[1:], strict=False) if h}
            if len(table) >= 2:
                found.append(table)
        block.clear()

    for line in (material or "").splitlines():
        if _PIPE_ROW.match(line):
            if not _TABLE_RULE.match(line.strip().strip("|").strip()):
                block.append(cells(line))
            continue
        close()
    close()
    return found


def _header_for(must: dict, header: list[str]) -> str | None:
    """Must-have's column: most shared words, unit breaks ties."""
    want = _words(str(must.get("name") or ""))
    unit = str(must.get("unit") or "").strip()
    best, best_score = None, 0
    for h in header:
        score = len(want & _words(h)) * 2 + (1 if unit and f"({unit})" in h.replace(" ", "") else 0)
        if score > best_score:
            best, best_score = h, score
    return best if best_score >= 2 else None


def _table_value(cell: str, must: dict) -> Any:
    """Must-have value from a cell; `None` if none."""
    text = (cell or "").strip()
    if must.get("kind") == "yesno":
        if text in _YES or text.startswith(("있음", "지원", "가능")):
            return "있음"
        if text in _NO_WORDS or text.startswith(("없음", "미지원", "불가")):
            return "없음"
        return None
    m = re.search(units._TERM, text)
    if not m:
        return None
    try:
        return units._ko_number(m.group(0))
    except ValueError:
        return None


def must_values_from_tables(data: dict, material: str) -> dict:
    """Must-have values from pasted tables (header = condition, row = option), read before the model."""
    musts = [m for m in data.get("musts") or [] if isinstance(m, dict) and m.get("name")]
    if not musts:
        return data
    options = [dict(o) for o in data.get("options") or [] if isinstance(o, dict) and o.get("name")]
    for table in material_tables(material):
        header = list(next(iter(table.values())).keys())
        columns = {m["name"]: h for m in musts if (h := _header_for(m, header))}
        if not columns:
            continue
        rows = list(table.items())
        if len(options) < 2:
            options = [{"name": name, "musts": {}} for name, _ in rows]
        for option in options:
            key = _option_key(option["name"])
            row = next((r for name, r in rows
                        if key and (key in _option_key(name) or _option_key(name) in key)), None)
            if row is None:
                continue
            given = dict(option.get("musts") or {})
            for must in musts:
                header_name = columns.get(must["name"])
                if header_name and (value := _table_value(row.get(header_name, ""), must)) is not None:
                    given[must["name"]] = value
            option["musts"] = given
    return {**data, "options": options}


#: must on a yearly amount: 「연구비 연간 집행 한도」, 「1년 예산」
_ANNUAL = re.compile(r"연간|매년|해마다|1년|한\s?해|연\s{0,2}(?:한도|예산|집행|비용)|년\s{0,2}(?:한도|예산)")


def _budget_total(option: str, must: dict, costs: dict | None) -> float | None:
    """Option's total compare-cost judged against the same budget as `must`, on its VAT basis."""
    budget = (costs or {}).get("budget") or {}
    try:
        if abs(float(str(must.get("limit")).replace(",", "")) - float(budget.get("amount"))) > 0.5:
            return None
    except (TypeError, ValueError):
        return None
    key = _option_key(option)
    for name, total in (budget.get("compared") or {}).items():
        other = _option_key(name)
        if key and other and (key in other or other in key):
            return float(total)
    return None


def _yearly_cost(option: str, costs: dict | None) -> float | None:
    """Option's peak yearly cost from compare-cost (first year or a later one)."""
    key = _option_key(option)
    for name, entry in ((costs or {}).get("options") or {}).items():
        other = _option_key(name)
        if key and other and (key in other or other in key):
            years = [entry.get(k) for k in ("first_year", "next_year") if entry.get(k) is not None]
            return float(max(years)) if years else None
    return None


def _within_under(option: str, must: dict, costs: dict | None) -> tuple[str, float] | None:
    """A scenario under which `option`'s total meets the budget `must` names, with that total."""
    budget = (costs or {}).get("budget") or {}
    try:
        limit = float(str(must.get("limit")).replace(",", ""))
        if abs(limit - float(budget.get("amount"))) > 0.5:
            return None
    except (TypeError, ValueError):
        return None
    key = _option_key(option)
    for scenario, compared in (budget.get("scenarios") or {}).items():
        for name, total in compared.items():
            other = _option_key(name)
            if key and other and (key in other or other in key) and float(total) <= limit:
                return scenario, float(total)
    return None


#: a must that data stay in-house
_RESIDENCY = re.compile(
    r"외부\s{0,2}반출|반출\s{0,2}(?:불가|금지)|외부\s{0,2}(?:저장|전송|보관|이전)\s{0,2}(?:불가|금지)"
    r"|국외\s{0,2}이전\s{0,2}(?:불가|금지)|데이터\s{0,2}(?:주권|레지던시)|망\s{0,2}분리")
_CLOUD = re.compile(r"클라우드|cloud|SaaS|퍼블릭|구독형|외부\s{0,2}(?:서버|호스팅|데이터\s{0,2}센터)",
                    re.I)
_IN_HOUSE = re.compile(
    r"온\s{0,2}프레미스|설치형|자체\s{0,2}(?:서버|구축)|사내\s{0,2}(?:서버|구축)|내부\s{0,2}(?:망|서버)"
    r"|프라이빗\s{0,2}클라우드|전용\s{0,2}(?:리전|망)|(?:반출|외부\s{0,2}전송)\s{0,2}(?:없|않|불필요)")


def _residency(option: str, options: list[str], text: str) -> bool | None:
    """Whether `option` keeps data in-house, by what it is: a cloud service holds them outside
    unless the material says otherwise; `None` when the material doesn't say."""
    said = _described(option, options, text)
    if _IN_HOUSE.search(said):
        return True
    if _CLOUD.search(said):
        return False
    return None


_ABSENT = re.compile(r"없|미지원|미제공|불포함|불가|안\s{0,2}됨|제공\s{0,2}안|(?<![A-Za-z])[Xx](?![A-Za-z])")


def _states_absence(option: str, options: list[str], must: str, material: str) -> bool:
    """Whether the material says `option` lacks `must`: a pasted table row of it, or a word of
    the must beside 「없음」·「미지원」 in what the material writes of it."""
    if any(option in line for line in material.split("\n") if _PIPE_ROW.match(line)):
        return True
    said = _option_text(option, options, material)
    stems = {w[:2] for w in re.findall(r"[가-힣]{2,}", must) if w[:2] not in ("필수", "조건", "여부")}
    stems |= {w.lower() for w in re.findall(r"[A-Za-z]{2,}", must)}
    low = said.lower()
    for line in low.split("\n"):
        for stem in stems:
            for m in re.finditer(re.escape(stem), line):
                if _ABSENT.search(line[max(0, m.start() - 12): m.end() + 20]):
                    return True
    return False


def _mentions(option: str, options: list[str], must: str, material: str) -> bool:
    """Whether the material writes anything of `must` for `option`: a pasted table row of it,
    or a word of the must in what the material writes of it."""
    if any(option in line for line in material.split("\n") if _PIPE_ROW.match(line)):
        return True
    said = _option_text(option, options, material).lower()
    stems = {w[:2] for w in re.findall(r"[가-힣]{2,}", must) if w[:2] not in _GENERIC_STEMS}
    stems |= {w.lower() for w in re.findall(r"[A-Za-z]{2,}", must)}
    return not stems or any(stem in said for stem in stems)


def must_status(data: dict, numbers: list[float], material: str = "",
                costs: dict | None = None, today: dt.date | None = None) -> dict | None:
    """Each option 충족 / 탈락(사유) / 조건 미확인; unstated limits/values left out; a yearly money
    limit the reading left blank is judged on compare-cost's yearly cost. A duration must (납기,
    보증 기간) is judged in days by code from the material's words, not the reading's numbers."""
    if material:
        data = must_values_from_tables(data, material)
    musts = []
    limits: dict[str, dict] = {}
    unjudged: list[str] = []
    for must in data.get("musts") or []:
        if not isinstance(must, dict) or not must.get("name"):
            continue
        kind = must.get("kind")
        if material and duration_must(must):
            if limit := duration_limit(must, material, today):
                limits[must["name"]] = limit
                musts.append(must)
            else:
                # no limit the text settles: not judged, said so
                unjudged.append(str(must["name"]))
        elif kind == "yesno" or (kind in ("max", "min") and _grounded(must.get("limit"), numbers)):
            musts.append(must)
    options = [o for o in data.get("options") or [] if isinstance(o, dict) and o.get("name")]
    if not musts or len(options) < 2:
        return None
    out: dict[str, dict] = {}
    names = [str(o["name"]) for o in options]
    for option in options:
        given = option.get("musts") or {}
        failed, unknown, conditional = [], [], []
        for must in musts:
            raw = given.get(must["name"])
            if must["name"] in limits:
                _judge_duration(str(option["name"]), names, must, limits[must["name"]], raw,
                                material, failed, unknown, conditional)
                continue
            plain = raw.get("value") if isinstance(raw, dict) else raw
            if must.get("kind") != "yesno" and plain is not None and not _grounded(plain, numbers):
                raw = None
            value = _must_value(raw, must)
            if (must.get("kind") == "max" and _ANNUAL.search(must["name"])
                    and str(must.get("unit") or "원") == "원"
                    and (yearly := _yearly_cost(option["name"], costs)) is not None):
                # a yearly money limit is judged on the code-computed yearly cost, never on a
                # reading of one of the material's figures (the hourly price, a count)
                value = yearly
            elif (value is None and must.get("kind") == "max"
                    and str(must.get("unit") or "원") == "원"
                    and (total := _budget_total(option["name"], must, costs)) is not None):
                # the budget limit read no total: compare-cost's total on the budget's VAT
                # basis is the option's, computed from the material, not 「자료 없음」
                value = total
            residency = (_residency(str(option["name"]), names, material)
                         if must.get("kind") == "yesno" and _RESIDENCY.search(must["name"])
                         else None)
            if residency is False and value is not False:
                # 「데이터 외부 반출 불가」 and a cloud service: the data sit on its servers
                failed.append(f"{must['name']} 아님(클라우드라 데이터가 외부 서버에 있음)")
                continue
            if residency is True and value is None:
                value = True
            if (value is False and material and residency is None
                    and not _states_absence(str(option["name"]), names, must["name"], material)):
                # a reading of 「없음」 the material never states is no verdict
                # (「탈락 — 보증기간 없음」 for a stated warranty)
                value = None
            if (value is True and material and residency is None
                    and not _mentions(str(option["name"]), names, must["name"], material)):
                # a 「있음」 the material never writes of this option is no verdict either: the
                # option's lines say nothing of the must
                value = None
            if value is None:
                unknown.append(must["name"])
            elif must["kind"] == "yesno" and value is False:
                failed.append(f"{must['name']} 없음")
            elif must["kind"] in ("max", "min"):
                limit = float(str(must["limit"]).replace(",", ""))
                unit = str(must.get("unit") or "")
                if (value > limit) if must["kind"] == "max" else (value < limit):
                    sign = ">" if must["kind"] == "max" else "<"
                    if must["kind"] == "max" and (within := _within_under(
                            option["name"], must, costs)):
                        # within the budget under a condition the material states: open,
                        # not out (never 탈락 on the total without its discount)
                        unknown.append(f"{must['name']}(「{within[0]}」 적용 시 "
                                       f"{within[1]:,.0f}{unit}, 적용 없이 {value:,.0f}{unit})")
                        continue
                    failed.append(f"{must['name']} {value:,.0f}{unit} {sign} 조건 {limit:,.0f}{unit}")
        status = "탈락" if failed else "조건 미확인" if unknown else "충족"
        out[option["name"]] = {"status": status, "failed": failed, "unknown": unknown}
        if conditional:
            out[option["name"]]["conditional"] = conditional
    result = {"musts": [m["name"] for m in musts], "options": out}
    if unjudged:
        result["unjudged"] = unjudged
    return result


def _judge_duration(option: str, names: list[str], must: dict, limit: dict, raw: Any,
                    material: str, failed: list[str], unknown: list[str],
                    conditional: list[str]) -> None:
    """One duration must for one option, in days: the material's duration under the must's word,
    else the reading's number only when the option's text writes it with that unit. A range
    across the limit is open; an extension meets a minimum, said with its cost."""
    value = option_duration(option, names, must, material)
    if value is None:
        plain = _plain(raw.get("value") if isinstance(raw, dict) else raw)
        unit = _EN_UNIT.get(str(must.get("unit") or "").strip().lower(),
                            str(must.get("unit") or "").strip())
        said = _option_text(option, names, material)
        if plain is not None and unit in _UNIT_DAYS and any(
                re.sub(r"\s", "", d["text"]) == f"{float(plain):g}{unit}" for d in durations(said)):
            days = float(plain) * _UNIT_DAYS[unit]
            value = {"text": f"{float(plain):g}{unit}", "lo": days, "hi": days,
                     "rough": unit in _ROUGH, "unit": unit}
            if unit in _ROUGH:
                value["months"] = (float(plain) * (12 if unit == "년" else 1),) * 2
    if value is None:
        unknown.append(must["name"])
        return
    kind = must["kind"]
    verdict = duration_verdict(value, limit, kind)
    if verdict != "met" and kind == "min" and (more := value.get("extended")) and (
            duration_verdict(more, limit, kind) == "met"):
        conditional.append(f"{must['name']} {more['text']} 연장 시 충족(연장 비용 추가)")
        return
    if verdict == "failed":
        sign = ">" if kind == "max" else "<"
        failed.append(f"{must['name']} {_days_text(value, limit)} {sign} "
                      + ("기한" if kind == "max" else "조건") + f" {limit['text']}")
    elif verdict == "open":
        unknown.append(f"{must['name']}({_days_text(value, limit)}, 조건 {limit['text']} — 범위가 걸침)")


def _open_text(unknown: list[str]) -> str:
    """Open conditions: a bare name has no value in the material; one with its reason in
    brackets (a range across the limit, a budget met only under a condition) says why."""
    return ", ".join(u if "(" in u else f"{u} 자료 없음" for u in unknown)


def _must_line(option: str, row: dict) -> str:
    if row["status"] == "탈락":
        line = f"- {option}: 탈락 — " + "; ".join(row["failed"])
    elif row["status"] == "조건 미확인":
        line = f"- {option}: 조건 미확인 — " + _open_text(row["unknown"])
    else:
        line = f"- {option}: 충족"
    if row.get("conditional"):
        line += " (" + "; ".join(row["conditional"]) + ")"
    return line


def _must_block(result: dict, *, data: bool = False) -> str:
    unjudged = result.get("unjudged") or []
    left = ([f"- Not judged: {', '.join(unjudged)} — the request and material settle no limit for "
             "it the code can count in days; work it out from the dates and periods they write."]
            if unjudged else [])
    if data:
        lines = ["# 필수 조건 대조(코드)",
                 "The request's must-have conditions (" + ", ".join(result["musts"]) + ") set "
                 "against the values read from the material. 탈락 means a value the material gives "
                 "misses a condition; 조건 미확인 means the material gives no value for it — say "
                 "which condition is open where you recommend. Weigh these with the rest of the "
                 "material; the reading may miss something the material says."]
        lines += [_must_line(option, row) for option, row in result["options"].items()]
        return "\n".join(lines + left)
    lines = ["# 필수 조건 판정(코드)",
             "The request's must-have conditions (" + ", ".join(result["musts"]) + ") checked against the "
             "material's values. Each alternative's status follows this result. Do not recommend a 탈락 "
             "alternative; recommend a 조건 미확인 alternative only conditionally, as in 「확인되면 권고」."]
    lines += [_must_line(option, row) for option, row in result["options"].items()]
    if all(r["status"] == "탈락" for r in result["options"].values()):
        lines.append("- Every alternative is 탈락: the conclusion is 「조건을 모두 충족하는 대안 없음」")
    return "\n".join(lines + left)


_RECOMMEND = re.compile(r"권고|추천|선정|채택|도입\s{0,2}(?:을|를)?\s{0,2}(?:제안|건의)|고른다|골랐")
_DROPPED_WORD = re.compile(r"탈락|제외|미충족|충족하지\s{0,2}못|불가")
_CONDITIONAL = re.compile(r"확인되면|확인\s{0,2}후|확인되는\s{0,2}경우|조건부|전제로|충족되면")
_REASON = re.compile(r"다만|하지만|그러나|비록|낮지만|높지만|때문|이유|감안|고려|불구")
_NONE_MEETS = re.compile(r"충족(?:하는)?\s{0,2}대안(?:이)?\s{0,2}없")


def recommended_option(line: str, options: list[str]) -> str | None:
    """Recommended option: first named outside a 「탈락」 clause."""
    if not _RECOMMEND.search(line):
        return None
    named = sorted((line.find(o), o) for o in options if o and o in line)
    for k, (at, option) in enumerate(named):
        clause = line[at: named[k + 1][0] if k + 1 < len(named) else len(line)]
        if not _DROPPED_WORD.search(clause[: 30 + len(option)]):
            return option
    return None


def _recommend_problem(line: str, musts: dict | None, scored: dict | None) -> str:
    status = (musts or {}).get("options") or {}
    options = list(dict.fromkeys([*status, *((scored or {}).get("options") or {})]))
    if not _RECOMMEND.search(line):
        return ""
    if status and all(r["status"] == "탈락" for r in status.values()):
        return "" if _NONE_MEETS.search(line) else (
            "모든 대안이 필수 조건에서 탈락했다. 「조건을 모두 충족하는 대안 없음」을 결론으로 써라")
    pick = recommended_option(line, options)
    if pick is None:
        return ""
    row = status.get(pick)
    if row and row["status"] == "탈락":
        return f"권고한 「{pick}」은 필수 조건에서 탈락했다({'; '.join(row['failed'])}). 탈락 대안은 권고하지 않는다"
    if row and row["status"] == "조건 미확인" and not _CONDITIONAL.search(line):
        return (f"「{pick}」은 조건 미확인({', '.join(row['unknown'])})이다. 「확인되면 권고」처럼 조건부로만 쓴다")
    if scored and pick in scored["options"]:
        eligible = [o for o in scored["options"] if status.get(o, {}).get("status", "충족") == "충족"]
        if eligible:
            best = max(scored["options"][o]["total"] for o in eligible)
            leaders = [o for o in eligible if scored["options"][o]["total"] == best]
            if pick not in leaders and not _REASON.search(line):
                return (f"권고한 「{pick}」이 점수(코드 계산)로 조건을 충족한 대안 중 1위가 아니다"
                        f"(1위: {', '.join(leaders)} {best:g}점). 1위를 권고하거나 다른 대안을 고른 이유를 함께 써라")
    return ""


async def comparison_recommendation(doc: Doc, musts: dict | None, scored: dict | None):
    """Recommendation vs must-haves and computed scores."""
    found: list[Finding] = []
    if not musts and not scored:
        return found, {}
    if not doc.sections:
        return found, {}
    # each recommending sentence read separately: summary listing all options before the pick;
    # the opening section too, where the bottom line is stated first
    stating = sorted({0, *(i for i, s in enumerate(doc.sections)
                           if re.search(r"결론|권고|요약|추천|제언", str(s.get("heading") or "")))})
    for index in stating:
        for line in str(doc.sections[index].get("content") or "").split("\n"):
            if line.lstrip().startswith(("|", "#", "```")):
                continue
            for sentence in units.SENTENCE_BREAK.split(line):
                if why := _recommend_problem(sentence, musts, scored):
                    found.append(Finding(
                        index, sentence.strip(), "recommend_mismatch", why + ".",
                        evidence=_must_block(musts) if musts else _score_block(scored)[:1200],
                        rank=0,
                        still=lambda s, m=musts, sc=scored: bool(_recommend_problem(s, m, sc))))
    return found, {}


def _object(word: str) -> str:
    last = (word or " ")[-1]
    return "을" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "를"


def verdict_sentence(musts: dict, scored: dict | None = None) -> str:
    """The recommendation the must-have matrix (and scores) allow, as one sentence."""
    rows = (musts or {}).get("options") or {}
    if not rows:
        return ""

    def said(option: str) -> str:
        row = rows[option]
        if row["status"] == "탈락":
            return f"{option}: 탈락 — " + "; ".join(row["failed"])
        if row["status"] == "조건 미확인":
            return f"{option}: 조건 미확인 — " + _open_text(row["unknown"])
        return f"{option}: 충족"

    passing = [o for o, r in rows.items() if r["status"] == "충족"]
    pending = [o for o, r in rows.items() if r["status"] == "조건 미확인"]
    if scored and len(passing) > 1:
        totals = {o: scored["options"][o]["total"] for o in passing if o in scored.get("options", {})}
        if totals:
            best = max(totals.values())
            leaders = [o for o, t in totals.items() if t == best]
            passing = leaders if len(leaders) == 1 else passing
    others = "; ".join(said(o) for o in rows if o not in passing)
    tail = f"({others})" if others else ""
    if len(passing) == 1:
        return f"필수 조건을 모두 충족하는 {passing[0]}{_object(passing[0])} 권고합니다{tail}."
    if passing:
        return f"필수 조건을 모두 충족하는 대안은 {', '.join(passing)}입니다{tail}."
    if pending:
        return (f"{', '.join(pending)}{_object(pending[-1])} 조건이 확인되면 권고합니다"
                f"({'; '.join(said(o) for o in rows)}).")
    return f"필수 조건을 모두 충족하는 대안이 없습니다({'; '.join(said(o) for o in rows)})."


def settle_verdict(sections: list[dict], still: list[Finding], musts: dict | None,
                   scored: dict | None = None) -> tuple[list[dict], list[Finding]]:
    """Recommendations the repair left against the matrix replaced by the code's verdict."""
    verdict = verdict_sentence(musts or {}, scored)
    wrong = [f for f in still if f.code == "recommend_mismatch"]
    if not verdict or not wrong:
        return sections, still
    out = [dict(s) for s in sections]
    settled: list[Finding] = []
    placed = False
    for finding in wrong:
        body = str(out[finding.section].get("content") or "")
        if not finding.sentence or finding.sentence not in body:
            continue
        if placed:
            # a later one is left as written and reported (deleting it leaves the next
            # sentence with no subject)
            continue
        # the first wrong sentence carries the verdict
        body = body.replace(finding.sentence, verdict, 1)
        out[finding.section]["content"] = re.sub(r"[ \t]{2,}", " ", body).strip()
        placed = True
        settled.append(finding)
    return out, [f for f in still if f not in settled]
