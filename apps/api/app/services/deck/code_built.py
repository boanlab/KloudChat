"""Slides built by code: Gantt charts."""

from __future__ import annotations

import re
import uuid

from app.services import scheduling
from app.services.deck.asks import _NUMBERS_LAYOUTS
from app.services.deck.counts import requested_slides, slide_range
from app.services.deck.fields import _CONTENT_FIELDS
from app.services.deck.fit import auto_fit
from app.services.deck.layouts import _STRUCTURAL

#: a request asking for Gantt charts
_ASKS_GANTT = re.compile(r"간트|gantt", re.I)
#: a title about one algorithm's worked result
_RESULT_TITLE = re.compile(r"간트|gantt|차트|대기|평균|계산|결과|풀이|도출|실행\s?순서", re.I)
#: a slide setting up the example (its process table is the deck's data, never a chart's
#: place)
_SETUP_TITLE = re.compile(r"예제|구성|데이터|입력|조건|프로세스\s?(?:목록|정보|표)")
#: a table header of the example's processes
_INPUT_HEADER = re.compile(r"도착|버스트|burst|arrival|실행\s?시간", re.I)
#: titles about the whole deck, never one algorithm's chart
_NOT_ONE_ALGORITHM = re.compile(r"비교|퀴즈|요약|정리|개요|목차|마무리|결론|문제|소개")


def _as_table(slide: dict, rows: list[list[str]], *, keep_points: bool) -> None:
    """`slide` shows `rows` alone; its old points go to the notes when `keep_points`."""
    points = [str(b).strip() for b in slide.get("bullets") or [] if str(b).strip()]
    for field in _CONTENT_FIELDS:
        slide.pop(field, None)
    slide.pop("textScale", None)
    if (slide.get("image") or {}).get("diagram"):
        slide.pop("image", None)
    if keep_points and points:
        said = " ".join(p if re.search(r"[.!?]$", p) else f"{p}." for p in points)
        slide["notes"] = f"{said} {slide.get('notes') or ''}".strip()[:800]
    slide["layout"] = "table"
    slide["rows"] = rows
    auto_fit(slide)


def _sets_up_example(slide: dict) -> bool:
    """A slide presenting the example's processes (by its title or its own input table)."""
    title = str(slide.get("title") or "")
    if _SETUP_TITLE.search(title) and not _RESULT_TITLE.search(title):
        return True
    rows = slide.get("rows") or []
    return bool(rows) and bool(_INPUT_HEADER.search(" ".join(map(str, rows[0]))))


def _points_text(slide: dict) -> str:
    return "\n".join([*(str(b) for b in slide.get("bullets") or []), str(slide.get("body") or "")])


def gantt_room(request: str, slides: list[dict]) -> int | None:
    """Slides a Gantt chart may add: none under an exact count, up to a range's top
    (「12장 안팎」 is 10~14), else any (None)."""
    if requested_slides(request):
        return 0
    if span := slide_range(request):
        return max(0, span[1] - len(slides))
    return None


def place_gantt_charts(slides: list[dict], request: str, *, may_add: bool = True,
                       room: int | None = None) -> int:
    """Each scheduling algorithm the request asks a Gantt chart for gets a code-run table: on the
    algorithm's result slide, else the slide whose points list the intervals, else a slide added
    after it while `room` lasts (None: no limit; `may_add=False`: none), else its points move to
    the notes. A slide setting up the example keeps its table. Returns slides changed or added."""
    if not may_add:
        room = 0
    if not _ASKS_GANTT.search(request or ""):
        return 0
    every = scheduling.schedules(request)
    if not every:
        return 0
    charted: set[str] = set()
    changed = 0
    # slides about each algorithm (or each reading), in deck order
    groups: dict[tuple[str, ...], list[int]] = {}
    for i, slide in enumerate(slides):
        title = str(slide.get("title") or "")
        if slide.get("layout") in _STRUCTURAL or _NOT_ONE_ALGORITHM.search(title):
            continue
        if found := scheduling.titled(title, every):
            groups.setdefault(tuple(s.alg.rows[0] for s in found), []).append(i)
    for s in every:
        # a table already holding every interval stands
        for i in (i for key, at in groups.items() if s.alg.rows[0] in key for i in at):
            rows = slides[i].get("rows") or []
            if scheduling.shows_runs("\n".join(" | ".join(map(str, r)) for r in rows), s):
                charted.add(s.alg.rows[0])
    added: list[tuple[int, dict]] = []
    for key, at in groups.items():
        todo = [s for s in every if s.alg.rows[0] in key and s.alg.rows[0] not in charted]
        if not todo:
            continue
        rows = scheduling.gantt_rows(todo[0]) if len(todo) == 1 else scheduling.readings_rows(todo)
        eligible = [i for i in at if not _sets_up_example(slides[i])]
        target = next((i for i in eligible
                       if _RESULT_TITLE.search(str(slides[i].get("title") or ""))), None)
        if target is None:
            target = next((i for i in eligible if slides[i].get("layout") in _NUMBERS_LAYOUTS),
                          None)
        if target is None:
            # points already listing every interval: that slide becomes the table, no
            # second slide repeats it
            target = next((i for i in eligible if all(
                scheduling.shows_runs(_points_text(slides[i]), s) for s in todo)), None)
        if target is not None:
            _as_table(slides[target], rows, keep_points=True)
        elif room is None or room > 0:
            added.append((at[-1] + 1, _gantt_slide(todo, rows, slides[at[-1]])))
            room = None if room is None else room - 1
        elif eligible:
            _as_table(slides[eligible[-1]], rows, keep_points=True)
        else:
            # only the example's own slide is about it and the deck is full: the data stays
            continue
        charted.update(s.alg.rows[0] for s in todo)
        changed += 1
    # an algorithm only named beside another (「SRTF와 RR 스케줄링」): its chart follows that slide
    for s in every:
        if s.alg.rows[0] in charted or room == 0:
            continue
        at = [i for i, slide in enumerate(slides)
              if slide.get("layout") not in _STRUCTURAL
              and not _NOT_ONE_ALGORITHM.search(str(slide.get("title") or ""))
              and s in scheduling.mentioned(str(slide.get("title") or ""), every)]
        if at:
            added.append((at[-1] + 1, _gantt_slide([s], scheduling.gantt_rows(s),
                                                   slides[at[-1]])))
            room = None if room is None else room - 1
            charted.add(s.alg.rows[0])
            changed += 1
    # inserted from the back so earlier positions hold; same position keeps deck order
    for _, (at, slide) in sorted(enumerate(added), key=lambda p: (p[1][0], p[0]), reverse=True):
        slides.insert(at, slide)
    return changed


def _gantt_slide(todo: list, rows: list[list[str]], beside: dict) -> dict:
    """A slide holding `todo`'s Gantt table, with notes saying the order and the average."""
    # 「라운드 로빈(q=2)」 over 「RR(q=2)」; both priority readings
    name = todo[0].alg.rows[-1] if len(todo) == 1 else "우선순위 스케줄링"
    finished = {run[0]: run[2] for run in todo[0].runs}
    order = " → ".join(sorted(finished, key=finished.get))
    notes = " ".join(f"{s.reading + ' 방식의 ' if len(todo) > 1 else ''}평균 대기시간은 "
                     f"{s.average_text}입니다." for s in todo)
    slide = {"id": f"gantt_{uuid.uuid4().hex[:6]}", "title": f"{name} 간트 차트",
             "accent": beside.get("accent", ""),
             "notes": (f"완료 순서는 {order}입니다. " if len(todo) == 1 else "") + notes}
    _as_table(slide, rows, keep_points=False)
    return slide
