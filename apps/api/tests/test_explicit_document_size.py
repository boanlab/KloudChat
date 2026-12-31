"""An explicit short document is not enlarged to the default outline size."""

from __future__ import annotations

import io
import json

import httpx
import pytest
from patching import patch_package
from pptx import Presentation
from pypdf import PdfReader

from app.services import deck, deck_export, report


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("반드시 4장: 표지, 신청 단계, 역할 비교, 요약", 4),
        ("표지 포함4장으로 만들어 줘", 4),
        ("세 장짜리 발표", 3),
        ("한 장으로 핵심만", 1),
        ("2026년 3분 발표", None),
        ("3~5장 발표", None),
        ("3 ~ 5장 발표", None),
        ("4장 이상으로 발표", None),
        ("4장소를 소개", None),
        ("제4장 내용을 발표", None),
        ("표지와 본문 2장으로 발표", None),
        ("표지와 본문 2장, 총 3장으로 발표", 3),
    ],
)
def test_explicit_slide_count_does_not_inherit_the_default_minimum(prompt, expected):
    assert deck.counts.requested_slides(prompt) == expected


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("결과와 한계 두 절", 2),
        ("1쪽 보고서, 2개 섹션으로", 2),
        ("결과 한 절만", 1),
        ("배경과 결과를 2절로", 2),
        ("2026년 조사 결과를 1쪽으로, 3분 안에 읽게", None),
        ("제2절의 내용을 요약", None),
        ("1.2절을 참고해 보고서 작성", None),
        ("3~5개 섹션", None),
        ("3 ~ 5개 섹션", None),
        ("2절약 사례를 소개", None),
    ],
)
def test_only_section_counts_set_a_report_outline_size(prompt, expected):
    assert report.outline.requested_sections(prompt) == expected


def test_count_scan_handles_long_spacing_and_many_candidates(linear_scan):
    # growth first, in a child process: a scan that backtracks fails here instead of hanging
    linear_scan("""
from app.services.outline import requested_count
def run(n):
    padding = " \\t\\n\\u3000" * n
    requested_count("4장," * n, ("장",), maximum=30)
    requested_count("표지" + padding + "포함" + padding + "4" + padding + "장", ("장",), maximum=30)
""", 10_000)
    from app.services.outline import requested_count

    padding = " \t\n\u3000" * 50_000
    assert requested_count("4장," * 20_000, ("장",), maximum=30) == 4
    spaced = "표지" + padding + "포함" + padding + "4" + padding + "장"
    assert requested_count(spaced, ("장",), maximum=30) == 4
    assert requested_count("4장" + padding + "이상", ("장",), maximum=30) is None
    assert requested_count("4" + padding + "대", ("장",), maximum=30) is None


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("표지\t포함\n4\u3000장으로", 4),
        ("본문\t2장,\n총\u30003장으로", 3),
        ("3\t~\n5장 발표", None),
        ("4장\u3000이상으로", None),
        ("4장, 3장 중 선택", None),
        ("4장, 3장 말고 표지\t포함\n5장으로", 5),
    ],
)
def test_count_context_preserves_whitespace_and_conflicting_totals(prompt, expected):
    assert deck.counts.requested_slides(prompt) == expected


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        ("A100", True),
        ("GPU는 RTX 4090", True),
        ("RTX-4090", True),
        ("H100-SXM5", True),
        ("3B-v2", True),
        ("서버A100", True),
        ("", False),
        ("발표 자료", False),
        ("PPT", False),
        ("2026", False),
        ("A 100", False),
        ("3B 100", False),
        ("RTX 40-90", False),
        ("A100-", False),
    ],
)
def test_a_product_name_before_a_count_is_recognised(before, expected):
    from app.services.outline import _ends_with_product

    assert _ends_with_product(before) is expected


def _outline(service, count, *, agenda=False):
    if service is report:
        return {
            "title": "동아리 조사",
            "subject": "동아리",
            "sections": [f"항목 {i}" for i in range(count)],
        }
    layouts = ["title", "agenda" if agenda else "steps", "table", "statement"]
    return {
        "title": "동아리 안내",
        "subject": "동아리",
        "slides": [
            {"title": "동아리 안내" if i == 0 else f"항목 {i}", "layout": layouts[i % len(layouts)]}
            for i in range(count)
        ],
    }


def _planner(monkeypatch, service, replies):
    calls = []

    async def complete(model, messages, api_key, max_tokens, **kwargs):
        calls.append(messages)
        reply = replies[min(len(calls) - 1, len(replies) - 1)]
        if isinstance(reply, Exception):
            raise reply
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return text, {"inputTokens": 2, "outputTokens": 1}

    patch_package(monkeypatch, service, "_complete", complete)
    return calls


async def _plan(service, prompt):
    return [
        event
        async for event in service.writing.write(
            request=prompt,
            model="synthetic",
            api_key="synthetic",
            web_search=False,
            may_ask=False,
        )
    ]


@pytest.mark.parametrize(
    ("service", "prompt", "count"),
    [
        (report, "동아리 조사 결과와 한계 두 절", 2),
        (deck, "동아리 안내, 표지 포함 4장", 4),
    ],
)
async def test_short_outline_reaches_approval_with_its_exact_requested_size(
    monkeypatch, service, prompt, count
):
    calls = _planner(monkeypatch, service, [_outline(service, count)])
    events = await _plan(service, prompt)
    proposal = next(event["plan"] for event in events if event["type"] == "proposal")
    assert len(proposal["sections" if service is report else "slides"]) == count
    assert len(calls) == 1
    assert f"{count}~{count}" in str(calls[0])


@pytest.mark.parametrize(
    ("service", "prompt", "count"),
    [
        (report, "동아리 조사 결과와 한계 두 절", 2),
        (deck, "동아리 안내, 표지 포함 4장", 4),
    ],
)
@pytest.mark.parametrize("offset", [-1, 1])
async def test_wrong_size_is_replanned_once_without_slicing_content(
    monkeypatch, service, prompt, count, offset
):
    corrected = _outline(service, count)
    corrected["title"] = "수정된 전체 구성"
    calls = _planner(monkeypatch, service, [_outline(service, count + offset), corrected])
    events = await _plan(service, prompt)
    proposal = next(event["plan"] for event in events if event["type"] == "proposal")
    assert proposal["title"] == "수정된 전체 구성"
    assert len(proposal["sections" if service is report else "slides"]) == count
    assert len(calls) == 2
    usage = next(event for event in events if event["type"] == "usage")
    assert (usage["inputTokens"], usage["outputTokens"]) == (4, 2)


@pytest.mark.parametrize(
    ("service", "prompt", "count"),
    [
        (report, "동아리 결과와 한계 두 절", 2),
        (deck, "동아리 안내, 표지 포함 4장", 4),
    ],
)
@pytest.mark.parametrize("retry_fails", [False, True])
async def test_unresolved_size_stops_before_approval_after_one_retry(
    monkeypatch, service, prompt, count, retry_fails
):
    wrong = _outline(service, count + 1)
    calls = _planner(
        monkeypatch, service, [wrong, httpx.ConnectError("offline") if retry_fails else wrong]
    )
    events = await _plan(service, prompt)
    assert len(calls) == 2
    assert not any(event["type"] == "proposal" for event in events)
    error = next(event["message"] for event in events if event["type"] == "error")
    assert str(count) in error and ("절" in error or "장" in error)


async def test_added_agenda_is_checked_against_explicit_total(monkeypatch):
    # Eight body/cover rows become nine if the missing agenda is appended.
    calls = _planner(monkeypatch, deck, [_outline(deck, 8), _outline(deck, 8, agenda=True)])
    events = await _plan(deck, "동아리 안내 발표자료 총 8장")
    slides = next(event["plan"]["slides"] for event in events if event["type"] == "proposal")
    assert len(slides) == 8
    assert any(slide["layout"] == "agenda" for slide in slides)
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("service", "prompt", "count", "bounds"),
    [
        (report, "동아리 조사 보고서", 4, "3~12"),
        (deck, "동아리 소개 발표", 5, "5~12"),
    ],
)
async def test_unspecified_size_keeps_the_existing_defaults(
    monkeypatch, service, prompt, count, bounds
):
    calls = _planner(monkeypatch, service, [_outline(service, count)])
    events = await _plan(service, prompt)
    assert any(event["type"] == "proposal" for event in events)
    assert bounds in str(calls[0])


async def test_approved_report_is_not_replanned_or_trimmed(monkeypatch):
    calls = _planner(
        monkeypatch,
        report,
        ["## 배경\n동아리 조사다.\n## 결과\n참여가 늘었다.\n## 한계\n원인은 알 수 없다."],
    )
    events = [
        event
        async for event in report.writing.write(
            request="동아리 결과 두 절",
            model="synthetic",
            api_key="synthetic",
            web_search=False,
            approved_plan={"title": "직접 수정한 목차", "sections": ["배경", "결과", "한계"]},
        )
    ]
    headings = [
        event["heading"] for event in events if event["type"] == "section" and not event.get("done")
    ]
    assert headings == ["배경", "결과", "한계"]
    result = next(event["sections"] for event in events if event["type"] == "report")
    assert [section["heading"] for section in result] == headings
    assert not any("보고서의 제목과 목차" in str(call) for call in calls)


async def test_approved_deck_is_not_replanned_or_trimmed(monkeypatch):
    written = []

    async def write_slides(**kwargs):
        written.extend(kwargs["plan"])
        yield {"type": "deck", "slides": kwargs["plan"]}

    patch_package(monkeypatch, deck, "_write_slides", write_slides)
    calls = _planner(monkeypatch, deck, [])
    events = [
        event
        async for event in deck.writing.write(
            request="동아리 소개 4장",
            model="synthetic",
            api_key="synthetic",
            web_search=False,
            approved_plan=_outline(deck, 5),
        )
    ]
    assert len(written) == 5 and events[-1]["type"] == "deck"
    assert calls == []


@pytest.mark.parametrize(
    ("prompt", "approved_count", "expected_count"),
    [
        ("동아리 신청 안내, 표지 포함 4장", 4, 4),
        ("동아리 신청 안내, 표지 포함 4장", 5, 5),
        ("동아리 신청 안내", 4, 4),
        ("2026년 동아리 신청 안내, 3분 발표", 4, 4),
    ],
)
async def test_explicit_total_preserves_retold_slots_through_writing_and_export(
    monkeypatch, prompt, approved_count, expected_count
):
    rows = [
        {"title": "Application guide", "layout": "title"},
        {
            "title": "Application steps",
            "layout": "steps",
            "steps": [
                ["Apply", "Students submit registration forms and event descriptions"],
                ["Confirm", "Staff verify receipt attendance venue location and guidance"],
            ],
        },
        {
            "title": "Roles",
            "layout": "table",
            "rows": [
                ["Role", "Students", "Staff"],
                [
                    "Action",
                    "Submit registration forms and event descriptions",
                    "Verify receipt attendance venue location and guidance",
                ],
            ],
        },
        {"title": "Summary", "layout": "bullets", "bullets": ["Bring the completed form"]},
    ]
    if approved_count == 5:
        rows.append({"title": "Questions", "layout": "closing", "body": "Thank you"})
    plan = [{"title": row["title"], "layout": row["layout"]} for row in rows]
    draft = json.dumps({"slides": rows})
    drafted = deck.outline._split_deck_draft(draft, plan, set(), prompt)
    # The real overlap detector prefers the table and would remove the earlier steps.
    assert deck.facts._retold(plan, drafted) == {1}

    calls = []
    own = {"title": "Application steps", "layout": "steps", "steps": [
        ["Fill in", "Download the form from the club page"],
        ["Submit", "Hand it to the student union office"],
    ], "notes": "Two steps. The office answers within a week."}

    async def complete(model, messages, api_key, max_tokens, **kwargs):
        calls.append(messages)
        # The retold slide's own pass gets its own slide; every other call the draft.
        alone = 'writing only the "Application steps" slide' in str(messages[-1]["content"])
        reply = own if alone and len(calls) > 1 else json.loads(draft)
        return json.dumps(reply, ensure_ascii=False), {"inputTokens": 2, "outputTokens": 1}

    patch_package(monkeypatch, deck, "_complete", complete)

    async def no_figures(**kwargs):
        return [], {"inputTokens": 0, "outputTokens": 0}

    monkeypatch.setattr(deck.layouts.diagrams, "plan", no_figures)
    events = [
        event
        async for event in deck.writing.write(
            request=prompt,
            model="synthetic",
            api_key="synthetic",
            web_search=False,
            approved_plan={"title": "Application guide", "slides": plan},
        )
    ]
    slides = next(event["slides"] for event in events if event["type"] == "deck")
    # every approved slide ships, with or without a stated total
    assert expected_count == approved_count
    assert [slide["title"] for slide in slides] == [row["title"] for row in plan]
    assert slides[1]["steps"][0][0] == "Fill in"
    alone = next(call for call in calls[1:]
                 if 'writing only the "Application steps" slide' in str(call[-1]["content"]))
    # Told what the rest of the deck says, the table slide after it included.
    assert "Roles:" in str(alone[-1]["content"]).split("Already said")[1]
    assert len({e["slide"]["id"] for e in events
                if e["type"] == "slide" and e.get("done")}) == expected_count
    assert all(e["progress"]["total"] == expected_count for e in events if "progress" in e)
    assert all(
        deck.fields.has_content(slide) or slide["layout"] in deck.layouts._STRUCTURAL
        for slide in slides
    )
    pptx = Presentation(io.BytesIO(deck_export.pptx.to_pptx("Guide", slides)))
    pdf = PdfReader(io.BytesIO(deck_export.pdf.to_pdf("Guide", slides)))
    assert len(pptx.slides) == len(pdf.pages) == expected_count



_TALK = (
    "다음 주 학회(한국정보과학회 추계) 구두 발표용 슬라이드 만들어 줘. 발표 15분, 10장 안팎. "
    "아래 초록과 실험 결과로.\n\n"
    "제목: 소형 언어모델을 위한 문서 재순위화 경량화\n"
    "저자: 이서준, 김나래(한빛대학교)\n"
    "초록: 교차 인코더를 지식 증류한 경량 재순위화기를 제안한다. 상위 후보 20개만 정밀 평가한다.\n"
    "실험 결과 (생성 모델: 3B sLM, 검색 상위 100개 후보, A100 1장)\n"
    "| 방식 | EM | 지연(ms) |\n"
    "| 교차 인코더 | 72.8 | 412 |\n"
    "- 조기 종료 제거 시: EM 72.1, 지연 71ms\n"
)


def test_a_count_in_material_under_the_ask_does_not_replace_its_stated_size():
    assert deck.counts.requested_slides(_TALK) is None
    assert deck.counts.slide_range(_TALK) == (8, 12)
    # A total stated in the first paragraph still wins over the material.
    assert deck.counts.requested_slides(_TALK.replace("10장 안팎", "총 12장")) == 12
    # Conditions added after planning still count.
    merged = _TALK + "\n\n덧붙인 조건:\n- 장수는 6장으로 맞춘다"
    assert deck.counts.requested_slides(merged) == 6


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("A100 1장으로 학습한 결과 발표, 5장", 5),
        ("RTX 4090 2장 서버 소개 발표 8장으로", 8),
        ("H100 1장 실험 발표 만들어 줘", None),
        ("5장", 5),
        ("총 12장", 12),
        ("요약을 한 장으로 합쳐 줘", None),
        ("표 한 장만 만들어 줘", None),
    ],
)
def test_a_count_after_a_model_name_is_hardware_not_slides(prompt, expected):
    assert deck.counts.requested_slides(prompt) == expected


def test_a_report_keeps_its_section_count_over_numbers_in_material():
    ask = (
        "아래 실험 메모로 결과 보고서를 3개 섹션으로 써 줘.\n\n"
        "제목: 재순위화 비교\n"
        "- 비교 대상: 2개 섹션(A/B)으로 나눈 질의 세트\n"
        "- 장비: A100 1장\n"
        "- 결과: EM 72.8\n"
    )
    assert report.outline.requested_sections(ask) == 3


async def test_a_range_s_top_is_a_ceiling_the_outline_is_asked_back_to(monkeypatch):
    shorter = _outline(deck, 9)
    shorter["title"] = "줄인 구성"
    calls = _planner(monkeypatch, deck, [_outline(deck, 14), shorter])
    events = await _plan(deck, "동아리 안내 발표 자료를 8장 안팎으로 만들어 줘")
    proposal = next(event["plan"] for event in events if event["type"] == "proposal")
    assert len(calls) == 2 and "6–10 slides" in str(calls[1])
    assert proposal["title"] == "줄인 구성" and 6 <= len(proposal["slides"]) <= 10


async def test_an_outline_inside_its_range_is_not_asked_again(monkeypatch):
    calls = _planner(monkeypatch, deck, [_outline(deck, 9)])
    events = await _plan(deck, "동아리 안내 발표 자료를 8장 안팎으로 만들어 줘")
    assert any(event["type"] == "proposal" for event in events)
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("Make a 6-slide investor update deck in English.", 6),
        ("Create 8 slides on our Q3 results.", 8),
    ],
)
def test_an_english_ask_counts_its_slides(prompt, expected):
    assert deck.counts.requested_slides(prompt) == expected
