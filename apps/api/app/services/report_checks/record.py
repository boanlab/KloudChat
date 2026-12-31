"""What the checks before writing found."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from app.services import key_figures
from app.services.report_checks.calls import Complete

# ── before writing ──


@dataclass(slots=True)
class Prepass:
    format_id: str = ""
    process: Any = None
    base_date: str = ""
    #: `base_date` source: 「text」, 「file」 (attachment name), 「said:오늘」 (today/yesterday), or ""
    base_source: str = ""
    dates: list[dict] = field(default_factory=list)
    lead: dict | None = None
    quote_input: dict | None = None
    quote: dict | None = None
    scores: dict | None = None
    periods: dict | None = None
    musts: dict | None = None
    costs: dict | None = None
    #: never-agreeing cost readings: writer gets no totals
    costs_withheld: bool = False
    #: the options split readings still priced alike, with their budget comparison
    costs_partial: dict | None = None
    rfp: dict | None = None
    #: per-role headcount and MM (`staffing`): MM never written as people
    staff: dict[str, dict] = field(default_factory=dict)
    figures: list[key_figures.Figure] = field(default_factory=list)
    blocks: list[str] = field(default_factory=list)
    #: `{"skill", "summary"}` per run; `error` = failed, `skipped` = nothing to do
    runs: list[dict] = field(default_factory=list)

    @property
    def settings(self):
        """Its 진행 과정 설정; older runs without one read the format's."""
        from app.services import process_settings

        if self.process is not None:
            return self.process
        return process_settings.for_format(self.format_id)

    @property
    def counts_from_meeting(self) -> bool:
        """Relative dates from meeting day (`date_base = "meeting"`)."""
        return self.settings.date_base == "meeting"

    @property
    def undated(self) -> bool:
        """Minutes with no known meeting date: stays 「[회의 일자]」."""
        return self.counts_from_meeting and not self.base_source

    @property
    def bound_dates(self) -> list[dict]:
        lead = [d for d in (self.lead or {}).get("items") or [] if d.get("status") == "ok"]
        return [d for d in self.dates if d.get("status") in ("ok", "repeat")] + lead


@dataclass(slots=True)
class PrepassJob:
    """Pre-pass step inputs: request, material, calls."""

    format_id: str
    request: str
    material: str
    complete: Complete
    model: str
    api_key: str
    today: dt.date | None
    tiebreak_model: str
    usage: dict
    #: thinking completion for the split-settling read (`report.calls._complete_thinking`); None = plain third read
    deliberate: Complete | None = None
    #: the writer is a strong model: blocks are data for it, never verdicts to follow
    strong: bool = False

    def count(self, more: dict) -> None:
        for key in ("inputTokens", "outputTokens"):
            self.usage[key] = self.usage.get(key, 0) + int((more or {}).get(key, 0))


# ── record ──

LABELS = {
    "quote_total": "견적 합계가 계산과 다름",
    "minutes_row": "실행 항목의 담당·기한",
    "comparison_blank": "비교표 빈칸",
    "comparison_score": "점수가 계산과 다름",
    "career_number": "자료에 없는 숫자",
    "ungrounded_value": "근거 없는 값(확인 필요로 표시)",
    "career_total": "총 경력이 계산과 다름",
    "requirement_missing": "누락된 요구사항 ID",
    "validity_missing": "견적 유효기간 없음",
    "conflict_missing": "자료 충돌 값 누락",
    "unverified_missing": "조건 미확인 대안 누락",
    "page_over": "요청 페이지 수 초과",
    "schedule_over": "일정이 사업 기간을 넘음",
    "client_name": "표지 고객사명",
    "gaejo_prose": "개조식 본문의 줄글 문단",
    "gaejo_ending": "명사형이 아닌 종결",
    "summary_missing": "핵심 두 줄 없음",
    "summary_lines": "핵심이 두 줄이 아님",
    "minutes_columns": "실행 항목 출처·비고 열 없음",
    "minutes_due": "계산된 기한이 「미정」·「[기한]」으로 남음",
    "minutes_meeting_day": "자료에 없는 회의 날짜",
    "minutes_undated_due": "회의 날짜 없이 계산한 기한",
    "minutes_owner": "자료에 없는 담당",
    "minutes_spec": "자료에 없는 수치",
    "minutes_unsourced": "자료에 없는 회의 내용·실행 항목",
    "minutes_blank_column": "자료에 없는 빈 열",
    "recommend_mismatch": "권고가 필수 조건·점수와 어긋남",
    "status_missing": "탈락·조건 미확인 표시 없음",
    "lead_time_date": "납기 날짜·기한 판정이 계산과 다름",
    "lead_date_missing": "납기를 날짜로 계산하지 않음",
    "placeholder_answerable": "자료에 있는 값을 빈칸으로 둠",
    "staff_headcount": "투입 MM을 인원수로 표기",
    "count_label": "지적 건수가 다른 대상에 연결됨",
}
#: judge findings (E5): shown for review, not counted as repairs
MODEL_LABELS = {
    "owner_change": "반영되지 않은 담당 변경(확인 필요)",
    "number_binding": "다른 대상에 연결된 숫자(확인 필요)",
    "experience_repeat": "반복된 경험(확인 필요)",
    "rule_broken": "검토 규칙 위반(확인 필요)",
    "section_missing": "템플릿의 절 없음(확인 필요)",
    "section_order": "템플릿과 다른 절 순서(확인 필요)",
    "table_missing": "템플릿이 정한 표 없음(확인 필요)",
}


def summary(codes_before: list[str], codes_after: list[str]) -> str:
    """「견적 합계 1 → 0, 실행 항목 칸 2 → 1」."""
    keys = list(dict.fromkeys(codes_before + codes_after))
    return ", ".join(
        f"{LABELS.get(k, k)} {codes_before.count(k)} → {codes_after.count(k)}" for k in keys
    )
