"""Repairs of the Markdown a model writes."""

from __future__ import annotations

import re

from app.services import captions, diagram_render, diagrams, table_mend, units
from app.services import deck as deck_rules
from app.services.report.dates import _TABLE_RULE
from app.services.report.genres import _MATERIAL, _UPLOAD, _carries_material

#: own-work documents empty without material
_RESULTS = re.compile(r"결과|시험|실험|측정|캡스톤|제안서|설계 변경|기획서|연구 ?계획")
#: web-sourced documents needing a search
_FROM_THE_WEB = re.compile(
    r"동향|조사해|시장 ?조사|최신 ?자료|문헌|선행 ?연구|최근 (?:\d+ ?년|연구)|연구를 정리|"
    r"현황을 조사|비교표|인용|참고문헌|시카고|APA|출처를"
)


def _from_the_web(request: str) -> bool:
    return bool(_FROM_THE_WEB.search(request))


_FIGURE_LINE = re.compile(r"^!\[(?P<alt>[^\]]{0,200})\]\((?P<src>[^)\s]{1,8000000})\)\s*$")
_CAPTION_LINE = re.compile(
    r"^\s{0,3}[*_]{0,2}\s{0,2}(?P<kind>그림|표|Figure|Table)\s{0,2}\d{0,3}\s{0,2}(?P<sep>[.:．：]?)\s{0,2}"
    r"(?P<text>.{1,160}?)\s{0,2}[*_]{0,2}\s*$",
    re.I,
)


_TRAILING_TABLE_CAPTION = re.compile(
    r"(?<=[.!?。\]])\s{1,4}[*_]{0,2}" + captions.TABLE
    + r"\s{0,2}\d{0,3}\s{0,2}[.:：]\s{0,2}(?P<text>[^.!?\n]{2,80}?)[*_]{0,2}\s*$"
)


def repair_pipe_tables(body: str) -> str:
    """Bare 「a | b | c」 lines (2+, equal cells) as a Markdown table; a half-formed table (a
    bare header and rule, a row ending in a bare 「|」) rebuilt whole first, so its first row
    never becomes the header."""
    lines = table_mend.rebuild(body or "").split("\n")
    out: list[str] = []
    i = 0

    def cells(line: str) -> list[str] | None:
        text = line.strip()
        if not text or text.startswith(("|", "```", "#", ">", "!")) or " | " not in text:
            return None
        # 「- 비목 | 예산」: the list marker is not cell text
        text = re.sub(r"^(?:[-*•·]|\d{1,2}[.)])\s+", "", text)
        parts = [c.strip() for c in text.split("|")]
        return parts if len(parts) >= 2 and all(parts) else None

    fenced = False
    while i < len(lines):
        if lines[i].strip().startswith("```"):
            fenced = not fenced
        # nothing in a fence is a table
        first = None if fenced else cells(lines[i])
        if first is None:
            out.append(lines[i])
            i += 1
            continue
        run = [first]
        j = i + 1
        while j < len(lines) and (row := cells(lines[j])) is not None and len(row) == len(first):
            run.append(row)
            j += 1
        if len(run) < 2:
            out.append(lines[i])
            i += 1
            continue
        if out and out[-1].strip():
            out.append("")
        out.append("| " + " | ".join(run[0]) + " |")
        out.append("|" + "---|" * len(run[0]))
        out.extend("| " + " | ".join(row) + " |" for row in run[1:])
        if j < len(lines) and lines[j].strip():
            out.append("")
        i = j
    return "\n".join(out)


def split_glued_tables(body: str) -> str:
    """Repeated head row and rule start a second table."""
    lines = (body or "").split("\n")
    rule = re.compile(r"^\s*\|?\s*:?-{2,}")
    out: list[str] = []
    for i, line in enumerate(lines):
        starts_new = (
            line.strip().startswith("|") and i + 1 < len(lines) and rule.match(lines[i + 1])
            and out and out[-1].strip().startswith("|") and not rule.match(out[-1])
        )
        if starts_new:
            out.append("")
        out.append(line)
    return "\n".join(out)


def balance_fences(body: str) -> str:
    """Unpaired fences mended so none swallows the section."""
    lines = (body or "").split("\n")
    fences = [i for i, line in enumerate(lines) if line.strip().startswith("```")]
    if len(fences) % 2 == 0:
        return body
    for i in fences:
        if lines[i].strip() != "```":
            continue
        after = next((line for line in lines[i + 1:] if line.strip()), "")
        if re.search(r"[가-힣]{2,}.*(?:다|요)[.!?]", after) and not after.strip().startswith("```"):
            del lines[i]
            return "\n".join(lines)
    return "\n".join(lines).rstrip() + "\n```"


#: a bare fence whose first line names the app's block: 「```\nsteps: 이름 | 설명」
_NAMED_UNDER_FENCE = re.compile(
    r"(?m)^```[ \t]{0,8}\n[ \t]{0,3}(callout|kpi|steps|cards|chart)"
    r"(?:[ \t]{0,3}[:：][ \t]{0,3}|[ \t]{0,3}(?=\n))(?:\n)?", re.I)


def unglue_blocks(body: str) -> str:
    """Move a fence or table row glued to a sentence onto its own line; name a block on the fence from the line under a bare fence."""
    body = _NAMED_UNDER_FENCE.sub(lambda m: f"```{m.group(1).lower()}\n", body or "")
    body = re.sub(r"(?m)^([^\n`|]*\S)[ \t]+(```[A-Za-z]*)[ \t]*$", r"\1\n\n\2", body)
    body = re.sub(r"(?m)^(?!```)([^\n`]*[.!?。])[ \t]+```[ \t]*$", r"\1\n```", body)
    return re.sub(r"(?m)^([^\n|]*[.!?。\]])[ \t]+(\|[^\n]*\|)[ \t]*$", r"\1\n\n\2", body)


def _caption_text(line: str, kind: str) -> str | None:
    m = _CAPTION_LINE.match(line or "")
    if not m or m.group("kind").lower() not in (kind, {"그림": "figure", "표": "table"}[kind]):
        return None
    if not m.group("sep") and re.match(r"[a-z]", m.group("text")):
        return None  # a sentence about it: 「Table 1 lists the action items.」
    return m.group("text").strip(" *_.:")
# single `.` alternative avoids ambiguity; dotted dates/numbers end a sentence only at line end
_SENTENCE = re.compile(r"(?:[^.!?\n]|(?:(?<=\bp)|(?<=\bpp)|(?<=\d)(?=\.\d)|(?<=\d)(?=\.(?:\s{1,2}\d|\s{0,2}\())|(?:(?<=\d\.\s\d)|(?<=\d\.\s\d\d))(?!\.\s{0,2}[\d(])(?!\.\s*$))\.){0,2000}?(?<!\bp)(?<!\bpp)(?:(?!(?<=\d)\.\s{0,2}[\d(])(?<!\d\.\s\d)(?<!\d\.\s\d\d)[.!?]|(?:(?<=\d\.\s\d)|(?<=\d\.\s\d\d))\.(?=\s*$))(?:\s{0,2}\[\d{1,3}\](?:\[\d{1,3}\]){0,20})?(?=\s|$)")


#: 「[[그림: kind | caption | body]]」; the body may hold single brackets (「[김도윤: 검수]」)
_FIGURE_MARK = re.compile(r"\[\[\s*그림\s*[:：]\s*(?P<body>(?:[^\]\n]|\](?!\])){3,900}?)\s*\]\]")
#: a mark left open to the line's end: taken out, never shown
_FIGURE_OPEN = re.compile(r"[ \t]*\[\[\s*그림\s*[:：][^\n]*")
_FIGURE_REF, _TABLE_REF = "〔그림〕", "〔표〕"
#: an English document's bracket around a reference to an undrawable figure: 「(see 〔그림〕)」
_DANGLING_BRACKET = re.compile(r"[ \t]?\((?:[A-Za-z]{1,12}[ \t]){0,3}〔(?:그림|표)〕\)")
#: phrase around a reference to an undrawable figure
_DANGLING_REF = re.compile(
    r"(?:위|아래|다음)?\s?〔(?:그림|표)〕(?:과|와|에서|에|은|는|을|를|의|처럼)?\s*"
    r"(?:같이|처럼|보듯이|보듯|나타낸 것처럼|정리한 것처럼|나타냈듯이)?\s*,?\s*"
)


def _figure_markdown(made: dict, png: bytes) -> str:
    """Figure drawn with deck shapes, plus caption."""
    caption = str(made.get("caption") or "").strip() or "그림"
    return f"![{caption}]({diagram_render.data_uri(png)})\n\n*그림: {caption}*"


#: prose pointing at a table by place: 「위 표」「아래 표」「다음 표」「이 표」
_TABLE_POINTER = re.compile(r"(?:위|아래|다음|앞의|이)\s?표(?=[에의와를로는가이은도]|\s|$)")


def drop_table(body: str, table: str) -> str:
    """`body` without one Markdown table and the caption line right above it (「**표: …**」);
    prose that pointed at it by place points at the figure."""
    at = body.find(table)
    if at < 0:
        return body
    head = body[:at].rstrip("\n").split("\n")
    if head and _TABLE_CAPTION_LINE.match(head[-1]):
        head.pop()
    rest = body[at + len(table):].lstrip("\n")
    joined = "\n".join(head).rstrip()
    out = re.sub(r"\n{3,}", "\n\n", f"{joined}\n\n{rest}" if rest else joined).strip("\n")
    # the figure stands in for the table: 「위 표에 따라」 → 「그림에 따라」
    return _TABLE_POINTER.sub("그림", out)


#: a table row that only holds a figure mark: 「| [[그림: compare | … | …]] |  |」
_FIGURE_ROW = re.compile(r"^[ \t]*\|[ \t]*(?P<mark>\[\[\s*그림\s*[:：].*?\]\])[ \t]*(?:\|[ \t]*)*$", re.M)


def figure_marks_out_of_tables(body: str) -> str:
    """A figure mark the writer put in a table row goes on its own line after the table, so the
    table keeps its rows and taking the mark out later leaves no stray 「|」 lines."""
    if "그림" not in (body or "") or "|" not in body:
        return body
    lines = body.split("\n")
    out: list[str] = []
    held: list[str] = []
    for line in lines:
        m = _FIGURE_ROW.match(line)
        if m:
            held.append(m.group("mark"))
            continue
        if held and not line.lstrip().startswith("|"):
            out += ["", *held, ""] if line.strip() else ["", *held]
            held = []
        out.append(line)
    if held:
        out += ["", *held]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def figure_marks(body: str) -> list[dict[str, str]]:
    """Placed figures: kind, caption, description, mark."""
    out = []
    for m in _FIGURE_MARK.finditer(body or ""):
        parts = [x.strip() for x in m.group("body").split("|")]
        kind = parts[0].lower() if parts else ""
        if kind not in diagrams.FIGURES or len(parts) < 3:
            out.append({"mark": m.group(0), "kind": "", "caption": "", "description": ""})
            continue
        out.append({"mark": m.group(0), "kind": kind, "caption": parts[1][:80],
                    "description": " | ".join(parts[2:])[:700]})
    return out


#: a sentence's end: a full stop or a closing mark after it, a citation, a closed quote
_SENTENCE_DONE = re.compile(r"(?:[.!?。…]|[.!?。][)\]」』\"'*]+|\[\d{1,3}(?:\s?,\s?\d{1,3})*\][.]?)\s*$")
_LAST_STOP = re.compile(r"[.!?。](?:\s?\[\d{1,3}(?:\s?,\s?\d{1,3})*\])?(?=\s)")


def cut_unfinished_tail(body: str) -> str:
    """A section whose last paragraph stops mid-sentence (「… 이러한 부처별 추」, the call ran
    out) ends at its last whole sentence; tables, lists, headings and fences are left alone."""
    text = (body or "").rstrip()
    if not text:
        return body
    start = text.rfind("\n") + 1
    last = text[start:]
    stripped = last.strip()
    if (not stripped or stripped.startswith(("|", "#", "-", "*", "+", ">", "```", "!", "["))
            or re.match(r"\d{1,3}[.)]\s", stripped) or "```" in text[start - 4:start]
            or text.count("```") % 2 or _SENTENCE_DONE.search(stripped)
            or re.search(r"[다요음함임됨:：)\]」』”\"'*_]$", stripped)):
        return body
    stops = list(_LAST_STOP.finditer(last))
    if not stops:
        return body
    kept = last[:stops[-1].end()].rstrip()
    # only a short dangling piece goes: a long one is a sentence the writer meant
    if len(last) - len(kept) > 200:
        return body
    return text[:start] + kept


def shown_while_writing(body: str) -> str:
    """Section as shown before figures are drawn."""
    return _FIGURE_MARK.sub(
        lambda m: f"*〔그림 준비 중: {(m.group('body').split('|') + ['', ''])[1].strip() or '그림'}〕*",
        body or "",
    )


def drop_figure(body: str, mark: str) -> str:
    """Undrawable figure's mark and nearest 〔그림〕 reference removed."""
    at = body.find(mark)
    if at < 0:
        return body
    head, tail = body[:at], body[at + len(mark):]
    ref = head.rfind(_FIGURE_REF)
    if ref >= 0:
        # the reference with its particle (「〔그림〕에서」), with or without 「위」 before it
        match = next((m for start in range(max(0, ref - 3), ref + 1)
                      if (m := _DANGLING_REF.match(head, start)) and m.end() > ref), None)
        if match:
            before, after = head[: match.start()].rstrip(" "), head[match.end():].lstrip(" ")
            joint = " " if before and not before.endswith("\n") and after else ""
            head = before + joint + after
        else:
            head = head[:ref] + head[ref + len(_FIGURE_REF):]
    return re.sub(r"\n{3,}", "\n\n", head.rstrip() + "\n\n" + tail.lstrip())


def _table_rows(body: str):
    """(label, value cell, line index, cells) per table body row."""
    lines = (body or "").split("\n")
    for i, line in enumerate(lines):
        if not line.strip().startswith("|") or re.match(r"^\s{0,16}\|?\s{0,16}:?-{2}", line):
            continue
        if i + 1 < len(lines) and re.match(r"^\s{0,16}\|?\s{0,16}:?-{2}", lines[i + 1]):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0]:
            yield re.sub(r"\s+", "", cells[0]), cells[1], i, cells


#: prose pointing at the table that follows: 「아래 표는」, 「다음 표와 같이」
_TABLE_BELOW = re.compile(r"(?:아래|다음)\s?표(?=[에의와를로는가이은도]|\s|$)")


def _without_pointer(line: str) -> str:
    """A prose line less its sentences pointing at the table below (「〔표〕는 …」, 「아래 표는 …」)."""
    if not line.strip() or re.match(r"^\s{0,8}(?:\||#)", line):
        return line
    parts = re.split(r"(?<=[.!?。])\s{1,8}", line.strip())
    kept = [p for p in parts if _TABLE_REF not in p and not _TABLE_BELOW.search(p)]
    return " ".join(kept) if len(kept) < len(parts) else line


def drop_repeated_tables(sections: list[dict]) -> list[dict]:
    """Duplicate table removed with its caption."""
    seen: dict[str, str] = {}
    out = []
    for sec in sections:
        lines = str(sec.get("content") or "").split("\n")
        tables: list[tuple[int, int]] = []
        i = 0
        while i < len(lines):
            if lines[i].strip().startswith("|") and i + 1 < len(lines) and re.match(
                r"^\s*\|?\s*:?-{2,}", lines[i + 1]
            ):
                end = i
                while end < len(lines) and lines[end].strip().startswith("|"):
                    end += 1
                tables.append((i, end))
                i = end
            else:
                i += 1
        drop: list[tuple[int, int]] = []
        for start, end in tables:
            rows = list(_table_rows("\n".join(lines[start:end])))
            same = [r for r in rows if seen.get(r[0]) == re.sub(r"[^\d.]", "", r[1]) and re.search(r"\d", r[1])]
            if len(rows) >= 3 and len(same) >= 0.7 * len(rows):
                cap = start - 1
                while cap >= 0 and not lines[cap].strip():
                    cap -= 1
                if cap >= 0 and re.match(r"^\s*(?:\*\*)?" + captions.TABLE + r"\s?\d{0,3}\s?[.:：]",
                                         lines[cap]):
                    start = cap
                    cap -= 1
                    while cap >= 0 and not lines[cap].strip():
                        cap -= 1
                if cap >= 0 and (kept := _without_pointer(lines[cap])) != lines[cap]:
                    # the sentence introducing the dropped table goes with it
                    lines[cap] = kept
                drop.append((start, end))
            else:
                for label, value, _, _ in rows:
                    if re.search(r"\d", value):
                        seen.setdefault(label, re.sub(r"[^\d.]", "", value))
        for start, end in reversed(drop):
            del lines[start:end]
        out.append({**sec, "content": re.sub(r"\n{3,}", "\n\n", "\n".join(lines))} if drop else sec)
    return out


#: talk about writing instructions the reader never saw (incl. checks of settled blocks)
_PROMPT_TALK = re.compile(
    r"쓸 수 있는 수치|수치 목록|요청 자료(?:에|의|로)|작성 지침|아직 (?:작성|쓰이)지 않았|개요(?:에|의) 따르면"
    r"|(?:확정|계산)\s{0,2}블록|확정 날짜 블록"
    r"|[×x*]\s{0,2}[\d.,]{1,12}\s{0,2}=\s{0,2}[\d,]{1,20}\s{0,2}원[^.\n]{0,80}?(?:과|와)\s{0,2}"
    r"(?:다릅니다|다르다|달라|일치하지\s{0,2}않)"
    r"|본\s{0,2}섹션|[\"「]?\d{2,4}\s{0,2}자\s{0,2}내외[\"」]?\s{0,2}로|(?:한두|두세|\d)\s{0,2}문장으로\s{0,2}압축"
)
#: writer's note to itself, 「[[확정 수치 검토: … 압축.]]」; not a figure mark or a citation
_WRITER_NOTE = re.compile(r"\[\[(?!\s*그림\s*[:：])(?!\s*\d{1,3}\s*\]\])(?:(?!\n\s*\n)[^\[\]]){2,3000}\]\]")
#: note left open to the paragraph's end, or closed with its opening already gone
_OPEN_NOTE = re.compile(r"\[\[(?!\s*그림\s*[:：])(?!\s*\d{1,3}\s*\]\])[^\[\]\n]{20,}$", re.M)
_CLOSED_NOTE_TAIL = re.compile(r"^(?:(?!\n\s*\n)[^\[\]]){0,3000}?\]\](?!\()", re.M)


def drop_writer_notes(body: str) -> str:
    """`[[…]]` notes the writer left itself removed whole, never sentence by sentence."""
    if "]]" not in body and "[[" not in body:
        return body
    out = _WRITER_NOTE.sub("", body)
    out = _OPEN_NOTE.sub("", out)
    out = _CLOSED_NOTE_TAIL.sub(lambda m: "" if "[[" not in m.group(0) else m.group(0), out)
    out = re.sub(r"[ \t]+\n", "\n", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip("\n") + ("\n" if body.endswith("\n") else "")
_LONE_LANGUAGE = re.compile(r"(?m)^```[ \t]*\n(callout|kpi|cards|diagram|mermaid|chart)[ \t]*$")
_TABLE_CAPTION_LINE = re.compile(r"^\s*(?:\*\*)?" + captions.TABLE + r"\s?(?:\d{1,3})?[.:]")


def _cells(line: str) -> list[str]:
    return line.strip().strip("|").split("|")


def drop_cut_rows(body: str) -> str:
    """Truncated table rows dropped; empty tables lose their caption."""
    lines = body.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith("|"):
            out.append(lines[i])
            i += 1
            continue
        block = []
        while i < len(lines) and lines[i].lstrip().startswith("|"):
            block.append(lines[i])
            i += 1
        width = len(_cells(block[0]))
        kept = [row for row in block
                if row.rstrip().endswith("|") or len(_cells(row)) >= width]
        rows = [row for row in kept[1:] if not re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", row)]
        if len(block) > 2 and not rows:
            while out and not out[-1].strip():
                out.pop()
            if out and _TABLE_CAPTION_LINE.match(out[-1]):
                out.pop()
            continue
        out.extend(kept)
    return "\n".join(out)


def drop_prompt_talk(body: str) -> str:
    """Instruction-talk sentences removed; empty paragraphs dropped."""
    out = []
    for line in body.split("\n"):
        if line.lstrip().startswith(("|", "```", "!", "#")) or not _PROMPT_TALK.search(line):
            out.append(line)
            continue
        kept = "".join(m.group(0) for m in _SENTENCE.finditer(line + " ")
                       if not _PROMPT_TALK.search(m.group(0)))
        rest = _SENTENCE.sub("", line + " ").strip()
        line = (kept + (" " + rest if rest and not _PROMPT_TALK.search(rest) else "")).strip()
        if line:
            out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


#: fences drawn as blocks; others printed as text
_DRAWN_FENCES = ("mermaid", "callout", "kpi", "cards", "diagram", "chart")


def unfence_pictures(body: str) -> str:
    """Code fence holding a picture, or prose fenced as markdown, unwrapped."""
    lines = body.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        opening = re.match(r"^\s{0,16}```\s{0,16}([\w-]{0,100})\s{0,200}$", lines[i])
        if not opening:
            out.append(lines[i])
            i += 1
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip().startswith("```"):
            j += 1
        if opening.group(1).lower() in _DRAWN_FENCES:
            # drawn block copied with its closing fence
            out.extend(lines[i:j + 1])
            i = j + 1
            continue
        inner = lines[i + 1:j]
        if (opening.group(1).lower() in _PROSE_FENCES
                or any(_FIGURE_LINE.match(x.strip()) or "](data:image/" in x for x in inner)
                or (not opening.group(1) and (_fenced_table(inner) or _fenced_prose(inner)))):
            # a picture, prose wrapped as 「```markdown」 or in a bare fence, or a table with
            # its caption in a bare fence: the body itself
            out.extend(inner)
        else:
            out.extend(lines[i:j + 1])
        i = j + 1
    return "\n".join(out)


#: words of a tool or API error message: 「required_context_missing」, 「Provide the … argument」
_ERROR_WORDS = re.compile(
    r"\b(?:error|errors|missing|required|argument|arguments|parameter|context|tool|invalid|"
    r"unable|cannot|failed|failure|exception|provide|undefined|null|denied|timeout)\b"
    r"|\b[a-z]{2,20}(?:_[a-z]{2,20}){1,5}\b",
    re.I,
)


def error_text(body: str, request: str = "") -> bool:
    """Whether a section of a Korean document is a tool or error message instead of prose
    (「required_context_missing / Required context is missing. Provide the … argument」)."""
    text = re.sub(r"```.*?```", " ", body or "", flags=re.S)
    text = "\n".join(ln for ln in text.split("\n") if not ln.lstrip().startswith(("|", "!")))
    hangul = len(re.findall(r"[가-힣]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if latin < 20 or hangul > latin * 0.25:
        return False
    if request and len(re.findall(r"[가-힣]", request)) < len(re.findall(r"[A-Za-z]", request)):
        return False  # an English document
    return len(_ERROR_WORDS.findall(text)) >= 2


def _fenced_table(inner: list[str]) -> bool:
    """Lines of a bare fence that are only a Markdown table: its rows with a rule row, and a
    caption (「**표 1. …**」) or blank lines around them."""
    rows = [x.strip() for x in inner if x.strip()]
    return (any(_TABLE_RULE.match(x) for x in rows)
            and all(x.startswith("|") or _CAPTION_LINE.match(x) for x in rows))


#: code's marks, which no sentence of the document carries: braces, semicolons, calls
_CODE_MARK = re.compile(
    r"[{};=<>$\\]|[A-Za-z_][A-Za-z0-9_]{0,40}\(|^\s{0,8}(?:def|class|import|return|from)\s")


def _fenced_prose(inner: list[str]) -> bool:
    """Lines of a bare fence that are only Korean sentences (「… 열었습니다.」): the document's
    own paragraph."""
    lines = [x.strip() for x in inner if x.strip()]
    return bool(lines) and all(
        x.rstrip(")」] ").rstrip(".!?")[-1:] in ("다", "요", "음", "함")
        and len(re.findall(r"[가-힣]", x)) >= len(x) // 3 and not _CODE_MARK.search(x)
        for x in lines)


#: fence language that only wraps document prose: 「```markdown」
_PROSE_FENCES = ("markdown", "md", "text", "txt", "plain", "plaintext")


_JSON_PROSE_FENCE = re.compile(r"```json[ \t]{0,8}\n(\{[\s\S]{0,200000}?\})\s{0,8}\n```")


_KPI_ROW = re.compile(r"^\s{0,3}(?![|`#>*-])[^|\n`]{1,24}?\s\|\s[^|\n`]{1,48}$")
_KPI_EDGE = re.compile(r"^\s{0,3}`{1,2}\s{0,2}(?:kpi)?\s{0,2}$", re.I)


def mend_kpi_fences(body: str) -> str:
    """Loose KPI rows wrapped in a ```kpi fence."""
    if " | " not in (body or ""):
        return body
    lines = body.split("\n")
    out: list[str] = []
    fenced = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append(line)
            i += 1
            continue
        if fenced:
            out.append(line)
            i += 1
            continue
        opened = bool(_KPI_EDGE.match(line))
        j = i + 1 if opened else i
        rows: list[str] = []
        while j < len(lines) and (_KPI_ROW.match(lines[j]) or not lines[j].strip()):
            if lines[j].strip():
                rows.append(lines[j].strip())
            j += 1
        closed = opened and j < len(lines) and bool(_KPI_EDGE.match(lines[j]))
        bare = not opened and 2 <= len(rows) <= 4 and all(re.match(r"[\d+\-−]", r) for r in rows)
        if rows and len(rows) <= 4 and (closed or bare):
            out += ["```kpi", *rows, "```"]
            i = j + 1 if closed else j
            if not closed and i < len(lines) and not lines[i - 1].strip():
                out.append("")
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


#: droppable all-empty columns; sign columns stay
_DROPPABLE_COLUMN = re.compile(r"기한|마감|완료\s{0,2}(?:예정)?일|일정|비고")


def drop_empty_columns(body: str) -> str:
    """All-empty 기한·비고 column dropped, caption too."""
    if "|" not in (body or ""):
        return body
    lines = body.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith("|"):
            out.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and lines[j].lstrip().startswith("|"):
            j += 1
        block = lines[i:j]
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in block]
        rule = next((k for k, row in enumerate(rows)
                     if row and all(re.fullmatch(r":?-{2,}:?", c) for c in row if c)), None)
        body_rows = rows[rule + 1:] if rule == 1 else []
        width = len(rows[0])
        empty = [c for c in range(width)
                 if len(body_rows) >= 2 and c > 0 and _DROPPABLE_COLUMN.search(rows[0][c])
                 and all(c >= len(r) or r[c] in ("", "-", "—") for r in body_rows)]
        if empty and len(empty) < width - 1 and all(len(r) == width for r in rows):
            gone = {rows[0][c] for c in empty}
            block = ["| " + " | ".join(c for k, c in enumerate(r) if k not in empty) + " |"
                     for r in rows]
            for at in (len(out) - 1, len(out) - 2):
                if 0 <= at < len(out) and _CAPTION_LINE.match(out[at] or ""):
                    for name in gone:
                        out[at] = re.sub(rf"\s{{0,2}}[·,/]\s{{0,2}}{re.escape(name)}(?=\s|$|[·,/])", "", out[at])
            if j < len(lines) and _CAPTION_LINE.match(lines[j] or ""):
                for name in gone:
                    lines[j] = re.sub(rf"\s{{0,2}}[·,/]\s{{0,2}}{re.escape(name)}(?=\s|$|[·,/])", "", lines[j])
        out += block
        i = j
    return "\n".join(out)


#: final-digit sound for particle agreement
_DIGIT_CODA = {"0": "ㅇ", "1": "ㄹ", "2": "", "3": "ㅁ", "4": "", "5": "", "6": "ㄱ",
               "7": "ㄹ", "8": "ㄹ", "9": ""}
_PARTICLES = {"은": ("은", "는"), "는": ("은", "는"), "이": ("이", "가"), "가": ("이", "가"),
              "을": ("을", "를"), "를": ("을", "를"), "과": ("과", "와"), "와": ("과", "와"),
              "으로": ("으로", "로"), "로": ("으로", "로")}


def fix_number_particles(text: str) -> str:
    """Particle after a figure/table number agrees with its reading (「표 1은」)."""
    def agree(m: re.Match) -> str:
        number, particle = m.group(2), m.group(3)
        coda = "ㅂ" if number.endswith("0") and len(number) > 1 else _DIGIT_CODA[number[-1]]
        closed, opened = _PARTICLES[particle]
        if particle in ("으로", "로"):
            pick = opened if coda in ("", "ㄹ") else closed
        else:
            pick = closed if coda else opened
        return f"{m.group(1)}{pick}"
    return re.sub(r"((?:그림|표) (\d{1,3}))(으로|로|은|는|이|가|을|를|과|와)(?=[\s,.)」]|$)", agree, text)


_ABBREVIATION_END = re.compile(r"(?:\bvs|\be\.g|\bi\.e|\bet al|\bcf|\bFig|\bEq|\bNo|\bpp?)\.$", re.I)


def split_long_paragraphs(body: str, limit: int = 400) -> str:
    """Long prose paragraphs split at sentence ends; blocks and sentences intact."""
    out: list[str] = []
    fenced = False
    body = re.sub(r"(?m)^([^|\n][^\n]*)\n(?=\|)", r"\1\n\n", body or "")
    for block in re.split(r"\n\s*\n", body):
        stripped = block.strip()
        if stripped.count("```") % 2:
            fenced = not fenced
        prose = (
            not fenced
            and "```" not in stripped
            and len(stripped) > limit
            and not re.match(r"^(?:\||#|>|[-*+]\s|[□■○◦ㅇㆍ·∙※]\s|\d{1,3}[.)]\s|\[\[)", stripped)
            and "\n|" not in stripped
        )
        if not prose:
            out.append(block)
            continue
        sentences = re.split(r"(?<=[.!?。])" + units.NO_NUMBER_DOT_BREAK + r"(?:\s+)(?=[^\s])", stripped)
        # abbreviation dots don't end sentences
        merged: list[str] = []
        for sentence in sentences:
            if merged and _ABBREVIATION_END.search(merged[-1]):
                merged[-1] += " " + sentence
            else:
                merged.append(sentence)
        sentences = merged
        chunk: list[str] = []
        size = 0
        for sentence in sentences:
            if chunk and size >= 150 and size + len(sentence) > limit:
                out.append(" ".join(chunk))
                chunk, size = [], 0
            chunk.append(sentence)
            size += len(sentence)
            if size >= 180 and (len(chunk) >= 3 or size >= 330):
                out.append(" ".join(chunk))
                chunk, size = [], 0
        if chunk:
            if out and size < 120 and out[-1] and not out[-1].startswith(("|", "#", "```")):
                out[-1] = out[-1] + " " + " ".join(chunk)
            else:
                out.append(" ".join(chunk))
    return "\n\n".join(out)


def demote_subheadings(body: str) -> str:
    """In-section `##`/`#` demoted to `###`; fenced code untouched."""
    out, fenced = [], False
    for line in (body or "").split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and re.match(r"^#{1,2}\s+\S", line):
            line = "###" + line.lstrip("#")
            line = re.sub(r"^###(?=\S)", "### ", line)
        out.append(line)
    return "\n".join(out)


def _without_own_heading(body: str, heading: str) -> str:
    """Section text minus a repeated own heading."""
    lines = body.lstrip().split("\n", 1)
    first = re.sub(r"^#{1,6}\s*|\*+", "", lines[0]).strip()
    # lone bold first line is a heading
    if (
        re.fullmatch(r"\*\*[^*\n]{1,40}\*\*\s*", lines[0])
        and not re.search(r"[.!?。]", lines[0])
        and len(lines) > 1
    ):
        return lines[1].lstrip()
    if first != heading.strip() and (
        re.match(r"^#{1,6}\s+", lines[0]) or re.fullmatch(r"\*\*.+\*\*\s*", lines[0])
    ):
        # numbered headings may repeat the outline; numbered lists stay
        first = re.sub(r"^\d+[.)]\s+", "", first)
    if first and first == heading.strip():
        return lines[1].lstrip() if len(lines) > 1 else ""
    # short title-like first line matching the heading: a renamed heading
    if (
        len(lines) > 1
        and len(first) <= 40
        and not re.search(r"[.!?。:|]", first)
        and lines[1].startswith("\n")
    ):
        a, b = _heading_grams(first), _heading_grams(heading)
        if a and b and (len(a & b) / len(b) >= 0.8 or len(a & b) / len(a) >= 0.8):
            return lines[1].lstrip()
    return body


def _heading_grams(text: str) -> set[str]:
    plain = re.sub(r"[^가-힣A-Za-z0-9]", "", text)
    return {plain[i : i + 2] for i in range(len(plain) - 1)} if len(plain) > 1 else {plain}


def _results_without_data(request: str, attached: list[str], *, web: bool = False) -> bool:
    """Request needs material nothing attached carries; `web`: search is on this turn, so a
    research request (「…동향을 조사해서」) has its material coming."""
    if any(block.strip() for block in attached) or _carries_material(request):
        return False
    if web and _from_the_web(request):
        # a market or trend study searched this turn: only an upload it points at is missing
        # (「회의 녹취 요약 서비스 시장 조사」 names 녹취 as the topic, not as material)
        return bool(_UPLOAD.search(request))
    if _MATERIAL.search(request):
        return True
    if not _RESULTS.search(request):
        return False
    return not deck_rules.layouts.has_numbers(request, [])


def _fold_alternatives(headings: list[str], alternatives: list[str]) -> list[str]:
    """Per-alternative sections merged into one 대안 비교."""
    if not alternatives or not headings:
        return headings
    names = [a for a in alternatives if len(a) >= 2]
    keep: list[str] = []
    dropped = 0
    for h in headings:
        compact = h.replace(" ", "")
        if any(n.replace(" ", "") in compact for n in names) and "비교" not in h:
            dropped += 1
            continue
        keep.append(h)
    if dropped and not any("비교" in h for h in keep):
        at = next((i + 1 for i, h in enumerate(keep) if "계산" in h or "전제" in h), None)
        keep.insert(min(len(keep), 2) if at is None else at, "대안 비교")
    return keep


#: restarted phrase: same noun under two particles, first adverbial (「방향으로 방향을」)
_DOUBLED = re.compile(
    r"(?<![가-힣])([가-힣]{2,6})(으로|로|에서|에게|에|의|와|과|도)\s+"
    r"\1(으로|로|에서|에게|에|을|를|이|가|은|는|의|와|과|도)(?![가-힣])"
)


def undouble_words(text: str) -> str:
    """Restarted phrase keeps its second half; tables and code untouched."""
    out = []
    fenced = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
        if fenced or line.lstrip().startswith("|"):
            out.append(line)
            continue
        out.append(_DOUBLED.sub(lambda m: f"{m.group(1)}{m.group(3)}", line))
    return "\n".join(out)
