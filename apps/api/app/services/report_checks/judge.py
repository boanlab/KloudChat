"""One judge call per document: shown, not rewritten."""

from __future__ import annotations

import asyncio
import re

from app.core import logs
from app.services.report_checks.calls import Complete, _json
from app.services.report_checks.common import _column, log, tables
from app.services.report_checks.minutes import _ACTION_HEADING, _list_row_values
from app.services.verify import Check, Doc, Finding, model_check

# ── judge (large self-hosted model): one call per document, shown not rewritten ──

JUDGE_TIMEOUT = 60.0

_OWNER_PROMPT = """Below are the meeting material and the action items of the minutes. Among the items whose owner the material
changed (○○ 대신 △△, changed by mail) or newly assigned, pick only the rows where the minutes do not give the final owner.
Do not pick a row the material gives no grounds for.

Material:
{material}

Action items (one row per line):
{rows}

Answer with one JSON object only: {{"items": [{{"row": "행을 그대로", "final_owner": "자료의 최종 담당", "why": "자료 근거 한 줄"}}]}}"""

_BINDING_PROMPT = """Below are the material and the document's sentences with numbers. Pick only the sentences where the number
belongs to a different target in the material (another alternative, item, scenario or period) and the document attached it to
the wrong one. Do not pick calculated values or numbers not in the material.

Material:
{material}

Document sentences (one per line):
{lines}

Answer with one JSON object only: {{"items": [{{"sentence": "문장을 그대로", "number": "숫자", "belongs_to": "자료에서 그 숫자의 대상", "why": "한 줄"}}]}}"""

_REPEAT_PROMPT = """Below is one applicant's {what}. Pick only the sentences that repeat the same situation, action or result
of the same experience in two or more places. Do not pick them when they are different aspects of the same experience
(a one-line motive and the detailed process).

{text}

Answer with one JSON object only: {{"items": [{{"sentence": "뒤에 나온 문장을 그대로", "repeats": "앞에 나온 같은 내용", "why": "한 줄"}}]}}"""


async def judge_json(complete: Complete, model: str, api_key: str, prompt: str,
                     max_tokens: int = 1200) -> tuple[list[dict], dict]:
    """Judge `items`; [] on failure, timeout or bad shape."""
    try:
        text, spent = await asyncio.wait_for(
            complete(model, [{"role": "user", "content": prompt}], api_key, max_tokens),
            JUDGE_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 — a judge that cannot answer finds nothing
        log.info("judge call failed: %s", logs.safe(repr(exc)))
        return [], {}
    items = _json(text).get("items")
    return [i for i in items if isinstance(i, dict)][:12] if isinstance(items, list) else [], spent


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _place(sections: list[dict], quoted: str) -> tuple[int, str] | None:
    """Section and line a judge quoted."""
    want = _flat(quoted).strip("「」\"' ")
    if len(want) < 6:
        return None
    for index, sec in enumerate(sections):
        for line in str(sec.get("content") or "").split("\n"):
            flat = _flat(line)
            if want in flat or (len(flat) >= 6 and flat in want):
                return index, line if line.lstrip().startswith("|") else line.strip()
    return None


def _action_lines(sections: list[dict]) -> list[str]:
    rows = [line for t in tables(sections) if _column(t.header, r"담당|책임") is not None
            for line, _ in t.rows]
    for sec in sections:
        if _ACTION_HEADING.search(str(sec.get("heading") or "")):
            rows.extend(ln for ln in str(sec.get("content") or "").split("\n")
                        if _list_row_values(ln) is not None)
    return list(dict.fromkeys(rows))[:40]


def judge_owners(complete: Complete, judge: str, api_key: str) -> Check:
    @model_check
    async def owner_change(doc: Doc):
        rows = _action_lines(doc.sections)
        if not rows or not (doc.material or "").strip():
            return [], {}
        items, spent = await judge_json(complete, judge, api_key, _OWNER_PROMPT.format(
            material=doc.material[:8000], rows="\n".join(rows)))
        found = []
        for item in items:
            final = str(item.get("final_owner") or "").strip()
            where = _place(doc.sections, str(item.get("row") or ""))
            if not where or not final or final in where[1]:
                continue
            found.append(Finding(
                where[0], where[1], "owner_change",
                f"자료의 최종 담당은 「{final}」일 수 있다(판정: {str(item.get('why') or '')[:160]}). 확인 필요.",
                rank=2, auto=False, still=lambda s, f=final: f not in s))
        return found, spent

    return owner_change


_NUMBER_LINE = re.compile(r"\d[\d,.]{0,15}\s{0,2}(?:%|원|만|억|명|건|개월|분|시간|점|대|개)")


def judge_bindings(complete: Complete, judge: str, api_key: str) -> Check:
    @model_check
    async def number_binding(doc: Doc):
        lines = [ln.strip() for sec in doc.sections for ln in str(sec.get("content") or "").split("\n")
                 if _NUMBER_LINE.search(ln)]
        if not lines or not (doc.material or "").strip():
            return [], {}
        items, spent = await judge_json(complete, judge, api_key, _BINDING_PROMPT.format(
            material=doc.material[:8000], lines="\n".join(dict.fromkeys(lines))[:6000]))
        found = []
        for item in items:
            where = _place(doc.sections, str(item.get("sentence") or ""))
            number = str(item.get("number") or "").strip()
            if not where or not number:
                continue
            found.append(Finding(
                where[0], where[1], "number_binding",
                f"「{number}」은 자료에서 「{str(item.get('belongs_to') or '')[:60]}」의 값일 수 있다"
                f"({str(item.get('why') or '')[:160]}). 확인 필요.", rank=2, auto=False))
        return found, spent

    return number_binding


def judge_repeats(complete: Complete, judge: str, api_key: str) -> Check:
    @model_check
    async def experience_repeat(doc: Doc):
        text = "\n\n".join(f"## {s.get('heading') or ''}\n{s.get('content') or ''}" for s in doc.sections)
        if len(text) < 200:
            return [], {}
        items, spent = await judge_json(complete, judge, api_key, _REPEAT_PROMPT.format(
            what="경력기술서", text=text[:10000]))
        found = []
        for item in items:
            if where := _place(doc.sections, str(item.get("sentence") or "")):
                found.append(Finding(
                    where[0], where[1], "experience_repeat",
                    f"같은 경험의 같은 내용이 되풀이된다: 「{str(item.get('repeats') or '')[:80]}」. 확인 필요.",
                    rank=3, auto=False))
        return found, spent

    return experience_repeat


_RULES_PROMPT = """Below is a document and the review rules its writer must follow. Pick only the sentences that break \
a rule. Copy each sentence exactly as written in the document. Do not pick a sentence the rules do not cover, and do \
not suggest rewrites.

Rules (numbered):
{rules}

Document:
{text}

Answer with one JSON object only: {{"items": [{{"sentence": "문장을 그대로", "rule": 1, "why": "어긋나는 이유 한 줄"}}]}}"""


def judge_rules(rules: tuple[str, ...] | list[str], complete: Complete, judge: str,
                api_key: str) -> Check:
    """User 검토 규칙 via one judge call; findings shown, never rewritten."""
    listed = list(rules)

    @model_check
    async def rule_review(doc: Doc):
        text = "\n\n".join(f"## {s.get('heading') or ''}\n{s.get('content') or ''}"
                            for s in doc.sections)
        if not listed or len(text.strip()) < 20:
            return [], {}
        items, spent = await judge_json(complete, judge, api_key, _RULES_PROMPT.format(
            rules="\n".join(f"{n}. {r}" for n, r in enumerate(listed, 1)), text=text[:12000]))
        found = []
        for item in items:
            where = _place(doc.sections, str(item.get("sentence") or ""))
            try:
                number = int(item.get("rule") or 0)
            except (TypeError, ValueError):
                number = 0
            if not where or not 1 <= number <= len(listed):
                continue
            found.append(Finding(
                where[0], where[1], "rule_broken",
                f"검토 규칙 {number}「{listed[number - 1][:80]}」에 어긋날 수 있다"
                f"({str(item.get('why') or '')[:160]}). 확인 필요.", rank=3, auto=False))
        return found, spent

    return rule_review
