"""Text that says the same thing twice."""

from __future__ import annotations

import re

from app.services import units
from app.services.report.numbers import _LEANS_BACK, _LINE_LEAD, _LIST_LEAD, _SPACED_SENTENCE_END

_KPI_FENCE = re.compile(r"^```kpi\b.*?^```\s*$", re.S | re.M)


#: prose subtraction is scratch work; cost workings stay
_SHOWN_ARITHMETIC = re.compile(
    r"(?<![\d.])\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}[-−–]\s{0,8}\d[\d,]{0,15}(?:\.\d{1,15})?\s{0,8}=\s{0,8}(\d[\d,]{0,15}(?:\.\d{1,15})?)"
)
_NUMBER_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?")
#: typed 개조식 markers count as list lines
_GAEJO_MARKS = ("□", "■", "○", "◦", "ㅇ", "ㆍ", "·", "∙", "※")
_SENTENCE_END = re.compile(r"(?<=[.!?。])" + units.NO_NUMBER_DOT_BREAK + r"\s{1,8}|(?<=다\.)\s{0,8}(?=[가-힣A-Za-z(「\d])")


def _number_keys(text: str) -> set[str]:
    return {m.group(0).replace(",", "") for m in _NUMBER_TOKEN.finditer(text)}


def _collapse_arithmetic(body: str) -> str:
    """Prose scratch arithmetic collapsed to its result."""
    out = []
    fenced = False
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
        if fenced or line.lstrip().startswith("|"):
            out.append(line)
        else:
            out.append(_SHOWN_ARITHMETIC.sub(r"\1", line))
    return "\n".join(out)


#: where a sentence's clauses part: 「…하며, …」
_CLAUSE_BREAK = re.compile(r",\s")


def _says_more(sentence: str) -> bool:
    """Whether a sentence has a clause of its own with no figure (「…4% 허용 여부를 결재받아야
    하며, 영남 출고 SLA 협의 자리가 필요합니다」): more than the row's figures read back."""
    clauses = _CLAUSE_BREAK.split(sentence)
    return len(clauses) > 1 and any(
        not _NUMBER_TOKEN.search(c) and len(re.findall(r"[가-힣A-Za-z]", c)) >= 8
        for c in clauses)


def trim_table_echo(body: str) -> str:
    """Sentences only echoing same-section table cells dropped; last prose sentence kept."""
    lines = body.split("\n")
    table_cells: set[str] = set()
    for line in lines:
        if line.lstrip().startswith("|"):
            for cell in line.strip().strip("|").split("|"):
                table_cells |= _number_keys(cell)
    if len(table_cells) < 2:
        return _collapse_arithmetic(body)
    out: list[str] = []
    fenced = False
    prose_kept = 0
    for line in lines:
        if line.strip().startswith("```"):
            fenced = not fenced
            out.append(line)
            continue
        if fenced or line.lstrip().startswith(("|", "#", "-", "*", ">", *_GAEJO_MARKS)) or not line.strip():
            out.append(line)
            continue
        line = _SHOWN_ARITHMETIC.sub(r"\1", line)
        sentences = [x.strip() for x in _SENTENCE_END.split(line) if x.strip()]
        keep = []
        for sentence in sentences:
            numbers = _number_keys(sentence)
            # an echo: the row's figures and nothing more; who decided what stays (회의록)
            echo = (len(numbers) >= 2 and numbers <= table_cells and not _DECIDED.search(sentence)
                    and not _says_more(sentence))
            keep.append(not echo or bool(_ENUMERATED.match(sentence)))
        # a cut sentence the next kept one leans on comes back
        for i in range(len(sentences) - 2, -1, -1):
            if not keep[i] and keep[i + 1] and _LEANS_BACK.match(sentences[i + 1]):
                keep[i] = True
        kept = [x for x, k in zip(sentences, keep, strict=True) if k]
        prose_kept += len(kept)
        if kept:
            out.append(" ".join(kept))
    if prose_kept == 0:
        return _SHOWN_ARITHMETIC.sub(r"\1", body)
    return "\n".join(out)


_LEADING_CONCLUSION = re.compile(r"결론|요약|제언|권고|핵심\s*요약|executive|summary", re.I)


def _section_text(section: dict) -> str:
    return re.sub(r"<[^>]{1,2000}>", " ", str(section.get("content") or ""))


def trim_leading_conclusion(sections: list[dict]) -> list[dict]:
    """Front-loaded conclusion drops restatements of later numbers; never emptied."""
    if len(sections) < 2 or not _LEADING_CONCLUSION.search(str(sections[0].get("heading") or "")):
        return sections
    body = str(sections[0].get("content") or "")
    if str(sections[0].get("format") or "markdown") != "markdown":
        return sections
    trimmed, cut = trim_restatements(body, [_section_text(s) for s in sections[1:]])
    if cut and trimmed.strip():
        sections[0] = {**sections[0], "content": trimmed}
    return sections


_KO_COUNT = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6}
_SENTENCE_ASK = re.compile(
    r"(요약|결론|서론|개요|배경|제언|권고|도입)[은는이가도]?\s{0,8}(?:절|부분|문단)?[은는이가도]?\s{0,8}"
    r"(한|두|세|네|다섯|여섯|\d{1,15})\s{0,8}문장(?:\s{0,8}(?:으로|이내|이하|안에|까지|만))?"
)


def requested_sentence_counts(request: str) -> dict[str, int]:
    """Requested sentence counts per section."""
    out: dict[str, int] = {}
    for m in _SENTENCE_ASK.finditer(request or ""):
        count = _KO_COUNT.get(m.group(2)) or int(m.group(2)) if m.group(2) else None
        if count:
            out[m.group(1)] = count
    return out


def enforce_sentence_counts(sections: list[dict], request: str) -> list[dict]:
    """Sentence-count limits applied to prose only."""
    wanted = requested_sentence_counts(request)
    if not wanted:
        return sections
    for index, section in enumerate(sections):
        heading = str(section.get("heading") or "")
        count = next((n for word, n in wanted.items() if word in heading), None)
        if not count or str(section.get("format") or "markdown") != "markdown":
            continue
        body = str(section.get("content") or "")
        out, seen, fenced = [], 0, False
        for line in body.split("\n"):
            if line.strip().startswith("```"):
                fenced = not fenced
            if fenced or not line.strip() or line.lstrip().startswith(("|", "#", "-", "*", ">", "!", *_GAEJO_MARKS)):
                out.append(line)
                continue
            kept = []
            for sentence in _SENTENCE_END.split(line):
                if not sentence.strip():
                    continue
                if seen < count:
                    kept.append(sentence.strip())
                    seen += 1
            if kept:
                out.append(" ".join(kept))
        if seen > count or out != body.split("\n"):
            sections[index] = {**section, "content": "\n".join(out).strip() + "\n"}
    return sections


_FILLER = re.compile(
    r"(명시되어 있지 않습니다|확인되지 않았습니다|자료에 (?:다른|별도의) [^.]*없습니다|"
    r"고려할 필요가 있습니다|중요한 역할을 합니다|할 수 있을 것으로 보입니다|"
    r"필요할 것으로 판단됩니다|주목할 만합니다|의미가 있다고 할 수 있습니다)"
)
_NUMBER_FACT = re.compile(r"(?<![A-Za-z\d])\d[\d,.]*(?:\s*(?:만|억|천))?[가-힣%]?")


_PARTICLE = re.compile(
    r"(되었습니다|였습니다|이었습니다|했습니다|합니다|됩니다|입니다|습니다|되었고|이었고|였고|"
    r"되었|되어|하였|하여|했다|한다|하는|하고|하며|이며|으며|에서는|에서|으로|은|는|이|가|을|를|"
    r"의|에|로|와|과|도|된|한|며)$"
)
#: filler words; restatement still counts
_CONNECTIVES = frozenset(
    "이번 총 동안 기간 대상 기준 통해 위해 경우 또한 그리고 이후 당시 전체 각각 모두 해당 "
    "진행 운영 실시 수행 소속 포함 전제 결과 과정 중 및 등".split()
)


def _stems(text: str) -> set[str]:
    """Content-word stems; short stems and connectives excluded."""
    out = set()
    for word in re.findall(r"[가-힣A-Za-z]{2,}", text):
        stem = _PARTICLE.sub("", word) or word
        if len(stem) >= 2 and stem not in _CONNECTIVES:
            out.add(stem)
    return out


#: Formula or numbered step: never a restatement to trim (「… = N(명) × 9,900원 × 12개월」, 「2단계」).
_WORKED_LINE = re.compile(r"[=×÷]|\d\s?[x*/]\s?\d|(?:^|\s|\()\d{1,2}\s?단계")
_ASSESSMENT_LINE = re.compile(
    r"[①-⑩]|^\s*(?:\*\*)?(?:서술형\s?)?\d{1,2}\s?[.)번](?:\*\*)?\s|^\s*\*\*서술형|"
    r"\d{1,2}\s?점\)|[?？]\s{0,8}$|(?:정답|모범\s?답|채점|배점|보기)\s?[:：]|시오\.?\s{0,8}$"
)
#: A decision, who made it, or the sign-off it waits on.
_DECIDED = re.compile(r"결정|승인|결재|합의|제안|요청|지시|확정|하기로|않기로|보류")
#: one item of a counted run (「첫째, …」 … 「셋째, …」): cutting one breaks the run
_ENUMERATED = re.compile(r"^(?:[-*+]\s+)?(?:첫째|둘째|셋째|넷째|다섯째|여섯째|마지막으로)(?=[\s,])")
#: section heading asking a question: 「Q7. 신청 기간과 방법은?」
QUESTION_HEADING = re.compile(r"\?\s*$|^\s*(?:Q|문)\s?\d{1,2}\b")
#: line asking a question: 「**Q2. 신청 기간은?**」
_QUESTION_LINE = re.compile(r"\?\s*(?:\*\*|__)?\s*$")


def trim_restatements(
    body: str, earlier: list[str], *, keep_items: bool = False, question: bool = False
) -> tuple[str, list[str]]:
    """`(body, cut sentences)`: pure restatements and filler dropped; blocks kept, never emptied.
    An answer's lead sentence (after a question heading or line) and any sentence the next one
    leans on (「이 …」, 「둘째,」) stay."""
    if not body.strip():
        return body, []
    # pool grows sentence by sentence
    earlier_text = " ".join(earlier)
    earlier_numbers = set(_NUMBER_FACT.findall(earlier_text))
    earlier_words = _stems(earlier_text)
    has_table = any(line.strip().startswith("|") for line in body.split("\n"))
    # per line: (line, sentences or None, kept flags)
    rows: list[tuple[str, list[str] | None, list[bool]]] = []
    in_block = False
    answer_lead = question
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            in_block = not in_block
        if line.strip().startswith("|"):
            # reading a table back is a restatement
            cells = " ".join(
                c for c in line.split("|") if c.strip() and not set(c.strip()) <= set("-: ")
            )
            earlier_numbers |= set(_NUMBER_FACT.findall(cells))
            earlier_words |= _stems(cells)
        if (in_block or line.strip().startswith("|") or line.strip().startswith("#")
                or not line.strip() or _ASSESSMENT_LINE.search(line)
                or _WORKED_LINE.search(line)
                or keep_items and _LIST_LEAD.match(line).group(0).strip()):
            rows.append((line, None, []))
            if line.strip().startswith("#") and _QUESTION_LINE.search(line):
                answer_lead = True
            continue
        sentences = [x for x in _SPACED_SENTENCE_END.split(line) if x.strip()]
        flags: list[bool] = []
        for sentence in sentences:
            text = sentence.strip()
            numbers = set(_NUMBER_FACT.findall(text))
            words = _stems(text)
            # ratios of given numbers aren't new facts
            given = {n for n in numbers if n in earlier_numbers or re.fullmatch(r"\d{1,15}배", n)}
            restated = (
                bool(numbers)
                and numbers <= given
                and (
                    len(numbers) >= 2
                    and len(words - earlier_words) <= max(1, len(words) // 5)
                    # three given numbers together: same statement
                    or len(numbers) >= 3
                    and len(words - earlier_words) <= len(words) // 2
                    or len(numbers) == 1
                    and len(text) >= 8
                    and not (words - earlier_words)
                )
            )
            dangling = (
                not has_table
                and re.search(r"(?:위|아래|다음|이)\s*표(?:는|에서|를|가|의)", text)
                and re.search(r"(?:보여|나타내|정리|제시|요약)", text)
            )
            keep = (answer_lead or _QUESTION_LINE.search(text) or _ENUMERATED.match(text)
                    or not (restated or dangling or _FILLER.search(text)))
            # the question's answer is the sentence after it
            answer_lead = bool(_QUESTION_LINE.search(text))
            flags.append(bool(keep))
            if keep:
                earlier_numbers |= numbers
                earlier_words |= words
        rows.append((line, sentences, flags))
    # a cut sentence the next one leans on comes back; chains walk backwards
    chain: list[tuple[int, int] | None] = []
    for r, (line, sentences, _) in enumerate(rows):
        if sentences is None:
            if line.strip():
                chain.append(None)
            continue
        chain.extend((r, k) for k in range(len(sentences)))
    for i in range(len(chain) - 2, -1, -1):
        here, after = chain[i], chain[i + 1]
        if here is None or after is None:
            continue
        flags_here, flags_after = rows[here[0]][2], rows[after[0]][2]
        if (not flags_here[here[1]] and flags_after[after[1]]
                and _LEANS_BACK.match(rows[after[0]][1][after[1]].strip())):
            flags_here[here[1]] = True
    cut: list[str] = []
    out_lines: list[str] = []
    for line, sentences, flags in rows:
        if sentences is None:
            out_lines.append(line)
            continue
        if sentences and not any(flags) and not any(x.strip() for x in out_lines):
            # never emptied
            flags[0] = True
        cut.extend(x.strip() for x, f in zip(sentences, flags, strict=True) if not f)
        kept = [x for x, f in zip(sentences, flags, strict=True) if f]
        if kept and kept == sentences:
            out_lines.append(line)
        elif kept:
            # indent kept; marker kept if the first sentence went
            lead = (_LINE_LEAD if flags[0] else _LIST_LEAD).match(line).group(0)
            out_lines.append(lead + " ".join(k.strip() for k in kept))
        elif not sentences:
            out_lines.append(line)
    if not cut:
        return body, []
    return "\n".join(out_lines).strip() + "\n", cut


_FIGURE_BLOCK = re.compile(r"```(?:mermaid|chart)\b.*?```\n?(?:\*[^\n]*\*\n?)?", re.S)
_FIGURE_KEYWORDS = {"graph", "flowchart", "LR", "TD", "TB", "RL", "style", "fill", "classDef",
                    "class", "subgraph", "end", "direction", "br", "hot", "mermaid", "chart"}


def _figure_words(block: str) -> set[str]:
    """Diagram label words without syntax."""
    body = re.sub(r"^```\w*|```$", "", block.strip(), flags=re.M)
    body = re.sub(r"\*[^\n]*\*\s*$", "", body)
    return {w for w in re.findall(r"[가-힣A-Za-z][가-힣A-Za-z0-9]{1,}", body) if w not in _FIGURE_KEYWORDS}


def drop_repeated_figures(text: str) -> str:
    """Duplicate diagram dropped (4/5 word overlap); captioned one kept."""
    blocks = list(_FIGURE_BLOCK.finditer(text))
    if len(blocks) < 2:
        return text
    words = [_figure_words(m.group(0)) for m in blocks]
    captioned = [bool(re.search(r"\*[^\n]*\*\s*$", m.group(0).strip())) for m in blocks]
    drop: set[int] = set()
    for i in range(len(blocks)):
        for j in range(i + 1, len(blocks)):
            a, b = words[i], words[j]
            if not a or not b:
                continue
            small, large = (a, b) if len(a) <= len(b) else (b, a)
            if len(small & large) / len(small) < 0.8:
                continue
            loser = i if (captioned[j] and not captioned[i]) else j
            drop.add(loser)
    if not drop:
        return text
    out = text
    for index in sorted(drop, reverse=True):
        m = blocks[index]
        out = out[: m.start()] + out[m.end():]
    return re.sub(r"\n{3,}", "\n\n", out).strip() + ("\n" if text.endswith("\n") else "")


def drop_kpi(text: str) -> str:
    """Every ```kpi block dropped; the numbers stay in the sentences and tables stating them."""
    if "```kpi" not in (text or ""):
        return text
    out = _KPI_FENCE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", out).strip() + ("\n" if text.endswith("\n") else "")
