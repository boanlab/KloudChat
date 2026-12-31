"""Citations and the reference list."""

from __future__ import annotations

import re

from app.services import captions, placeholders, units
from app.services.report.genres import _REFERENCE_HEADING
from app.services.report.markup import _FIGURE_LINE, _SENTENCE

#: sentence pointing into a source's internals (「매뉴얼 제2장」, 「p. 12」)
_SOURCE_INNARDS = re.compile(
    r"(?:매뉴얼|보고서|백서|가이드라인|가이드|안내서|지침|자료|문서)\s{0,2}(?:의\s{0,2})?"
    r"(?:제\s?\d{1,3}\s?(?:장|절|부|편)|\d{1,3}\s?(?:장|절)(?=[\s에은는의]))"
    r"|(?<![가-힣])제\s?\d{1,3}\s?장\s{0,2}['‘「“\"]"
    r"|(?<![가-힣A-Za-z])pp?\.\s?\d{1,4}"
    r"|(?:해당|이|그|동|위)\s(?:매뉴얼|백서|가이드라인|가이드|안내서|지침|자료|문서)(?:은|는|이|가|에서|에|의)"
)


def source_innard_sentences(sections: list[dict]) -> dict[int, list[str]]:
    """Per section, sentences pointing into source internals; references skipped."""
    found: dict[int, list[str]] = {}
    for index, sec in enumerate(sections):
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            continue
        for line in str(sec.get("content") or "").split("\n"):
            if line.lstrip().startswith(("|", "```", "!", "#")):
                continue
            for m in _SENTENCE.finditer(line):
                sentence = m.group(0).strip()
                if _SOURCE_INNARDS.search(sentence):
                    found.setdefault(index, []).append(sentence)
    return found





_TRAILING_CITE = re.compile(r"\s{0,2}((?:\[\d{1,3}(?:[,，]\s?\d{1,3})*\]){1,6})(?=\s{0,2}[.!?。]?\s*$)")


def _cited(sentence: str) -> tuple[str, ...] | None:
    m = _TRAILING_CITE.search(sentence)
    if not m:
        return None
    return tuple(sorted(set(re.findall(r"\d{1,3}", m.group(1)))))


def collapse_repeated_citations(body: str) -> str:
    """Same-source citations in consecutive sentences kept once, on the last."""
    out: list[str] = []
    for block in re.split(r"(\n\s*\n)", body or ""):
        stripped = block.strip()
        if (
            not stripped
            or "\n" in stripped
            or re.match(r"^(?:\||#|>|[-*+]\s|[□■○◦ㅇㆍ·∙※]\s|\d{1,3}[.)]\s|```|!\[|\*\*"
                        + captions.TABLE + r"|\*" + captions.FIGURE + ")", stripped)
        ):
            out.append(block)
            continue
        parts = re.split(r"(?<=[.!?。])" + units.NO_NUMBER_DOT_BREAK + r"(\s{1,64})(?=\S)", block)
        sentences = parts[0::2]
        cites = [_cited(sentence) for sentence in sentences]
        for index in range(len(sentences) - 1):
            if not cites[index] or cites[index] != cites[index + 1]:
                continue
            bare = _TRAILING_CITE.sub("", sentences[index], count=1)
            # figures keep their own citation for the evidence check
            if re.search(r"\d", bare):
                continue
            sentences[index] = bare
        parts[0::2] = sentences
        out.append("".join(parts))
    return "".join(out)


def _renumber_references(sections: list[dict], lang: str = captions.KO
                          ) -> tuple[list[dict], set[str]]:
    """Captions renumbered in document order; returns sections and names already cited (in
    `lang`'s words: 「표 1」, 「Table 1」)."""
    rule = re.compile(r"^\s{0,3}\|?\s{0,3}:?-{2,}")
    moved = {"표": {}, "그림": {}}
    counts = {"표": 0, "그림": 0}
    for sec in sections:
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            continue
        lines = str(sec.get("content") or "").split("\n")
        for i, line in enumerate(lines):
            if (figure := _FIGURE_LINE.match(line.strip())) or line.strip().startswith("```mermaid"):
                counts["그림"] += 1
                old = re.match(r"\s{0,16}" + captions.FIGURE + r"\s?(\d{1,3})",
                               figure.group("alt")) if figure else None
                if old:
                    moved["그림"].setdefault(old.group(1), counts["그림"])
            elif (line.strip().startswith("|") and i + 1 < len(lines) and rule.match(lines[i + 1])
                  and not (i and lines[i - 1].strip().startswith("|"))):
                counts["표"] += 1
                above = next((x for x in reversed(lines[:i]) if x.strip()), "")
                old = re.match(r"^\s*(?:\*\*)?" + captions.TABLE + r"\s?(\d{1,3})[.:]", above)
                if old:
                    moved["표"].setdefault(old.group(1), counts["표"])
    renames = {f"{kind} {old}": str(new) for kind, table in moved.items()
               for old, new in table.items() if str(new) != old}
    caption = re.compile(r"^\s*(?:\*\*" + captions.TABLE + r"\s?\d|!\[" + captions.FIGURE
                         + r"\s?\d|\*" + captions.FIGURE + r"\s?\d)")
    # prose names its tables in the document's own words; an English 「Table 2.」 ends a sentence
    pointer = re.compile(r"(표|그림)\s?(\d{1,3})(?![\d.])" if lang != captions.EN
                         else r"(?<![A-Za-z])([Tt]able|[Ff]igure)\s?(\d{1,3})(?!\d|\.\d)")

    def renamed(m: re.Match[str]) -> str:
        new = renames.get(f"{captions.kind(m.group(1))} {m.group(2)}")
        return f"{m.group(1)} {new}" if new else m.group(0)
    out, mentioned = [], set()
    for sec in sections:
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            out.append(sec)
            continue
        lines = str(sec.get("content") or "").split("\n")
        for i, line in enumerate(lines):
            if caption.match(line) or line.lstrip().startswith("|"):
                continue
            line = pointer.sub(renamed, _english_references(line) if lang == captions.EN else line)
            mentioned |= {captions.name(m.group(1), m.group(2), lang)
                          for m in pointer.finditer(line)}
            lines[i] = line
        out.append({**sec, "content": "\n".join(lines)})
    return out, mentioned


#: code's own Korean lead into a table or figure (`table_mend.cite`): 「Action Items은(는) 표 1과
#: 같습니다.」, 「표 1에 정리했습니다.」, 「표 1 참조」
_KO_LEAD = re.compile(
    r"^(?P<pad>\s{0,8})(?:(?P<title>[^\n]{1,120}?)(?:은\(는\)|은|는)\s)?(?P<kind>표|그림)\s(?P<n>\d{1,3})"
    r"(?:(?:과|와)\s같(?:습니다|음)|에\s정리했습니다|\s참조)\.?\s{0,4}$")
#: code's own Korean bracket after a sentence: 「…the session(표 1).」
_KO_BRACKET = re.compile(r"\s?\(((?:표|그림) \d{1,3}(?:, (?:표|그림) \d{1,3}){0,20})\)")


def _english_references(line: str) -> str:
    """An English document's line with the Korean references code wrote into it earlier in
    English: 「Action Items은(는) 표 1과 같습니다.」 → 「See Table 1 for Action Items.」,
    「…the session(표 1).」 → 「…the session (Table 1).」."""
    if not re.search(r"표|그림", line):
        return line
    if m := _KO_LEAD.match(line):
        label = captions.name(m.group("kind"), m.group("n"), captions.EN)
        return m.group("pad") + captions.lead(label, (m.group("title") or "").strip())
    return _KO_BRACKET.sub(lambda m: " (" + re.sub(
        r"(표|그림) ", lambda k: captions.word(k.group(1), captions.EN) + " ", m.group(1)) + ")",
        line)
_REF_START = re.compile(r"(?<!\S)\[(\d{1,3})\]\s")


def _title_key(entry: str) -> str:
    """Longest lowercased Latin run (the title, in practice)."""
    body = re.sub(r"https?://\S{1,400}|doi:\S{1,200}|arXiv:\s{0,3}\S{1,40}", " ", entry)
    runs = re.findall(r"[A-Za-z][A-Za-z0-9:,'\- ]{12,300}", body)
    title = max(runs, key=len) if runs else body
    return " ".join(re.findall(r"[a-z0-9]+", title.lower()))[:80]


def _references_from_table(body: str) -> str:
    """Table-form reference list as numbered lines."""
    if not re.search(r"(?m)^\s{0,3}\|", body):
        return body
    # rejoin rows split by blank lines
    body = re.sub(r"\|\s{0,8}\n\s{0,8}\n\s{0,3}(\[\d{1,3}\]\s{0,3}\|)", r"| \1", body)
    out = []
    for line in body.split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        first = next((c for c in cells if c), "")
        number = re.fullmatch(r"\[(\d{1,3})\]", first)
        if line.lstrip().startswith(("|", "[")) and number:
            rest = [
                c.rstrip(". ") for c in cells[cells.index(first) + 1 :]
                if c and c not in ("(미정)", "미정", "-", "–") and not placeholders.is_blank(c)
            ]
            out.append(f"{first} " + ". ".join(rest) + ".")
        elif re.fullmatch(r"\s{0,3}\|?[\s|:\-]{3,200}\|?\s{0,3}", line) or (
            line.lstrip().startswith("|") and not number
        ):
            continue
        else:
            out.append(line)
    return "\n".join(out)


def _split_references(body: str) -> tuple[str, list[tuple[int, str]]] | None:
    body = _references_from_table(body)
    starts = list(_REF_START.finditer(body))
    if len(starts) < 2:
        return None
    lead = body[: starts[0].start()].strip()
    bounds = [m.start() for m in starts] + [len(body)]
    entries = [
        # blank line ends an entry
        (int(m.group(1)), re.split(r"\n\s{0,8}\n", body[m.end() : bounds[i + 1]].strip())[0])
        for i, m in enumerate(starts)
    ]
    return lead, entries


#: notes end like sentences; entries don't
_PROSE_END = re.compile(r"(?:니다|[이한된있없했였같않]다|이다|이에요|해요)\s{0,2}$")
#: boundary between run-together entries
_NEXT_ENTRY = re.compile(
    r"(?<=[.)])\s{1,4}(?="
    r"[가-힣]{2,4}\s{0,1}(?:\([^()]{0,40}\))?\.\s{0,2}(?:\(\d{4}\)\.\s{0,2})?[『「]"
    r"|[A-Z][a-z]{1,30},\s(?:[A-Z][a-z]{1,30}|[A-Z]\.)"
    r"|\(저자\s{0,2}확인\s{0,2}필요\)|\[저자\]|\[\d{1,3}\]\s)"
)


_ENTRY_START = re.compile(
    r"^(?:\[\d{1,3}\]|\d{1,3}[.)]|[-*]\s|[가-힣]{2,5}(?:\([^()]{0,40}\))?[.,]"
    r"|[A-Z][A-Za-z'’-]{1,30},|\(저자|\[저자\]|[『「*])"
)


def reference_list_only(sections: list[dict]) -> list[dict]:
    """Reference section cleaned: notes dropped, one entry per line, bold labels kept."""
    out = []
    for sec in sections:
        if not (
            _REFERENCE_HEADING.search(str(sec.get("heading") or ""))
            and str(sec.get("format") or "markdown") == "markdown"
        ):
            out.append(sec)
            continue
        text = str(sec.get("content") or "")
        # trailing number belongs to the next entry
        text = re.sub(r"[ \t]{1,4}(\[\d{1,3}\])[ \t]{0,4}\n", r"\n\1 ", text)
        text = re.sub(r"\s{0,4}(\*\*[^*\n]{2,40}\*\*)\s{0,4}", r"\n\n\1\n\n", text)
        lines: list[str] = []
        for block in re.split(r"\n\s{0,8}\n|\n", text):
            block = block.strip()
            if not block:
                continue
            if re.fullmatch(r"\*\*[^*\n]{2,40}\*\*", block):
                lines.append(block)
                continue
            pieces = re.split(r"(?<=[다요])\.\s{1,4}|(?<=\d{4}\.)\s{1,4}(?=[가-힣])", block)
            for piece in pieces:
                piece = piece.strip()
                if piece and _PROSE_END.search(piece.rstrip(".")):
                    # trailing Korean note after the last entry
                    starts = [m.end() for m in re.finditer(r"[.)]\s{1,4}(?=[가-힣])", piece)]
                    piece = piece[: starts[-1]].strip() if starts else ""
                if not piece:
                    continue
                for entry in _NEXT_ENTRY.split(piece):
                    entry = entry.strip()
                    if entry and (_ENTRY_START.match(entry) or re.search(r"[『「]", entry[:40])):
                        lines.append(entry)
                    elif entry and lines and re.match(r"[A-Za-z0-9]", entry):
                        lines[-1] = f"{lines[-1]} {entry}"
        kept = [
            line for i, line in enumerate(lines)
            if not line.startswith("**")
            or (i + 1 < len(lines) and not lines[i + 1].startswith("**"))
        ]
        content = "\n\n".join(kept)
        out.append({**sec, "content": content + "\n"} if content.strip() else sec)
    return out


_AUTHOR_YEAR = re.compile(
    r"(?:\(\s{0,2}([가-힣]{2,4}|[A-Z][a-z]{1,20})(?:\s{0,2}(?:외|et al\.))?[\s,]{1,3}((?:1[5-9]|20)\d{2})[a-z]?\s{0,2}\)"
    r"|([가-힣]{2,4}|[A-Z][a-z]{1,20})\s{0,1}\(((?:1[5-9]|20)\d{2})[a-z]?\))"
)


def fill_reference_list(sections: list[dict], material: str) -> list[dict]:
    """Empty reference section rebuilt from cited 「저자 (연도)」 works."""
    index = next(
        (
            i for i, sec in enumerate(sections)
            if _REFERENCE_HEADING.search(str(sec.get("heading") or ""))
            and str(sec.get("format") or "markdown") == "markdown"
        ),
        None,
    )
    if index is None:
        return sections
    current = str(sections[index].get("content") or "")
    if any(_ENTRY_START.match(line.strip()) or re.search(r"[『「]", line[:40])
           for line in current.splitlines() if line.strip()):
        return sections
    body = "\n".join(str(sec.get("content") or "") for i, sec in enumerate(sections) if i != index)
    cited: list[tuple[str, str]] = []
    for m in _AUTHOR_YEAR.finditer(body):
        name, year = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        if (name, year) not in cited:
            cited.append((name, year))
    if not cited:
        return sections
    lines = [line.strip(" -*·\t") for line in (material or "").splitlines()]
    entries = []
    for name, year in cited:
        found = next(
            (line for line in lines
             if line.startswith(name) and year in line and re.search(r"[『「]|\*[^*]{2,}\*", line)
             and len(line) <= 300),
            "",
        )
        entries.append(found.replace("**", "") if found else f"{name} ({year}). [서지 정보]")
    out = list(sections)
    out[index] = {**sections[index], "content": "\n\n".join(entries) + "\n"}
    return out


def drop_unbacked_citations(sections: list[dict], sources: list[dict]) -> list[dict]:
    """Unbacked 「[n]」 markers dropped; pasted numbered notes aren't sources."""
    backed = set(range(1, len(sources or []) + 1))
    for sec in sections:
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            backed |= {
                int(n) for n in re.findall(r"(?m)^\s{0,4}\[(\d{1,3})\]", str(sec.get("content") or ""))
            }

    def strip(text: str) -> str:
        text = re.sub(
            r"[ \t]{0,2}\[(\d{1,3})\](?!\()",
            lambda m: m.group(0) if int(m.group(1)) in backed else "",
            text,
        )
        return re.sub(r"[ \t]{1,2}([.,])", r"\1", text) if text else text

    out = []
    for sec in sections:
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")) or str(
            sec.get("format") or "markdown"
        ) != "markdown":
            out.append(sec)
            continue
        out.append({**sec, "content": strip(str(sec.get("content") or ""))})
    return out


def tidy_references(sections: list[dict]) -> list[dict]:
    """Reference list deduplicated and renumbered, citations following."""
    index = next(
        (
            i for i, sec in enumerate(sections)
            if _REFERENCE_HEADING.search(str(sec.get("heading") or ""))
            and str(sec.get("format") or "markdown") == "markdown"
        ),
        None,
    )
    if index is None:
        return sections
    split = _split_references(str(sections[index].get("content") or ""))
    if split is None:
        return sections
    lead, entries = split
    mapping: dict[int, int] = {}
    kept: list[str] = []
    by_key: dict[str, int] = {}
    for old, text in entries:
        key = _title_key(text)
        if key and key in by_key:
            mapping[old] = by_key[key]
            continue
        kept.append(text)
        by_key[key] = len(kept)
        mapping[old] = len(kept)
    listing = "\n\n".join(
        ([lead] if lead else []) + [f"[{n}] {text}" for n, text in enumerate(kept, 1)]
    )

    def renumber(text: str) -> str:
        text = re.sub(
            r"\[(\d{1,3})\](?!\()",
            lambda m: f"[{mapping.get(int(m.group(1)), int(m.group(1)))}]",
            text,
        )
        return re.sub(r"(\[\d{1,3}\])(?:[ ,]{0,2}\1){1,10}", r"\1", text)

    out = []
    for i, sec in enumerate(sections):
        if i == index:
            out.append({**sec, "content": listing + "\n"})
        elif str(sec.get("format") or "markdown") == "markdown":
            out.append({**sec, "content": renumber(str(sec.get("content") or ""))})
        else:
            out.append(sec)
    return out
