"""Undecided cells and what may fill them."""

from __future__ import annotations

import asyncio
import json
import re

from app.core import logs
from app.services import research
from app.services.report.calls import _complete
from app.services.report.common import log
from app.services.report.markup import _cells, _table_rows

_UNDECIDED = re.compile(r"^\s*(?:\(미정\)|미정|TBD|-|—|\[[가-힣][가-힣 ·]{0,9}\])\s*$")


def fill_undecided_cells(sections: list[dict]) -> list[dict]:
    """Placeholder assumption takes the figure from another table, matched by first cell."""
    decided: dict[str, str] = {}
    unit = re.compile(r"\d.{0,300}(?:원|만|억|조|%|명|박스|회|개월|건)")
    for sec in sections:
        for label, value, _, _ in _table_rows(str(sec.get("content") or "")):
            if _UNDECIDED.match(value) or not re.search(r"\d", value):
                continue
            # value with unit beats a bare one
            if label not in decided or (unit.search(value) and not unit.search(decided[label])):
                decided[label] = value
    out = []
    for sec in sections:
        lines = str(sec.get("content") or "").split("\n")
        changed = False
        for label, value, i, cells in list(_table_rows("\n".join(lines))):
            if _UNDECIDED.match(value) and label in decided:
                cells[1] = decided[label]
                lines[i] = "| " + " | ".join(cells) + " |"
                changed = True
        out.append({**sec, "content": "\n".join(lines)} if changed else sec)
    return out


_GAP = re.compile(
    r"명시\s?(?:없|되지)|확인\s?필요|자료\s?(?:없|에\s?없)|정보\s?없|공개\s?(?:안|되지)|미정|미확인"
    r"|^\s{0,16}\[[가-힣][가-힣 ·]{0,9}\]\s{0,16}$|^\s{0,16}[-—]\s{0,16}$|^\s{0,16}\(?\s{0,8}N/?A\s{0,8}\)?\s{0,16}$",
    re.I,
)
_GAPS_PER_REPORT = 4

_GAP_PROMPT = """Find 「{header}」 of 「{label}」 in the web material below and write it as one line
(60 characters or fewer) for a single table cell.

Check first:
- Same target: is the material about that very company, product or industry, 「{label}」 (a similar other industry or company is not)?
- Same measure: does the material's value match 「{header}」 in definition, unit and period (a website bounce rate is not a subscription churn rate)?
Write a value only when both hold, and copy the passage of the material's text it came from verbatim, unchanged.
Write the value in Korean.

Answer with one JSON object only:
{{"same_target": true, "same_measure": true, "value": "칸에 들어갈 한 줄 [n]", "quote": "자료 구절"}}
둘 중 하나라도 아니면 {{"same_target": false, "same_measure": false, "value": "", "quote": ""}}

{context}"""
#: business's own assumptions: never filled from the web
_OWN_ASSUMPTION = re.compile(
    r"원가|비용|가격|판매가|단가|이탈률|해지율|유지율|전환율|CAC|LTV|매출|이익|예산|고정비|변동비|"
    r"마진|공헌|성장률|점유율|규모|목표|구독료|객단가"
)


def table_gaps(sections: list[dict]) -> list[tuple[int, int, int, str, str]]:
    """Open comparison cells, at most one per row."""
    found: list[tuple[int, int, int, str, str]] = []
    rule = re.compile(r"^\s{0,16}\|?\s{0,16}:?-{2}")
    for si, sec in enumerate(sections):
        lines = str(sec.get("content") or "").split("\n")
        for i in range(len(lines) - 1):
            if not (lines[i].lstrip().startswith("|") and rule.match(lines[i + 1])):
                continue
            header = [c.strip(" *") for c in _cells(lines[i])]
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                cells = [c.strip() for c in _cells(lines[j])]
                for col in range(1, min(len(cells), len(header))):
                    if _GAP.search(cells[col]) and header[col]:
                        label = re.sub(r"\[\d{1,3}\]|\*", "", cells[0]).strip()
                        found.append((si, j, col, label, header[col]))
                        break
                j += 1
    return found


async def fill_gaps_from_search(
    sections: list[dict], sources: list[dict], *, model: str, api_key: str
) -> tuple[list[dict], dict]:
    """Open comparison cells searched individually and filled; unsettled ones kept."""
    spent = {"inputTokens": 0, "outputTokens": 0}
    gaps = [g for g in table_gaps(sections)
            if not _OWN_ASSUMPTION.search(f"{g[3]} {g[4]}")][:_GAPS_PER_REPORT]
    if not gaps:
        return sections, spent

    async def look(label: str, header: str):
        findings = await research.run(f"{label} {header}", model=model, api_key=api_key,
                                      max_sources=2)
        if not findings.sources or "본문 발췌" not in findings.context:
            return None, findings, {}
        text, used = await _complete(
            model,
            [{"role": "user", "content": _GAP_PROMPT.format(
                label=label, header=header, context=findings.context[:12000])}],
            api_key,
            max_tokens=400,
        )
        start, end = text.find("{"), text.rfind("}")
        try:
            judged = json.loads(text[start:end + 1]) if start >= 0 else {}
        except json.JSONDecodeError:
            judged = {}
        value = str(judged.get("value") or "").strip()
        quote = re.sub(r"\s+", "", str(judged.get("quote") or ""))
        page = re.sub(r"\s+", "", findings.context)
        # same measure, words and numbers on the page
        numbers = re.findall(r"\d[\d,.]*", re.sub(r"\[\d{1,3}\]", "", value))
        if (judged.get("same_target") is not True or judged.get("same_measure") is not True
                or len(quote) < 6 or quote not in page
                or any(n.replace(",", "") not in quote.replace(",", "") for n in numbers)):
            return None, findings, used
        return value, findings, used

    looked = await asyncio.gather(*(look(g[3], g[4]) for g in gaps), return_exceptions=True)
    out = [dict(sec) for sec in sections]
    for (si, li, col, label, header), result in zip(gaps, looked, strict=True):
        if isinstance(result, BaseException):
            log.info("gap search for %r failed: %s", logs.safe(label), logs.safe(result))
            continue
        answer, findings, used = result
        spent["inputTokens"] += int(findings.usage.get("inputTokens", 0)) + int(
            used.get("inputTokens", 0) if used else 0)
        spent["outputTokens"] += int(findings.usage.get("outputTokens", 0)) + int(
            used.get("outputTokens", 0) if used else 0)
        if (not answer or answer.startswith("없음") or _GAP.search(answer) or len(answer) > 160
                or not re.search(r"\[\d{1,2}\]", answer)):
            continue
        renumber: dict[str, str] = {}
        for src in findings.sources:
            if f"[{src['ordinal']}]" in answer:
                ordinal = len(sources) + 1
                sources.append({**src, "ordinal": ordinal})
                renumber[str(src["ordinal"])] = str(ordinal)
        if not renumber:
            continue
        answer = re.sub(
            r"\[(\d{1,2})\]", lambda m, mapped=renumber: f"[{mapped.get(m.group(1), '')}]", answer
        )
        answer = re.sub(r"\[\]", "", answer).replace("|", "/").strip()
        lines = str(out[si].get("content") or "").split("\n")
        cells = [c.strip() for c in _cells(lines[li])]
        cells[col] = answer
        lines[li] = "| " + " | ".join(cells) + " |"
        out[si]["content"] = "\n".join(lines)
        log.info("filled %r / %r from a second search", logs.safe(label), logs.safe(header))
    return out, spent
