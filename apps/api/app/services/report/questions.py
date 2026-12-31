"""Question sets carried and answered."""

from __future__ import annotations

import re

from app.services.context import instruction_part
from app.services.report.common import log
from app.services.report.genres import _REFERENCE_HEADING

_QUESTION_NUMBER = re.compile(
    r"^\s{0,16}(?:#{1,4}\s{0,8})?(?:\*\*)?\s{0,8}(?:\[?\d{1,2}\s?[.)\]번]|[①-⑩]|문항\s?\d{1,2}|Q\d{1,2})"
)
#: 「(?<!십)시오」: notices' 「주십시오」 isn't a question
_ASKS = re.compile(r"\?|(?<!십)시오\.?|것은\??\s{0,16}(?:\*\*)?\s{0,16}$|무엇인가|설명하라|쓰라")
_ASKED_FOR = re.compile(r"문항|평가|퀴즈|시험|문제")
_QUESTION_TAIL = re.compile(
    r"^(?:[①-⑩]|\(?[1-5가-마]\)|[-*+]\s|\||>|---|#{1,4}\s{0,8}(?:\*\*)?\s{0,8}(?:정답|해설|채점|모범)|"
    r"(?:\*\*)?\s{0,8}(?:정답|해설|풀이|채점|"
    r"모범|예시\s?답|배점|평가\s?기준|부분\s?점수|오답|\d{1,2}\s?점)|.{0,40}\d{1,2}\s?점\)?$)"
)
_ASSESSMENT_HEADING = re.compile(r"평가|문항|퀴즈")


def _question_lines(text: str) -> list[int]:
    """Lines opening a question, incl. bare numbers whose next line asks."""
    lines = text.split("\n")
    found = []
    for i, line in enumerate(lines):
        if not _QUESTION_NUMBER.match(line):
            continue
        if _ASKS.search(line) or (
            len(line) < 60 and i + 1 < len(lines) and _ASKS.search(lines[i + 1])
            and not _QUESTION_NUMBER.match(lines[i + 1])
        ):
            found.append(i)
    return found


def _stem_of(lines: list[str], i: int) -> str:
    """Asking words of the question at line `i`."""
    return lines[i] if _ASKS.search(lines[i]) or i + 1 >= len(lines) else lines[i + 1]


def _stem_key(line: str) -> str:
    stem = _QUESTION_NUMBER.sub("", line)
    stem = re.sub(r"\([^)]{0,20}\)", "", stem)
    return re.sub(r"[^가-힣A-Za-z0-9]", "", stem)[:12]


#: a line that opens another piece of the material: a file's bold name in a project's
#: knowledge block (「**04강_가상화의_원리.pdf**」) or a heading, unless it belongs to the set
_PIECE = re.compile(r"^(?:\*\*[^*\n]{2,200}\*\*|#{1,3}\s.{1,200})$")
_SET_PART = re.compile(r"정답|해설|채점|모범|문항|문제|평가|퀴즈|객관식|서술형|단답형")
#: a file's own name in bold always opens another piece, whatever it is called
_FILE_PIECE = re.compile(r"^\*\*[^*\n]{1,200}\.[A-Za-z0-9]{2,5}\*\*$")


def opens_piece(line: str) -> bool:
    """Whether `line` starts another piece of the material than the questions above it."""
    line = line.strip()
    return bool(_FILE_PIECE.match(line) or (_PIECE.match(line) and not _SET_PART.search(line)))


#: lines between two questions of one set at most (a reading passage fits)
_SET_GAP = 60


def _question_runs(lines: list[str], stems: list[int]) -> list[list[int]]:
    """Questions grouped into sets; a set ends where another piece of the material opens
    before the next question, or the next question is far away."""
    runs: list[list[int]] = []
    for stem in stems:
        if runs:
            last = runs[-1][-1]
            if stem - last <= _SET_GAP and not any(
                    opens_piece(line) for line in lines[last + 1:stem]):
                runs[-1].append(stem)
                continue
        runs.append([stem])
    return runs


def question_set(material: str) -> str:
    """The material's question set (5+ questions in one piece), as written."""
    lines = (material or "").split("\n")
    stems = max(_question_runs(lines, _question_lines(material or "")), key=len, default=[])
    if len(stems) < 5:
        return ""
    # last question ends at the first non-question line
    end = stems[-1] + 1
    after_blank = False
    answers = 0  # inside a 「## 정답 및 해설」 section: its heading level
    while end < len(lines):
        line = lines[end].strip()
        heading = re.match(r"^(#{1,4})\s", line)
        if re.match(r"^(?:검색어:|본문 발췌:|출처: https?://|\[\d{1,3}\] )", line):
            break
        # bold title after a gap starts the next piece
        if (after_blank and re.fullmatch(r"\*\*[^*]{2,60}\*\*", line)
                and not re.search(r"정답|해설|채점|모범|문항|\d", line)):
            break
        if heading and re.search(r"정답|해설|채점|모범", line):
            answers = answers or len(heading.group(1))
        elif answers:
            if heading and len(heading.group(1)) <= answers:
                break
        # plain line ends a question only after a blank
        elif line and not _QUESTION_TAIL.match(line) and after_blank:
            break
        after_blank = not line
        end += 1
    while end > stems[-1] + 1 and not lines[end - 1].strip():
        end -= 1
    block = [line for line in lines[stems[0]:end] if line.strip() != "---"]
    # inner headings as bold lines
    block = [re.sub(r"^\s{0,16}#{1,4}\s{0,16}(.{1,2000}?)\s{0,64}$", r"**\1**", line) for line in block]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(block)).strip()


def carry_question_set(sections: list[dict], material: str, request: str) -> list[dict]:
    """Material questions carried verbatim."""
    if not _ASKED_FOR.search(instruction_part(request)):
        return sections
    block = question_set(material)
    if not block:
        return sections
    body = re.sub(r"[^가-힣A-Za-z0-9]", "", "\n".join(str(s.get("content") or "") for s in sections))
    # the set's own questions, not every numbered question elsewhere in the material
    given = block.split("\n")
    keys = [k for k in (_stem_key(_stem_of(given, i)) for i in _question_lines(block)) if k]
    if not keys or sum(1 for k in keys if k in body) >= 0.6 * len(keys):
        return sections
    body_idx = [i for i, s in enumerate(sections)
                if not _REFERENCE_HEADING.search(str(s.get("heading") or ""))]
    if not body_idx:
        return sections
    target = next((i for i in body_idx
                   if _ASSESSMENT_HEADING.search(str(sections[i].get("heading") or ""))),
                  body_idx[-1])
    out = [dict(s) for s in sections]
    out[target]["content"] = (
        str(out[target].get("content") or "").rstrip() + "\n\n**평가 문항**\n\n" + block
    )
    log.info("carried %d questions into %r", len(keys), out[target].get("heading"))
    return out
