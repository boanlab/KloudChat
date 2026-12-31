"""Checks before writing."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from app.core import logs
from app.services import skill_scripts
from app.services.report_checks.calls import Complete, _failure, _json
from app.services.report_checks.careers import _career_block, career_periods
from app.services.report_checks.common import _PRICE_LINE, log
from app.services.report_checks.compare_cost import _compare_check, _compare_cost, _quote_key, _vote
from app.services.report_checks.dates import (
    _NO_BASE,
    _base_words,
    _date_block,
    _undated,
    _with_context,
    meeting_base,
    meeting_date,
)
from app.services.report_checks.quote import (
    _QUOTE_PROMPT,
    _quote_block,
    _quote_figures,
    excluded_items,
    grounded_quote_input,
)
from app.services.report_checks.record import Prepass, PrepassJob
from app.services.report_checks.rfp import _lead_block, rfp_terms
from app.services.report_checks.staffing import staffing


async def prepare(
    format_id: str | None, request: str, material: str, *, complete: Complete, model: str,
    api_key: str, usage: dict | None = None, today: dt.date | None = None,
    tiebreak_model: str = "", process: Any = None, deliberate: Complete | None = None,
    strong: bool = False,
) -> Prepass:
    """Pre-pass: code-settled facts before writing; steps from pipeline `prepass`, runs in `Prepass.runs`."""
    from app.pipeline.runner import CURRENT_STAGE
    from app.services import process_settings

    if process is None:
        process = process_settings.for_format(format_id)
    pre = Prepass(format_id=format_id or "", process=process)
    if not (material or "").strip():
        return pre
    job = PrepassJob(format_id or "", request, material, complete, model, api_key, today,
                     tiebreak_model, usage if usage is not None else {}, deliberate, strong)
    for name in process.prepass:
        token = CURRENT_STAGE.set(f"prepass:{name}")
        try:
            await PREPASS_STEPS[name](pre, job)
        finally:
            CURRENT_STAGE.reset(token)
    return pre


async def _date_calc(pre: Prepass, job: PrepassJob) -> None:
    """Relative dates from meeting/memo date; lead times from material's anchor date."""
    request, material, today = job.request, job.material, job.today
    meeting = pre.counts_from_meeting
    # minutes only: RFP/memo relative dates never read from today
    base, source = (meeting_base(request, material, today, nearest=True) if meeting
                    else (meeting_date(request, material, today), "text"))
    scanned = material
    if meeting and not skill_scripts.dates().scan(material, base or today or dt.date.today()):
        # a memo typed as the request itself (the material holds no day): its days are read
        typed = [ln for ln in (request or "").splitlines() if ln.strip() and ln.strip() not in material]
        scanned = "\n".join([*typed, material]).strip()
    if base is None and meeting:
        # meeting date 「[회의 일자]」: relative deadlines stay words
        probe = today or dt.date.today()
        rows = _undated(skill_scripts.dates().scan(scanned, probe), probe)
    else:
        rows = skill_scripts.dates().scan(scanned, base)
    _with_context(rows, scanned)
    pre.dates = rows
    first = next((r["base_date"] for r in rows if r.get("base_date")),
                 base.isoformat() if base else "")
    pre.base_date = first
    pre.base_source = source if base else ""
    undated = meeting and base is None
    if block := _date_block(rows, first, undated=undated):
        pre.blocks.append(block)
    # 「발주 후 8주」: from material's absolute date regardless of meeting date
    lead = skill_scripts.dates().lead_times(material)
    lead_rows = [r for r in lead["items"] if r["status"] == "ok"]
    if lead["items"]:
        pre.lead = lead
        pre.blocks.append(_lead_block(lead))
    relative = [r for r in rows if r.get("kind") not in ("full_date", "month_day")]
    parts = []
    if relative or not lead_rows:
        parts.append(
            f"날짜 {sum(r['status'] in ('ok', 'repeat') for r in relative)}개 풂"
            + (f", 미정·[기한] {sum(r['status'] in ('unresolved', 'unclear') for r in relative)}개"
               if any(r['status'] in ('unresolved', 'unclear') for r in relative) else "")
            + (f", 회의 일자가 없어 날로 풀지 않음 {sum(r['status'] == _NO_BASE for r in relative)}개"
               " → 기한 [기한], 원문은 비고"
               if any(r['status'] == _NO_BASE for r in relative) else "")
            + (f" (기준 {first}{', ' + w if (w := _base_words(pre.base_source)) else ''})"
               if first else " (회의 일자 없음 → [회의 일자])" if undated else " (기준일 없음)"))
    if lead["items"]:
        starts = ", ".join(dict.fromkeys(f"{r['anchor']} {r['start']}" for r in lead_rows))
        late = sum(1 for r in lead_rows if r.get("within") is False)
        parts.append(
            f"기간 {len(lead_rows)}개 → 날짜" + (f"({starts} 기준)" if starts else "")
            + (f", 기한 {lead['deadline']} 초과 {late}개" if lead.get("deadline") else "")
            + (f", 못 풂 {len(lead['items']) - len(lead_rows)}개"
               if len(lead["items"]) > len(lead_rows) else ""))
    pre.runs.append({"skill": "date-calc", "summary": " · ".join(parts)})


async def _proposal_rfp(pre: Prepass, job: PrepassJob) -> None:
    """RFP terms: client names, period, page limit."""
    if terms := rfp_terms(job.material, job.request):
        pre.rfp = terms
        shown = [x for x in (
            "고객사 " + "·".join(terms["clients"][:2]) if terms.get("clients") else "",
            f"사업 종료 {terms['end']}" if terms.get("end") else "",
            f"사업 기간 {terms['months']}개월" if terms.get("months") else "",
            f"본문 {terms['pages']}쪽 이내" if terms.get("pages") else "") if x]
        pre.runs.append({"skill": "proposal-check", "summary": "RFP: " + ", ".join(shown)})


def _quote_empty(result: dict) -> bool:
    """A quote result that settles nothing: lines all left out, or a 0원 total."""
    lines = result.get("lines") or []
    if lines:
        return not [line for line in lines if not line.get("excluded")] \
            or not result.get("total")
    return not result.get("quotes")


async def _quote_calc(pre: Prepass, job: PrepassJob) -> None:
    """Quote lines read twice (third settles split), summed by code."""
    material, api_key = job.material, job.api_key
    settings = pre.settings
    complete, model, tiebreak_model, count = job.complete, job.model, job.tiebreak_model, job.count
    if _PRICE_LINE.search(material):
        async def read_quote(override: str) -> tuple[Any, Any]:
            text, more = await complete(
                override or model,
                [{"role": "user", "content": _QUOTE_PROMPT.format(material=material[:12000])}],
                api_key, 1500,
            )
            count(more)
            data, dropped = grounded_quote_input(_json(text), material)
            if data["items"] or data.get("quotes"):
                return (data, dropped, skill_scripts.quotes().run(data)), dropped
            return None, dropped

        try:
            agreed, how, outcomes = await _vote(
                read_quote, lambda a, b: _quote_key(a[2]) == _quote_key(b[2]),
                tiebreak_model or model)
            dropped = next((o[1] for o in outcomes if o[1]), [])
            if how == "split":
                pre.runs.append({"skill": "quote-calc", "error": True,
                                 "summary": "견적 계산 불일치 — 직접 확인 필요"})
            elif agreed is not None and _quote_empty(agreed[2]):
                # every line left out (or a 0원 sum): no settled block for the writer
                # (「공급가액 0원 … 합계 0원」)
                pre.runs.append({"skill": "quote-calc", "error": True, "skipped": True,
                                 "summary": "견적 계산 보류 — 계산할 항목이 남지 않아 확정값 없음"})
            elif agreed is not None:
                data, dropped, result = agreed
                pre.quote_input, pre.quote = data, result
                pre.staff = staffing(material, data)
                left_out = excluded_items(data)
                pre.blocks.append(_quote_block(result, left_out, bool(data.get("basis_assumed")),
                                               material))
                if "quote-totals" in settings.code_checks:
                    pre.figures.extend(_quote_figures(result))
                counted = [line for line in result.get("lines") or [] if not line.get("excluded")]
                summary = (f"견적 {len(counted)}항목 → 공급가액(VAT 별도) {result['supply']:,}원, "
                           f"합계(VAT 포함) {result['total']:,}원"
                           if result.get("lines") else f"업체 견적 {len(result.get('quotes') or [])}건")
                if left_out:
                    summary += " · " + ", ".join(
                        f"제외: {i['name']} ({i['reason']})" for i in left_out[:4])
                if dropped:
                    summary += f" (자료에 없는 값이라 뺀 것: {', '.join(dropped[:4])})"
                if how == "voted":
                    summary += " · 세 번 읽어 둘이 같은 값"
                pre.runs.append({"skill": "quote-calc", "summary": summary})
            elif dropped:
                pre.runs.append({"skill": "quote-calc", "error": True, "summary":
                                 f"견적 계산 못 함 (자료에 없는 값이라 뺀 것: {', '.join(dropped[:4])})"})
            else:
                # compare-cost totals cover it: not a miss
                by_option = "compare-cost" in settings.prepass
                pre.runs.append({"skill": "quote-calc", "error": not by_option,
                                 "skipped": by_option,
                                 "summary": "견적 계산 못 함 (응답에서 견적 항목을 읽지 못함)"})
        except Exception as exc:  # noqa: BLE001 — written without the block; said in the step
            log.info("quote pre-pass failed: %s", logs.safe(repr(exc)))
            pre.runs.append({"skill": "quote-calc", "summary": f"견적 계산 실패 ({_failure(exc)})",
                             "error": True})


async def _staffing(pre: Prepass, job: PrepassJob) -> None:
    if not pre.staff:
        pre.staff = staffing(job.material)


async def _career_periods(pre: Prepass, job: PrepassJob) -> None:
    """Period months and total, by code."""
    material, request, today = job.material, job.request, job.today
    if span := career_periods(material, request, today or dt.date.today()):
        pre.periods = span
        pre.blocks.append(_career_block(span))
        pre.runs.append({"skill": "date-calc", "summary":
                         f"기간 {len(span['periods'])}개" + (
                             f" → 총 경력 {span['total_text']}" if not span.get("vague")
                             else " (달이 정해지지 않은 기간 있음)")})
    else:
        pre.runs.append({"skill": "date-calc", "skipped": True,
                         "summary": "자료에서 경력 기간을 읽지 못해 기간 계산 안 함"})


PREPASS_STEPS: dict[str, Callable[[Prepass, PrepassJob], Any]] = {
    "date-calc": _date_calc,
    "proposal-rfp": _proposal_rfp,
    "quote-calc": _quote_calc,
    "staffing": _staffing,
    "compare-cost": _compare_cost,
    "compare-check": _compare_check,
    "career-periods": _career_periods,
}
