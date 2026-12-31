"""Minutes: rows, owners, dues, sources."""

from __future__ import annotations

import re

from app.services import placeholders, stated_policy, units
from app.services.report_checks.common import (
    _TABLE_RULE,
    Table,
    _column,
    _owner_due,
    _words,
    cells,
    tables,
)
from app.services.report_checks.dates import _SPEAKER
from app.services.report_checks.gaejo import _LIST_LINE
from app.services.report_checks.minutes_head import _REPEAT_CELL, _cell_dates, bound_rows
from app.services.report_checks.quote import _grounded, _material_numbers
from app.services.verify import Doc, Finding

_DUE_CELL_OK = re.compile(
    r"^(?:\*\*)?\s{0,2}(?:20\d{2}[-./]\d{1,2}[-./]\d{1,2}\s{0,2}(?:\([월화수목금토일]\))?"
    r"|\d{1,2}\s{0,2}[/.]\s{0,2}\d{1,2}\s{0,2}(?:\([월화수목금토일]\))?"
    r"|\d{1,2}\s{0,2}월\s{0,2}\d{1,2}\s{0,2}일\s{0,2}(?:\([월화수목금토일]\))?"
    r"|미정|확인\s{0,2}필요|해당\s{0,2}없음|완료|-|—|\[[가-힣][가-힣 ·]{0,9}\]"
    r"|(?:매주|격주)\s{0,2}[월화수목금토일]요일(?:\s{0,2}\([^)]{0,30}\))?)\s{0,2}(?:\*\*)?$"
)
_RELATIVE_WORDS = re.compile(r"다음\s{0,2}주|이번\s{0,2}주|모레|내일|이번\s{0,2}달|\d\s{0,2}주\s{0,2}뒤|까지")


def date_matches(found: tuple[int | None, int, int], entry: dict) -> bool:
    year, month, day = found
    pool = [entry["date"], *entry.get("dates", [])]
    return any(int(p[5:7]) == month and int(p[8:10]) == day and (year is None or int(p[:4]) == year)
               for p in pool)


#: what an empty owner/deadline cell is told to hold: a value never invented, nor a bracket blank
EMPTY_OWNER = "담당 칸이 비었다 — 이름, 자료에 없으면 「미정」(표 아래 「확인 필요」 한 줄)"
EMPTY_DUE = "기한 칸이 비었다 — 날짜, 자료에 없으면 「미정」(표 아래 「확인 필요」 한 줄)"


async def minutes_rows(doc: Doc, dates: list[dict]) -> tuple[list[Finding], dict]:
    """Each action row: owner and due date (「미정」 + reason if none given or deferred), per date-calc."""
    found: list[Finding] = []
    bound = [d for d in dates if d.get("status") in ("ok", "repeat")]
    for table in tables(doc.sections):
        owner, due = _owner_due(table.header)
        if owner is None or due is None:
            continue
        note = _column(table.header, r"비고|사유|메모|원문")
        task = _task_column(table.header, (owner, due, note))
        for line, row in table.rows:
            if len(row) <= max(owner, due):
                continue
            who, when = row[owner].strip(" *"), row[due].strip(" *")
            problems: list[str] = []
            if not who:
                problems.append(EMPTY_OWNER)
            if not when:
                problems.append(EMPTY_DUE)
            elif not _DUE_CELL_OK.match(when):
                if _RELATIVE_WORDS.search(when) or len(when) > 16:
                    problems.append("기한 칸에는 값만 쓴다(날짜(요일)·미정·[기한])")
            if note is not None and len(row) > note and not row[note].strip(" -—*"):
                if "미정" in (who + when):
                    problems.append("「미정」이면 비고에 사유(회의에서 정하지 않음 등)를 적는다")
            if _stray_repeat(when, row[task] if task is not None and task < len(row) else "", bound):
                problems.append("반복 일정(「매주 …」)은 그 일을 말한 행의 기한에만 쓴다 — 이 행은 "
                                "자료가 이 일에 준 기한(날짜·미정·[기한])으로")
            others = " ".join(c for k, c in enumerate(row) if k != due)
            entries = bound_rows(others, bound)
            written = _cell_dates(when)
            evidence = ""
            if entries and written and not any(date_matches(w, e) for w in written for e in entries):
                shown = ", ".join(dict.fromkeys(e["shown"] for e in entries))
                problems.append(f"기한이 date-calc 해석값({shown})과 다르다")
                evidence = "\n".join(f"「{e['text']}」 → {e['shown']} (출처: {e['source_line'][:120]})"
                                     for e in entries[:3])
            if problems:
                found.append(Finding(
                    table.section, line, "minutes_row", "; ".join(problems) + ". 이 행만 고쳐라.",
                    evidence=evidence, rank=1,
                    still=lambda s, t=table, o=owner, d=due, n=note, b=bound, k=task:
                    _row_still_wrong(s, t, o, d, n, b, k)))
    return found, {}


#: a memo clause that gives someone a task or leaves one open: 「…하기로 함」, 「검토」
_ACTION_SAID = re.compile(r"기로|가져오|맡|담당|검토|예정|해야|필요|정하지|미정|추후|나중에|요청")
_UNOWNED = re.compile(r"^(?:미정|확인\s{0,2}필요|\[[가-힣 ·]{1,10}\])")
#: a memo's clauses: at stops and commas, after 「…함」「…됨」「…했음」 (not 「다음」「모임」)
_MEMO_CLAUSE = re.compile(r"[\n.,:;。]|(?<=[함됨])\s|(?<=[었았였했있없]음)\s")
UNASSIGNED_WHY = ("이 행의 할 일은 자료에서 누구에게도 맡겨지지 않았다(결정이나 안건일 뿐이다). "
                  "실행 항목 표에서 이 행을 빼라 — 결정이면 결정 사항에만 둔다.")


def unassigned_rows(sections: list[dict], material: str) -> list[tuple[int, str, list[str]]]:
    """(section, row, [task]) for action rows with no owner whose task no memo clause gives anyone
    or leaves open. A task sharing a word with a memo clause giving one of its people a task is
    that person's (the writer left the owner out); decision-table rows are no action rows."""
    from app.services import stated_days, stated_meeting

    clauses = [re.sub(r"\s+", "", c).lower() for c in _MEMO_CLAUSE.split(material or "")
               if _ACTION_SAID.search(c)]
    named = [c for c in clauses if stated_meeting._ASSIGNED.search(c)
             and any(n in c for n in stated_meeting.people(material))]
    out = []
    for table in tables(sections):
        owner, due = _owner_due(table.header)
        if owner is None or due is None or _DECIDED_TABLE.search(
                " ".join([*table.header, str(sections[table.section].get("heading") or "")])):
            continue
        task = _task_column(table.header, (owner, due, _column(table.header, r"비고|사유|메모|원문")))
        for line, row in table.rows:
            if task is None or len(row) <= max(owner, task):
                continue
            if not _UNOWNED.match(row[owner].strip(" *")):
                continue
            if not stated_meeting.task_given(row[task], clauses) and not any(
                    w in c for w in stated_days._words(row[task]) for c in named):
                out.append((table.section, line, [row[task].strip(" *")]))
    return out


#: a table of what was decided, whose rows no one is to do
_DECIDED_TABLE = re.compile(r"결정|합의|의결")


def _reference_heading() -> re.Pattern:
    from app.services import report

    return report.genres._REFERENCE_HEADING


def minutes_unsourced(doc: Doc) -> list[Finding]:
    """Findings sent back to the writer once; what stands is settled by `settle_unsourced`."""
    from app.services import stated_meeting

    material = doc.memo or doc.given or doc.material
    rows = [Finding(i, row, "minutes_unsourced", UNASSIGNED_WHY, rank=1,
                    still=lambda s, t=task[0]: t in s)
            for i, row, task in unassigned_rows(doc.sections, material)]
    def next_part(index: int) -> bool:
        return stated_meeting.is_next_part(str(doc.sections[index].get("heading") or ""))

    held = stated_meeting.open_rows(doc.sections)
    # an agenda table's row is judged whole (`w`)
    return rows + [Finding(i, piece, "minutes_unsourced",
                           stated_meeting.why(said, piece, material, held), rank=1,
                           still=lambda s, m=material, n=next_part(i),
                           w=piece.startswith("|") and said == [piece.strip()]: bool(
                               stated_meeting.untraced(s, m, next_part=n, rows=held)
                               or (w and stated_meeting.unset_agenda(s, m, listed=True))))
                   for i, piece, said in stated_meeting.findings(
                       doc.sections, material, _reference_heading())]


def settle_unsourced(sections: list[dict], material: str, *, strong: bool) -> list[dict]:
    """What the writer left of `minutes_unsourced` after its one repair (`stated_meeting.settle`
    for sentences): a strong writer's row is marked 「(확인 필요)」, anyone else's goes with the
    「※」 line naming its task."""
    from app.services import stated_meeting

    out = [dict(sec) for sec in sections]
    for index, row, task in unassigned_rows(out, material):
        content = str(out[index].get("content") or "")
        if strong:
            out[index]["content"] = stated_policy.mark(content, row, task)
            continue
        # the 「※」 line may name it short: 「3번(튜터링 모집 시행)」, or by its number alone
        short = " ".join(task[0].split()[-2:])
        number = re.match(r"\|\s{0,4}(\d{1,2})\s{0,4}\|", row.strip())
        by_number = re.compile(rf"※\s{{0,2}}{number.group(1)}\s{{0,2}}번(?!\d)") if number else None

        out[index]["content"] = "\n".join(
            ln for ln in content.split("\n") if ln.strip() != row.strip()
            and not (ln.lstrip().startswith("※") and (
                (short and short in ln) or (by_number and by_number.match(ln.lstrip())))))
    held = stated_meeting.open_rows(out)
    for index, piece, said in stated_meeting.findings(out, material, _reference_heading()):
        whole = "\n".join(str(sec.get("content") or "") for sec in out).replace(piece, "", 1)
        out[index]["content"] = stated_meeting.settle(
            str(out[index].get("content") or ""), piece, said, strong=strong, material=material,
            elsewhere=whole, rows=held,
            next_part=stated_meeting.is_next_part(str(out[index].get("heading") or "")))
    return out


#: a cell that says nothing: 「미정」, 「확인 필요」, 「-」
_EMPTY_CELL = re.compile(r"\(?(?:미정|확인\s{0,2}필요|해당\s{0,2}없음|-|—|–)?\)?")
_RULE_ROW = re.compile(r"\|?(?:[ \t]{0,4}:?-{2,}:?[ \t]{0,4}\|){1,40}[ \t]{0,4}(?::?-{2,}:?)?[ \t]{0,4}$")
#: columns minutes keep even when empty
_ACTION_COLUMN = re.compile(r"할\s{0,2}일|담당|책임|기한|마감|비고|출처|안건|항목|결정|내용|구분|상태")


def minutes_blank_columns(sections: list[dict], material: str) -> tuple[list[dict], int]:
    """Table columns no memo word names and no cell fills (「납기 | 미정 | 미정」) taken out."""
    flat = re.sub(r"\s+", "", material or "").lower()
    out, dropped = [], 0
    for sec in sections:
        lines = str(sec.get("content") or "").split("\n")
        i = 0
        while i < len(lines):
            if not (lines[i].lstrip().startswith("|") and i + 1 < len(lines)
                    and _RULE_ROW.match(lines[i + 1].strip())):
                i += 1
                continue
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            header = cells(lines[i])
            body = [cells(ln) for ln in lines[i + 2:j]]
            gone = [k for k, name in enumerate(header)
                    if body and len(header) > 2 and not _ACTION_COLUMN.search(name)
                    and re.sub(r"\s+|\([^)]{0,20}\)|[*_`]", "", name).lower() not in flat
                    and all(len(r) <= k or _EMPTY_CELL.fullmatch(r[k].strip(" *")) for r in body)]
            if gone and len(gone) < len(header) - 1:
                lines[i:j] = ["| " + " | ".join(c for k, c in enumerate(row) if k not in gone)
                              + " |" for row in (header, cells(lines[i + 1]), *body)]
                dropped += len(gone)
            i = j
        out.append({**sec, "content": "\n".join(lines)})
    return out, dropped


def _stray_repeat(when: str, action: str, bound: list[dict]) -> bool:
    """「매주 월요일」 on a row other than the recurring line's task."""
    repeats = [d for d in bound if d.get("status") == "repeat"]
    return bool(repeats and _REPEAT_CELL.search(when or "") and action.strip()
                and not any(_action_hits(action, d) for d in repeats))


def _row_still_wrong(line: str, table: Table, owner: int, due: int, note: int | None,
                     bound: list[dict], task: int | None = None) -> bool:
    row = cells(line)
    if len(row) <= max(owner, due):
        return True
    who, when = row[owner].strip(" *"), row[due].strip(" *")
    if not who or not when:
        return True
    if _stray_repeat(when, row[task] if task is not None and task < len(row) else "", bound):
        return True
    if not _DUE_CELL_OK.match(when) and (_RELATIVE_WORDS.search(when) or len(when) > 16):
        return True
    entries = bound_rows(" ".join(c for k, c in enumerate(row) if k != due), bound)
    written = _cell_dates(when)
    return bool(entries and written and not any(date_matches(w, e) for w in written for e in entries))


# ── minutes: rows form and five columns ──

_ACTION_HEADING = re.compile(r"실행|할\s{0,2}일|조치|후속|담당")
#: rows item value end: 「<small>정다은 · 2026-10-23(금)</small>」 or bare 「정다은 · 10월 23일」
_ROW_VALUES = re.compile(
    r"(?:<small>\s{0,2}(?P<a>[^<·]{1,20}?)\s{0,2}·\s{0,2}(?P<b>[^<]{1,40}?)\s{0,2}</small>"
    r"|\s(?P<c>[가-힣A-Za-z○]{2,10}(?:\s[가-힣]{2,5})?|미정|확인\s필요|\[[가-힣]{2,6}\])\s{0,2}·\s{0,2}(?P<d>[^·\n]{1,30}?))[\s*]{0,4}$")
_SOURCE_WORD = re.compile(r"회의|메일|출처|자료|전사|녹음|메모")


def _list_row_values(line: str) -> tuple[str, str, str] | None:
    """`(담당, 기한, preceding text)` of a rows item, or None."""
    if not _LIST_LINE.match(line):
        return None
    m = _ROW_VALUES.search(line)
    if not m:
        return None
    who = (m.group("a") or m.group("c") or "").strip(" *")
    when = (m.group("b") or m.group("d") or "").strip(" *")
    return who, when, line[: m.start()]


def _list_row_problems(line: str, bound: list[dict]) -> tuple[list[str], str]:
    values = _list_row_values(line)
    if values is None:
        return [], ""
    who, when, text = values
    problems: list[str] = []
    if not _DUE_CELL_OK.match(when):
        if _RELATIVE_WORDS.search(when) or len(when) > 16:
            problems.append("기한 값에는 날짜(요일)·미정·[기한]만 쓴다 — 원문 표현은 앞 문장으로")
    rest = re.sub(r"^\s{0,12}[-*+]\s{1,3}\*\*[^*\n]{1,120}\*\*", "", text)
    if "미정" in f"{who} {when}" and len(re.sub(r"<[^>]{1,20}>|[*\-\s.]", "", rest)) < 4:
        problems.append("「미정」이면 사유(회의에서 정하지 않음 등)를 앞 문장에 적는다")
    if _mailed(bound) and not _SOURCE_WORD.search(text):
        problems.append("출처(회의 또는 메일)를 앞 문장에 적는다")
    entries = bound_rows(text, bound)
    written = _cell_dates(when)
    evidence = ""
    if entries and written and not any(date_matches(w, e) for w in written for e in entries):
        shown = ", ".join(dict.fromkeys(e["shown"] for e in entries))
        problems.append(f"기한이 date-calc 해석값({shown})과 다르다")
        evidence = "\n".join(f"「{e['text']}」 → {e['shown']} (출처: {e['source_line'][:120]})"
                             for e in entries[:3])
    return problems, evidence


async def minutes_list_rows(doc: Doc, dates: list[dict]) -> tuple[list[Finding], dict]:
    """Row-form action items (「- **할 일** … <small>담당 · 기한</small>」) checked like table rows."""
    found: list[Finding] = []
    bound = [d for d in dates if d.get("status") in ("ok", "repeat")]
    for index, sec in enumerate(doc.sections):
        if not _ACTION_HEADING.search(str(sec.get("heading") or "")):
            continue
        for line in str(sec.get("content") or "").split("\n"):
            problems, evidence = _list_row_problems(line, bound)
            if problems:
                found.append(Finding(
                    index, line.strip(), "minutes_row", "; ".join(problems) + ". 이 항목만 고쳐라.",
                    evidence=evidence, rank=1,
                    still=lambda s, b=bound: bool(_list_row_problems(s, b)[0])))
    return found, {}


def _mailed(dates: list[dict]) -> bool:
    """Whether follow-up mail is part of the material (a date counted from a mail)."""
    return any(d.get("base_kind") == "mail" for d in dates)


def minutes_columns(sections: list[dict], dates: list[dict]) -> tuple[list[dict], int]:
    """Add missing 출처·비고 columns; 출처 = the date's source line (회의 or mail), else 「[출처]」.
    One meeting and no mail: no 출처 column, every row would say 「회의」."""
    bound = [d for d in dates if d.get("status") in ("ok", "repeat")]
    mailed = _mailed(dates)
    out = [dict(s) for s in sections]
    added = 0
    for table in tables(out):
        owner, due = _owner_due(table.header)
        if owner is None or due is None:
            continue
        lacks_source = mailed and _column(table.header, r"출처|근거") is None
        lacks_note = _column(table.header, r"비고|사유|메모|원문") is None
        if not (lacks_source or lacks_note):
            continue
        content = str(out[table.section].get("content") or "")
        lines = content.split("\n")
        start = next((i for i, ln in enumerate(lines) if cells(ln) == table.header
                      and i + 1 < len(lines) and _TABLE_RULE.match(lines[i + 1])), None)
        if start is None:
            continue
        extra = ["출처"] * lacks_source + ["비고"] * lacks_note
        lines[start] = "| " + " | ".join([*table.header, *extra]) + " |"
        lines[start + 1] = "|" + "---|" * (len(table.header) + len(extra))
        for k, (_, row) in enumerate(table.rows):
            cellsrc = []
            if lacks_source:
                entries = bound_rows(" ".join(c for j, c in enumerate(row) if j != due), bound)
                kinds = {("메일(" + e["base_date"] + ")") if e.get("base_kind") == "mail" else "회의"
                         for e in entries}
                cellsrc.append(next(iter(kinds)) if len(kinds) == 1 else "[출처]")
            if lacks_note:
                cellsrc.append("-")
            lines[start + 2 + k] = "| " + " | ".join([*row, *cellsrc]) + " |"
        out[table.section] = {**out[table.section], "content": "\n".join(lines)}
        added += 1
    return out, added


#: 「출처: 회의」 in a 비고 cell, with the comma before or after it
_SAID_SOURCE = re.compile(r"(?:,\s{0,2})?출처\s{0,2}[:：]\s{0,2}(?:회의|회의록|메모)(?:\s{0,2},)?")


def minutes_one_source(sections: list[dict], dates: list[dict]) -> tuple[list[dict], int]:
    """No mail in the material: an action table's 출처 column saying one thing on every row
    dropped, and 「출처: 회의」 taken out of its 비고 cells — a column that tells nothing."""
    if _mailed(dates):
        return sections, 0
    out = [dict(s) for s in sections]
    dropped = 0
    for table in tables(out):
        owner, due = _owner_due(table.header)
        if owner is None or due is None:
            continue
        source = _column(table.header, r"^\**\s{0,2}(?:출처|근거)\s{0,2}\**$")
        note = _column(table.header, r"비고|사유|메모|원문")
        values = {row[source].strip(" *") for _, row in table.rows if source is not None
                  and source < len(row)}
        cut = source is not None and len(values) <= 1 and values <= {"회의", "회의록", "메모", "-", ""}
        content = str(out[table.section].get("content") or "")
        lines = content.split("\n")
        start = next((i for i, ln in enumerate(lines) if cells(ln) == table.header
                      and i + 1 < len(lines) and _TABLE_RULE.match(lines[i + 1])), None)
        if start is None:
            continue
        changed = False
        width = len(table.header)
        for k, (_, row) in enumerate(table.rows):
            row = list(row)
            if note is not None and note < len(row) and _SAID_SOURCE.search(row[note]):
                row[note] = _SAID_SOURCE.sub("", row[note]).strip(" ,") or "-"
                changed = True
            if cut and source < len(row):
                row.pop(source)
                changed = True
            lines[start + 2 + k] = "| " + " | ".join(row) + " |"
        if cut:
            header = [h for j, h in enumerate(table.header) if j != source]
            lines[start] = "| " + " | ".join(header) + " |"
            lines[start + 1] = "|" + "---|" * (width - 1)
            dropped += 1
        if changed:
            out[table.section] = {**out[table.section], "content": "\n".join(lines)}
    return out, dropped


_WRITTEN_DATES = frozenset({"full_date", "month_day", "named_month_end", "vague", "unclear"})


def _action_hits(action: str, entry: dict) -> int:
    """Row-task words shared with the date's line (and the line before; repeats: own line only)."""
    own = _SPEAKER.sub("", entry.get("source_line", ""))
    near = own if entry.get("status") == "repeat" else (entry.get("context") or own)
    return len(_words(action) & _words(near))


def _strong_dates(row_text: str, bound: list[dict], action: str | None = None, *,
                  written: bool = False) -> list[dict]:
    """Dates a row is plainly about: 2+ shared words incl. a task word, no closer rival date;
    `written`: the material's own dates count too."""
    words = _words(row_text)
    scored = []
    for d in bound:
        # code-resolved dates only: material's own dates left 미정 = writer's call; 「오늘」 = meeting day
        if (d.get("kind") in _WRITTEN_DATES and not written) or d.get("date") == d.get("base_date"):
            continue
        # names and 「회의」 on every row: shared name alone binds nothing
        if action is not None and not _action_hits(action, d):
            continue
        near = words & _words(d.get("context") or d.get("source_line", ""))
        if len(near) >= 2:
            # own-line words weighted double
            own = _words(_SPEAKER.sub("", d.get("source_line", "")))
            scored.append((len(near) + len(words & own), d))
    if not scored:
        return []
    best = max(n for n, _ in scored)
    top = [d for n, d in scored if n == best]
    # 「다음 주부터 매주 월요일」: repeat is the deadline
    repeating = {d.get("source_line") for d in top if d.get("status") == "repeat"}
    top = [d for d in top if d.get("status") == "repeat" or d.get("source_line") not in repeating]
    return top if len({_due_value(d) for d in top}) == 1 else []


def _due_value(entry: dict) -> str:
    if entry.get("status") == "repeat":
        every = "격주" if entry.get("repeat") == "biweekly" else "매주"
        return f"{every} {entry['weekday']}요일({entry['first_date']}부터)"
    return str(entry.get("shown") or "")


#: 「미정(정현우 과장 복귀 후)」: undecided, with the reason
_DEFERRED = re.compile(r"^\**\s{0,2}미정\s{0,2}[(（]\s{0,2}(?P<why>[^()（）]{1,60}?)\s{0,2}[)）]\s{0,2}\**$")


#: prose calling a deadline open: 「시안 제출 기한은 미정입니다」, 「마감이 정해지지 않았습니다」
_OPEN_DUE = re.compile(
    r"(기한|마감일?|제출일|완료일)\s?(?:은|는|이|가)\s?(?:아직\s?)?"
    r"(?:미정|정해지지\s?않았|정하지\s?않았|확정되지\s?않았)"
    r"(입니다|습니다|이며|으며|이고|이다|고|음|다)(?![가-힣])")
_OPEN_TAIL = {"이며": "이며", "으며": "이며", "이고": "이고", "고": "이고", "음": "임", "이다": "이다",
              "다": "이다"}
_DUE_CELL = re.compile(r"(\d{4}-\d{2}-\d{2})(?:\([월화수목금토일]\))?")


def minutes_open_due(sections: list[dict], dates: list[dict]) -> tuple[list[dict], int]:
    """A sentence calling a task's deadline open (「시안 제출 기한은 미정입니다」) while the one
    action row for that task gives the memo's date: the sentence takes the row's date."""
    from app.services import stated_days, stated_policy

    known = {d.get("date") for d in dates if d.get("status") in ("ok", "repeat") and d.get("date")}
    rows: list[tuple[set[str], str]] = []
    for table in tables(sections):
        owner, due = _owner_due(table.header)
        if due is None:
            continue
        for _, row in table.rows:
            if len(row) <= due:
                continue
            cell = row[due].strip(" *")
            if (m := _DUE_CELL.fullmatch(cell)) and m.group(1) in known:
                task = " ".join(c for k, c in enumerate(row) if k not in (owner, due))
                rows.append((stated_days._words(task), cell))
    if not rows:
        return sections, 0
    out, fixed = [dict(s) for s in sections], 0
    for index, sec in enumerate(out):
        content = str(sec.get("content") or "")
        for piece in stated_policy.pieces(content):
            if piece.lstrip().startswith("|") or not (m := _OPEN_DUE.search(piece)):
                continue
            clause = piece[:m.end()].rsplit(",", 1)[-1]
            words = stated_days._words(clause) or stated_days._words(piece)
            hits = {cell for task, cell in rows if task & words}
            if len(hits) != 1:
                continue
            cell = hits.pop()
            noun = m.group(1)
            josa = "은" if (ord(noun[-1]) - 0xAC00) % 28 else "는"
            tail = _OPEN_TAIL.get(m.group(2), "입니다")
            mended = f"{piece[:m.start()]}{noun}{josa} {cell}{tail}{piece[m.end():]}"
            content = content.replace(piece, mended, 1)
            fixed += 1
        out[index] = {**sec, "content": content}
    return out, fixed


def minutes_deferred(sections: list[dict]) -> tuple[list[dict], int]:
    """「미정(사유)」 owner/due cells become 「미정」 with the reason in 비고: the reason is no owner."""
    out = [dict(s) for s in sections]
    moved = 0
    for table in tables(out):
        owner, due = _owner_due(table.header)
        note = _column(table.header, r"비고|사유|메모|원문")
        if owner is None or due is None or note is None:
            continue
        content = str(out[table.section].get("content") or "")
        for line, row in table.rows:
            if len(row) <= max(owner, due, note):
                continue
            row = list(row)
            reasons = []
            for k in (owner, due):
                if m := _DEFERRED.match(row[k].strip()):
                    row[k] = "미정"
                    reasons.append(m.group("why").strip())
            if not reasons:
                continue
            kept = row[note].strip(" -—")
            row[note] = ", ".join(dict.fromkeys([*([kept] if kept else []), *reasons]))
            content = content.replace(line, "| " + " | ".join(row) + " |", 1)
            moved += 1
        out[table.section] = {**out[table.section], "content": content}
    return out, moved


def _task_column(header: list[str], others: tuple[int | None, ...]) -> int | None:
    """Task column: 「할 일」, else 「조치」·「과제」…, 「내용」, 「항목」 (a number column before a
    「할 일」 one is no task), else first non-owner·due·note column."""
    for pattern in (r"할\s{0,2}일", r"조치|과제|업무|실행", r"내용", r"항목"):
        found = _column(header, pattern)
        if found is not None and found not in others:
            return found
    return next((k for k in range(len(header)) if k not in others), None)


def _owner_in_line(cell: str, entry: dict) -> bool:
    """Whether the row's owner said the due or is named in its line; no owner, no binding."""
    line = re.sub(r"\s", "", str(entry.get("source_line") or ""))
    names = [re.sub(r"\s|\([^)]{0,30}\)|(?:님|씨)$", "", part.strip(" *"))
             for part in _OWNER_SPLIT.split(cell or "")]
    names = [n for n in names if len(n) >= 2 and not _ANY_OWNER.search(n)]
    # 「박정민 팀장」 matched by the name before the title
    return any(n in line or (len(n) > 3 and n[:3] in line) for n in names)


#: a note saying the meeting set no due (「회의에서 기한을 정하지 않음」)
_SAID_UNDECIDED = re.compile(
    r"정하지\s{0,2}않|미정|확인\s{0,2}(?:이\s{0,2})?필요|(?:언급|명시|지정|확정)(?:되지|하지)\s{0,2}않")


def _in_date_sentence(action: str, entry: dict) -> bool:
    """Whether the task is named in the sentence holding the date, when its line has several
    (「… 다음 회의 때 공유하겠다. 학생 테스트 그룹 모집은 …」: the date is the checklist's)."""
    own = _SPEAKER.sub("", str(entry.get("source_line") or ""))
    said = str(entry.get("text") or "")
    sentences = [s for s in re.split(r"(?<=[.!?。])\s+", own) if s.strip()]
    if len(sentences) < 2 or not said:
        return True
    holding = next((s for s in sentences if said in s), "")
    # 「갱신」 in the row, 「갱신해 줘요」 in the sentence: the same word
    return not holding or any(a.startswith(b) or b.startswith(a)
                              for a in _words(action) for b in _words(holding))


def minutes_due_fill(sections: list[dict], dates: list[dict], *,
                     blanked: bool = False) -> tuple[list[dict], int]:
    """Fill 「미정」/「[기한]」 action rows with date-calc's resolved date.
    `blanked`: after the checks, only 「[기한]」 cells, and the material's own written dates too."""
    # meeting date only: lines re-dated by later header or mail left to writer
    base = next((d.get("base_date") for d in dates), "")
    bound = [d for d in dates if d.get("status") in ("ok", "repeat")
             and d.get("base_date") == base and d.get("base_kind") in ("meeting", "given")]
    if not bound:
        return sections, 0
    out = [dict(s) for s in sections]
    filled = 0
    for table in tables(out):
        owner, due = _owner_due(table.header)
        if owner is None or due is None:
            continue
        note = _column(table.header, r"비고|사유|메모|원문")
        task = _task_column(table.header, (owner, due, note))
        content = str(out[table.section].get("content") or "")
        picks = []
        for line, row in table.rows:
            if len(row) <= max(owner, due) or not placeholders.is_blank(row[due]) and (
                    blanked or row[due].strip(" *()") != "미정"):
                continue
            if note is not None and note < len(row) and _SAID_UNDECIDED.search(row[note]):
                # the writer read the material as giving no due: 「미정」 stands
                continue
            action = row[task] if task is not None and task < len(row) else ""
            entries = _strong_dates(" ".join(c for k, c in enumerate(row) if k not in (due, note)),
                                    bound, action, written=blanked)
            if (entries and _owner_in_line(row[owner], entries[0])
                    and _in_date_sentence(action, entries[0])):
                picks.append((line, row, entries, _action_hits(action, entries[0])))
        # one line's date → best-matching row; ties only when line names several tasks
        actions = [row[task] if task is not None and task < len(row) else "" for _, row in table.rows]
        for line, row, entries, hits in picks:
            if hits < max(_action_hits(a, entries[0]) for a in actions):
                continue
            row = list(row)
            row[due] = _due_value(entries[0])
            content = content.replace(line, "| " + " | ".join(row) + " |", 1)
            filled += 1
        out[table.section] = {**out[table.section], "content": content}
    return out, filled


_QUANTITY = re.compile(
    rf"(?<![\d.,A-Za-z])({units._TERM})\s?(km|cm|mm|kg|kW|m|V|W|L|명분|인분|개월|개|명|원|시간|시|대|팀|곳)(?![A-Za-z])"
)
#: owner words naming no one: need no material backing
_ANY_OWNER = re.compile(
    r"미정|확인\s{0,2}필요|해당\s{0,2}없음|전체|전원|공동|참석자|각자|각\s{0,2}(?:담당|팀원|구성원|부서)"
    r"|담당자\s{0,2}별|^[-—–]?$|^\[[가-힣 ·]{1,10}\]$")
_OWNER_SPLIT = re.compile(r"[,·/、→]|\s(?:및|와|과)\s")


_NATIVE = {"한": 1, "하나": 1, "두": 2, "둘": 2, "세": 3, "셋": 3, "네": 4, "넷": 4, "다섯": 5,
           "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}
#: spoken counts (「두 명씩」=「2명」); material side only, so a stray match only excuses
_NATIVE_COUNT = re.compile(
    r"(?<![가-힣])(하나|한|둘|두|셋|세|넷|네|다섯|여섯|일곱|여덟|아홉|열)\s?(명|개|곳|군데|대|팀|시간|시)"
)


def _digits(text: str) -> str:
    return _NATIVE_COUNT.sub(
        lambda m: f"{_NATIVE[m.group(1)]}{'곳' if m.group(2) == '군데' else m.group(2)}", text or "")


def _quantities(text: str) -> list[tuple[float, str, re.Match]]:
    out = []
    for m in _QUANTITY.finditer(text or ""):
        try:
            value = units._ko_number(m.group(1))
        except ValueError:
            continue
        unit = {"명분": "명", "인분": "명"}.get(m.group(2), m.group(2))
        out.append((value, unit, m))
    return out


def _quantity_known(value: float, unit: str, given: set[tuple[float, str]], numbers: list[float]) -> bool:
    if unit == "시":
        return _grounded(value, numbers)
    if any(u == unit and abs(v - value) < 1e-6 * max(1.0, abs(v)) for v, u in given):
        return True
    same = [v for v, u in given if u == unit][:60]
    # gap between two material values: 「B사는 A사보다 40만원 비싸다」
    if any(abs(abs(a - b) - value) < 0.5 for a in same for b in same if a != b):
        return True
    if unit == "원":
        # sum of material amounts: 「총상금 40만 원(20만 원 × 2팀)」
        money = [v for v, u in given if u == "원"][:60]
        pool = sorted(set(numbers))[:80]
        return any(abs(a * b - value) < 0.5 for a in money for b in pool) or any(
            abs(a + b - value) < 0.5 for a in money for b in money)
    return False


_HEADCOUNT = re.compile(r"참석|불참|참여|출석|인원")


#: unitless number after a label: 「(정원 40)」
_LABELLED = re.compile(rf"([가-힣A-Za-z]{{1,10}})\s{{0,2}}({units._TERM})(?![\d.,]|\s?[가-힣A-Za-z%])")
_LIST_MARK = re.compile(r"(?m)^\s{0,4}(\d{1,2})[.)]\s")


def _labelled_numbers(material: str) -> list[tuple[str, float]]:
    out = []
    for m in _LABELLED.finditer(material or ""):
        try:
            out.append((m.group(1), units._ko_number(m.group(2))))
        except ValueError:
            continue
    return out


def _listed_count(material: str) -> int:
    """Count of items the material numbers 1, 2, 3 …."""
    marks = [int(m.group(1)) for m in _LIST_MARK.finditer(material or "")]
    count = 0
    while count + 1 in marks:
        count += 1
    return count


_CLAUSE_BREAK = re.compile(
    r"(?:(?<=며)|(?<=[하되있었았였이않]고)|(?<=지만)|(?<=는데))(?:,\s{0,2}|\s{1,2})(?=\S)"
    r"|(?<=,)\s{1,2}")


def _owner_known(cell: str, flat: str) -> bool:
    value = cell.strip(" *")
    if _ANY_OWNER.search(value):
        return True
    for part in _OWNER_SPLIT.split(value):
        name = re.sub(r"\([^)]{0,30}\)", "", part).strip(" *")
        name = re.sub(r"(?:님|씨)$", "", name).replace(" ", "")
        if len(name) >= 2 and name not in flat:
            return False
    return True


def _skip_line(line: str) -> bool:
    stripped = line.strip()
    return (not stripped or stripped.startswith(("#", "![", "```", "|"))
            or bool(re.match(r"^\*\*(?:표|그림|Table|Figure)\s{0,2}\d", stripped)))


def minutes_grounding(sections: list[dict], material: str) -> tuple[list[dict], list[str]]:
    """Repair owners/quantities absent from material; returns sections and repair codes."""
    flat = re.sub(r"\s+", "", material or "")
    numbers = _material_numbers(material)
    given = {(v, u) for v, u, _ in _quantities(_digits(material))}
    out = [dict(s) for s in sections]
    codes: list[str] = []

    labelled = _labelled_numbers(material)
    listed = _listed_count(material)

    def known(value: float, unit: str, text: str, at: int) -> bool:
        if _quantity_known(value, unit, given, numbers):
            return True
        # 「정원 40명」 vs memo's 「(정원 40)」: same label before the number
        before = text[max(0, at - 16):at]
        if any(label in before and abs(v - value) < 1e-9 for label, v in labelled):
            return True
        return unit == "개" and listed >= 2 and value == listed

    def unknown(text: str, around: str = "") -> list[re.Match]:
        headcount = bool(_HEADCOUNT.search(f"{around} {text}"))
        return [m for v, u, m in _quantities(text)
                if not (headcount and u == "명") and not known(v, u, text, m.start())]

    def blank(text: str) -> str:
        for m in reversed(unknown(text)):
            text = text[:m.start()] + "[수치]" + text[m.end():]
        return text

    def repair_sentence(sentence: str) -> str:
        """Drop the clause with an unsupported number; last clause → 「[수치]」; lone sentence dropped."""
        clauses, cut = [], 0
        for m in _CLAUSE_BREAK.finditer(sentence):
            clauses.append(sentence[cut:m.start()])
            cut = m.end()
        clauses.append(sentence[cut:])
        bad = [bool(unknown(c)) for c in clauses]
        if all(bad):
            return ""
        kept = [c for c, b in zip(clauses[:-1], bad[:-1], strict=True) if not b]
        last = blank(clauses[-1]) if bad[-1] else clauses[-1]
        return " ".join([*kept, last])

    for table in tables(out):
        owner, due = _owner_due(table.header, r"기한|마감|완료일|due|일시|시점")
        # one 「담당·기한」 column: its row is a sentence, kept whole
        combined = owner is None and _column(table.header, r"담당|책임|owner") is not None
        content = str(out[table.section].get("content") or "")
        for line, row in table.rows:
            row = list(row)
            changed = False
            if owner is not None and len(row) > owner and not _owner_known(row[owner], flat):
                row[owner] = placeholders.for_header(table.header[owner])
                codes.append("minutes_owner")
                changed = True
            around = " ".join([*table.header, *row])
            spec_cells = [k for k, c in enumerate(row) if k not in (owner, due) and unknown(c, around)]
            if spec_cells and owner is None and not combined:
                content = content.replace(line + "\n", "", 1).replace(line, "", 1)
                codes.append("minutes_spec")
                continue
            for k in spec_cells:
                found = unknown(row[k], around)
                if len(found) >= 2:
                    row[k] = "[수치]"
                else:
                    m = found[0]
                    row[k] = (row[k][:m.start()] + "[수치]" + row[k][m.end():]).strip()
                codes.append("minutes_spec")
                changed = True
            if changed:
                content = content.replace(line, "| " + " | ".join(row) + " |", 1)
        out[table.section] = {**out[table.section], "content": content}
    for index, sec in enumerate(out):
        lines = str(sec.get("content") or "").split("\n")
        fenced = False
        for k, line in enumerate(lines):
            if line.strip().startswith("```"):
                fenced = not fenced
                continue
            if fenced or _skip_line(line) or not unknown(line):
                continue
            kept = []
            for part in units.SENTENCE_BREAK.split(line):
                if unknown(part):
                    codes.append("minutes_spec")
                    part = repair_sentence(part)
                if part:
                    kept.append(part)
            lines[k] = " ".join(kept)
        out[index] = {**sec, "content": "\n".join(lines)}
    return out, codes
