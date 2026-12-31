"""Placeholders the material can fill."""

from __future__ import annotations

import re

from app.services import placeholders, units
from app.services.report_checks.common import _words
from app.services.verify import Doc, Finding

# ── placeholders the material can fill ──

_DAY_VALUE = (r"(?:20\d{2}\s{0,2}[-./년]\s{0,2})?\d{1,2}\s{0,2}(?:[/.]|월\s{0,2})\s{0,2}\d{1,2}\s{0,2}일?"
              r"(?:\s{0,2}\([월화수목금토일]\))?")
_SLOTS: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (re.compile(r"이메일|메일\s{0,2}주소|e-?mail", re.I),
     re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,4}")),
    (re.compile(r"연락처|전화"), re.compile(r"\d{2,3}-\d{3,4}-\d{4}")),
    (re.compile(r"석수|좌석"), re.compile(r"(?<![\d,])\d[\d,]{0,6}\s{0,2}석")),
    (re.compile(r"인원|명수|참석자\s{0,2}수|인력|정원"),
     re.compile(r"(?<![\d,])\d[\d,]{0,6}\s{0,2}명(?!분)")),
    (re.compile(r"입사|시작\s{0,2}월|시작일|연월"),
     re.compile(r"(?:20\d{2}|(?<!\d)\d{2})\s{0,2}(?:년|[./])\s{0,2}\d{1,2}\s{0,2}월?")),
    (re.compile(r"기한|일자|날짜|마감|완료일|게시일|시점"), re.compile(_DAY_VALUE)),
    (re.compile(r"금액|비용|단가|예산"),
     re.compile(r"(?<![\d,])\d[\d,]{0,15}\s{0,2}(?:억|천만|만)?\s{0,2}원")),
    (re.compile(r"진행률|비율|퍼센트"), re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3})?\s{0,2}(?:%|퍼센트)")),
    (re.compile(r"기간"), re.compile(r"(?<!\d)\d{1,3}\s{0,2}(?:개월|년|주)")),
    (re.compile(r"수치|측정값"),
     re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3})?\s{0,2}(?:%|퍼센트)"
                r"|(?<![\d,])\d[\d,]{0,12}\s{0,2}(?:명|석|건|개|대|원|일|kg|km)(?!분)")),
)
_COMMON = frozenset({"회의", "자료", "확인", "다음", "기준", "경우", "결과", "내용", "관련", "예정",
                     "필요", "정도", "이번", "해당", "진행", "현재", "부분", "사항", "미정", "원문",
                     "비고", "출처", "담당", "기한", "완료"})


def _slot(name: str) -> re.Pattern[str] | None:
    return next((value for pattern, value in _SLOTS if pattern.search(name)), None)


_OPTION_LABEL = re.compile(r"(?<![가-힣A-Za-z0-9])([A-Z]|[1-9])안")


def _option_part(src: str, option: str) -> str:
    """Part of a multi-option material line about one option; whole line otherwise."""
    marks = [m for m in _OPTION_LABEL.finditer(src)]
    if len({m.group(1) for m in marks}) < 2:
        return src
    starts = [m.start() for m in marks if m.group(1) == option]
    if not starts:
        return ""
    start = starts[0]
    after = next((m.start() for m in marks if m.start() > start and m.group(1) != option),
                 len(src))
    return src[start:after]


def answerable_blanks(sections: list[dict], material: str) -> list[tuple[int, str, str, list[str]]]:
    """Blanks the material fills nearby: `(section, sentence/row, blank, evidence lines)`."""
    lines = [ln.strip() for ln in (material or "").splitlines() if ln.strip()]
    out: list[tuple[int, str, str, list[str]]] = []
    for index, sec in enumerate(sections):
        for line in str(sec.get("content") or "").split("\n"):
            if not placeholders.PLACEHOLDER.search(line) or line.lstrip().startswith(("#", "```")):
                continue
            pieces = [line] if line.lstrip().startswith("|") else [
                p for p in units.SENTENCE_BREAK.split(line) if placeholders.PLACEHOLDER.search(p)]
            # option paragraph reads only its option's part, so 「A안 … [금액]」 never gets B안's value
            named_options = {m.group(1) for m in _OPTION_LABEL.finditer(line)}
            option = (next(iter(named_options)) if len(named_options) == 1
                      and not line.lstrip().startswith("|") else "")
            for piece in pieces:
                own = _words(placeholders.PLACEHOLDER.sub(" ", piece)) - _COMMON
                for m in placeholders.PLACEHOLDER.finditer(piece):
                    name = m.group(1)
                    # blank's own name ties too: 「[경력 시작 월]」 ↔ 「총 경력 … 2019년 4월」
                    named = _words(name) - _COMMON
                    labelled = re.compile(re.escape(name) + r"\s{0,2}[:：]\s{0,2}\S")
                    value = _slot(name)
                    near = _words(piece[max(0, m.start() - 12):m.start()]) - _COMMON
                    evidence = []
                    for src in lines:
                        if option:
                            src = _option_part(src, option)
                            if not src:
                                continue
                        if placeholders.PLACEHOLDER.search(src) and not labelled.search(src):
                            continue
                        if labelled.search(src):
                            evidence.append(src)
                            continue
                        if value is None:
                            continue
                        # value already in the sentence is not the blank's
                        fresh = [v.group(0) for v in value.finditer(src)
                                 if _digits_of(v.group(0)) not in _digits_of(piece)]
                        if not fresh:
                            continue
                        shared = (own | named) & _words(src)
                        if len(shared) >= 2 or (shared and shared & (near | named)):
                            evidence.append(src)
                    if evidence:
                        out.append((index, piece, m.group(0), evidence[:4]))
    return out


async def material_blanks(doc: Doc) -> tuple[list[Finding], dict]:
    """Blanks the material can fill: repair fills from shown lines."""
    found: list[Finding] = []
    for index, piece, blank, evidence in answerable_blanks(doc.sections, doc.material):
        if any(f.section == index and f.sentence == piece for f in found):
            continue
        values = [v.group(0) for src in evidence for v in (_slot(blank[1:-1]) or re.compile(r"$^"))
                  .finditer(src)]

        def still(text: str, blank=blank, values=values) -> bool:
            if blank in text:
                return True
            return bool(values) and not any(_digits_of(v) in _digits_of(text) for v in values)

        found.append(Finding(
            index, piece, "placeholder_answerable",
            f"「{blank}」 자리의 값을 자료가 준다. 아래 자료 줄의 값으로 채워라(자료에 없는 값은 쓰지 "
            "말고, 자료가 다른 대상을 말하면 원문 그대로 답한다).",
            evidence="\n".join(evidence), still=still, rank=2))
    return found, {}


def _digits_of(text: str) -> str:
    return re.sub(r"[\s,]", "", text)


#: a count the material ties to a quoted remark: 「'밤샘 중 휴식 공간 부족' 23건」
_QUOTED_COUNT = re.compile(
    r"[‘'\"「『“](?P<label>[^’'\"」』”\n]{2,40})[’'\"」』”]\s{0,2}(?P<n>\d{1,5})\s{0,2}(?P<unit>건|명|회|표)")
_ITEM_LINE = re.compile(r"^(?P<indent>\s{0,12})(?:[-*+]|\d{1,2}[.)])\s{1,4}(?P<text>.*)$")


def quoted_counts(material: str) -> list[tuple[str, str, str]]:
    """(label, count, unit) for each count the material gives with its quoted remark."""
    return [(m.group("label").strip(), m.group("n"), m.group("unit"))
            for m in _QUOTED_COUNT.finditer(material or "")]


def _parent_item(lines: list[str], k: int) -> str:
    """Text of the nearest list item above line `k` that is less indented."""
    m = _ITEM_LINE.match(lines[k])
    if not m:
        return ""
    depth = len(m.group("indent"))
    for j in range(k - 1, -1, -1):
        up = _ITEM_LINE.match(lines[j])
        if up and len(up.group("indent")) < depth:
            return up.group("text")
        if not lines[j].strip():
            break
    return ""


#: words any complaint shares (「부족」, 「불만」): they tie a count to nothing
_REMARK_WORDS = frozenset({"부족", "문제", "지적", "불만", "불편", "개선", "미흡", "필요", "요청", "의견",
                           "응답", "답변", "주관식", "건수"})


def _remark_words(text: str) -> set[str]:
    return _words(text) - _REMARK_WORDS


def count_label_problems(text: str, lines: list[str], k: int,
                         counts: list[tuple[str, str, str]]) -> list[str]:
    """Counts in line `k` written for something other than their remark, or listed as the
    evidence of an item that is about something else."""
    out = []
    parent = _parent_item(lines, k)
    for label, n, unit in counts:
        for m in re.finditer(rf"(?<![\d,.]){n}\s{{0,2}}{unit}", text):
            near = text[max(0, m.start() - 40):m.start()]
            words = _remark_words(label)
            if not words:
                continue
            if not (words & _words(near)):
                out.append(f"「{n}{unit}」은 자료에서 「{label}」의 건수다. 이 문장의 대상에 붙이지 말고 "
                           f"「{label}」 지적 {n}{unit}이라고 쓰거나 빼라")
            elif parent and not (words & _words(parent)):
                out.append(f"「{label}」 {n}{unit}은 상위 항목 「{parent[:40]}」의 근거가 아니다. "
                           f"그 지적이 말하는 문제 항목에 붙이거나 따로 적어라")
    return out


async def count_labels(doc: Doc) -> tuple[list[Finding], dict]:
    """A count the material gives for one remark (「'휴식 공간 부족' 23건」) set to another."""
    counts = quoted_counts(doc.material)
    found: list[Finding] = []
    if not counts:
        return found, {}
    for index, sec in enumerate(doc.sections):
        lines = str(sec.get("content") or "").split("\n")
        for k, line in enumerate(lines):
            if line.lstrip().startswith(("|", "#", "```")):
                continue
            whys = count_label_problems(line, lines, k, counts)
            if whys:
                found.append(Finding(
                    index, line.strip(), "count_label", "; ".join(dict.fromkeys(whys)) + ".",
                    evidence="\n".join(f"자료: 「{lb}」 {n}{u}" for lb, n, u in counts), rank=1,
                    still=lambda s, c=counts: bool(count_label_problems(s, [s], 0, c))))
    return found, {}
