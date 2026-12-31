"""Numbered captions of figures and tables."""

from __future__ import annotations

import re

from app.services import captions
from app.services.report.genres import _REFERENCE_HEADING
from app.services.report.markup import (
    _DANGLING_BRACKET,
    _DANGLING_REF,
    _FIGURE_LINE,
    _FIGURE_MARK,
    _FIGURE_OPEN,
    _FIGURE_REF,
    _TABLE_REF,
    _TRAILING_TABLE_CAPTION,
    _caption_text,
    figure_marks_out_of_tables,
    fix_number_particles,
)
from app.services.report.references import _renumber_references

#: a section named only for where it sits: its name is no table's caption
_GENERIC_SECTION = re.compile(r"(?:붙임|별첨|첨부|참고|부록|기타|비고)(?:\s?(?:자료|\d{1,2}))?")
#: a line titling the table under it: 「- 표: 교체 방식 비교」, 「[표] …」, 「<표 2> …」
_TABLE_TITLE = re.compile(
    r"^\s{0,8}(?:[-*•·]\s{1,3})?[*_]{0,2}\s{0,2}(?:\[\s?" + captions.TABLE + r"\s?\d{0,3}\s?\]"
    r"|[<〈《【]\s?" + captions.TABLE + r"\s?\d{0,3}\s?[>〉》】]"
    r"|" + captions.TABLE + r"\s?\d{0,3}\s?[.:：])\s{0,2}(?P<text>[^\n|]{1,80}?)\s{0,2}[*_]{0,2}\s*$")
#: a label or heading that leads into a table: 「## 교체 일정」, 「**예산 내역**」, 「차수별 일정:」
_LEAD_LABEL = re.compile(
    r"^\s{0,8}(?:#{1,6}\s+(?P<h>[^\n]{1,60}?)|(?:[-*•·]\s{1,3})?\*\*(?P<b>[^*\n]{1,40})\*\*\s{0,2}[:：]?"
    r"|(?:[-*•·]\s{1,3})?(?P<c>[^\n:：.。]{2,40})[:：])\s*$")


def _table_title(line: str) -> str | None:
    m = _TABLE_TITLE.match(line or "")
    return m.group("text").strip(" *_.:") if m else None


def _lead_caption(result: list[str]) -> str:
    """Caption from the line leading into a table, or the nearest heading above it."""
    k = len(result) - 1
    while k >= 0 and not result[k].strip():
        k -= 1
    if k >= 0 and (m := _LEAD_LABEL.match(result[k])) \
            and not re.match(r"\s*(?:\||\*\*" + captions.TABLE + r"\s?\d|\*" + captions.FIGURE
                             + r"\s?\d|!\[)", result[k]):
        return (m.group("h") or m.group("b") or m.group("c") or "").strip(" *_.:")
    for line in reversed(result[:max(k, 0)]):
        if (m := re.match(r"^\s{0,3}#{1,6}\s+(.{1,60}?)\s*$", line)):
            return m.group(1).strip(" *_")
    return ""


def caption_figures_and_tables(sections: list[dict]) -> list[dict]:
    """Figures captioned below, tables above, numbered in order; an English document's
    captions and references in English (「**Table 1. …**」, 「(Table 1)」)."""
    lang = captions.of_sections(sections)
    sections, mentioned = _renumber_references(sections, lang)
    figure_no = table_no = 0
    previous_table: tuple[list[str], str] | None = None
    out = []
    for sec in sections:
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")) or str(
            sec.get("format") or "markdown"
        ) != "markdown":
            out.append(sec)
            continue
        content = str(sec.get("content") or "")
        section_name = re.sub(r"^\s*(?:[\dⅠ-Ⅻ]{1,3}[.)]|[가-하][.)]|제\s?\d{1,2}\s?[장절])\s*", "",
                              str(sec.get("heading") or "")).strip(" *#")
        if _GENERIC_SECTION.fullmatch(section_name):
            section_name = ""
        used_titles: set[str] = set()
        # 「−」 lacks a PDF glyph; empty 「[]」; title-less 「표 4」 line
        content = content.replace("\u2212", "-")
        content = re.sub(r"\s?\[\s*\]", "", content)
        content = re.sub(r"(?m)^\s*" + captions.TABLE + r"\s?\d{1,3}\s*\n", "", content)
        lines = content.split("\n")
        result: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            figure = _FIGURE_LINE.match(line.strip())
            if figure:
                figure_no += 1
                title = _caption_text(figure.group("alt"), "그림") or figure.group("alt").strip()
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and (text := _caption_text(lines[j], "그림")):
                    title = title or text
                    lines[j] = ""
                label = captions.name("그림", figure_no, lang)
                if not _resolve_reference(result, lines, i, _FIGURE_REF, label) \
                        and label not in mentioned:
                    _point_from_paragraph_before(result, label)
                alt = captions.picture_alt(figure_no, title or captions.untitled("그림", lang), lang)
                result.append(f"![{alt}]({figure.group('src')})")
                i += 1
                continue
            if line.strip().startswith("```mermaid"):
                end = i + 1
                while end < len(lines) and not lines[end].strip().startswith("```"):
                    end += 1
                result.extend(lines[i : end + 1])
                figure_no += 1
                j = end + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                title = _caption_text(lines[j], "그림") if j < len(lines) else None
                if title is not None:
                    lines[j] = ""
                result.append("")
                result.append(captions.figure_caption(
                    figure_no, title or captions.untitled("도식", lang), lang))
                _resolve_reference(result, lines, i, _FIGURE_REF,
                                   captions.name("그림", figure_no, lang))
                i = end + 1
                continue
            if line.strip().startswith("|") and i + 1 < len(lines) and re.match(
                r"^\s{0,3}\|?\s{0,3}:?-{2,}", lines[i + 1]
            ):
                table_no += 1
                k = len(result) - 1
                while k >= 0 and not result[k].strip():
                    k -= 1
                if k >= 0 and re.fullmatch(r"\s{0,3}\*\*" + captions.TABLE + r"\s?\d{1,3}\.?\*\*\s*",
                                           result[k]):
                    # a bare number caption from an earlier pass: numbered again below
                    del result[k:]
                    k = len(result) - 1
                    while k >= 0 and not result[k].strip():
                        k -= 1
                given = (_caption_text(result[k], "표") or _table_title(result[k])) if k >= 0 \
                    else None
                if given is not None:
                    del result[k:]
                elif k >= 0 and (tail := _TRAILING_TABLE_CAPTION.search(result[k])):
                    # caption glued to the paragraph's last line lifted off
                    given = tail.group("text").strip(" *_.:")
                    result[k] = result[k][: tail.start()].rstrip()
                header = [c.strip(" *") for c in line.strip().strip("|").split("|") if c.strip()]
                end = i
                while end < len(lines) and lines[end].strip().startswith("|"):
                    end += 1
                if given is None:
                    k = end
                    while k < len(lines) and not lines[k].strip():
                        k += 1
                    if k < len(lines) and (below := _caption_text(lines[k], "표")) is not None:
                        given = below
                        lines[k] = ""
                # no caption given: the nearest label or heading, else a descriptive section
                # name, else the number alone; never its column names (「표 1. 항목·내용·비고」)
                title = given or next((t for t in (_lead_caption(result), section_name)
                                       if t and t not in used_titles), "")
                if title:
                    used_titles.add(title)
                    k = len(result) - 1
                    while k >= 0 and not result[k].strip():
                        k -= 1
                    if k >= 0 and re.fullmatch(r"\s{0,8}\*\*" + re.escape(title)
                                               + r"\*\*\s{0,2}[:：]?\s*", result[k]):
                        del result[k:]  # the bold label became the caption
                # table shaped like the previous takes its caption, number advanced
                if not given and previous_table and previous_table[0] == header:
                    step = re.search(r"(\d{1,2})\s?(차시|회차|주차|단계|일차|개월차)", previous_table[1])
                    if step:
                        title = (previous_table[1][: step.start(1)] + str(int(step.group(1)) + 1)
                                 + previous_table[1][step.end(1):])
                previous_table = (header, title)
                label = captions.name("표", table_no, lang)
                if not _resolve_reference(result, lines, i, _TABLE_REF, label) \
                        and label not in mentioned:
                    _point_from_paragraph_before(result, label)
                result.extend(["", captions.table_caption(table_no, title, lang), ""])
                result.extend(lines[i:end])
                i = end
                continue
            result.append(line)
            i += 1
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(result)).strip("\n")
        # dangling reference removed with its phrase
        if _FIGURE_REF in text or _TABLE_REF in text:
            # an English 「(see 〔표〕)」 goes whole
            text = _DANGLING_BRACKET.sub("", text) if lang == captions.EN else text
            text = re.sub(r"[ \t]{2,}", " ", _DANGLING_REF.sub(" ", text))
            text = re.sub(r" ([.,)])", r"\1", text)
            # a paragraph that began with the reference begins with its next word
            text = re.sub(r"(?m)^ (?=[^\s\-*+|>\d])", "", text)
        text = figure_marks_out_of_tables(text)
        text = fix_number_particles(_FIGURE_OPEN.sub("", _FIGURE_MARK.sub("", text)))
        out.append({**sec, "content": text})
    return out


def _resolve_reference(result: list[str], lines: list[str], at: int, ref: str, name: str) -> bool:
    """Nearest 〔그림〕/〔표〕 becomes the number; returns whether the text referenced it."""
    for k in range(len(result) - 1, -1, -1):
        if ref in result[k]:
            j = result[k].rfind(ref)
            result[k] = result[k][:j] + name + result[k][j + len(ref):]
            return True
    for k in range(at + 1, len(lines)):
        if ref in lines[k]:
            lines[k] = lines[k].replace(ref, name, 1)
            return True
    return False


def _point_from_paragraph_before(result: list[str], name: str) -> None:
    """Unreferenced figure/table cited at the end of the nearest prior prose paragraph."""
    for k in range(len(result) - 1, -1, -1):
        line = result[k].rstrip()
        if not line.strip():
            continue
        if re.match(r"^\s*#", line):
            return
        if re.match(r"^\s*(?:\||>|!\[|\*\*" + captions.TABLE + r"|\*" + captions.FIGURE
                    + r"|```|[-*+]\s|[□■○◦ㅇㆍ·∙※]\s|\d{1,3}[.)]\s)", line):
            continue
        m = re.search(r"(\s?(?:\[\d{1,3}\])+)?([.!?。])$", line)
        if m:
            head = line[: m.start()]
            # merge into an existing bracket
            if (prior := re.search(r"\((" + captions.EITHER + r" \d{1,3}(?:, " + captions.EITHER
                                   + r" \d{1,3}){0,20})\)$", head)):
                if name in prior.group(1).split(", "):
                    return
                head = head[: prior.start()] + f"({prior.group(1)}, {name})"
            else:
                head = (head.rstrip() if captions.in_english(name) else head) \
                    + captions.pointer(name)
            result[k] = head + (m.group(1) or "") + m.group(2)
        return
