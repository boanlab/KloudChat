"""Page counts and condensing to a limit."""

from __future__ import annotations

import asyncio
import math
import re
from typing import Any

from app.core import logs
from app.services.report_checks.calls import Complete
from app.services.report_checks.common import log
from app.services.report_checks.gaejo import _ATTACHMENT

_NUMBER_TOKEN = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\d.,])\d+(?:\.\d+)?")


def _tokens(text: str) -> list[float]:
    out = []
    for m in _NUMBER_TOKEN.finditer(text or ""):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            continue
    return out


def _whole(sections: list[dict]) -> str:
    return "\n".join(str(s.get("content") or "") for s in sections)
_PAGES_ASKED = re.compile(
    r"(?<!\d)(\d{1,2}|한|두|세)\s{0,2}(?:쪽|장|페이지|page)\s{0,3}(?:이내|이하|안으로|짜리|분량|으로|로|내외)"
)


def page_limit(process: Any, request: str, material: str = "") -> int | None:
    """Body page limit: user's, else RFP's (`page_limit_rfp`), else 서식's (`page_limit`)."""
    structure = process.structure
    m = _PAGES_ASKED.search(request or "")
    if m:
        word = m.group(1)
        return int(word) if word.isdigit() else {"한": 1, "두": 2, "세": 3}[word]
    if structure.page_limit_rfp and (rfp := _BODY_PAGES.search(f"{request}\n{material}")):
        return int(rfp.group(1))
    return structure.page_limit or None


def body_sections(sections: list[dict]) -> list[dict]:
    """Body as counted: everything before 붙임."""
    return [s for s in sections if not _ATTACHMENT.match(str(s.get("heading") or ""))]


async def page_count(
    title: str, sections: list[dict], title_block: dict | None, tokens: dict | None = None
) -> int | None:
    """Body pages in PDF export; None if unrenderable."""
    from app.services import report_export  # heavy: fonts and reportlab load on first use

    try:
        pdf = await asyncio.to_thread(
            report_export.pdf.to_pdf, title, body_sections(sections), tokens=tokens,
            title_block=title_block,
        )
    except Exception as exc:  # noqa: BLE001 — the count is a check, not the export
        log.info("page count render failed: %s", logs.safe(str(exc)))
        return None
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf)) or None


#: 개조식 closing 「끝.」 after the 붙임 list (시행규칙 제4조제5항)
_CLOSING_LINE = re.compile(r"(?:^|\s)끝\.[ \t\u00a0]{0,8}$", re.M)


async def body_pages(
    title: str,
    sections: list[dict],
    title_block: dict | None,
    tokens: dict | None = None,
    page_settings: dict | None = None,
) -> tuple[int | None, int | None]:
    """`(hwpx, pdf)` pages of a 개조식 body through 붙임 and 「끝.」, as exported; None if unrenderable."""
    from app.services import report_export

    def measure() -> tuple[int, int]:
        pdf = report_export.pdf.to_pdf(title, sections, tokens=tokens, page_settings=page_settings,
                                   title_block=title_block)
        _, hwpx = report_export.pages.hwpx_pages(title, sections, tokens=tokens,
                                           page_settings=page_settings, title_block=title_block,
                                           until=_CLOSING_LINE)
        return hwpx, report_export.pages.pdf_pages(pdf, _CLOSING_LINE)[1]

    try:
        hwpx, pdf = await asyncio.to_thread(measure)
    except Exception as exc:  # noqa: BLE001 — the count is a check, not the export
        log.info("body page count render failed: %s", logs.safe(str(exc)))
        return None, None
    return hwpx or None, pdf or None


_CONDENSE_PROMPT = """Below is the 「{heading}」 section of a 개조식 report. The report body is now {pages} pages and must fit in {limit}.
This section is now {lines} lines ({chars:,} characters). Rewrite it in {target} lines or fewer (cut about {cut} lines).

Rules:
- Cut history, background and detailed explanation first; keep decision requests, legal obligations, budget shortfalls and deadlines.
- Do not change numbers. Numbers in the items you keep stay exactly as in the original.
- The detailed tables have already been moved to 「붙임」. Do not write the tables again; point to the details you cut with one last line 「※ 세부는 붙임」.
- If there is a leading ```callout block (the two 핵심 lines), keep it as it is.
- Keep the 개조식 form (lists with □ ○ - ㆍ depth). Do not write the section heading.

Section:
{content}"""

CONDENSE_ROUNDS = 2


def _lines(text: str) -> int:
    return sum(1 for ln in (text or "").split("\n") if ln.strip())


def _tables_to_attachment(sections: list[dict]) -> list[dict]:
    """Move body pipe tables and captions to 붙임 (created if missing), leaving pointers."""
    out = [dict(s) for s in sections]
    moved: list[str] = []
    for sec in out:
        if _ATTACHMENT.match(str(sec.get("heading") or "")):
            continue
        kept: list[str] = []
        lines = str(sec.get("content") or "").split("\n")
        i, fenced = 0, False
        while i < len(lines):
            line = lines[i]
            if line.lstrip().startswith("```"):
                fenced = not fenced
            if not fenced and line.lstrip().startswith("|"):
                caption = kept.pop() if kept and re.match(r"^\s{0,4}표\s{0,2}[:：]", kept[-1]) else ""
                j = i
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    j += 1
                moved.append("\n".join(x for x in (caption, *lines[i:j]) if x))
                kept.append(f"※ 세부 표는 붙임 {len(moved)}")
                i = j
                continue
            kept.append(line)
            i += 1
        sec["content"] = "\n".join(kept)
    if not moved:
        return [dict(s) for s in sections]
    where = next((k for k, s in enumerate(out) if _ATTACHMENT.match(str(s.get("heading") or ""))), None)
    tables = "\n\n".join(f"붙임 {n}.\n{t}" for n, t in enumerate(moved, 1))
    if where is None:
        out.append({"id": f"att_{len(out)}", "heading": "붙임", "content": tables,
                    "format": "markdown", "status": "done"})
    else:
        body = str(out[where].get("content") or "").rstrip()
        out[where]["content"] = f"{body}\n\n{tables}".strip()
    return out


async def condense(sections: list[dict], *, pages: int, limit: int, complete: Complete,
                   model: str, api_key: str, usage: dict | None = None) -> list[dict]:
    """One condensing round; rewrites that drop a number are discarded."""
    out = _tables_to_attachment(sections)
    body = [i for i, s in enumerate(out) if not _ATTACHMENT.match(str(s.get("heading") or ""))]
    total = sum(_lines(str(out[i].get("content") or "")) for i in body) or 1
    keep = max(1.0, total * limit / max(pages, 1) * 0.9)

    targets = [i for i in body if len(str(out[i].get("content") or "")) > 120]

    async def one(index: int):
        sec = out[index]
        content = str(sec.get("content") or "")
        lines = _lines(content)
        target = max(2, math.floor(lines * keep / total))
        return await complete(model, [{"role": "user", "content": _CONDENSE_PROMPT.format(
            heading=sec.get("heading") or "", pages=pages, limit=limit, lines=lines,
            chars=len(content), target=target, cut=max(1, lines - target),
            content=content)}], api_key, min(4000, len(content) + 400))

    replies = await asyncio.gather(*(one(i) for i in targets), return_exceptions=True)
    for index, reply in zip(targets, replies, strict=True):
        if isinstance(reply, BaseException):
            continue
        text, spent = reply
        for key in ("inputTokens", "outputTokens"):
            if usage is not None:
                usage[key] = usage.get(key, 0) + int((spent or {}).get(key, 0))
        before = str(out[index].get("content") or "")
        after = (text or "").strip()
        kept = set(_tokens(after)) >= {n for n in _tokens(before) if n >= 10}
        if after and len(after) < len(before) and kept:
            out[index]["content"] = after
    whole = set(_tokens(_whole(out)))
    if not {n for n in _tokens(_whole(sections)) if n >= 10} <= whole:
        return [dict(s) for s in sections]
    return out
_BODY_PAGES = re.compile(r"본문\s{0,3}(\d{1,3})\s{0,2}(?:쪽|페이지|매|page)\s{0,3}(?:이내|이하|까지)")
