"""People and person-months."""

from __future__ import annotations

import re

from app.services import units
from app.services.report_checks.common import _column, cells, tables
from app.services.verify import Doc, Finding

# ── staffing: people vs MM ──

#: 「AI 엔지니어 1명 3.0MM」, 「퍼블리셔 2명 각 4MM」
_STAFF_LINE = re.compile(
    r"([A-Za-z가-힣][A-Za-z가-힣 ]{0,20}?)\s{0,2}(\d{1,3})\s{0,2}명\s{0,3}(?:[,·×x*]\s{0,2})?(?:각\s{0,2})?"
    r"(\d{1,3}(?:\.\d{1,2})?)\s{0,2}(?:MM|M/M|맨먼스)", re.I)


def staffing(material: str, quote_input: dict | None = None) -> dict[str, dict]:
    """Per-role headcount and MM from material (code, then quote-calc): `{role: {"people", "mm"}}`."""
    out: dict[str, dict] = {}
    for m in _STAFF_LINE.finditer(material or ""):
        role = re.sub(r"^(?:[-*·•]\s{0,2}|및\s|그리고\s)", "", m.group(1).strip()).strip()
        if len(role) >= 2:
            out.setdefault(role, {"people": float(m.group(2)), "mm": float(m.group(3))})
    for item in (quote_input or {}).get("items") or []:
        name = str(item.get("name") or "").strip() if isinstance(item, dict) else ""
        if not name or item.get("mm") is None or name in out:
            continue
        try:
            people = float(item["people"]) if item.get("people") is not None else None
            out[name] = {"people": people, "mm": float(item["mm"])}
        except (TypeError, ValueError):
            continue
    return out


def _headcount_problem(role: str, said: float, row: dict) -> str:
    people, mm = row.get("people"), row.get("mm")
    if people is not None and abs(said - people) > 1e-9:
        return (f"「{role} {said:g}명」: 자료는 {role} {people:g}명"
                + (f" × {mm:g}MM" if mm is not None else "") + "이다. 인원은 자료의 사람 수로, "
                "투입량은 MM으로 따로 써라(MM을 인원으로 쓰지 않는다)")
    if people is None and (said != int(said) or (mm is not None and abs(said - mm) < 1e-9
                                                    and said != 1)):
        return (f"「{role} {said:g}명」은 투입량 {mm:g}MM을 인원으로 옮긴 것이다. 자료가 인원을 "
                "밝히지 않으면 인원은 쓰지 말고 MM만 쓴다")
    return ""


def _said_headcounts(text: str, roles: dict[str, dict]) -> list[tuple[str, float]]:
    found = []
    for role in roles:
        for m in re.finditer(re.escape(role) + r"\s{0,2}(?:\(|은|는|이|가)?\s{0,2}(\d{1,3}(?:\.\d{1,2})?)"
                             r"\s{0,2}명(?!분)", text):
            found.append((role, float(m.group(1))))
    return found


async def staff_counts(doc: Doc, roles: dict[str, dict]) -> tuple[list[Finding], dict]:
    """Headcount written as MM (「3명(3.0MM)」 where plan is 1명 × 3.0MM)."""
    found: list[Finding] = []
    for index, sec in enumerate(doc.sections):
        content = str(sec.get("content") or "")
        for table in tables([{"content": content}]):
            people_col = _column(table.header, r"인원|인력\s{0,2}수|명수")
            if people_col is None:
                continue
            for line, row in table.rows:
                role = next((r for r in roles if row and r in row[0]), None)
                cell = row[people_col] if role and people_col < len(row) else ""
                m = re.match(r"\s{0,2}(\d{1,3}(?:\.\d{1,2})?)\s{0,2}명?\s{0,2}$", cell)
                if role and m and (why := _headcount_problem(role, float(m.group(1)), roles[role])):
                    found.append(Finding(index, line, "staff_headcount", why + ".", rank=1,
                                         still=lambda s, r=role, c=people_col: _row_off(s, r, c, roles)))
        for raw in content.split("\n"):
            if raw.lstrip().startswith(("|", "#", "```", "!")):
                continue
            for sentence in units.SENTENCE_BREAK.split(raw):
                whys = [w for role, n in _said_headcounts(sentence, roles)
                        if (w := _headcount_problem(role, n, roles[role]))]
                if whys:
                    found.append(Finding(
                        index, sentence.strip(), "staff_headcount", " ".join(whys) + ".", rank=1,
                        still=lambda s: any(_headcount_problem(r, n, roles[r])
                                            for r, n in _said_headcounts(s, roles))))
    return found, {}


def _row_off(line: str, role: str, column: int, roles: dict[str, dict]) -> bool:
    row = cells(line)
    cell = row[column] if column < len(row) else ""
    m = re.match(r"\s{0,2}(\d{1,3}(?:\.\d{1,2})?)\s{0,2}명?\s{0,2}$", cell)
    return bool(m and _headcount_problem(role, float(m.group(1)), roles[role]))
