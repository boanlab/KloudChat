"""Structure rules of a form."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.services.report_checks.calls import Complete
from app.services.report_checks.common import tables
from app.services.report_checks.judge import (
    judge_bindings,
    judge_owners,
    judge_repeats,
    judge_rules,
)
from app.services.report_checks.record import Prepass
from app.services.verify import Check, Doc, Finding

# ── structure rules (서식 shape, code-checked) ──

_SPACE = re.compile(r"\s+")


def _squeezed(text: str) -> str:
    return _SPACE.sub("", str(text or "")).strip("*# ").lower()


def _section_order(sections_wanted: tuple[str, ...]) -> Check:
    """서식 sections present and in order (shown, not rewritten)."""

    async def section_order(doc: Doc) -> tuple[list[Finding], dict]:
        headings = [_squeezed(s.get("heading")) for s in doc.sections]
        found: list[Finding] = []
        last = -1
        for want in sections_wanted:
            key = _squeezed(want)
            at = next((i for i, h in enumerate(headings) if key and (key in h or h in key) and h),
                      None)
            if at is None:
                found.append(Finding(
                    max(len(doc.sections) - 1, 0), str(doc.sections[-1].get("heading") or "")
                    if doc.sections else "", "section_missing",
                    f"템플릿의 절 「{want}」이 없다. 확인 필요.", rank=4, auto=False))
                continue
            if at < last:
                found.append(Finding(
                    at, str(doc.sections[at].get("heading") or ""), "section_order",
                    f"템플릿이 정한 순서와 다르게 「{want}」이 앞에 있다. 확인 필요.", rank=4,
                    auto=False))
            last = max(last, at)
        return found, {}

    return section_order


def _required_table(table: dict) -> Check:
    """Table with the 서식's required columns (under matching heading if given)."""
    columns = [str(c) for c in table.get("columns") or []]
    heading = _squeezed(table.get("heading"))

    async def required_table(doc: Doc) -> tuple[list[Finding], dict]:
        wanted = [_squeezed(c) for c in columns]
        for t in tables(doc.sections):
            if heading and heading not in _squeezed(doc.sections[t.section].get("heading")):
                continue
            header = [_squeezed(h) for h in t.header]
            if all(any(w and w in h for h in header) for w in wanted):
                return [], {}
        index = next((i for i, s in enumerate(doc.sections)
                      if heading and heading in _squeezed(s.get("heading"))),
                     max(len(doc.sections) - 1, 0))
        sentence = str(doc.sections[index].get("heading") or "") if doc.sections else ""
        return [Finding(index, sentence, "table_missing",
                        f"템플릿이 정한 표(열: {' · '.join(columns)})가 없다. 확인 필요.", rank=4,
                        auto=False)], {}

    return required_table


def structure_checks(process: Any) -> list[Check]:
    """서식 structure checks: section order (unless outline fixed) and required tables."""
    structure = process.structure
    out: list[Check] = []
    if structure.sections and not process.fixed_outline:
        out.append(_section_order(tuple(structure.sections)))
    out += [_required_table(t) for t in structure.tables]
    return out


JUDGED_CHECKS: dict[str, Callable[[Complete, str, str], Check]] = {
    "judge-owners": lambda complete, judge, api_key: judge_owners(complete, judge, api_key),
    "judge-bindings": lambda complete, judge, api_key: judge_bindings(complete, judge, api_key),
    "judge-repeats": lambda complete, judge, api_key: judge_repeats(complete, judge, api_key),
}


def model_checks(pre: Prepass | None, *, complete: Complete | None, judge: str,
                 api_key: str) -> list[Check]:
    """Judged checks (E5) from pipeline settings, then 검토 규칙; findings shown, never rewritten."""
    if pre is None or complete is None or not judge:
        return []
    out = [JUDGED_CHECKS[name](complete, judge, api_key) for name in pre.settings.judged]
    if pre.settings.rules:
        out.append(judge_rules(pre.settings.rules, complete, judge, api_key))
    return out
