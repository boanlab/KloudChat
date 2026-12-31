"""Tables, words and patterns the checks share."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

log = logging.getLogger(__package__)

#: steps, checks and amendments per 진행 과정 설정 (`process_settings.py`), on `Prepass.process`

_PRICE_LINE = re.compile(
    r"(?:단가|MM|M/M|견적|월\s{0,2}단가|×|x\s{0,2}\d|\d\s{0,2}(?:명|대|개|식|회|개월|부|권)\s{0,4}[×x*])"
    r"[^\n]{0,80}?\d[\d,]{2,15}\s{0,2}(?:만\s{0,2})?원"
    r"|\d[\d,]{2,15}\s{0,2}(?:만\s{0,2})?원[^\n]{0,40}?(?:부가세|VAT)",
    re.I,
)


def price_line(line: str) -> bool:
    """Whether a line prices something: 「PM 1명 5MM(월 7,000,000원)」."""
    return bool(_PRICE_LINE.search(line or ""))


_WEIGHTS = re.compile(
    r"가중치|중요도|배점|비중\s{0,2}\d|\d{1,3}\s{0,2}[:·/]\s{0,2}\d{1,3}\s{0,2}[:·/]\s{0,2}\d{1,3}"
    # 3+ criteria with bare numbers: 「비용 50, 모바일 앱 30, HR 연동 20」
    r"|(?:[가-힣A-Za-z][가-힣A-Za-z ]{0,10}\s\d{1,3}(?:점|%)?\s{0,2}[,，]\s{0,2}){2,6}"
    r"[가-힣A-Za-z][가-힣A-Za-z ]{0,10}\s\d{1,3}(?:점|%)?(?!\d)")
_FULL_DATE = re.compile(
    r"(20\d{2})\s{0,2}(?:[-./]|년)\s{0,2}(\d{1,2})\s{0,2}(?:[-./]|월)\s{0,2}(\d{1,2})"
)
_MEETING = re.compile(r"회의|미팅|모임|위원회|간담회|녹음|전사|\b(?:[Mm]eeting|[Ss]ync)\b")
_VALIDITY = re.compile(r"(?:견적\s{0,2})?유효\s{0,2}기간\s{0,2}(?:은|는|:|：)?\s{0,2}([^\n,.;]{2,30})")
_TABLE_RULE = re.compile(r"^\s{0,8}\|?\s{0,8}:?-{2,}")


# ── tables ──


@dataclass(slots=True)
class Table:
    section: int
    header: list[str]
    rows: list[tuple[str, list[str]]]
    above: str = ""


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def tables(sections: list[dict]) -> list[Table]:
    found: list[Table] = []
    for index, sec in enumerate(sections):
        lines = str(sec.get("content") or "").split("\n")
        i = 0
        while i < len(lines) - 1:
            if lines[i].lstrip().startswith("|") and _TABLE_RULE.match(lines[i + 1]):
                header = cells(lines[i])
                rows = []
                j = i + 2
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    if j + 1 < len(lines) and _TABLE_RULE.match(lines[j + 1]):
                        # a header and rule glued on: the next table
                        break
                    rows.append((lines[j], cells(lines[j])))
                    j += 1
                above = next((ln for ln in reversed(lines[max(0, i - 3):i]) if ln.strip()), "")
                found.append(Table(index, header, rows, above))
                i = j
                continue
            i += 1
    return found


def _column(header: list[str], pattern: str) -> int | None:
    rx = re.compile(pattern)
    return next((k for k, h in enumerate(header) if rx.search(h)), None)


def _owner_due(header: list[str], due: str = r"기한|마감|완료일|due") -> tuple[int | None, int | None]:
    """Owner and due columns; one combined 「담당·기한」 column is neither."""
    owner, when = _column(header, r"담당|책임|owner"), _column(header, due)
    return (None, None) if owner is not None and owner == when else (owner, when)


def _words(text: str) -> set[str]:
    """2+ char words, particles trimmed: what binds a row to a line."""
    out = set()
    for word in re.findall(r"[가-힣A-Za-z0-9○]{2,20}", text or ""):
        word = re.sub(r"(?:까지|에서|으로|에게|님이|님은|님|이가|은|는|이|가|을|를|의|에|로|과|와|도)$", "", word)
        if len(word) >= 2 and not word.isdigit():
            out.add(word)
    return out
_REQ_ID = re.compile(r"\b[A-Z]{2,4}-\d{2,3}\b")
