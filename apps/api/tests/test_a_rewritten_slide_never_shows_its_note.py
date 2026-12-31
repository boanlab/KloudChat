"""A slide's rewrite note is an instruction: none of it stays on the slide. An unsound outline is
asked again once, told why."""

from __future__ import annotations

import json

import pytest
from patching import patch_package

from app.services import deck


def test_the_count_a_deck_is_named_with_is_the_total_beside_a_parts_count() -> None:
    ask = ("전 직원 대상 정보보안 기본 교육 슬라이드 8장을 만들어 줘. 피싱, 비밀번호·MFA, "
           "사고 발생 시 신고 절차, 퀴즈 1장 포함.")
    assert deck.counts.requested_slides(ask) == 8
    # two counts both named with the deck stay no total
    assert deck.counts.requested_slides("슬라이드 8장 또는 슬라이드 10장") is None


def test_a_line_of_the_note_never_stays_on_the_slide() -> None:
    note = ("Of the 차시 sequence in the material, 7장 is missing from the deck. 7장은 필수 요소로 "
            "확인. Put the material's sequence on this slide in full.")
    slide = {"id": "s", "layout": "bullets", "title": "일정",
             "bullets": ["7장은 필수 요소로 확인", "1~6차시 수업 계획",
                         "7장은 필수 요소로 확인합니다"],
             "body": "", "notes": "7장은 필수 요소로 확인"}
    out = deck.rewrite.strip_note_echo(slide, note)
    assert out["bullets"] == ["1~6차시 수업 계획"] and out["notes"] == ""
    # a line of the slide's own is never taken for the note's
    own = {"bullets": ["컨테이너 격리는 커널 공유로 가벼움"], "notes": "발표자 설명 문장입니다."}
    assert deck.rewrite.strip_note_echo(own, note) == own
    assert deck.rewrite.strip_note_echo(own, "") == own


@pytest.mark.asyncio
async def test_a_rewrite_drops_the_note_it_was_written_under(monkeypatch) -> None:
    slides = [{"id": "s1", "layout": "bullets", "title": "일정", "bullets": ["옛"]}]
    note = "이 장에 차시 전체 흐름을 넣어 주세요. 7장은 필수 요소로 확인."
    text = json.dumps({"bullets": ["1~3차시 기초", "7장은 필수 요소로 확인"],
                       "notes": "차시 흐름을 말합니다."})

    async def complete(*_args):
        return text, {"inputTokens": 1, "outputTokens": 1}

    patch_package(monkeypatch, deck, "_complete", complete)
    fixed, _ = await deck.rewrite.rewrite_slide(request="r", slides=slides, target_id="s1",
                                        model="local/q", api_key="k", note=note)
    assert fixed["bullets"] == ["1~3차시 기초"]


@pytest.mark.asyncio
async def test_an_unsound_outline_is_asked_again_once_and_told_why(monkeypatch) -> None:
    english = json.dumps({"title": "T", "slides": [
        {"title": "Intro", "layout": "title"}, {"title": "Problem", "layout": "bullets"},
        {"title": "Idea", "layout": "bullets"}, {"title": "Results", "layout": "bullets"}]})
    korean = json.dumps({"title": "제목", "slides": [
        {"title": "소개", "layout": "title"}, {"title": "문제", "layout": "bullets"},
        {"title": "아이디어", "layout": "bullets"}, {"title": "결과", "layout": "bullets"}]})
    asked: list[str] = []

    async def complete(model, messages, api_key, max_tokens):
        asked.append(messages[-1]["content"])
        return (english if len(asked) == 1 else korean), {"inputTokens": 1, "outputTokens": 1}

    patch_package(monkeypatch, deck, "_complete", complete)
    events = [e async for e in deck.writing.write(request="논문 발표 슬라이드 4장을 만들어 줘",
                                          model="local/q", api_key="k", web_search=False)]
    assert len(asked) == 2 and "rejected" in asked[1] and "Korean" in asked[1]
    assert any(e["type"] == "proposal" for e in events)
