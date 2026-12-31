"""What a rewrite dropped."""

from __future__ import annotations

import json
import re
from typing import Any

from app.services import diagrams
from app.services.deck.charts import _CHART_WORDS
from app.services.deck.fields import has_content
from app.services.deck.notes import deck_language

#: slide fields the audience does not read as its figures
_NOT_SHOWN = frozenset({"id", "notes", "accent", "layout", "image", "diagram", "factCheck",
                        "textScale"})
#: a figure as shown: currency, number, unit (「$4」, 「64 percent」, 「27 point」, 「420만」); a
#: Korean word after the number is read whole (「3분기」 is not 「3분」)
_SHOWN_FIGURE = re.compile(
    r"(?<![\dA-Za-z.,])(?<![\d.,]/)([$€₩£]\s?)?(\d{1,2}/\d{1,2}(?![\d/])|\d{1,3}(?:,\d{3})*(?:\.\d{1,3})?)"
    r"(?![\d,])( ?(?:%p?|percent|per\s?cent|points?|pts?|pp)"
    r"|(?:[bkmxsh]|ms|gb|tb|pg)\b| ?[가-힣]{1,6})?", re.I)
#: Korean units a number carries, longest first (「분기」 before 「분」)
_KOREAN_UNITS = ("퍼센트", "포인트", "개월", "시간", "분기", "반기", "억", "만", "천", "원",
                 "명", "건", "개", "배", "점", "초", "분", "일", "주", "년", "월", "위", "회", "쪽")
#: one unit however it is written
_UNIT_SAME = {"퍼센트": "%", "percent": "%", "per cent": "%",
              "%p": "pt", "포인트": "pt", "point": "pt", "points": "pt", "pts": "pt", "pp": "pt"}
#: an ask that may take figures away: 「줄여」, 「빼」, 「remove」, 「shorten」
_DROPS_FIGURES = re.compile(
    r"빼|지워|지우|삭제|없애|줄여|줄이|간단|짧게|요약|수치\s?없이|"
    r"\b(?:remove|delete|drop|shorten|cut|fewer|simplif\w{0,4}|summari[sz]\w{0,3})\b", re.I)


def _chart_figures(slide: dict) -> list[str]:
    """A chart's values as shown, with its unit (「114억 원」)."""
    chart = slide.get("chart") if isinstance(slide.get("chart"), dict) else {}
    unit = str(chart.get("unit") or "")
    return [_chart_value(v, unit) for s in chart.get("series") or [] if isinstance(s, dict)
            for v in s.get("values") or [] if isinstance(v, (int, float))]


#: particles after a counter word: 「3곳에서」, 「4분기에는」
_PARTICLES = ("에서는", "에서", "에게", "으로", "부터", "까지", "에는", "에도", "이며", "이고",
              "이다", "와", "과", "은", "는", "이", "가", "을", "를", "에", "의", "로", "도", "만",
              "씩", "간", "째")


def _without_particle(word: str) -> str:
    """`word` minus the particles it ends with, its first syllable kept."""
    for _ in range(2):
        tail = next((p for p in _PARTICLES if word.endswith(p) and len(word) > len(p)), "")
        if not tail or word in _KOREAN_UNITS:
            break
        word = word[: -len(tail)]
    return word


def _counter(word: str, spaced: bool) -> str:
    """The counter a number carries from the Korean word after it: the unit it starts with
    (「억원입니다」 → 억, 「분기에는」 → 분기, 「주차」 → 주차), else a one-syllable counter
    (「3곳에서」 → 곳); none for a particle (「1의」) or a word of the sentence."""
    known = next((u for u in _KOREAN_UNITS if word.startswith(u)), "")
    if known:
        rest = word[len(known):]
        return known + rest[:1] if rest[:1] in ("차", "째") else known
    if spaced:
        return ""
    core = _without_particle(word)
    return core if len(core) == 1 and core not in _PARTICLES else ""


#: a number that names a table, figure or slide (「표 1의」), not a figure
_REFERENCE_BEFORE = re.compile(
    r"(?:(?<![가-힣])(?:표|그림)|\b(?:table|figure|slide|section))\s?$", re.I)


#: one amount written in two scaled parts: 「4만 8천」, 「1억 2천만」
_SCALED_PARTS = re.compile(
    r"(?<![\d.,])(\d{1,4}(?:\.\d{1,2})?) ?(억|만) ?(\d{1,4}(?:,\d{3})?) ?(천만|백만|만|천)"
    r"(?![가-힣]?\d)")
_PART_SCALE = {"억": 100_000_000, "천만": 10_000_000, "백만": 1_000_000, "만": 10_000, "천": 1_000}


def _scaled_amounts(words: str) -> tuple[str, list[tuple[str, str, str]]]:
    """`words` with each two-part amount blanked, and those amounts as one figure each
    (「4만 8천 건」 is 48000 건, 「1억 2천만원」 120000000 원)."""
    found = []
    for m in _SCALED_PARTS.finditer(words):
        big, small = _PART_SCALE[m.group(2)], _PART_SCALE[m.group(4)]
        if small >= big:
            continue
        value = float(m.group(1)) * big + float(m.group(3).replace(",", "")) * small
        word = re.match(r"( ?)([가-힣]{1,6})", words[m.end():])
        unit = _counter(word.group(2), bool(word.group(1))) if word else ""
        said = m.group(0) + (word.group(1) + unit if unit else "")
        found.append((m.start(), m.end(), (f"{value:.0f}", _UNIT_SAME.get(unit, unit), said)))
    for start, end, _ in reversed(found):
        words = words[:start] + " " * (end - start) + words[end:]
    return words, [f for *_, f in found]


def figures_in(words: str) -> list[tuple[str, str, str]]:
    """`(number, unit, as written)` for each figure in `words`, each once: the same reading
    for the text before an edit and after it."""
    out: dict[tuple[str, str], str] = {}
    words, scaled = _scaled_amounts(words)
    for number, unit, said in scaled:
        out.setdefault((number, unit), said)
    for m in _SHOWN_FIGURE.finditer(words):
        if _REFERENCE_BEFORE.search(words[max(0, m.start() - 8):m.start()]):
            continue
        number, unit = m.group(2).replace(",", ""), " ".join((m.group(3) or "").split()).lower()
        said = m.group(0)
        if re.fullmatch(r"[가-힣]+", unit):
            spaced = said[len((m.group(1) or "") + m.group(2)):][:1] == " "
            unit = _counter(unit, spaced)
            said = f"{m.group(1) or ''}{m.group(2)}{' ' if spaced and unit else ''}{unit}"
        unit = "$" if m.group(1) else _UNIT_SAME.get(unit, unit)
        if len(number) == 1 and not unit:
            continue  # a lone digit is a list number or slide count, not a figure
        out.setdefault((number, unit), said.strip())
    return [(number, unit, said) for (number, unit), said in out.items()]


#: Korean money units in won, and the thousands and billions of English figures (「1K」)
_SCALE = {"억": 100_000_000, "만": 10_000, "천": 1_000, "원": 1, "k": 1_000, "b": 1_000_000_000}


def _value(number: str, unit: str) -> float | None:
    """The figure as one number, its scale applied (「38.5억」, 「1K」, a bare 「1,000」)."""
    try:
        if unit in _SCALE or not unit:
            return round(float(number) * _SCALE.get(unit, 1), 2)
    except ValueError:
        return None
    return None


def amounts_in(words: str) -> set[float]:
    """The figures in `words` as numbers, however they are written (「38.5억」, 「38억 5천만」,
    「3,850,000,000원」; 「1K」, 「1,000」)."""
    out = {v for number, unit, _ in figures_in(words) if (v := _value(number, unit)) is not None}
    # a count written without its thousands comma: 「per 1000」 for 「1,000」
    out |= {float(n) for n in _BARE_THOUSANDS.findall(words)}
    return out


#: a number of four or more digits with no comma (「1000」), not part of a longer figure
_BARE_THOUSANDS = re.compile(r"(?<![\d.,])\d{4,12}(?![\d,]|\.\d)")


def figure_kept(figure: tuple[str, str, str], shown: list[tuple[str, str, str]],
                amounts: set[float]) -> bool:
    """Whether `figure` is still among `shown`: the same number with its unit (or one side
    without one), or the same amount written another way (「38억 5천만」, 「1000」 for 「1,000」,
    「1k」)."""
    number, unit, _ = figure
    if any(n == number and (u == unit or not u or not unit) for n, u, _ in shown):
        return True
    return (not unit or unit in _SCALE) and (value := _value(number, unit)) is not None and (
        value in amounts)


def _shown_words(slide: dict) -> str:
    """Everything the slide shows as words: its fields, its chart's values, the labels of the
    diagram drawn on it."""
    drawn = [slide.get("diagram"), (slide.get("image") or {}).get("diagram")
             if isinstance(slide.get("image"), dict) else None]
    labels = [str(d.get("source") or "") + " " + str(d.get("caption") or "")
              for d in drawn if isinstance(d, dict)]
    return " ".join([*(t for k, v in slide.items() if k not in _NOT_SHOWN
                       for t in _strings(_cells_with_units(v) if k == "rows" else v)),
                     *_chart_figures(slide), *labels])


#: a unit a table row or column states once for its cells: 「출고 지연(일)」, 「매출 (억 원)」
_HEAD_UNIT = re.compile(
    r"[(（]\s{0,2}([^()（）\d\s]{1,3}(?: [^()（）\d\s]{1,2})?)\s{0,2}[)）]\s{0,2}$")
#: a table cell that is a number alone: 「4」, 「71」, 「-12.5」
_BARE_CELL = re.compile(r"[-+]?\d{1,3}(?:,\d{3})*(?:\.\d{1,3})?")


def _cells_with_units(rows: Any) -> Any:
    """Table rows with each bare number cell carrying the unit its row label or column header
    states (「출고 지연(일)」 row, 「4」 → 「4일」): the figure the cell shows, read as written."""
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], list):
        return rows
    heads = [str(c) for c in rows[0]]
    out = [rows[0]]
    for row in rows[1:]:
        if not isinstance(row, list) or not row:
            out.append(row)
            continue
        side = _HEAD_UNIT.search(str(row[0]))
        cells = [row[0]]
        for j, cell in enumerate(row[1:], start=1):
            text = str(cell).strip()
            top = _HEAD_UNIT.search(heads[j]) if j < len(heads) else None
            unit = (side or top).group(1) if (side or top) and _BARE_CELL.fullmatch(text) \
                else ""
            cells.append(f"{text}{unit}" if unit else cell)
        out.append(cells)
    return out


def _shown_figures(slide: dict) -> list[tuple[str, str, str]]:
    """`(number, unit, as written)` for each figure the slide shows, its chart's values and
    diagram labels too."""
    return figures_in(_shown_words(slide))


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def lost_figures(old: dict, new: dict, asked: str = "") -> list[str]:
    """Figures `old` showed that its rewrite `new` no longer shows (「64%」, 「91%」), unless the
    ask may take some away."""
    if _DROPS_FIGURES.search(asked or ""):
        return []
    shown, amounts = _shown_figures(new), amounts_in(_shown_words(new))
    # kept when the number stays with its unit, or one side writes no unit (「64」 in a cell)
    return [f[2] for f in _shown_figures(old) if not figure_kept(f, shown, amounts)]


def lost_across(old: list[dict], new: list[dict], skip: frozenset[str] | set[str] = frozenset()
                ) -> list[str]:
    """Figures the deck `old` showed anywhere that `new` shows nowhere (a deck cut to fewer
    slides), read as `lost_figures` reads one slide, including a lone count with what it counts in
    an English deck (「3 reviewers」) and 「40 tasks」, 「신규 거래처 3곳」; figures written as in
    `skip` (said with a chart) left out."""
    from app.services import revise

    shown = [f for slide in new for f in _shown_figures(slide)]
    amounts = amounts_in(" ".join(_shown_words(slide) for slide in new))
    texts = [t for slide in old for t in _counting_texts(slide)]
    english = deck_language(old) == "en"
    # a figure the old deck showed only under the checks' mark: no fact the person lost
    unchecked = {m.group(1) for t in texts for m in revise._MARKED_FIGURE.finditer(t)}
    bare = " ".join(revise._MARKED_FIGURE.sub(" ", t) for t in texts)
    unchecked = {f for f in unchecked
                 if not re.search(rf"(?<![\w.,$]){re.escape(f)}(?![\d.,%])", bare)}
    skip = {*skip, *unchecked}
    new_counts = {n for slide in new for t in _counting_texts(slide)
                  for n in re.findall(r"(?<![\w.,$])\d+(?![\w.,%])", t)}
    out: dict[tuple[str, str], str] = {}
    for slide in old:
        # a value only the chart plots: named by its category (「기타 10억원」)
        labels = _chart_labels(slide)
        written = {f[:2] for f in figures_in(" ".join(
            t for k, v in slide.items() if k not in (*_NOT_SHOWN, "chart")
            for t in _strings(_cells_with_units(v) if k == "rows" else v)))}
        for figure in _shown_figures(slide):
            if not figure_kept(figure, shown, amounts) and figure[2] not in skip:
                named = labels.get(figure[:2]) if figure[:2] not in written else None
                out.setdefault(figure[:2], named or _whole_figure(figure, texts, english))
        if english:
            for text in _counting_texts(slide):
                for m in _LONE_COUNT.finditer(text):
                    if m.group(1) not in new_counts and _counted_noun(text, m.end()):
                        out.setdefault((m.group(1), ""), _whole_figure(
                            (m.group(1), "", m.group(1)), texts, english))
    return list(dict.fromkeys(out.values()))


#: a one-digit count before an English word: 「3 reviewers」 (not 「slide 3」 nor 「3.5」)
_LONE_COUNT = re.compile(r"(?<![\w.,$/+-])(\d)(?= [A-Za-z])")
#: English words that end the phrase a number counts: 「40 tasks per run」 → 「40 tasks」
_PHRASE_END = frozenset((
    "a", "an", "the", "and", "or", "but", "of", "per", "for", "in", "on", "at", "by", "to",
    "from", "with", "without", "vs", "versus", "than", "over", "under", "above", "below", "into",
    "across", "each", "is", "are", "was", "were", "be", "been", "has", "have", "had", "will",
    "can", "may", "that", "which", "who", "as", "after", "before", "during", "within",
))


def _counting_texts(slide: dict) -> list[str]:
    """The slide's shown strings one by one, a metric's value with its label (「20+ Page
    threshold」), and its diagram's labels."""
    out = []
    for key, value in slide.items():
        if key in _NOT_SHOWN:
            continue
        if key == "metrics" and isinstance(value, list):
            out += [" ".join(map(str, pair)) for pair in value if isinstance(pair, list)]
            continue
        out += _strings(value)
    drawn = [slide.get("diagram"), (slide.get("image") or {}).get("diagram")
             if isinstance(slide.get("image"), dict) else None]
    out += [str(d.get(k) or "") for d in drawn if isinstance(d, dict) for k in ("source",
                                                                               "caption")]
    return out


def _counted_noun(text: str, at: int) -> str:
    """The words a number ending at `text[at]` counts, up to the next break or linking word,
    lower case unless written in capitals: 「document drafting tasks」, 「page threshold」;
    empty when none or more than three."""
    words: list[str] = []
    at += text[at:at + 1] == "+"
    while m := _NEXT_WORD.match(text, at):
        if m.group(1).lower() in _PHRASE_END:
            break
        words.append(m.group(1))
        if len(words) > 3:
            return ""
        at = m.end()
    return " ".join(w.lower() if w[1:] == w[1:].lower() else w for w in words)


#: the next English word after a space: 「 tasks」
_NEXT_WORD = re.compile(r" {1,2}([A-Za-z][A-Za-z-]{0,15})(?![A-Za-z-])")


def _whole_figure(figure: tuple[str, str, str], texts: list[str], english: bool) -> str:
    """A figure as the reply names it: in an English deck a bare or scaled number with the
    shortest phrase it counts anywhere in the deck (「40 tasks」, 「1k docs」, 「20+ page
    threshold」), else as written."""
    number, unit, said = figure
    if not english:
        return _korean_whole(said, unit, texts)
    if unit not in ("", "k", "m", "b"):
        return said
    best = ""
    for text in texts:
        for m in re.finditer(rf"(?<![\w.,$]){re.escape(said)}(?![\d,.])", text):
            plus = text[m.end():m.end() + 1] == "+" and not said.endswith("+")
            if noun := _counted_noun(text, m.end()):
                found = f"{said}{'+' if plus else ''} {noun}"
                if not best or len(found.split()) < len(best.split()):
                    best = found
    return best or said


#: Korean units that say no thing counted: sums, periods, rates
_NOT_COUNTERS = frozenset(("억", "만", "천", "원", "분기", "반기", "년", "월", "%", "pt", "배",
                           "퍼센트", "포인트", "위"))
#: a Korean word before a count: 「신규 거래처 3곳」
_WORD_BEFORE = re.compile(r"([가-힣A-Za-z]{1,10}) {1,2}$")


def _korean_whole(said: str, unit: str, texts: list[str]) -> str:
    """A Korean count as the reply names it: with the one or two words before it that say
    what it counts, the shortest found anywhere in the deck (「신규 거래처 3곳」), else as
    written; sums, periods and rates as written."""
    if not unit or unit in _NOT_COUNTERS or unit.isascii():
        return said
    best = ""
    for text in texts:
        for m in re.finditer(rf"(?<![\d.,]){re.escape(said)}(?![\d,.])", text):
            words: list[str] = []
            at = m.start()
            while len(words) < 2 and (w := _WORD_BEFORE.search(text[max(0, at - 12):at])):
                start = max(0, at - 12) + w.start()
                if start and re.match(r"[가-힣A-Za-z]", text[start - 1]):
                    break  # a word longer than the room: not named by half
                if _without_particle(w.group(1)) != w.group(1):
                    break  # 「…를」, 「…에서」: a word of the sentence, not of the name
                words.insert(0, w.group(1))
                at -= len(w.group(0))
            if words:
                found = f"{' '.join(words)} {said}"
                if not best or len(found) < len(best):
                    best = found
    return best or said


#: a chart's kind as the reply names it
_CHART_WORD = {"bar": ("막대", "bar"), "line": ("선", "line"), "pie": ("원형", "pie"),
               "donut": ("도넛", "donut")}


def _chart_values(slide: dict) -> set[float]:
    chart = slide.get("chart") if isinstance(slide.get("chart"), dict) else {}
    return {round(float(v), 3) for s in chart.get("series") or [] if isinstance(s, dict)
            for v in s.get("values") or [] if isinstance(v, (int, float))}


def _table_keys(slide: dict) -> set[str]:
    rows = slide.get("rows") if isinstance(slide.get("rows"), list) else []
    return {" ".join(str(r[0]).split()).lower() for r in rows[1:]
            if isinstance(r, list) and r and str(r[0]).strip()}


def _chart_gone(slide: dict, new: list[dict]) -> bool:
    """Whether the chart `slide` draws is drawn on no slide of `new` (its values plotted)."""
    values = _chart_values(slide)
    return chart_of(slide) and not any(
        values and values <= _chart_values(other) for other in new if chart_of(other))


def _plotted(slide: dict) -> list[tuple[str, str, str]]:
    return figures_in(" ".join(_chart_figures(slide)))


def _chart_labels(slide: dict) -> dict[tuple[str, str], str]:
    """Each value a chart plots, named with its category (and series when there are more):
    「기타 10억원」."""
    chart = slide.get("chart") if isinstance(slide.get("chart"), dict) else {}
    unit = str(chart.get("unit") or "")
    categories = [str(c) for c in chart.get("categories") or []]
    series = [s for s in chart.get("series") or [] if isinstance(s, dict)]
    out: dict[tuple[str, str], str] = {}
    for one in series:
        for i, value in enumerate(one.get("values") or []):
            if not isinstance(value, (int, float)) or i >= len(categories):
                continue
            name = categories[i] if len(series) == 1 else f"{categories[i]} {one.get('name') or ''}"
            for figure in figures_in(_chart_value(value, unit)):
                out.setdefault(figure[:2], f"{' '.join(name.split())} {figure[2]}")
    return out


def charted_only(old: list[dict], new: list[dict]) -> set[str]:
    """Figures of `old` that only a chart `new` no longer draws plotted (said with the chart,
    not again one by one), unless the new deck still shows some of that chart's values."""
    shown = [f for slide in new for f in _shown_figures(slide)]
    amounts = amounts_in(" ".join(_shown_words(slide) for slide in new))
    gone = [s for s in old if _chart_gone(s, new)]
    # a chart some of whose values the new deck still shows: the rest named one by one
    plotted = {f[2] for s in gone
               if not any(figure_kept(f, shown, amounts) for f in _plotted(s))
               for f in _plotted(s)}
    written = {f[2] for s in old for f in figures_in(" ".join(
        t for k, v in s.items() if k not in (*_NOT_SHOWN, "chart") for t in _strings(v)))}
    return plotted - written


def lost_blocks(old: list[dict], new: list[dict], *, english: bool = False) -> list[str]:
    """Charts and tables the deck `old` drew that the deck `new` draws nowhere (a deck cut to
    fewer slides), named by their slide: 「「지역별 매출 구성」 원형 차트」."""
    tables = [_table_keys(s) for s in new if _table_keys(s)]
    out: list[str] = []
    for slide in old:
        title = " ".join(str(slide.get("title") or "").split())[:60]
        if chart_of(slide):
            if _chart_gone(slide, new):
                kind = _CHART_WORD.get(str(slide["chart"].get("kind") or ""), ("", ""))
                out.append(f"the {kind[1] + ' ' if kind[1] else ''}chart on '{title}'" if english
                           else f"「{title}」 {kind[0] + ' ' if kind[0] else ''}차트")
        keys = _table_keys(slide)
        if keys and not any(len(keys & other) * 2 >= len(keys) for other in tables):
            out.append(f"the table on '{title}'" if english else f"「{title}」 표")
    return out


#: a value's unit left over from a chart's mixed one: 「128억원/%」
_DANGLING_UNIT = re.compile(r"(\d[\d,.]{0,15} ?[가-힣A-Za-z]{1,3}) ?/ ?%p?(?![\w%])")


def settle_blanks(slides: list[dict]) -> int:
    """Slides with no unit left dangling from a chart's mixed one (「128억원/%」 → 「128억원」);
    a guard blank (「이익률 실적: [수치]」) stays for the reader to see. The count changed."""
    changed = 0
    for slide in slides:
        for key, value in list(slide.items()):
            if key in _NOT_SHOWN or key == "chart":
                continue
            fixed = json.loads(_DANGLING_UNIT.sub(r"\1", json.dumps(value, ensure_ascii=False)))
            if fixed != value:
                changed += 1
                slide[key] = fixed
    return changed


def picture_of(slide: dict) -> str:
    """The picture a slide carries, named for the reply (「흐름도」, 「그림」); empty if none."""
    image = slide.get("image") if isinstance(slide.get("image"), dict) else {}
    made = slide.get("diagram") if isinstance(slide.get("diagram"), dict) else image.get("diagram")
    if isinstance(made, dict) or made:
        figure = str(made.get("figure") or "") if isinstance(made, dict) else ""
        return diagrams.FIGURES.get(figure, "도식")
    return "그림" if image.get("src") or slide.get("image") else ""


def without_picture(slide: dict) -> dict:
    """The slide minus its picture: a drawn diagram goes with the image made from it."""
    return {k: v for k, v in slide.items() if k not in ("image", "diagram")}


def chart_of(slide: dict) -> bool:
    """Whether the slide draws a chart."""
    chart = slide.get("chart")
    return isinstance(chart, dict) and bool(chart.get("series"))


def _chart_value(value: Any, unit: str) -> str:
    text = f"{value:g}" if isinstance(value, float) else str(value)
    return f"{text}{unit}"


def without_chart(slide: dict) -> dict:
    """The slide minus its chart: a slide left empty says the chart's own values as bullets;
    notes stop pointing at the chart."""
    chart = slide.get("chart") if isinstance(slide.get("chart"), dict) else {}
    out = {k: v for k, v in slide.items() if k != "chart"}
    if str(out.get("layout") or "").startswith("chart"):
        out["layout"] = "bullets"
    if not has_content(out):
        unit = str(chart.get("unit") or "")
        series = [s for s in chart.get("series") or [] if isinstance(s, dict)]
        bullets = []
        for i, category in enumerate(chart.get("categories") or []):
            said = [(str(s.get("name") or ""), (s.get("values") or [])[i])
                    for s in series if i < len(s.get("values") or [])
                    and (s.get("values") or [])[i] is not None]
            if not said:
                continue
            if len(series) == 1:
                bullets.append(f"{category}: {_chart_value(said[0][1], unit)}")
            else:
                bullets.append(f"{category}: " + ", ".join(
                    f"{name} {_chart_value(value, unit)}".strip() for name, value in said))
        if bullets:
            out["bullets"] = bullets
    if isinstance(out.get("notes"), str) and _CHART_WORDS.search(out["notes"]):
        kept = [s for s in re.split(r"(?<=[.!?。])\s+", out["notes"])
                if s.strip() and not _CHART_WORDS.search(s)]
        out["notes"] = " ".join(kept)
    return out


#: a note saying the slide lacks what it shows: 「차트를 사용하지 않고」, 「표 없이」
_DENIED = re.compile(
    r"(?P<what>차트|그래프|표|그림|도식|이미지)\S{0,2}\s{0,4}(?:사용하지\s?않|쓰지\s?않|넣지\s?않"
    r"|없이|생략하|제외하|빼고)")


def notes_agree(slide: dict, notes: str) -> str:
    """Notes minus sentences saying the slide lacks a chart, table or picture it shows."""
    if not notes or not _DENIED.search(notes):
        return notes
    shown = {"차트": chart_of(slide), "그래프": chart_of(slide), "표": bool(slide.get("rows")),
             "그림": bool(picture_of(slide)), "도식": bool(picture_of(slide)),
             "이미지": bool(picture_of(slide))}
    kept = [s for s in re.split(r"(?<=[.!?。])\s+", notes)
            if not ((m := _DENIED.search(s)) and shown.get(m.group("what")))]
    return " ".join(k for k in kept if k.strip())
