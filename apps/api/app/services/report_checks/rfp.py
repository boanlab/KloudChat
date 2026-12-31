"""Terms of an RFP."""

from __future__ import annotations

import datetime as dt
import re

from app.services import placeholders
from app.services.report_checks.common import _FULL_DATE, tables
from app.services.report_checks.dates import _lead_verdict
from app.services.report_checks.pages import _BODY_PAGES
from app.services.verify import Doc, Finding


def _lead_block(lead: dict) -> str:
    rows = lead.get("items") or []
    if not rows:
        return ""
    lines = []
    for r in rows[:30]:
        label = f"{r['label']}: " if r.get("label") else ""
        where = f" — 출처: 「{r['source_line'][:120]}」"
        if r["status"] != "ok":
            lines.append(f"- {label}「{r['text']}」 → could not be resolved ({r['reason']}): do not guess "
                         f"a date; keep the original wording{where}")
            continue
        verdict = _lead_verdict(r)
        lines.append(f"- {label}「{r['text']}」 → {r['shown']} ({r['anchor']} {r['start']} + "
                     f"{r['n']}{r['unit']})" + (f" · {verdict}" if verdict else "") + where)
    deadline = (f"\nThe deadline is the material's 「{lead['deadline_line'][:120]}」. Use the within/over "
                f"verdicts above as they are."
                if lead.get("deadline") else "")
    return (
        "# 확정 날짜(코드 계산 — 기준 날짜 + 기간)\nThe code turned periods such as the material's "
        "「발주 후 n주」 into dates by adding them to the base date the material states. For completion "
        "and delivery dates use the dates below as they are; do not recalculate.\n"
        + "\n".join(lines) + deadline
    )


# ── proposal: RFP terms ──

_CLIENT_LABEL = re.compile(
    r"(?:발주\s{0,2}기관|수요\s{0,2}기관|발주처|고객사|기관명|수\s{0,2}신)\s{0,2}[:：]\s{0,2}([^\n,|·「『(\[]{2,40})")
#: 「[RFP 발췌 — 한빛물류(주) 「…」]」, 「[미팅 메모 — 그린텍스타일(주) 인사팀, …]」
_CLIENT_HEAD = re.compile(
    r"^\s{0,4}\[?\s{0,2}(?:RFP|제안\s{0,2}요청서|미팅\s{0,2}메모|고객\s{0,2}메일|과업\s{0,2}지시서|공고)[^\n—–\]]{0,20}[—–-]\s{0,2}"
    r"([^\n「『,\]]{2,40}?)\s{0,2}(?:[「『,\]]|$)", re.M)
#: RFP PDF page header: 「제안요청서  |  한국농식품정보원  |  2026」
_CLIENT_RUNNING = re.compile(r"^\s{0,4}(?:제안\s{0,2}요청서|RFP)\s{0,3}\|\s{0,3}([^|\n]{2,30}?)\s{0,3}\|")
_OURS_LINE = re.compile(r"우리\s{0,2}회사|제안사|당사|실적")
_PERIOD_LINE = re.compile(r"(?:사업|용역|수행|계약|과업)\s{0,2}기간[^\n]{0,100}")
_MONTHS = re.compile(r"(\d{1,2})\s{0,2}개월")


def _client_key(name: str) -> str:
    """Client name for comparison: 「(주)」, 「주식회사」, 「(가상)」, spaces stripped."""
    name = re.sub(r"\(\s{0,2}(?:주|가상|사|재|유)\s{0,2}\)|주식회사|㈜", "", name or "")
    return re.sub(r"[\s\"'“”‘’]+", "", name).strip(" -·:")


def rfp_terms(material: str, request: str) -> dict | None:
    """RFP's client names, period end (or months) and body page limit."""
    text = f"{request}\n{material}"
    clients: list[str] = []
    for line in text.splitlines():
        if _OURS_LINE.search(line[:20]):
            continue
        for m in (*_CLIENT_LABEL.finditer(line), *_CLIENT_HEAD.finditer(line),
                  *_CLIENT_RUNNING.finditer(line)):
            name = m.group(1).strip(" -·:")
            if (2 <= len(_client_key(name)) <= 30 and re.match(r"[가-힣A-Za-z(㈜]", name)
                    and not re.search(r"\d{2,4}\s{0,2}[-./년]", name)):
                clients.append(name)
    end, months, period_line = None, None, ""
    for m in _PERIOD_LINE.finditer(text):
        line = m.group(0)
        tilde = re.search(r"[~∼〜]", line)
        after = list(_FULL_DATE.finditer(line, tilde.end())) if tilde else []
        if after:
            try:
                end = dt.date(int(after[0].group(1)), int(after[0].group(2)), int(after[0].group(3)))
            except ValueError:
                end = None
        if (n := _MONTHS.search(line)) and end is None:
            months = int(n.group(1))
        if end or months:
            period_line = line.strip()[:120]
            break
    pages = int(m.group(1)) if (m := _BODY_PAGES.search(text)) else None
    out = {"clients": list(dict.fromkeys(clients))[:4], "end": end.isoformat() if end else None,
           "months": months, "pages": pages, "period_line": period_line}
    return out if any(out[k] for k in ("clients", "end", "months", "pages")) else None


def client_head(block: dict | None, rfp: dict | None, text: str = "") -> tuple[dict | None, str]:
    """Head 고객사 vs RFP client: `(fixed block or None, problem or "")`; fixed only for a single client."""
    if not block or not rfp or not rfp.get("clients"):
        return None, ""
    fields = [list(f) for f in block.get("fields") or []]
    at = next((i for i, f in enumerate(fields) if f and f[0] == "고객사"), None)
    if at is None:
        return None, ""
    written = str(fields[at][1] or "").strip()
    ours = next((str(f[1] or "") for f in fields if f and f[0] == "제안사"), "")
    keys = [_client_key(c) for c in rfp["clients"]]
    mine = _client_key(written)
    if mine and mine != _client_key(ours) and (
            any(mine in k or k in mine for k in keys if k) or mine in _client_key(text)):
        return None, ""
    unwritten = written in ("", "(기입)") or placeholders.is_blank(written)
    if unwritten and len(rfp["clients"]) > 1:
        return None, ""
    problem = (f"표지의 고객사 「{written}」가 RFP의 고객사({', '.join(rfp['clients'][:3])})와 다르다"
               if not unwritten else "표지에 고객사가 비었다")
    if len(set(keys)) == 1:
        fields[at][1] = rfp["clients"][0]
        return {**block, "fields": fields}, problem
    return None, problem


_SCHEDULE_HEADING = re.compile(r"일정|추진|수행\s{0,2}(?:계획|방안)|사업\s{0,2}관리|마일스톤")
_SCHEDULE_HEADER = re.compile(r"일정|기간|일자|완료|마감|시기|착수|종료")
_AFTER_PROJECT = re.compile(r"유지\s{0,2}보수|하자|보증|무상|사후|운영\s{0,2}지원")
_YEAR_MONTH = re.compile(r"(20\d{2})\s{0,2}년\s{0,2}(\d{1,2})\s{0,2}월(?!\s{0,2}\d)|(20\d{2})[.-](\d{2})(?![.\-\d])")
_MONTH_INDEX = re.compile(r"(?<![A-Za-z0-9])M\s{0,1}\+?\s{0,1}(\d{1,2})(?!\d)|(\d{1,2})\s{0,2}개월\s{0,2}(?:차|째)")


def _schedule_over(line: str, rfp: dict) -> str:
    """Why a schedule line exceeds the RFP period, or ""."""
    if _AFTER_PROJECT.search(line):
        return ""
    if end := rfp.get("end"):
        limit = dt.date.fromisoformat(end)
        for m in _FULL_DATE.finditer(line):
            try:
                day = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
            if day > limit:
                return f"{day.isoformat()}이 사업 종료일 {end}보다 늦다"
        for m in _YEAR_MONTH.finditer(line):
            year, month = int(m.group(1) or m.group(3)), int(m.group(2) or m.group(4))
            if 1 <= month <= 12 and (year, month) > (limit.year, limit.month):
                return f"{year}년 {month}월이 사업 종료({end})보다 늦다"
    if months := rfp.get("months"):
        for m in _MONTH_INDEX.finditer(line):
            index = int(m.group(1) or m.group(2))
            if index > months:
                return f"{index}개월 차가 사업 기간 {months}개월을 넘는다"
    return ""


async def proposal_schedule(doc: Doc, rfp: dict | None) -> tuple[list[Finding], dict]:
    """Schedule lines ending after the RFP period."""
    found: list[Finding] = []
    if not rfp or not (rfp.get("end") or rfp.get("months")):
        return found, {}
    seen: set[tuple[int, str]] = set()
    lines: list[tuple[int, str]] = []
    for index, sec in enumerate(doc.sections):
        if _SCHEDULE_HEADING.search(str(sec.get("heading") or "")):
            fenced = False
            for ln in str(sec.get("content") or "").split("\n"):
                if ln.lstrip().startswith(("```", "~~~")):
                    fenced = not fenced
                    continue
                # image data URI matches the month pattern (「M6」); unrepairable
                if fenced or not ln.strip() or ln.lstrip().startswith("![") or "data:image" in ln:
                    continue
                lines.append((index, ln))
    period = rfp.get("period_line") or ""
    bound = (f"사업 종료일 {rfp['end']}" if rfp.get("end")
             else f"사업 기간 {rfp['months']}개월(1개월 차~{rfp['months']}개월 차)")
    for table in tables(doc.sections):
        if _SCHEDULE_HEADER.search(" ".join(table.header)):
            lines.extend((table.section, line) for line, _ in table.rows)
    for index, line in lines:
        if (index, line) in seen:
            continue
        seen.add((index, line))
        if why := _schedule_over(line, rfp):
            found.append(Finding(
                index, line.strip() if not line.lstrip().startswith("|") else line, "schedule_over",
                f"일정이 RFP 사업 기간을 넘는다: {why}. 이 줄의 모든 날짜·기간을 {bound} 안으로 "
                "옮겨라(마지막 단계가 종료일을 넘지 않게 앞 단계를 당긴다). 사업 기간 뒤의 일은 "
                "「하자보수」·「사후 지원」으로 적고, 자료에 없는 날짜는 「협의」로 둔다.",
                evidence=f"RFP 사업 기간: {period} — {bound}", rank=1,
                still=lambda s, r=rfp: bool(_schedule_over(s, r))))
    return found, {}
