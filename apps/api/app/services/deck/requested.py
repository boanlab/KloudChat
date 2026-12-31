"""Contents a request asks for: quiz, decisions, minutes."""

from __future__ import annotations

import re

from app.services import quality_gate
from app.services.deck.enumerated import _ASKS_QUIZ, _QUIZ_TITLE
from app.services.deck.facts import _slide_words

_ASKS_DECISION = re.compile(r"요청 사항|요청사항|승인|의사\s?결정|결정 요청")
#: the request puts a quiz's answers in the speaker notes: 「정답과 해설은 발표자 노트에」
_ANSWERS_IN_NOTES = re.compile(
    r"(?:정답|해설|답)[^.\n]{0,20}(?:발표자\s?)?노트|answers?[^.\n]{0,30}(?:speaker\s)?notes", re.I)
#: an answer the notes give: 「1번 정답: ②」, 「답은 O」, 「Answer: B」
_ANSWER_SAID = re.compile(r"정답|답은|답\s?[:：]|answer\s?(?:is|[:：])", re.I)
#: a lesson's length (not 「10분 발표」) and a lesson (not 「교육부」「교육비」)
_ASKS_MINUTES = re.compile(r"(\d{2,3})\s?분(?!\s?(?:발표|브리핑|보고|회의|스피치|피치))")
_ASKS_LESSON = re.compile(
    r"수업|강의|차시|교육\s?(?:과정|프로그램|세션)|(?<![가-힣])연수(?![원생])")
_MONEY_TITLE = re.compile(r"수익|손익|재무|매출|수익성")
_MONEY = re.compile(r"\d[\d,.]*\s?(?:만|억|조)?\s?원|\d[\d,.]*\s?(?:박스|명|건)")


def _shown(slide: dict) -> str:
    """Audience-visible content (no notes or picture)."""
    return _slide_words({k: v for k, v in slide.items() if k not in ("notes", "image")})


_KO_COUNT = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8,
             "아홉": 9, "열": 10}
#: the questions a quiz is asked with: 「OX 퀴즈 3문제」 「퀴즈 다섯 문항」 「확인 문제 4개」
_QUIZ_COUNT = re.compile(
    r"(?:퀴즈|O\s?/?\s?X|확인\s?문제|평가\s?문항)[^\n.]{0,12}?"
    r"(?<![\d,])(\d{1,2}|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s?(?:개\s?)?(?:문제|문항|개)")
#: a quiz item on the screen: a question mark, a 「Q1」 or 「1.」 head, or an O/X ask
_QUESTION = re.compile(r"\?|^\s*(?:Q\s?\d{1,2}|문제\s?\d{1,2}|\d{1,2}\s?[.)]|[①-⑩])|O\s?[/,·]?\s?X|"
                       r"(?:니까|나요|까요|인가요?|일까|는가)\s*$")


def asked_questions(request: str) -> int:
    """How many quiz questions the request asks for, or 0."""
    from app.services.context import lead_instruction

    m = _QUIZ_COUNT.search(lead_instruction(request or "") or request or "")
    if not m:
        return 0
    word = m.group(1)
    return int(word) if word.isdigit() else _KO_COUNT.get(word, 0)


def quiz_questions(slides: list[dict], at: int) -> int:
    """Questions on the quiz slide `at` and every other slide titled a quiz."""
    count = 0
    for n, slide in enumerate(slides):
        if n != at and not _QUIZ_TITLE.search(str(slide.get("title") or "")):
            continue
        lines = [line for text in quality_gate._strings(
            {k: v for k, v in slide.items() if k not in ("notes", "image", "diagram", "id",
                                                         "title", "layout", "accent")})
                 for line in str(text).split("\n") if line.strip()]
        count += sum(1 for line in lines if _QUESTION.search(line))
    return count


def requested_contents(slides: list[dict], request: str) -> dict[int, str]:
    """Slides holding a requested part only in name or notes, with what to add."""
    from app.services.context import instruction_part, lead_instruction

    asked = instruction_part(request or "")
    titles = [str(s.get("title") or "") for s in slides]
    needs: dict[int, str] = {}

    def last_titled(pattern: re.Pattern) -> int | None:
        hits = [i for i, t in enumerate(titles) if pattern.search(t)]
        return hits[-1] if hits else None

    if _ASKS_QUIZ.search(lead_instruction(request or "")):
        at = last_titled(re.compile(r"퀴즈|문항|확인\s?문제|형성\s?평가|평가\s?문제"))
        # question: 「?」, options, or Korean question ending
        asking = r"\?|①|②|O\s?/\s?X|(?:니까|나요|까요|인가요?|일까|는가|시오)(?=[\s.\"']|$)"
        if at is not None and not re.search(asking, _shown(slides[at])):
            many = asked_questions(request)
            needs[at] = (f"This slide is a quiz. Put {f'all {many}' if many else '2~3'} real "
                         "questions on the screen with options (①~④) or O/X, and put the answers "
                         "and explanations in the speaker notes. Do not substitute a notice or a "
                         "summary.")
        elif at is not None and (count := asked_questions(request)) and (
                have := quiz_questions(slides, at)) < count:
            # 「OX 퀴즈 3문제」 with two on the screen: the one the slide lost is put back
            needs[at] = (f"This slide is the quiz the request asks for with {count} questions, "
                         f"but the screen shows {have}. Put all {count} on the screen, numbered "
                         f"Q1~Q{count}, each one line with O/X or options; keep the questions "
                         "already there, and put the answers and explanations in the speaker "
                         "notes.")
        if (at is not None and at not in needs
                and _ANSWERS_IN_NOTES.search(lead_instruction(request or ""))
                and (have := quiz_questions(slides, at))
                and len(_ANSWER_SAID.findall(str(slides[at].get("notes") or ""))) < have):
            # 「퀴즈 정답과 해설은 발표자 노트에」 with notes that only lead into the quiz
            needs[at] = (f"Keep the {have} quiz questions on the screen as they are. "
                         "In the speaker "
                         "notes give each question's answer and a one-line explanation, in order "
                         "(「1번 정답: … — …」), from the material and the earlier slides.")
    if _ASKS_DECISION.search(asked):
        at = last_titled(re.compile(r"요청|승인|결정|제안"))
        if at is not None and not (
            re.search(r"\d", _shown(slides[at])) and re.search(r"승인|요청|결정|배정|투입",
                                                              _shown(slides[at]))
        ):
            needs[at] = ("This slide asks for a decision. Write on the screen, with figures, what "
                         "(budget, staff, schedule) is to be approved, how much, and by when. Do "
                         "not leave it in the notes only.")
    minutes = _ASKS_MINUTES.search(asked)
    if minutes and _ASKS_LESSON.search(asked):
        total = int(minutes.group(1))
        planned = sum(int(m) for s in slides
                      for m in re.findall(r"(\d{1,2})\s?분", _shown(s)) if int(m) < total)
        if planned < 0.6 * total:
            at = next((i for i, t in enumerate(titles) if re.search(r"목차|흐름|순서|오늘", t)),
                      1 if len(slides) > 1 else 0)
            # the agenda slide keeps its time plan, so an example cannot take its place
            needs.setdefault(at, f"Put the time allocation of the {total}-minute lesson on this "
                                 "slide's screen: keep its items, name the parts after this "
                                 "deck's own slides (which slides each part covers), and give "
                                 f"each its minutes, summing to {total}분. The notes say the "
                                 "same split.")
    for i, title in enumerate(titles):
        if _MONEY_TITLE.search(title) and not _MONEY.search(_shown(slides[i])):
            needs.setdefault(i, "This slide shows profitability. Write the material's "
                                "profit-and-loss results (selling price and cost, break-even "
                                "sales volume, monthly operating profit, etc.) on the screen as "
                                "figures.")
    return needs
