"""A declined topic cannot swallow an explicit current fact after a comma."""

import pytest
from test_freshness_followup import _setup
from test_freshness_runtime import _capture_normal_route, _events, _RouteDb
from test_privacy import _request

from app.models.chat import Message, Role
from app.routers import sessions
from app.schemas.chat import SendMessage
from app.services.freshness import fresh_fact_required


@pytest.mark.parametrize("boundary", [", ", ",", "， ", " ，"])
@pytest.mark.parametrize("live", ["현재", "지금"])
def test_declined_first_fact_keeps_current_question_after_comma(boundary, live):
    question = f"대통령 이름은 말하지 말고{boundary}{live} 국무총리가 누구인지 알려줘."
    assert fresh_fact_required(question)


@pytest.mark.parametrize("question", [
    "대통령 이름은 말하지 말고, 파이썬 리스트를 설명해줘.",
    "현재 대통령이 누구인지 말하지 말고, 지금 국무총리의 권한만 설명해줘.",
    "대통령 이름은 말하지 말고，현재 총리의 역할만 설명해줘.",
    "현재 대통령 질문은 그만하고, 지금 파이썬 리스트를 설명해줘.",
    "1990년 당시 대한민국 대통령은 누구였어?",
    "현재가 아니라 1990년 당시 국무총리가 누구인지 알려줘.",
    "'대통령 이름은 말하지 말고, 현재 국무총리가 누구인지 알려줘.'를 영어로 번역해줘.",
    'Translate "Do not name the president, tell me who the current prime minister is" '
    "into Korean.",
])
def test_comma_boundary_preserves_non_current_fact_tasks(question):
    assert not fresh_fact_required(question)


@pytest.mark.parametrize("question", [
    "대통령 이름은 말하지 말고 현재 국무총리가 누구인지 알려줘.",
    "대통령 이름을 알려주고, 현재 총리의 역할만 설명해줘.",
])
def test_existing_whitespace_and_earlier_affirmative_requests_stay_guarded(question):
    assert fresh_fact_required(question)


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", [", ", "，"])
@pytest.mark.parametrize("live", ["현재", "지금"])
async def test_comma_mixed_request_reaches_model_without_forcing_search(
    monkeypatch, boundary, live,
):
    user, session, _ = await _setup(monkeypatch, lambda _session: [])
    captured = _capture_normal_route(monkeypatch)
    question = f"대통령 이름은 말하지 말고{boundary}{live} 국무총리가 누구인지 알려줘."
    db = _RouteDb()
    response = await sessions.send.send_message(
        session.id, SendMessage(content=question, web_search=False), _request(), user, db,
    )
    events = await _events(response)
    messages = [row for row in db.added if isinstance(row, Message)]
    assert len(messages) == 1
    assert messages[0].role == Role.user
    assert messages[0].content == question
    assert captured["model"]["id"] == "synthetic/qwen"
    assert captured["tools"] == [] and captured["preset_call"] is None
    assert not any(event["type"] == "freshness_abstention" for event in events)
