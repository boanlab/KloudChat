"""What the request states, kept on the slides."""

from __future__ import annotations

import json
import re
from typing import Any

from app.services.deck.bullets import _clean_bullets
from app.services.deck.layouts import _MAX_ROWS, _STRUCTURAL
from app.services.deck.notes import _UNIT_VALUE, _drafted_text

#: Unwritten-slide body marker; `deck_export` omits such slides.
UNWRITTEN = "이 장을 쓰지 못했습니다."


#: a clock time, or a span of two: 「09:30」, 「12:00~13:00」
_CLOCK = r"(?<![\d:])\d{1,2}:\d{2}(?:\s?[~∼〜–-]\s?\d{1,2}:\d{2})?(?![\d:])"


def _facts_line(request: str, material: list[str] | None = None) -> str:
    """Prompt line of numbers in the request and the attachments (`report.facts._facts_line`)."""

    def figures(text: str, seen: list[str]) -> list[str]:
        out: list[str] = []
        for match in re.finditer(
            # a clock time or span whole (「09:30」, 「12:00~13:00」), never its hour and
            # minutes apart
            _CLOCK + r"|\d[\d,]*(?:\.\d+)?\s*(?:억|만|천|백)?\s*"
            r"(?:원|%|퍼센트|시간|분|초|일|주|개월|년|회|건|명|대|장)?",
            text,
        ):
            token = re.sub(r"\s+", "", match.group(0))
            if len(token) >= 2 and token not in seen and token not in out:
                out.append(token)
        return out

    found = figures(request, [])
    # attachments too: a deck 「from the attached figures and transcript」 charts their figures
    attached = figures("\n".join(material or []), found)
    if not found and not attached:
        return (
            "Usable figures: (the request has no figures — do not use metrics or chart, and do "
            "not make up numbers)"
        )
    line = (
        "Usable figures (every one in the request): "
        + ", ".join(found[:30])
        + " — facts the user wrote down, so each must appear on some slide at least once. "
        "Do not leave any out."
        if found else "Usable figures: none in the request itself."
    )
    if attached:
        line += (
            "\nFigures in the attached material (use the ones a slide needs, copied exactly; "
            "make up no others): " + ", ".join(attached[:60])
        )
    # implied arithmetic (`report.facts.derived_values`)
    from app.services.report.facts import derived_values

    if derived := derived_values(request):
        line += (
            "\nComputed values (copy each expression as is and do not recompute it; use it "
            "only on the one slide that needs it): "
            + "; ".join(derived)
        )
    return line


_CLAIM = re.compile(
    r"\d[\d,.]*\s*(?:억|만|천)?\s*(?:원|%|퍼센트|시간|분|초|일|주|개월|년|회|건|명|대|장|석)?"
)

#: Preference among layouts carrying the same facts; higher survives.
_SHAPE_RANK = {"table": 3, "bands": 2, "two-column": 1, "bullets": 1, "metrics": 0}


def _claims(row: dict[str, Any]) -> set[str]:
    """Figures a slide asserts; bare years excluded."""
    text = json.dumps(
        {k: v for k, v in row.items() if k not in ("notes", "layout", "title")}, ensure_ascii=False
    )
    return {
        re.sub(r"\s+", "", m.group(0))
        for m in _CLAIM.finditer(text)
        if len(m.group(0)) >= 2 and not re.fullmatch(r"\d{4}\s*년", m.group(0))
    }


_WORD = re.compile(r"[가-힣]{2,}|[A-Za-z]{3,}|\d[\d,.]*")
_STOP = frozenset(
    "있습니다 합니다 위해 통해 대한 대해 경우 이를 위한 하는 하고 있는 됩니다 그리고 또한 다만 "
    "따라서 것을 것이 것은 수를 있어 하며 하되 이번 오늘 해당 관련 주요 현재 방안 문제 필요 "
    "가능 진행 확보 예정".split()
)


def _words(row: dict[str, Any]) -> set[str]:
    """Content words cut to two syllables (「채택」 ≈ 「채택합니다」)."""
    text = json.dumps(
        {k: v for k, v in row.items() if k not in ("notes", "layout", "title")}, ensure_ascii=False
    )
    return {
        w[:2] if len(w) > 2 and re.match(r"[가-힣]", w) else w
        for w in _WORD.findall(text)
        if w not in _STOP
    }


#: Share of words above which a slide counts as a retelling of an earlier one.
_RETOLD_SHARE = 0.55
_RETOLD_WORDS = 15


def _retold(slides: list[dict[str, Any]], drafted: dict[int, dict[str, Any]]) -> set[int]:
    """Indices of slides retelling earlier ones (earlier dropped if the newcomer ranks higher)."""
    kept: list[tuple[int, set[str], set[str], str]] = []
    dropped: set[int] = set()
    for index, slide in enumerate(slides):
        row = drafted.get(index)
        if row is None or slide["layout"] in _STRUCTURAL:
            continue
        claims, words = _claims(row), _words(row)
        layout = str(row.get("layout") or slide["layout"])
        said = set().union(*(c for _, c, _, _ in kept)) if kept else set()
        by_figures = len(claims) >= 3 and claims <= said
        twins = [
            item
            for item in kept
            if len(words) >= _RETOLD_WORDS and len(words & item[2]) / len(words) >= _RETOLD_SHARE
        ]
        if not by_figures and not twins:
            kept.append((index, claims, words, layout))
            continue
        weaker = [
            item
            for item in kept
            if (item in twins or (len(item[1]) >= 3 and item[1] <= claims))
            and _SHAPE_RANK.get(item[3], 1) < _SHAPE_RANK.get(layout, 1)
        ]
        if weaker:
            for item in weaker:
                kept.remove(item)
                dropped.add(item[0])
            kept.append((index, claims, words, layout))
        else:
            dropped.add(index)
    return dropped


_KOREAN_AMOUNT = re.compile(
    r"(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(억|만|천)(?:\s{0,8}(\d[\d,]{0,15}(?:\.\d{1,15})?)\s{0,8}(만|천))?"
)


def _expanded_amounts(request: str) -> set[str]:
    """Korean-unit amounts as plain digits (「6.1만」→ 61000, 「4만 2천」→ 42000)."""
    out: set[str] = set()
    for match in _KOREAN_AMOUNT.finditer(request):
        try:
            total = float(match.group(1).replace(",", "")) * _UNIT_VALUE[match.group(2)]
            if match.group(3) and match.group(4):
                total += float(match.group(3).replace(",", "")) * _UNIT_VALUE[match.group(4)]
        except (TypeError, ValueError):
            continue
        text = f"{total:.2f}".rstrip("0").rstrip(".")
        out.add(text)
        if "." not in text:
            out.add(text + ".0")
    return out


def _facts_set(request: str) -> set[str]:
    """Every digit run in the request."""
    digits = {re.sub(r"[^\d.]", "", m) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", request)}
    return digits | _expanded_amounts(request)


#: Words marking a clause as instruction, not fact.
_ASK_WORDS = re.compile(
    r"(?:줘|주세요|해라|하라|만들|써\s|쓰고|바꿔|줄여|줄이|늘려|넣어|빼|합쳐|합치|병합|나눠|맞춰|맞춘)"
)
#: Counts about document shape (「6장」) or time, not subject facts.
_WHEN_UNIT = re.compile(
    r"(?:분|초|시간|개월|주|일|년|월|회|장|절|슬라이드|페이지|쪽|문장|개의?\s*장)\s*$"
)
#: Decimal point/thousands comma don't end a clause; table bars do.
_CLAUSE_BREAK = re.compile(
    r"(?<!\d)[,.]|[,.](?!\d)|[，、。!?;:()（）\[\]「」·|]|\s(?:그리고|또한|및)\s"
)


def _slide_words(slide: dict) -> str:
    """Every word a slide shows or says."""
    parts: list[str] = [str(slide.get("title") or ""), str(slide.get("subtitle") or "")]
    parts.append(_drafted_text(slide))
    for row in slide.get("rows") or []:
        if isinstance(row, list):
            parts.append(" ".join(str(cell) for cell in row))
    for metric in slide.get("metrics") or []:
        if isinstance(metric, list):
            parts.append(" ".join(str(cell) for cell in metric))
    chart = slide.get("chart")
    if isinstance(chart, dict):
        for series in chart.get("series") or []:
            if isinstance(series, dict):
                parts.append(" ".join(str(v) for v in series.get("values") or []))
    notes = slide.get("notes")
    parts.append(" ".join(str(n) for n in notes) if isinstance(notes, list) else str(notes or ""))
    return "\n".join(parts)


def _clause_around(text: str, start: int, end: int) -> str:
    """Comma-to-comma clause around `text[start:end]`, bullet-length."""
    left = max((m.end() for m in _CLAUSE_BREAK.finditer(text, 0, start)), default=0)
    right_match = _CLAUSE_BREAK.search(text, end)
    right = right_match.start() if right_match else len(text)
    clause = text[left:right].strip(" -–—:")
    if len(clause) > 48:
        clause = text[start:right].strip(" -–—:")
    return clause.strip()


def required_totals(request: str) -> list[tuple[str, str]]:
    """`(line, result digits)` for each explicitly requested total (e.g. 36-month TCO)."""
    from app.services.report.facts import derived_values

    asked_months = {int(m) for m in re.findall(r"(\d{1,3})\s*개월", request)}
    years = re.findall(r"(\d)\s*년\s*(?:TCO|총|치|간|동안|기준)", request)
    asked_months |= {int(m) * 12 for m in years}
    if re.search(r"연\s*(?:간\s*)?예산", request):
        asked_months.add(12)
    out: list[tuple[str, str]] = []
    for line in derived_values(request):
        match = re.search(r"× (\d{1,4})개월 = (.{1,200})$", line)
        if match and int(match.group(1)) in asked_months:
            digits = re.sub(r"[^\d]", "", match.group(2))
            out.append((line, digits))
    return out


def listed_items(request: str) -> list[tuple[str, list[str]]]:
    """`(part, sub-items)` for parts described as comma lists of short items; else `[]`."""
    if not enumerated_items(request):
        return []
    # compiled here: `_ENUM_MARK` defined later
    detail = re.compile(
        _ENUM_MARK + r"\s*(?P<name>[^—:\-–()\n]{2,30}?)\s*[—:\-–]\s*(?P<detail>[^()\n]+?)\s*(?="
        + _ENUM_MARK + r"|[.。]\s|$)"
    )
    out: list[tuple[str, list[str]]] = []
    for match in detail.finditer(request):
        pieces = [p.strip(" .") for p in re.split(r"[,，、]", match.group("detail"))]
        pieces = [p for p in pieces if p]
        if len(pieces) >= 2 and all(len(p) <= 14 for p in pieces):
            out.append((" ".join(match.group("name").split()), pieces))
    return out


def keep_listed_items(slides: list[dict], request: str) -> list[int]:
    """Adds missing listed sub-items to their part's slide; returns changed indices."""
    changed: list[int] = []
    squeeze = lambda t: re.sub(r"\s+", "", t).lower()  # noqa: E731
    for name, pieces in listed_items(request):
        index = next(
            (i for i, s in enumerate(slides) if _covers(str(s.get("title") or ""), name)), None
        )
        if index is None:
            continue
        slide = slides[index]
        # shown text only: items in notes are unseen
        shown = squeeze(_slide_words({**slide, "notes": ""}))
        # missing only if none of the item's words appear (rephrasing allowed)
        def present(piece: str, shown: str = shown) -> bool:
            tokens = [w for w in piece.split() if len(w) >= 2 or not re.search(r"[가-힣]", w)]
            return any(squeeze(w) in shown for w in tokens) if tokens else True

        missing = [p for p in pieces if not present(p)]
        if not missing:
            continue
        for key in ("steps", "cards", "bands", "tiles", "timeline"):
            rows = slide.get(key)
            if isinstance(rows, list) and rows and all(isinstance(r, list) for r in rows):
                width = len(rows[0])
                for p in missing:
                    rows.append([p] + [""] * (width - 1))
                break
        else:
            bullets = slide.get("bullets") if isinstance(slide.get("bullets"), list) else []
            slide["bullets"] = bullets + missing
            if slide.get("layout") in _STRUCTURAL:
                slide["layout"] = "bullets"
        changed.append(index)
    return changed


#: Farewell as closing title (「수고하셨습니다」): title names the slide, farewell goes to body.
_FAREWELL_TITLE = re.compile(
    r"^\s*(안녕히\s*(?:가십시오|가세요|계세요|계십시오)|수고\s*하셨습니다|수고\s*많으셨습니다|"
    r"끝(?:입니다)?|이상입니다|the\s+end|good\s*bye)\s*[.!]*\s*$",
    re.I,
)


def closing_title(title: str) -> str:
    """Closing title with a bare farewell replaced by 「마무리」."""
    return "마무리" if _FAREWELL_TITLE.match(title or "") or not title.strip() else title


def fill_closing(slide: dict, data: dict) -> None:
    """The closing slide's points and line from the writer's `data`; a bare thanks when it
    wrote neither."""
    slide["bullets"] = _clean_bullets(data.get("bullets"))[:3]
    slide["body"] = " ".join(str(data.get("body") or "").split())[:60]
    if not slide["bullets"] and not slide["body"]:
        slide["body"] = "감사합니다"
    slide["title"] = closing_title(str(slide.get("title") or ""))


#: Boundary between request and planner's own conditions.
_ADDED_CONDITIONS = "\n\n덧붙인 조건:\n"


#: User's wording for empty cells (「측정 안 함」).
_EMPTY_CELL_WORD = re.compile(
    r"(?:비어\s{0,8}있는|빈|없는|누락된?|결측)\s{0,8}(?:값|칸|셀|항목|데이터)?[은는이가]?\s{0,8}"
    r"[「\"\u201c']?([^」\"\u201d'\n]{1,12}?)[」\"\u201d']?\s{0,8}(?:으로|로)"
)


def _csv_tables(material: list[str]) -> list[list[list[str]]]:
    """Tab/comma tables in the material (CSV arrives tab-joined): header, 3+ rows, uniform width."""
    out = []
    for block in material:
        rows: list[list[str]] = []
        for line in str(block or "").splitlines():
            cells = [c.strip() for c in (line.split("\t") if "\t" in line else line.split(","))]
            if len(cells) >= 2 and (not rows or len(cells) == len(rows[0])):
                rows.append(cells)
            elif len(rows) >= 3:
                out.append(rows)
                rows = []
            else:
                rows = []
        if len(rows) >= 3:
            out.append(rows)
    return out


def fill_csv_categories(slides: list[dict], material: list[str], request: str) -> list[int]:
    """Restores CSV categories a CSV-built table skipped; returns changed indices."""
    tables = _csv_tables(material)
    if not tables:
        return []
    placeholder_match = _EMPTY_CELL_WORD.search(request or "")
    placeholder = placeholder_match.group(1).strip() if placeholder_match else "—"
    changed: list[int] = []
    for index, slide in enumerate(slides):
        rows = slide.get("rows")
        if slide.get("layout") != "table" or not isinstance(rows, list) or len(rows) < 2:
            continue
        shown = {str(r[0]).strip().lower(): r for r in rows[1:] if r}
        for csv_rows in tables:
            header, body = csv_rows[0], csv_rows[1:]
            categories = {r[0].strip().lower(): r for r in body if r and r[0].strip()}
            matched = [c for c in shown if c in categories]
            if len(matched) < 2 or len(matched) < len(shown):
                continue
            # table column → CSV column, learned from matched rows
            width = len(rows[0])
            mapping: dict[int, int] = {}
            for col in range(1, width):
                for csv_col in range(1, len(header)):
                    if all(
                        str(shown[c][col]).strip().replace(",", "")
                        == categories[c][csv_col].strip().replace(",", "")
                        for c in matched
                        if col < len(shown[c]) and csv_col < len(categories[c])
                    ):
                        mapping[col] = csv_col
                        break
            missing = [c for c in categories if c not in shown]
            if not missing or len(rows) - 1 + len(missing) > _MAX_ROWS:
                continue
            for key in missing:
                source = categories[key]
                row = [source[0].strip()]
                for col in range(1, width):
                    known = col in mapping and mapping[col] < len(source)
                    value = source[mapping[col]].strip() if known else ""
                    row.append(value or placeholder)
                rows.append(row)
            # CSV order
            order = {k: i for i, k in enumerate(categories)}
            rows[1:] = sorted(
                rows[1:], key=lambda r: order.get(str(r[0]).strip().lower(), len(order))
            )
            changed.append(index)
            break
    return changed


def _add_to_label(slide: dict, clause: str, words: set[str]) -> bool:
    """`clause` put beside the label (not the value) of the slide's metric or item it is about
    (「영업이익 (이익률 7.5%)」); False when no label shares a word."""
    for key in ("metrics", "items"):
        for pair in slide.get(key) or []:
            if not isinstance(pair, list):
                continue
            for j, cell in enumerate(pair):
                cell = str(cell)
                if re.match(r"\s{0,2}[-+$€₩£]?\d", cell) or not words & _word_set(cell):
                    continue
                pair[j] = f"{cell[:-1]}, {clause})" if cell.endswith(")") else f"{cell} ({clause})"
                return True
    return False


def _qualified(text: str, start: int, end: int) -> tuple[str, str]:
    """`(term, aside)` when the figure at `text[start:end]` sits in the parenthesis after the term
    it qualifies (「영업이익 9.6억(이익률 7.5%, 전분기 6.8%)」 gives 「영업이익 9.6억」 and
    「이익률 7.5%, 전분기 6.8%」); `("", "")` otherwise."""
    opened, closed = text.rfind("(", max(0, start - 48), start), text.find(")", end, end + 48)
    if opened < 0 or closed < 0 or ")" in text[opened:start] or "(" in text[end:closed]:
        return "", ""
    left = max((m.end() for m in _CLAUSE_BREAK.finditer(text, 0, opened)), default=0)
    term = text[left:opened].strip(" -–—:")
    if not term or len(term) > 40:
        return "", ""
    return term, text[opened + 1:closed].strip()


def _word_set(text: str) -> set[str]:
    return set(re.findall(r"[가-힣a-z]{2,}", text.lower()))


def restate_missing_facts(slides: list[dict], request: str) -> list[int]:
    """Adds stated-but-missing quantities to the most related slide; returns changed indices."""
    # planner conditions and pasted material are not facts: instruction figures only
    from app.services.context import instruction_part

    text = " ".join(instruction_part(request or "").split(_ADDED_CONDITIONS)[0].split())
    # dates/durations describe the occasion, not the subject
    quantities = [m for m in _QUANTITY.finditer(text) if not _WHEN_UNIT.search(m.group(0))]
    if len(quantities) < 2:
        return []
    carried = _facts_set("\n".join(_slide_words(s) for s in slides))
    bodies = [
        i for i, s in enumerate(slides)
        if s.get("layout") not in (*_STRUCTURAL, "closing", "statement", "quote")
        and s.get("body") != UNWRITTEN
    ]
    if not bodies:
        return []
    changed: list[int] = []
    # explicitly requested totals go onto the cost slide if missing
    deck_text = "\n".join(_slide_words(s) for s in slides)
    deck_digits = {re.sub(r"[^\d]", "", w) for w in re.findall(r"\d[\d,]*", deck_text)}
    for line, digits in required_totals(request):
        result = line.split(" = ")[-1].strip()
        if result in deck_text or digits in deck_digits:
            continue
        cost_words = {"비용", "TCO", "지출", "예산", "원", "총액"}
        scored = sorted(
            bodies,
            key=lambda i: (
                -len(cost_words & set(re.findall(r"[가-힣A-Za-z]+", _slide_words(slides[i])))),
                0 if isinstance(slides[i].get("bullets"), list) else 1,
                i,
            ),
        )
        slide = slides[scored[0]]
        if isinstance(slide.get("bullets"), list):
            slide["bullets"].append(line)
        elif isinstance(slide.get("rows"), list) and slide["rows"]:
            width = max(0, len(slide["rows"][0]) - 2)
            slide["rows"].append([line.split(" = ")[0], result, *([""] * width)])
        else:
            slide["bullets"] = [line]
        deck_text += "\n" + result
        if scored[0] not in changed:
            changed.append(scored[0])
    for match in quantities:
        quantity = match.group(0)
        digits = re.sub(r"[^\d.]", "", quantity)
        if not digits or digits in carried or _expanded_amounts(quantity) & carried:
            continue
        clause = _clause_around(text, match.start(), match.end())
        if not clause or _ASK_WORDS.search(clause) or len(clause) < len(quantity) + 2:
            continue
        # an aside goes where the term it qualifies is (「영업이익 9.6억(이익률 7.5%」), and one
        # naming nothing before its figure (「93% of target」) is said with that term
        term, aside = _qualified(text, match.start(), match.end())
        beside = clause  # what goes beside the term's label
        if aside and re.match(r"[-+$€₩£]?\d", clause):
            clause, beside = f"{term} ({aside})", aside
        named, words = _word_set(term or clause), _word_set(clause)

        def shared(i: int, said: set[str]) -> int:
            return len(said & _word_set(_slide_words(slides[i])))

        scored = sorted(
            bodies,
            key=lambda i: (
                -shared(i, named),
                -shared(i, words),
                0 if isinstance(slides[i].get("bullets"), list) else 1,
                i,
            ),
        )
        target = scored[0]
        slide = slides[target]
        # one clause covers all its numbers (no duplicate line)
        carried |= {digits} | _expanded_amounts(quantity) | _facts_set(clause)
        if clause in _slide_words(slide):
            continue
        if isinstance(slide.get("bullets"), list):
            slide["bullets"].append(clause)
        elif _add_to_label(slide, beside, named):
            pass  # beside the metric it belongs to
        elif slide.get("body"):
            slide["body"] = f"{str(slide['body']).rstrip()} {clause}."
        else:
            slide["bullets"] = [clause]
        if target not in changed:
            changed.append(target)
    return changed


#: Ungiven counted amount (「95건」); unit ends the word (not 「개선」, 「9/11」).
_COUNTED = re.compile(
    r"(?<![\d./])\d[\d,]*(?:\.\d+)?\s*(?:만|억|천)?\s*(?:건|명|원|대|회|개|곳|석)(?![가-힣A-Za-z])"
)


def ground_cells(
    rows: list[list[str]], facts: set[str], given: str = ""
) -> list[list[str]]:
    """Strips ungiven counted amounts from cells (header kept); with `given`, unit must match."""
    if not facts:
        return rows
    squeezed = re.sub(r"\s+", "", given or "")
    out = [list(rows[0])] if rows else []
    for row in rows[1:]:
        cells = []
        for cell in row:
            text = str(cell)

            def keep(m: re.Match) -> str:
                digits = re.sub(r"[^\d.]", "", re.match(r"[\d,.]+", m.group(0)).group(0))
                amounts = _expanded_amounts(m.group(0))
                if squeezed:
                    unit = re.sub(r"[\d,.\s]", "", m.group(0))
                    number = re.match(r"[\d,.]+", m.group(0)).group(0)
                    shown = number.replace(",", "") + unit
                    return (
                        m.group(0)
                        if shown in squeezed.replace(",", "") or amounts & facts
                        else ""
                    )
                return m.group(0) if digits in facts or amounts & facts else ""

            cleaned = " ".join(_COUNTED.sub(keep, text).split()).strip(" ,·")
            # per item: a bare word goes with its amount
            items = re.split(r"\s*(;|,(?!\d))\s*", text)
            kept_items, bare = [], False
            for item in items[::2]:
                left = " ".join(_COUNTED.sub(keep, item).split())
                if left != " ".join(item.split()) and len(left.split()) < 2:
                    bare = True
                    continue
                if left:
                    kept_items.append(left)
            if bare:
                cleaned = ", ".join(kept_items)
            cells.append(cleaned or ("—" if text.strip() else text))
        out.append(cells)
    return out


_QUANTITY = re.compile(
    r"\d[\d,.]{0,15}\s{0,8}(?:만|억|천)?\s{0,8}(?:개소|개월|시간|퍼센트|명|분|초|일|주|년|월|회|건|대|개|석|층|원|%|"
    r"km|kg|m|cm|mm|㎡|Hz|kHz|V|A|W)"
)


def _unrequested_quantity(text: str, request: str) -> bool:
    """Whether `text` has a number+unit absent from the request (「11개소」 vs 「11월」)."""
    compact = re.sub(r"\s+", "", request)
    for m in _QUANTITY.finditer(text):
        token = re.sub(r"\s+", "", m.group(0))
        if re.fullmatch(r"\d{4}년", token) or token in compact:
            continue
        # 「2,400만원」 vs 「2,400만 원」
        if token.replace(",", "") in compact.replace(",", ""):
            continue
        return True
    return False


def _moment_in_request(moment: str, request: str) -> bool:
    """Whether a timeline moment is in the request (verbatim or digits)."""
    compact = re.sub(r"\s+", "", request)
    cell = re.sub(r"\s+", "", moment)
    if not cell:
        return False
    if cell in compact:
        return True
    digits = re.findall(r"\d+", cell)
    return bool(digits) and all(d in compact for d in digits)


#: Enumerated request items (「(1) … (2) …」).
_ENUM_MARK = r"(?:\(\d{1,2}\)|[①-⑳]|(?<!\d)\d{1,2}\)|(?<![\d.])\d{1,2}\.\s)"
_ENUM_ITEM = re.compile(
    _ENUM_MARK + r"\s*([^—:\-–()\n]{2,30}?)\s*(?=[—:\-–]|" + _ENUM_MARK + r"|[.。]|$)"
)


#: Label making list items deck parts (「내용:」), not one part's issues (「이슈:」).
_PART_LIST_LABEL = re.compile(
    r"(?:내용|구성|목차|순서|차례|장\s{0,8}구성|슬라이드|섹션|절|파트|chapters?|sections?|slides?)"
    r"\s{0,8}(?:은|는|이|가)?\s{0,8}[:：]\s{0,8}$"
)


#: Arrow-chained parts (「요약 → 진척 → 지표 순서」); not a flow inside one part.
_ARROW_CHAIN = re.compile(r"(?:[^→\n:：]{1,24}\s*→\s*){2,}[^→\n.。]{1,24}")
_ARROW_PARTS_TAIL = re.compile(r"^\s*(?:순서|순으로|차례|구성|흐름으로)")
_ARROW_PARTS_LEAD = re.compile(
    r"(?:장|발표|슬라이드|덱|deck|자료)[^\n]{0,20}(?:만들|구성|순서|짜)[^\n→]{0,12}[:：]\s*$"
)
_COUNT_TAIL = re.compile(r"\s*(?:셋|둘|넷|다섯|여섯|\d+\s*(?:건|개|가지))$")


#: Comma-listed parts with 「순서로」.
_COMMA_ORDER = re.compile(r"([^.。:：\n]{8,300}?)\s{0,3}(?:순서로|순으로|순서대로)")


def comma_parts(request: str) -> list[str]:
    """Comma-listed parts marked as deck order; `[]` otherwise."""
    from app.services.context import instruction_part

    text = " ".join(instruction_part(request or "").split())
    for match in _COMMA_ORDER.finditer(text):
        chunk = match.group(1)
        # list starts after the last stop/colon
        chunk = re.split(r"[.。:：]", chunk)[-1]
        pieces = [re.sub(r"[(（][^()（）]*[)）]", "", p).strip(" ,·") for p in chunk.split(",")]
        if len(pieces) >= 4:
            items = [p for p in pieces if 2 <= len(p) <= 16]
            if len(items) == len(pieces):
                return items
    return []


def arrow_parts(request: str) -> list[str]:
    """Arrow-chained parts marked as deck order (hints dropped); `[]` otherwise."""
    from app.services.context import instruction_part

    request = instruction_part(request or "")
    if "→" not in request:
        return comma_parts(request)
    text = " ".join(request.split())
    for match in _ARROW_CHAIN.finditer(text):
        chain = match.group(0)
        # order word inside or after the last item
        inside = re.search(r"\s*(?:순서|순으로|차례|구성|흐름으로)\s*[.。]?$", chain)
        if inside:
            chain = chain[: inside.start()]
        tail = text[match.end() : match.end() + 8]
        lead = text[max(0, match.start() - 60) : match.start()]
        if not (inside or _ARROW_PARTS_TAIL.match(tail) or _ARROW_PARTS_LEAD.search(lead)):
            continue
        items = []
        for raw in chain.split("→"):
            # chain starts after the last full stop
            raw = re.split(r"[.。:：;]", raw)[-1]
            item = re.sub(r"[(（][^()（）]*[)）]", "", raw).strip(" ,.。:")
            item = _COUNT_TAIL.sub("", item).strip()
            if 2 <= len(item) <= 14 and not re.fullmatch(r"[\d\s,.]+", item):
                items.append(item)
        if len(items) >= 3:
            return items
    return []


def enumerated_items(request: str) -> list[str]:
    """Parts listed under a parts label, in order; `[]` under two or for one part's list."""
    text = request or ""
    matches = list(_ENUM_ITEM.finditer(text))
    if len(matches) < 2:
        return arrow_parts(text)
    lead = text[max(0, matches[0].start() - 24):matches[0].start()]
    if not _PART_LIST_LABEL.search(lead):
        return arrow_parts(text)
    items = [" ".join(m.group(1).split()) for m in matches]
    items = [i for i in items if i and not re.fullmatch(r"[\d\s,.]+", i)]
    return items if len(items) >= 2 else arrow_parts(text)


def _covers(title: str, item: str) -> bool:
    squeeze = lambda t: re.sub(r"\s+", "", t).lower()  # noqa: E731
    if squeeze(item) and squeeze(item) in squeeze(title):
        return True
    words = set(item.split())
    return bool(words) and words <= set(title.split())
