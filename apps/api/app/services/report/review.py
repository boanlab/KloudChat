"""Sentences a judge or a rule holds back."""

from __future__ import annotations

import asyncio
import re

from app.services import hangul, key_figures, quality_gate, report_checks, units, usage_fields
from app.services.report.calls import _complete
from app.services.report.common import log
from app.services.report.genres import _REFERENCE_HEADING
from app.services.report.markup import _SENTENCE
from app.services.report.numbers import _JUDGE_WHY
from app.services.report.prompts import _PLACEHOLDER, PLACEHOLDER_LEFT

#: repeated metrics; one kind may have several names
_METRIC_KINDS = {
    "growth": r"성장률|CAGR|연평균\s?성장|연평균",
    "size": r"시장\s?규모|시장\s?가치|시장은|시장이",
    "share": r"점유율|비중",
    "margin": r"이익률|마진",
    "conversion": r"전환율|클릭률|CTR",
    "price": r"ARPU|객단가|판매가|단가",
}
_METRIC_VALUE = re.compile(
    r"(\d{1,4}(?:[.,]\d{1,3})?)\s?(%|억\s?달러|조\s?원|억\s?원|만\s?달러|달러|원)"
)


def metric_conflicts(sections: list[dict]) -> list[list[tuple[int, str]]]:
    """Groups of sentences giving one metric different values in the same unit."""
    found: dict[tuple[str, str], list[tuple[str, frozenset[str], int, str]]] = {}
    for index, sec in enumerate(sections):
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            continue
        for line in str(sec.get("content") or "").split("\n"):
            if line.lstrip().startswith(("|", "```", "!", "#", "**표", "**Table")):
                continue
            for m in _SENTENCE.finditer(line):
                sentence = m.group(0).strip()
                values = [(n, re.sub(r"\s", "", u)) for n, u in _METRIC_VALUE.findall(sentence)]
                for kind, pattern in _METRIC_KINDS.items():
                    if not re.search(pattern, sentence):
                        continue
                    mine = [v for v in values if (v[1] == "%") != (kind in ("size", "price"))]
                    if len(mine) == 1:
                        number, unit = mine[0]
                        found.setdefault((kind, unit), []).append(
                            (number.replace(",", ""), _scope(sentence), index, sentence)
                        )
                    break
    groups = []
    for entries in found.values():
        # conflict only when one scope contains the other
        clash: dict[int, tuple[int, str]] = {}
        for i, (value_a, scope_a, index_a, sentence_a) in enumerate(entries):
            for value_b, scope_b, index_b, sentence_b in entries[i + 1:]:
                if value_a != value_b and (scope_a <= scope_b or scope_b <= scope_a):
                    clash[id(sentence_a)] = (index_a, sentence_a)
                    clash[id(sentence_b)] = (index_b, sentence_b)
        if clash:
            groups.append(list(clash.values())[:6])
    return groups


_SCOPE_NOISE = frozenset({"연평균", "성장률", "CAGR", "시장", "규모", "점유율", "비중", "이익률",
                          "전환율", "약", "기준", "현재", "전망", "예상"})


def _scope(sentence: str) -> frozenset[str]:
    """Subject words before the first topic/subject particle."""
    head = re.split(r"(?<=[가-힣A-Za-z)])(?:은|는|이|가)\s", sentence, maxsplit=1)[0][:60]
    words = re.findall(r"[가-힣A-Za-z]+", head)
    return frozenset(w for w in words if w not in _SCOPE_NOISE)





#: model-only findings, for the reader to check
_TO_CHECK = ("fact", "question", "judged_figure", *report_checks.record.MODEL_LABELS)

_QUALITY_LABELS = {
    "unmentioned": "본문에서 언급하지 않은 그림·표", "particle": "번호 뒤 조사",
    "figure_numbering": "그림 번호", "table_numbering": "표 번호",
    "table_without_caption": "캡션 없는 표", "fence_glued": "깨진 블록",
    "stray_caption": "표와 떨어진 캡션", "pipe_rows_not_a_table": "표로 인식되지 않는 줄",
    "leftover_mark": "남은 표시", "mixed_script": "다른 언어 문자 섞임", "literal_br": "<br> 노출",
    "placeholder": "자리표시", "source_innards": "출처 내부 지칭",
    "prompt_talk": "작성 지침 언급", "fence_language_apart": "블록 형식 줄 분리",
    "cut_table_row": "잘린 표 행", "table_rows": "빠진 표 행·합계와 다른 행",
    "carried_number_changed": "자료와 자릿수가 다른 수치",
    "formula_unit_slip": "단위가 어긋난 계산식",
    "picture_in_code": "코드 블록 속 그림", "table_in_code": "코드 블록 속 표",
    "settled_figure_changed": "정해진 수치와 다른 값",
    "fact": "웹 자료와 다른 주장(확인 필요)",
    "question": "평가 문항 검토 필요",
    "judged_figure": "정해진 수치와 다를 수 있는 문장(확인 필요)",
    "long_paragraph": "긴 문단", "repeated_citation": "반복 인용",
    "metric_conflict": "같은 지표의 다른 값", "empty_section": "빈 절",
    "table_value_conflict": "표 사이 값 불일치", "broken_glyph_or_cite": "깨진 글자·빈 인용",
    "numeric_inconsistency": "앞뒤가 맞지 않는 수치", "unbalanced_fence": "닫히지 않은 블록",
    **report_checks.record.LABELS,
    **report_checks.record.MODEL_LABELS,
}


#: repair-prompt imperative endings
_INSTRUCTION = re.compile(r"(?:고쳐|맞춰|답하|써|바로잡|채우|빼|확인해|하)라(?![가-힣])|말라")


def reader_note(code: str, why: str) -> str:
    """Reader-facing finding text: what a model finding found, without the repair prompt or
    the judge's reasoning (「(판정: …)」)."""
    if code in report_checks.record.MODEL_LABELS:
        why = _JUDGE_WHY.sub(r"\1. 확인 필요.", why or "")
    if code == "judged_figure" or _INSTRUCTION.search(why or ""):
        return _QUALITY_LABELS.get(code, "확인 필요")
    return (why or "")[:200] or _QUALITY_LABELS.get(code, "확인 필요")


_FLAGGED_PER_REPORT = 10


def _sentence_with(line: str, needle: str) -> str:
    for m in _SENTENCE.finditer(line + " "):
        if needle in m.group(0):
            return m.group(0).strip()
    return ""


def flagged_sentences(
    sections: list[dict], material: str, settled: list | None = None
) -> list[tuple[int, str, str]]:
    """Sentence-level gate findings no mend settles."""
    found: list[tuple[int, str, str]] = []
    for index, written, said in quality_gate.scaled_numbers(sections, material):
        for line in str(sections[index].get("content") or "").split("\n"):
            if line.lstrip().startswith(("|", "!", "```", "#")):
                continue
            if sentence := _sentence_with(line, written):
                found.append((index, sentence, f"「{written}」는 자료의 「{said}」와 자릿수가 "
                              "다르다. 문장 안의 계산과 자료로 맞는 값을 확인해 고쳐라."))
                break
    for index, sec in enumerate(sections):
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            continue
        for line in str(sec.get("content") or "").split("\n"):
            if line.lstrip().startswith(("|", "!", "```", "#")):
                continue
            for formula in units.slipped_formulas(line):
                if sentence := _sentence_with(line, formula):
                    found.append((index, sentence, f"식 「{formula}」의 결과가 곱과 천 배 이상 "
                                  "다르다. 항 하나의 단위가 잘못 쓰였다(예: 4만 원을 4,000만원). "
                                  "자료의 값으로 항을 바로잡고 결과를 다시 계산해라."))
            for m in _SENTENCE.finditer(line + " "):
                if quality_gate._PLACEHOLDER.search(m.group(0)):
                    found.append((index, m.group(0).strip(), PLACEHOLDER_LEFT))
    for index, sec in enumerate(sections):
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            continue
        for piece, figure, wrote in key_figures.conflicts(str(sec.get("content") or ""), settled or []):
            if not piece.startswith("|"):
                found.append((index, piece, f"「{figure.name}」은 이 문서에서 {figure.value}로 정해진 "
                              f"값인데 이 문장은 {units._ko_written(wrote, figure.value)}"
                              f"{figure.unit}로 썼다. 정해진 값으로 고치고 그 값으로 계산한 수치도 "
                              "맞춰라. 이 문장이 다른 대상·경우(다른 고객층, 인상 시나리오 등)를 "
                              "말하는 것이면 원문을 그대로 답하라."))
    # order: wrong formula, changed figure, placeholder
    found.sort(key=lambda f: 0 if "식 「" in f[2] else 1 if "정해진" in f[2]
               else 2 if "자릿수" in f[2] else 3)
    return found[:_FLAGGED_PER_REPORT]


_JUDGE_FIGURES = """{figures}
문장: {sentence}

Question: does this sentence wrongly write a value that contradicts the settled figures (확정 수치)?
A scenario assuming a different case, a total, a step of a calculation, or the value of a
different item is not a contradiction. Answer with one word only: 「예」 or 「아니오」."""
_JUDGED_PER_REPORT = 40


def _all_in_material(sentence: str, known: list[float]) -> bool:
    """All numbers stated in the material."""
    written = report_checks.quote._material_numbers(sentence)
    return bool(written) and all(report_checks.quote._grounded(n, known) for n in written)


async def judge_figure_sentences(
    sections: list[dict], settled: list, *, judge: str, api_key: str, material: str = ""
) -> tuple[list[tuple[int, str, str]], dict]:
    """Code-passed settled-figure sentences checked by the judge model; returns flagged and usage."""
    spent = {"inputTokens": 0, "outputTokens": 0}
    if not settled:
        return [], spent
    known = report_checks.quote._material_numbers(material)
    names = [n for f in settled for n in f.names]
    figures = "확정 수치: " + ", ".join(f"{f.name} {f.value}" for f in settled) + "."
    asked: list[tuple[int, str]] = []
    for index, sec in enumerate(sections):
        if _REFERENCE_HEADING.search(str(sec.get("heading") or "")):
            continue
        for line in str(sec.get("content") or "").split("\n"):
            if line.lstrip().startswith(("|", "!", "```", "#")):
                continue
            for m in _SENTENCE.finditer(line + " "):
                sentence = m.group(0).strip()
                if (any(n in sentence for n in names) and re.search(r"\d", sentence)
                        and not key_figures.conflicts(sentence, settled)
                        and not (known and _all_in_material(sentence, known))):
                    asked.append((index, sentence))
    asked = asked[:_JUDGED_PER_REPORT]
    gate = asyncio.Semaphore(8)

    async def ask(sentence: str):
        async with gate:
            return await _complete(
                judge,
                [{"role": "user", "content": _JUDGE_FIGURES.format(figures=figures, sentence=sentence)}],
                api_key,
                max_tokens=6,
            )

    replies = await asyncio.gather(*(ask(s) for _, s in asked), return_exceptions=True)
    found = []
    for (index, sentence), reply in zip(asked, replies, strict=True):
        if isinstance(reply, BaseException):
            continue
        text, used = reply
        spent["inputTokens"] += used.get("inputTokens", 0)
        spent["outputTokens"] += used.get("outputTokens", 0)
        usage_fields.add_cached(spent, used)
        if text.strip().startswith("예"):
            found.append((index, sentence, f"이 문장은 확정 수치({figures[7:]})와 어긋난다. 정해진 "
                          "값으로 고치고 그 값으로 계산한 수치도 맞춰라. 다른 경우를 말하는 문장이면 "
                          "원문을 그대로 답하라."))
    if found:
        log.info("judge flagged %d of %d figure sentences", len(found), len(asked))
    return found, spent


def restore_choices(sections: list[dict], material: str) -> list[dict]:
    """Carried question's lost choices restored from the material."""
    from app.services import quality_gate

    questions = quality_gate.question_choices(material)
    if not questions:
        return sections
    out = []
    for sec in sections:
        body = str(sec.get("content") or "")
        flat = re.sub(r"[^가-힣A-Za-z0-9]", "", body)
        if not any(q[1] in flat for q in questions):
            out.append(sec)
            continue
        lines = body.split("\n")
        for stem, key, block, _ in questions:
            if not quality_gate.lost_question_parts(f"1. {stem}\n" + "\n".join(block), body):
                continue
            at = next((i for i, line in enumerate(lines)
                       if key in re.sub(r"[^가-힣A-Za-z0-9]", "", line)), None)
            if at is None or "①" in lines[at]:
                continue
            end = at + 1
            while end < len(lines) and re.match(r"\s{0,16}(?:[-*]\s{0,8})?[①-⑩]", lines[end]):
                end += 1
            log.info("choices put back under %r", stem[:40])
            lines[at + 1:end] = [line.strip() for line in block]
        out.append({**sec, "content": "\n".join(lines)})
    return out

#: a number, a citation mark, a Latin word: what a paragraph written again in Korean keeps
_KEPT_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|\[\d{1,3}(?:[,\-–] ?\d{1,3}){0,9}\]|[A-Za-z][A-Za-z0-9'-]{0,40}")


def chinese_paragraphs(body: str, given: str = "") -> list[tuple[int, list[str]]]:
    """(index, slips) of the plain prose paragraphs of `body` (split on blank lines) holding
    Chinese, or a script neither Korean nor the material's (Arabic, Thai, ...), a writer slipped
    into Korean; tables, fences and headings left out."""
    out = []
    for i, paragraph in enumerate(body.split("\n\n")):
        if re.search(r"^\s{0,3}(?:\||```|#)", paragraph, re.M):
            continue
        if slips := [*hangul.chinese_slips(paragraph, given),
                     *hangul.foreign_slips(paragraph, given)]:
            out.append((i, slips))
    return out


def korean_again(before: str, after: str, given: str = "") -> bool:
    """Whether `after`, a paragraph written again in Korean, can stand for `before`: no
    Chinese slip left, every number, citation mark and Latin word kept, about as long."""
    after = after.strip()
    if not after or hangul.chinese_slips(after, given) or hangul.foreign_slips(after, given) \
            or "\n\n" in after:
        return False
    if not 0.7 <= len(after) / max(len(before.strip()), 1) <= 1.4:
        return False
    return sorted(_KEPT_TOKEN.findall(before)) == sorted(_KEPT_TOKEN.findall(after))


def placeholder_heavy(text: str) -> bool:
    """Three or more value holes: unfilled frame."""
    return len(_PLACEHOLDER.findall(text or "")) >= 3
