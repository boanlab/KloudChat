"""Skill frames yielding to a named form, no search on own material, plans kept to the facts."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.models.chat import SessionKind
from app.routers import sessions
from app.services import answer_plan, asked_form, context, report, skill_packages
from app.services.workspace_context import WorkspaceContext, _skill_blocks

L27, STRONG_EXT = "local/qwen3.8-27b", "deepseek/deepseek-v4-pro-0813"
GROUPS = pytest.mark.parametrize("writer", [L27, STRONG_EXT])

# ── skill frames yield to the request's own form ─────────────────────────────

VIDEO_NOTE_REQUEST = (
    "이 영상 보고 금리 개념 학습 노트 정리해 줘. 신입 직원 경제 기초 스터디에서 같이 볼 "
    "거야.\n"
    "https://www.youtube.com/watch?v=EAs8qDciTak\n"
    "3줄 요약, 영상에서 설명한 핵심 개념, 스터디 토론 질문 2개로.")
PRESS_BRIEF_REQUEST = (
    "아래 발표문을 부서장 보고용으로 정리해 줘. 핵심은 5줄 이내로 요약하고, 우리 "
    "대학(비수도권 "
    "사립대, 재학생 약 8,000명, 올해 RISE 사업 참여 중)에 미치는 영향 3가지와 우리가 지금 "
    "준비할 "
    "일을 정리해 줘.\n\n---\n[교육부 보도 참고자료(가상)] 2027년 대학 재정지원사업 개편 "
    "방향\n\n"
    "교육부는 2027년부터 대학 재정지원사업을 '성과 중심·자율 혁신'으로 개편한다. 재정 "
    "건전성의 4개 지표를 새로 두고, 성과 지표는 3개로 줄인다.")
SNS_PLAN_REQUEST = (
    "11월 한 달 회사 SNS(인스타그램, 링크드인) 게시물 계획 짜 줘. 주 2회씩.\n"
    "자료(한빛소프트, 가상 — 아래가 전부임):\n"
    "- 11월 주요 일정: 11/1 무료 체험 45일 캠페인 시작, 11/12~13 「공공 디지털 혁신 박람회」 "
    "부스 참가(코엑스, B-21), 11/20 신기능 「AI 회의록 요약」 베타 출시\n"
    "- 회사 SNS 팔로워: 인스타그램 1,800명, 링크드인 4,200명\n"
    "날짜·채널·형식·주제·본문 초안·해시태그를 표로, 콘텐츠 전략 요점도 같이.")
WEEKLY_REPORT_REQUEST = (
    "아래 메모로 이번 주 주간 업무 보고서 써 줘. 팀장님께 올릴 거야.\n\n"
    "- 기간: 10/5~10/9\n- LMS 개편: 업체 1차 시안 일정 확인(10/15 도착 예정)\n"
    "- 이슈: 디자인 업체 견적 A사 380만원 / B사 420만원(납기 1주 빠름) — 결정 필요")


def test_the_form_a_request_names():
    assert asked_form.asked(VIDEO_NOTE_REQUEST) == ["3줄 요약", "질문 2개"]
    assert asked_form.asked(SNS_PLAN_REQUEST) == ["날짜·채널·형식·주제·본문 초안·해시태그를 표로"]
    # the press release's own counts are material, not the ask's form
    assert asked_form.asked(PRESS_BRIEF_REQUEST) == ["핵심은 5줄", "영향 3가지"]
    # a weekly report from a memo leaves the form to the skill
    assert asked_form.asked(WEEKLY_REPORT_REQUEST) == []
    assert asked_form.note(WEEKLY_REPORT_REQUEST) == ""
    assert asked_form.asked("대웅제약 총무·IT 담당자에게 보낼 첫 영업 메일 써 줘. 제목 3안이랑 "
                            "본문 1안.") == ["제목 3안", "본문 1안"]


def _gaejo_block(request: str) -> str:
    package = skill_packages.package_for("gaejo-briefing")
    skill = SimpleNamespace(id="s1", name=package.name, when_to_use=package.when_to_use,
                            body=package.body, description=package.description)
    return _skill_blocks([(skill, {})], SessionKind.chat, form=asked_form.note(request))[0].text


@GROUPS
def test_an_always_on_skill_yields_to_the_named_form(writer):
    from app.services import model_tier

    block = _gaejo_block(VIDEO_NOTE_REQUEST)
    assert "The request names its own form (「3줄 요약」 · 「질문 2개」)" in block
    assert "a study note reads as a note, not a report" in block
    # every writer gets it, the light setup too
    prompt = context.system_prompt(SessionKind.chat, extra=[block],
                                   light=model_tier.strong(writer))
    assert "This skill's frame gives way to it" in prompt
    # no named form: the skill's own frame
    assert "names its own form" not in _gaejo_block(WEEKLY_REPORT_REQUEST)


def test_the_skill_texts_name_where_their_frame_stops():
    gaejo = skill_packages.package_for("gaejo-briefing").body
    assert "A study or lecture note, a video summary" in gaejo
    assert "never compose one" in gaejo and "「정상 추진 중」" in gaejo


def test_a_genre_rule_yields_to_the_named_form():
    asked = ("공지문 써 줘. 3줄 요약, 바뀌는 것, 문의처 순서로.\n- 대상: 전 직원\n- 시행: 11/1")
    rule = report.genres._genre_rule(asked)
    assert rule.startswith("Genre: 안내·정책 문서") and rule.endswith(report.genres.GENRE_YIELD)
    assert not report.genres._genre_rule("공지문 써 줘.\n- 대상: 전 직원").endswith(
        report.genres.GENRE_YIELD
    )


# ── no automatic search on the person's own material ─────────────────────────

TALK_DECK_REQUEST = (
    "다음 주 학회(한국정보과학회 추계) 구두 발표용 슬라이드 만들어 줘. 발표 15분, 10장 안팎. "
    "아래 초록과 실험 결과로.\n\n제목: 소형 언어모델을 위한 검색 증강 생성에서의 문서 "
    "재순위화 "
    "경량화\n저자: 이서준, 김나래, 최영훈(한빛대학교 컴퓨터공학과)\n\n초록: 검색 증강 "
    "생성(RAG)은 "
    "소형 언어모델(sLM)의 사실성을 높이지만, 교차 인코더 기반 재순위화가 전체 지연 시간의 "
    "상당 "
    "부분을 차지한다. 본 연구는 교차 인코더를 지식 증류한 경량 재순위화기 LiteRerank(22M "
    "파라미터)를 제안한다.\n\n| 재순위화 방식 | KorQuAD-RAG EM | 사내 QA 정확도 |\n"
    "| 없음(BM25만) | 61.2 | 58.4 |\n| LiteRerank(제안) | 71.9 | 68.3 |")
HEADLINE_REQUEST = (
    "새 기능 「AI 회의록 요약」 출시 공지용 헤드라인 여러 안 뽑아 줘. 메일 "
    "제목·배너·SNS용으로 "
    "쓸 거야.\n기능 정보(한빛소프트 「한빛워크」, 가상):\n- 화상회의가 끝나면 5분 안에 "
    "요약·결정 "
    "사항·할 일 목록을 자동으로 만들어 회의 참석자에게 보냄\n- 베타 기간(11월 한 달) 기존 "
    "고객 "
    "무료\n각도(혜택·문제·호기심 등)를 달리해서 여러 개 만들고, 어디에 쓰면 좋을지도 붙여 "
    "줘.")
SALES_EMAIL_REQUEST = (
    "대웅제약 총무·IT 담당자에게 보낼 첫 영업 메일 써 줘. 제목 3안이랑 본문 1안.\n"
    "우리: 한빛소프트(가상 회사) 영업팀 김현수 매니저.\n"
    "- 우리 사례(가상): 제조·제약 업종 고객 없음. 공공기관 한빛시청 1,200명 사용 중\n"
    "대웅제약에 대해선 공개 자료로 조사해서, 그 회사에 맞는 이유 하나를 잡아 줘.")
TRAIN_TRIP_REQUEST = (
    "느린 기차 여행 플래너가 되어 줘.\n\n내 여행:\n- 출발: 암스테르담 / 도착: 로마\n"
    "- 일정: 9월 하순 10일\n\n해 줄 것:\n1. 경로 두 가지\n"
    "2. 구간마다 대략 소요 시간, 좌석 예약이 필수인지, 현실적인 가격대.")


def test_material_the_person_gives_needs_no_search():
    assert report.genres.given_material_suffices(TALK_DECK_REQUEST)
    assert report.genres.given_material_suffices(HEADLINE_REQUEST)
    assert report.genres.given_material_suffices(SNS_PLAN_REQUEST)
    assert report.genres.given_material_suffices(PRESS_BRIEF_REQUEST)
    # an explicit 「조사해서」 still searches, made-up company or not
    assert not report.genres.given_material_suffices(SALES_EMAIL_REQUEST)
    # a plan of the outside world (prices, seats) is not the person's material
    assert not report.genres.given_material_suffices(TRAIN_TRIP_REQUEST)
    assert not report.genres.given_material_suffices("최신 아이폰 가격 알려 줘")


def _turn(content: str, web_search: str = "auto", forced: str | None = None) -> bool:
    session = SimpleNamespace(kind=SessionKind.chat)
    payload = SimpleNamespace(web_search=web_search)
    workspace = WorkspaceContext(blocks=(), applied_skills=())
    return sessions.asks._material_only_turn(session, payload, forced, content, workspace)


@GROUPS
def test_a_chat_turn_on_given_material_offers_no_search(writer):
    # the guard reads the ask and the material, never the writer: every group alike
    assert _turn(HEADLINE_REQUEST) and _turn(PRESS_BRIEF_REQUEST)
    # the toggle turned on, or a search the turn must make first, stays
    assert not _turn(HEADLINE_REQUEST, web_search=True)
    assert not _turn(HEADLINE_REQUEST, forced="web_search")
    assert not _turn(SALES_EMAIL_REQUEST)


def test_a_search_asks_the_question_not_the_role_play():
    doctor_request = (
        "가상 의사가 되어 줘. 내가 증상을 말하면 진단과 치료 계획을 알려 줘. 진단과 치료 계획만 "
        "답하고 다른 건 쓰지 마. 설명도 쓰지 마. 첫 요청: 며칠째 두통과 어지럼증이 있어.")
    assert context.search_subject(doctor_request) == "며칠째 두통과 어지럼증이 있어."
    subject = context.search_subject(doctor_request)
    assert context.search_query(subject).startswith("며칠째 두통과 어지럼증")
    plain = "2026년 최저임금 얼마야?"
    assert context.search_subject(plain) == plain


def test_a_pasted_press_release_forces_no_current_fact_search():
    # the ask alone decides: 「2027년부터 … 개편한다」 in the pasted body is no current fact
    assert sessions.asks._ask_of(PRESS_BRIEF_REQUEST).startswith("아래 발표문을 부서장 보고용으로")
    assert "개편" not in sessions.asks._ask_of(PRESS_BRIEF_REQUEST)


# 「아직」 in a pasted report forces no search; 「웹 검색은 하지 말고」 is a no
COPYEDIT_2 = ("팀장님께 올릴 보고서인데 어투가 섞여 있어. 합니다체로 통일하고 문장만 매끄럽게 "
              "다듬어 줘. 숫자·날짜는 그대로 둬야 해.\n\n[보고서 본문]\n지난 3분기 고객 문의는 "
              "총 4,812건이었어요. 이는 전 분기(4,105건) 대비 17.2% 늘어난 수치임. 결제 오류가 "
              "1,530건으로 가장 많았고, 배송 지연이 그 뒤를 이었다. 다만 결제 오류는 아직 원인 "
              "분석이 끝나지 않았습니다. 4분기에는 상담 인력을 2명 늘릴 계획이에요. 고객 만족도 "
              "조사는 10월 중에 실시할 예정임. 결과는 11월 회의에서 공유드릴게요. 끝.")


def test_text_pasted_under_an_editing_ask_is_not_a_question():
    assert report.genres.edit_ask(COPYEDIT_2).endswith("숫자·날짜는 그대로 둬야 해.")
    assert sessions.asks._ask_of(COPYEDIT_2) == report.genres.edit_ask(COPYEDIT_2)
    assert context.search_plan("auto", sessions.asks._ask_of(COPYEDIT_2)) == (True, None)
    assert report.genres.given_material_suffices(COPYEDIT_2) and _turn(COPYEDIT_2)
    # an editing ask that also asks for a lookup still searches
    lookup = COPYEDIT_2.replace("다듬어 줘.", "다듬고 최신 통계로 바꿔 줘.")
    assert not report.genres.edits_given_text(lookup)
    assert not report.genres.edits_given_text("이 문장 다듬어 줘")


def test_a_no_to_search_is_read_with_its_particle():
    for ask in ("아래 자료만으로 비교표 정리해 줘. 웹 검색은 하지 말고 없는 건 확인 필요로 둬.",
                "검색 말고 네가 아는 걸로 답해 줘", "인터넷에서 찾지 말고 답해 줘"):
        assert context.declines_web_search(ask), ask
        assert context.search_plan("auto", ask) == (False, None)
    assert not context.declines_web_search("최신 검색 결과 말고 공식 문서 기준으로 알려 줘")
    assert context.search_plan("auto", "검색해서 알려 줘") == (True, "web_search")


# ── the answer plan keeps to the person's facts ──────────────────────────────

EMAIL_WRITER_REQUEST = (
    "전문 이메일 작가가 되어 줘. 상황과 목적에 맞게 이메일을 쓰고, 알맞은 인사와 맺음말을 "
    "넣어 줘.\n"
    "- 어조: 격식 있게\n- 언어: 영어\n- 길이: 짧게\n\n상황: 싱가포르 거래처 담당자에게 다음 주 "
    "화상회의를 잡고 싶어. 3분기 납품 일정이 2주 늦어진 걸 사과하고 새 일정을 협의하려는 거야.")


@GROUPS
def test_a_short_mail_gets_no_plan_and_a_plan_invents_nothing(writer):
    # 「길이: 짧게」 fixes the length: no expert skeleton to grow the mail
    assert answer_plan.restricted(EMAIL_WRITER_REQUEST)
    assert not answer_plan.wanted(EMAIL_WRITER_REQUEST)
    sent: list[str] = []

    async def complete(model, messages, api_key, max_tokens):
        sent.append(messages[-1]["content"])
        return "- 사과\n- 새 일정 협의\n- 화상회의 제안\n- 정확히: 날짜", {}

    unbounded = EMAIL_WRITER_REQUEST.replace("- 길이: 짧게\n", "")
    assert answer_plan.wanted(unbounded)
    out = asyncio.run(answer_plan.plan([{"role": "user", "content": unbounded}],
                                       complete=complete, model=writer, api_key="k"))
    assert out.startswith("- 사과")
    assert "never a cause, a remedy, a date, a time, a name or a promise" in sent[0]
    assert "지연 사유·대체 공급·우선 처리를 지어내지 않는다" in sent[0]
