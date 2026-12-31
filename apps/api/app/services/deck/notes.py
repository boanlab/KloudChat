"""Speaker notes."""

from __future__ import annotations

import json
import re
from typing import Any

from app.services import output_language, units
from app.services.deck.fields import _PAIRED, _cut

_UNIT_VALUE = {"억": 100_000_000, "만": 10_000, "천": 1_000}


def _numbers_come_from(values: list[str], facts: set[str]) -> bool:
    """Whether every digit run in `values` is in `facts`; digitless passes."""
    for value in values:
        digits = re.sub(r"[^\d.]", "", value)
        if digits and digits not in facts:
            return False
    return True


def unnumbered(title: str) -> str:
    """「01. 시장 구조」 → 「시장 구조」 (dividers/agenda print their own number)."""
    bare = re.sub(r"^\s*(?:\d{1,2}|[IVX]{1,4})\s?[.)．:]\s*", "", title or "").strip()
    return bare or (title or "")


#: User asked for speaker notes or a script.
_NOTES_ASK = re.compile(
    r"발표자\s{0,2}노트|노트\s{0,2}(?:포함|도|까지|를)|대본|스크립트|speaker\s{0,2}notes", re.I
)


def _object_particle(word: str) -> str:
    """을 after a final consonant, 를 after a vowel (or non-Hangul)."""
    last = (word or " ")[-1]
    if "가" <= last <= "힣":
        return "을" if (ord(last) - 0xAC00) % 28 else "를"
    return "를"


def fill_missing_notes(
    slides: list[dict[str, Any]], request: str, *, title: str = "", subtitle: str = ""
) -> list[int]:
    """Notes for every slide when asked, or when the deck speaks on most of its slides (the
    opening ones not left silent); no facts beyond the slide."""
    from app.services.context import instruction_part

    noted = sum(1 for slide in slides if str(slide.get("notes") or "").strip())
    if not _NOTES_ASK.search(instruction_part(request or "")) and (
            noted < 3 or noted * 2 < len(slides)):
        return []
    english = deck_language(slides) == "en"
    changed: list[int] = []
    for index, slide in enumerate(slides):
        if str(slide.get("notes") or "").strip():
            continue
        layout = str(slide.get("layout") or "")
        name = str(slide.get("title") or title or "").strip()
        if english:
            slide["notes"] = _english_note(slide, index, name, subtitle)
            changed.append(index)
            continue
        if layout == "title" or index == 0:
            # the subtitle is a phrase (「경영진 보고용 … 개요」), not a sentence to say after it
            note = f"안녕하세요. 오늘은 「{name}」에 대해 발표하겠습니다."
        elif layout == "agenda":
            items = [str(b).strip() for b in (slide.get("bullets") or []) if str(b).strip()]
            note = (
                f"발표는 {', '.join(items[:-1])}, 그리고 {items[-1]} 순서로 진행하겠습니다."
                if len(items) >= 2 else "발표 순서를 먼저 말씀드리겠습니다."
            )
        elif layout == "closing":
            note = "이상으로 발표를 마치겠습니다. 질문이 있으시면 말씀해 주십시오."
        elif layout == "section":
            note = f"다음은 {name}입니다."
        else:
            lines = [str(b).strip() for b in (slide.get("bullets") or []) if str(b).strip()]
            lines += [
                str(i[0]).strip() for i in (slide.get("items") or []) if i and str(i[0]).strip()
            ]
            rows = slide.get("rows") or []
            if not lines and rows and isinstance(rows[0], list):
                lines = [str(c).strip() for c in rows[0][1:] if str(c).strip()]
            point = f" 핵심은 {', '.join(lines[:3])}입니다." if lines else ""
            note = f"이 장에서는 {name}{_object_particle(name)} 살펴보겠습니다.{point}"
        slide["notes"] = note
        changed.append(index)
    return changed


def _english_note(slide: dict[str, Any], index: int, name: str, subtitle: str) -> str:
    """`fill_missing_notes` for a deck written in English."""
    layout = str(slide.get("layout") or "")
    if layout == "title" or index == 0:
        lead = f" {subtitle.strip()}" if subtitle.strip() and subtitle.strip() != name else ""
        lead = f" {_period(lead.strip())}" if lead else ""
        if name.endswith("?"):
            return f"Hello, everyone. Today's question: {name}{lead}"
        return f"Hello, everyone. Today I will talk about {_period(name)}{lead}"
    if layout == "agenda":
        items = [str(b).strip() for b in (slide.get("bullets") or []) if str(b).strip()]
        return (f"I will cover {', '.join(items[:-1])}, and {items[-1]}."
                if len(items) >= 2 else "Let me start with the outline of the talk.")
    if layout == "closing":
        return "That concludes my talk. I am happy to take your questions."
    if layout == "section":
        return f"Next, {_period(name)}"
    lines = [str(b).strip() for b in (slide.get("bullets") or []) if str(b).strip()]
    lines += [str(i[0]).strip() for i in (slide.get("items") or []) if i and str(i[0]).strip()]
    rows = slide.get("rows") or []
    if not lines and rows and isinstance(rows[0], list):
        lines = [str(c).strip() for c in rows[0][1:] if str(c).strip()]
    points = [line.rstrip(".;:") for line in lines[:3]]
    point = f" The key points are {_period(', '.join(points))}" if points else ""
    return f"On this slide, we look at {_period(name)}{point}"


def _period(text: str) -> str:
    """`text` ending a sentence: one stop, none added after 「?」, 「!」 or 「.」."""
    return text if text.endswith((".", "?", "!")) else f"{text}."


def deck_language(slides: list[dict]) -> str:
    """`en` for a deck written in English, else `ko`: its figures' labels and captions follow."""
    text = " ".join(f"{s.get('title') or ''} {_figure_source(s)}" for s in slides)
    return "en" if output_language.reads_english(text) else "ko"


def _figure_source(slide: dict) -> str:
    """Slide words a figure is planned and drawn from: the drafted text, a pattern's items and
    columns, a table's rows."""
    parts = [_drafted_text(slide)]
    parts += [_entry_line(entry) for entry in slide.get("items") or []]
    for column in slide.get("columns") or []:
        if isinstance(column, dict):
            items = " / ".join(str(item) for item in column.get("items") or [])
            parts.append(f"{column.get('title') or ''}: {items}".strip(": "))
    parts += [" | ".join(str(cell) for cell in row) for row in slide.get("rows") or []
              if isinstance(row, list)]
    return "\n".join(part for part in parts if part)


#: fewest note sentences before a re-ask (each re-ask is unchecked model text)
_NOTE_SENTENCES = 2

_NOTES_PROMPT = """The screen of the "{heading}" slide already reads:
{shown}

{neighbours}

Write two sentences the presenter will actually say aloud to the audience on this slide. Do
not repeat the screen's sentences; choose among why it matters, the one thing the audience
should remember, and words that lead to the next slide named above (on the last slide, a
close; never a slide the deck does not have). Write the words themselves, not
directions saying what to say such as 「~을 강조합니다」「~을 설명합니다」.
(Example: 「이 숫자가 중요한 이유는 …입니다.」) Do not invent figures or facts the request does
not have. Output only the sentences, in {language}, the language of the slides.

Original request: {request}"""


def _slide_lines_text(slide: dict) -> str:
    return "\n".join(_slide_lines(slide))


def _slide_lines(slide: dict) -> list[str]:
    """Every line the slide shows (for read-aloud checks)."""
    lines: list[str] = [str(slide.get("title") or "")]
    lines += [str(b) for b in slide.get("bullets") or []]
    if slide.get("body"):
        lines.append(str(slide["body"]))
    for key in ("cards", "steps", "bands", "tiles", "timeline", "rows", "metrics"):
        for row in slide.get(key) or []:
            if isinstance(row, list):
                lines.append(" ".join(str(c) for c in row))
    return [line for line in lines if line.strip()]


def _bigrams(text: str) -> set[str]:
    plain = re.sub(r"[^가-힣A-Za-z0-9%]", "", text)
    return {plain[i : i + 2] for i in range(len(plain) - 1)}


_DATED_ITEM = re.compile(
    r"(?<![\d/])(\d{1,2}/\d{1,2}|\d{1,2}월\s*\d{1,2}일)\s*([^,，.。;\n]{2,40}?)(?=\s*(?:[,，.。;\n]|$))"
)


#: a list item of the material that begins with its date: 「3. 12/18(금) 디자인 시안 3종 1차 제출」,
#: 「- 2027-01-08(금) 소비자 선호도 조사 완료」
_LISTED_MILESTONE = re.compile(
    r"^\s{0,4}(?:\d{1,2}[.)]|[-*•·])\s{0,3}"
    r"(?P<date>(?:(?:19|20)\d{2}[-./])?\d{1,2}[-./]\d{1,2}|\d{1,2}월\s*\d{1,2}일)\.?"
    r"(?:\s{0,2}\([월화수목금토일]\))?\s{1,3}(?P<what>[^\n]{2,60}?)\s*$", re.M)
#: a deck the request asks to show every milestone of: 「일정(마일스톤 전부)」, 「모든 일정」
_ALL_MILESTONES = re.compile(
    r"마일스톤|일정\s?(?:\(|전부|모두|전체)|(?:전부|모든|전체)\s?일정|all (?:the )?milestones",
    re.I)


#: a day in any of 「11/26」, 「11월 26일」, 「2026-11-26」, 「2026. 11. 26.」: its month and day
_DATE_KEY = re.compile(
    r"(?:(?:19|20)\d{2}\s?[-./년]\s?)?(?P<m>\d{1,2})\s?(?:[-./]|월)\s?(?P<d>\d{1,2})(?!\d)")


def listed_milestones(instruction: str, material: str = "") -> list[tuple[str, str]]:
    """Dated items to keep on a timeline: those the instruction lists, else — when it asks for
    the schedule whole — the material's dated list items, in order."""
    listed = [(d.strip(), what.strip()) for d, what in _DATED_ITEM.findall(instruction or "")]
    if len(listed) >= 2 or not _ALL_MILESTONES.search(instruction or ""):
        return listed
    items = [(m.group("date"), m.group("what").strip())
             for m in _LISTED_MILESTONE.finditer(material or "")]
    return items if len(items) >= 2 else listed


def keep_listed_dates(slide: dict, instruction: str, material: str = "") -> dict:
    """Timeline keeps every dated item the instruction listed (or, asked for the whole schedule,
    the material's dated list), in order."""
    if slide.get("layout") != "timeline" or not isinstance(slide.get("timeline"), list):
        return slide
    listed = listed_milestones(instruction, material)
    if len(listed) < 2:
        return slide

    def key(date: str) -> str:
        m = _DATE_KEY.search(date or "")
        return f"{int(m.group('m'))}/{int(m.group('d'))}" if m else ""

    pairs = [list(pair) for pair in slide["timeline"] if isinstance(pair, list) and len(pair) > 1]
    # the writer may put the date on either side (「킥오프 미팅 | 11/26(목)」)
    date_right = sum(bool(key(str(p[1]))) and not key(str(p[0])) for p in pairs) > len(pairs) / 2
    when = (lambda p: str(p[1])) if date_right else (lambda p: str(p[0]))
    present = {key(when(pair)) for pair in pairs}
    missing = [(d, what) for d, what in listed if key(d) not in present]
    if not missing:
        return slide
    order = {key(d): i for i, (d, _) in enumerate(listed)}
    merged = pairs + [[w, d] if date_right else [d, w] for d, w in missing]
    merged.sort(key=lambda pair: order.get(key(when(pair)), len(order)))
    # every listed milestone has its place (eight still fit one timeline)
    count = max(_PAIRED["timeline"][0], min(len(listed), 8))
    _, left_max, right_max = _PAIRED["timeline"]
    return {**slide, "timeline": [[_cut(" ".join(str(p[0]).split()), left_max),
                                   _cut(" ".join(str(p[1]).split()), right_max)]
                                  for p in merged[:count]]}


def _notes_in_json(text: str) -> str | None:
    """Notes string in a JSON reply (`notes`/`speaker_notes`/`note`, any depth), or `None`."""
    if "{" not in text or "}" not in text:
        return None
    block = text[text.find("{") : text.rfind("}") + 1]
    try:
        data = json.loads(block)
    except (json.JSONDecodeError, ValueError):
        return None

    def walk(node: object) -> str | None:
        if isinstance(node, dict):
            for key in ("notes", "speaker_notes", "note", "content", "text", "body", "script"):
                value = node.get(key)
                if isinstance(value, str) and value.strip():
                    return value
                if isinstance(value, list) and all(isinstance(v, str) for v in value):
                    return " ".join(v.strip() for v in value if v.strip())
            for value in node.values():
                if (found := walk(value)) is not None:
                    return found
        elif isinstance(node, list):
            for item in node:
                if (found := walk(item)) is not None:
                    return found
        return None

    return walk(data)


def _korean_sentences(text: str) -> str:
    """The sentences of a Korean deck's notes reply that are Korean: a reply that thinks aloud
    in English first (「We need to respond to user's specific request: …」) keeps only what the
    presenter says."""
    kept = []
    for sentence in re.split(r"(?<=[.!?。])\s+", text or ""):
        hangul = len(re.findall(r"[가-힣]", sentence))
        if hangul and hangul * 2 >= len(re.findall(r"[A-Za-z]", sentence)):
            kept.append(sentence)
    return " ".join(kept)


#: a note sentence about the output, not to the audience: 「두 문장만 출력합니다」,
#: 「Here are the notes」
_OUTPUT_TALK = re.compile(
    r"출력(?:합니다|하겠습니다|했습니다)|문장만\s?(?:씁|작성|출력)|덧붙인\s?조건|"
    r"(?:^|\s)(?:Output only|Here (?:are|is) the|"
    r"I will (?:now )?write)\b", re.I)


def ask_lines(request: str) -> str:
    """The request's ask lines (「… 만들어 줘.」, 「덧붙인 조건: …」), not its data lines
    (「- 고객: …」)."""
    return "\n".join(line for line in (request or "").split("\n")
                     if line.strip() and not re.match(r"\s*(?:[-*•·]|\d{1,2}[.)])\s", line))


def notes_without_prompt(text: str, prompt: str) -> str:
    """A re-asked note without the sentences that copy its own prompt (an instruction line,
    the request pasted under 「Original request」) or talk about the output (「두 문장만
    출력합니다」): new model text never reads its prompt back to the audience."""
    flat = re.sub(r"\s+", "", prompt or "")
    kept = []
    for sentence in [x for x in units.SENTENCE_BREAK.split((text or "").strip()) if x.strip()]:
        squeezed = re.sub(r"\s+", "", sentence)
        copied = len(squeezed) >= 20 and any(
            squeezed[i:i + 20] in flat for i in range(0, len(squeezed) - 19, 5))
        if copied or _OUTPUT_TALK.search(sentence):
            continue
        kept.append(sentence)
    return " ".join(kept).strip()


def _plain_notes(text: str) -> str:
    # JSON reply → its notes, never braces
    if (inner := _notes_in_json(text)) is not None:
        text = inner
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"^\s*[-*•]\s*", "", text, flags=re.M)
    text = " ".join(text.replace("\\n", " ").split())
    # surrounding quotes stripped
    return text.strip().strip('"“”\'')


#: a number with its scale and unit: 「1.2만 원」 「3%p」 「96 ms」 「25만 건」
_NOTE_QUANTITY = re.compile(
    r"(?<![\d.,A-Za-z])(?P<n>\d[\d,]*(?:\.\d+)?)(?!\.?\d)\s{0,2}(?:(?P<s>억|만|천)"
    r"(?:\s{0,2}(?P<n2>\d[\d,]*(?:\.\d+)?)\s{0,2}(?P<s2>만|천))?)?\s{0,2}"
    r"(?P<u>%\s{0,2}p|%\s{0,2}포인트|퍼센트\s{0,2}포인트|%|퍼센트|포인트|원|명|건|개월|ms|초|분|"
    r"시간|배|대|곳|가구|회|일|주|년|kg|km|GB|MB)?(?(u)(?![A-Za-z]))"
)
_UNIT_FAMILY = {"퍼센트": "%", "포인트": "%p"}


def _quantities(text: str) -> list[tuple[float, str]]:
    """`(value, unit)` per number in `text`: scale words applied, 「%포인트」 read as 「%p」."""
    out: list[tuple[float, str]] = []
    for m in _NOTE_QUANTITY.finditer(text or ""):
        try:
            value = float(m.group("n").replace(",", "")) * _UNIT_VALUE.get(m.group("s") or "", 1)
            if m.group("n2"):
                value += float(m.group("n2").replace(",", "")) * _UNIT_VALUE[m.group("s2")]
        except (KeyError, ValueError):
            continue
        unit = re.sub(r"\s", "", m.group("u") or "")
        unit = "%p" if unit.endswith("포인트") and unit != "포인트" else unit
        out.append((value, _UNIT_FAMILY.get(unit, unit)))
    return out


def _with_column_units(text: str) -> str:
    """Bare numbers in a Markdown table given their column's bracketed unit: under 「재순위화
    지연(ms/질의)」, 「96」 reads 「96 ms」."""
    out, header = [], None
    for line in (text or "").splitlines():
        if not line.strip().startswith("|"):
            header = None
            out.append(line)
            continue
        cells = line.strip().strip("|").split("|")
        if header is None:
            header = []
            for cell in cells:
                m = re.search(r"[(（]\s{0,2}([^()（）/]{1,8})", cell)
                header.append(m.group(1).strip() if m else "")
            out.append(line)
            continue
        if all(re.fullmatch(r"\s*:?-{2,}:?\s*", c) for c in cells):
            out.append(line)
            continue
        shown = [f"{c.strip()} {header[i]}" if i < len(header) and header[i]
                 and re.fullmatch(r"\s*-?\d[\d,]*(?:\.\d+)?\s*", c) else c
                 for i, c in enumerate(cells)]
        out.append("| " + " | ".join(shown) + " |")
    return "\n".join(out)


def _quantity_given(value: float, unit: str, given: list[tuple[float, str]]) -> bool:
    """Whether the source states `value` in `unit`, or bare; a unitless note number needs the
    value only (「96%」 is not 「96 ms」; 「5만 원」 is 「50,000원」)."""
    def same(other: float) -> bool:
        return abs(other - value) <= max(abs(value), 1.0) * 1e-9
    return any(same(v) and (not unit or not u or u == unit) for v, u in given)


#: a sentence opening one point of an enumeration: 「Second, …」, 「둘째, …」, 「두 번째로 …」
_ORDINAL = re.compile(
    r"^(?:(?P<en>first|second|third|fourth|fifth)(?:ly)?\s{0,2}[,:]"
    r"|(?:(?P<ko>첫|둘|셋|넷|다섯)째|(?P<ko2>첫|두|세|네|다섯)\s?번째)(?:로\s{0,2},?|\s{0,2},))"
    r"\s{0,2}", re.I)
_ORDINAL_AT = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
               "첫": 1, "둘": 2, "셋": 3, "넷": 4, "두": 2, "세": 3, "네": 4, "다섯": 5}
#: a sentence announcing how many points follow: 「Three things to remember.」, 「세 가지입니다」
_POINT_COUNT = re.compile(
    r"\b(?:two|three|four|five|[2-5])\s+(?:things|points|takeaways|lessons|reasons|key\b)"
    r"|(?:두|세|네|다섯|[2-5])\s?가지", re.I)


def _ordinal(sentence: str) -> int:
    m = _ORDINAL.match(sentence)
    return _ORDINAL_AT[(m.group("en") or m.group("ko") or m.group("ko2")).lower()] if m else 0


def _mended_ordinals(kept: list[str]) -> list[str]:
    """Notes whose enumeration lost a point (「Three things… Second…」 with no 「First」):
    the ordinal words and the count sentence go, the points stay."""
    found = [n for n in map(_ordinal, kept) if n]
    if not found or found == list(range(1, len(found) + 1)):
        return kept
    out = []
    for sentence in kept:
        if _POINT_COUNT.search(sentence) and not _ordinal(sentence):
            continue
        if m := _ORDINAL.match(sentence):
            rest = sentence[m.end():]
            sentence = rest[:1].upper() + rest[1:]
        out.append(sentence)
    return out


def notes_grounded(notes: str, facts: set[str], source: str | None = None) -> str:
    """Notes minus sentences with numbers not in the request; with `source`, numbers are
    compared with their scale and unit (「96%」 is not 「96 ms」)."""
    given = _quantities(_with_column_units(source)) if source is not None else None
    kept = []
    for sentence in units.SENTENCE_BREAK.split((notes or "").strip()):
        if not sentence.strip():
            continue
        if given is not None:
            ok = all(_quantity_given(v, u, given) for v, u in _quantities(sentence))
        else:
            ok = _numbers_come_from(re.findall(r"\d[\d,.]*(?:\s*(?:만|억|천))?", sentence), facts)
        if ok:
            kept.append(sentence.strip())
    return " ".join(_mended_ordinals(kept))


#: Stage directions instead of speech.
_META_NOTE = re.compile(
    r"(강조합니다|강조한다|설명합니다|설명한다|언급합니다|소개합니다|안내합니다|짚어\s*줍니다|"
    r"넘어갑니다|전달합니다|이야기합니다|말씀드립니다|보여\s*줍니다|상기시킵니다)\s*[.。]?$"
)


_KO_ENDING = re.compile(
    r"(에는|으로|에서|입니다|합니다|습니다|했습니다|됩니다|있어요|해요|이에요|예요|은|는|이|가|을|를|의|에|로|도|과|와)$"
)


def _stems_ko(sentence: str) -> set[str]:
    """Lowercased content-word stems (particles/endings cut)."""
    out = set()
    for word in re.findall(r"[가-힣A-Za-z0-9]{1,}", sentence):
        stem = _KO_ENDING.sub("", word) or word
        if len(stem) >= 2 or stem.isascii():
            out.add(stem.lower())
    return out


#: 「적어 준 것만」: notes only from slide and request words.
_ONLY_GIVEN = re.compile(
    r"적어\s*준\s*것만|적은\s*것만|준\s*것만|없는\s*내용|지어내지|추가하지\s*마"
)
#: Speaking words (add no claim).
_SPOKEN_WORDS = frozenset({
    "가지", "지켜", "주세요", "주시", "드립니다", "드리", "하세요", "보세요", "보시", "확인",
    "기억", "부탁", "먼저", "오늘", "이제", "다음", "함께", "같이", "설명", "말씀", "정리",
    "핵심", "바로", "꼭", "이렇게", "여기", "이번", "장에서", "장은", "살펴", "넘어", "마지막",
    "중요", "기본", "모두", "전부", "각각", "매일", "순서", "진행", "정해져", "있습니다",
})


def _claim_words(sentence: str, allowed: set[str]) -> set[str]:
    return {
        w for w in _stems_ko(sentence) - allowed
        if len(w) >= 2 and not w.isdigit() and w not in _SPOKEN_WORDS
    }


def notes_only_given(notes: str, slide: dict, request: str) -> str:
    """Under 「적어 준 것만」, drops note sentences adding claims; else unchanged."""
    if not notes or not _ONLY_GIVEN.search(request or ""):
        return notes
    allowed = _stems_ko(" ".join([request, *_slide_lines(slide), str(slide.get("title") or "")]))
    kept = []
    for sentence in units.SENTENCE_BREAK.split(notes.strip()):
        if not sentence.strip():
            continue
        if len(_claim_words(sentence, allowed)) <= 2:
            kept.append(sentence.strip())
    return " ".join(kept)


def _sentence_count(text: str) -> int:
    return len([x for x in units.SENTENCE_BREAK.split((text or "").strip()) if x.strip()])


def notes_neighbours(slides: list[dict], index: int) -> str:
    """The slides around `index`, for notes that lead on to the right slide."""
    def name(i: int) -> str:
        return unnumbered(str(slides[i].get("title") or "")).strip()

    lines = []
    if index > 0 and name(index - 1):
        lines.append(f"Previous slide: {name(index - 1)}")
    following = next((i for i in range(index + 1, len(slides)) if name(i)), None)
    lines.append(f"Next slide: {name(following)}" if following is not None
                 else "This is the deck's last slide.")
    return "\n".join(lines)


#: a notes sentence leading on to what comes next
_LEADS_ON = re.compile(
    r"다음\s?(?:장|슬라이드|페이지)|이어서|이제\s[^.]{0,30}(?:살펴|보겠|이야기|넘어)")


def _join_notes(existing: str, added: str) -> str:
    """Existing notes plus new sentences not already said; a second lead-on to the next
    slide is left out."""
    have = [x.strip() for x in units.SENTENCE_BREAK.split(existing or "") if x.strip()]
    for sentence in units.SENTENCE_BREAK.split(added or ""):
        sentence = sentence.strip()
        said = any(sentence == h or (len(sentence) > 12 and sentence in h) for h in have)
        if _LEADS_ON.search(sentence) and any(_LEADS_ON.search(h) for h in have):
            said = True
        if sentence and not said:
            have.append(sentence)
    return " ".join(have)


def notes_without_echo(notes: str, slide: dict) -> str:
    """Notes minus sentences that only read the slide aloud (char-bigram comparison)."""
    if not notes.strip():
        return ""
    lines = _slide_lines(slide)
    shown = [_bigrams(line) for line in lines]
    shown_all = set().union(*shown) if shown else set()
    short_lines = [
        [t for t in re.split(r"[\s|:·,]+", line) if t and len(t) <= 12]
        for line in lines
        if len(_bigrams(line)) < 8 and line != str(slide.get("title") or "")
    ]
    kept: list[str] = []
    for sentence in units.SENTENCE_BREAK.split(notes.strip()):
        sentence = sentence.strip()
        if not sentence:
            continue
        grams = _bigrams(sentence)
        if len(grams) < 6:
            kept.append(sentence)
            continue
        # read-aloud: Dice match, bullet containment, or multi-line coverage
        echo = any(
            2 * len(grams & g) / (len(grams) + len(g)) >= 0.6
            or (len(g) >= 5 and len(grams & g) / len(g) >= 0.5)
            for g in shown
            if g
        )
        covered = len(grams & shown_all) / len(grams)
        # terse line spelled out as a sentence
        spoken = any(
            tokens
            and all(t.lower() in sentence.lower() for t in tokens)
            and len(_stems_ko(sentence) - {t.lower() for t in tokens}) <= 3
            for tokens in short_lines
        )
        if (echo or covered >= 0.85 or spoken) and not _ordinal(sentence):
            # one point of an enumeration stays even when it reads its bullet
            continue
        if _META_NOTE.search(sentence) and not re.search(r"\d", sentence):
            # 「…을 강조합니다」: not speech
            continue
        kept.append(sentence)
    return " ".join(_mended_ordinals(kept))


def _drafted_text(data: dict | None) -> str:
    """Slide words for the figure planner."""
    if not data:
        return ""
    parts: list[str] = [str(b) for b in (data.get("bullets") or []) if str(b).strip()]
    if data.get("body"):
        parts.append(str(data["body"]))
    for key in ("cards", "steps", "bands", "tiles", "timeline"):
        for pair in data.get(key) or []:
            if isinstance(pair, list):
                parts.append(" — ".join(str(cell) for cell in pair))
    return "\n".join(parts)


def _entry_line(entry: object) -> str:
    """Step/item/column/tile as one line: name and words."""
    if isinstance(entry, dict):
        name = str(entry.get("title") or entry.get("name") or entry.get("label") or "").strip()
        text = str(entry.get("body") or entry.get("text") or entry.get("value") or "").strip()
        return f"{name}: {text}" if name and text else name or text
    if isinstance(entry, list):
        parts = [str(cell).strip() for cell in entry if str(cell).strip()]
        return f"{parts[0]}: {' '.join(parts[1:])}" if len(parts) > 1 else "".join(parts)
    return str(entry or "").strip()
