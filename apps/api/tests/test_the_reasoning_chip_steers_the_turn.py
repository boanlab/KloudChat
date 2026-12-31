"""The composer's reasoning chip (자동 / 빠르게 / 깊게): what the picked model is asked under each
choice, what the answer's line is told, and how the conversation keeps it."""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.models.chat import ChatSession, SessionKind
from app.models.user import User
from app.routers import sessions as sessions_router
from app.schemas.chat import SessionPatch
from app.services import reasoning as chip
from app.services import thinking


def _model(model_id: str, *, boundary: str = "external", strict: bool = False,
           kinds: tuple[str, ...] = ("chat", "report", "slides"), reasoning=None) -> dict:
    return {
        "id": model_id, "label": model_id, "kinds": list(kinds), "dataBoundary": boundary,
        "strictLocal": strict, "inputCreditCost": 0, "creditCost": 0,
        "contextWindow": 128_000, "supportsTools": True, "supportsVision": False,
        "reasoning": reasoning,
    }


DEEPSEEK = _model("deepseek/deepseek-v4.1-flash", reasoning={
    "efforts": ["none", "low", "high", "max"], "default": "high", "mandatory": False})
#: reasoning that cannot be turned off
GLM = _model("z-ai/glm-5.3", reasoning={
    "efforts": ["low", "high", "max"], "default": "max", "mandatory": True})
#: no effort levels at all: the chip cannot change it
PLAIN = _model("vendor/plain-model")

def test_only_models_with_levels_or_a_thinking_switch_can_be_steered() -> None:
    assert chip.controllable(DEEPSEEK["id"], DEEPSEEK["reasoning"])
    assert chip.controllable(GLM["id"], GLM["reasoning"])
    assert not chip.controllable(PLAIN["id"], None)
    assert not chip.controllable("x/only-none", {"efforts": ["none"]})
    # self-hosted: Qwen flash has a thinking switch, the 27B does not
    assert chip.controllable("local/qwen3.8-flash", None)
    assert not chip.controllable("local/qwen3.8-27b", None)
    assert chip.controllable("local/deepseek-v4-flash", None)


def test_the_chip_on_a_self_hosted_model_is_its_thinking_switch(monkeypatch) -> None:
    flash = _model("local/qwen3.8-flash", boundary="hybrid")
    assert chip.chip_fields(chip.DEEP, flash) == {
        "chat_template_kwargs": {"enable_thinking": True}, "thinking_token_budget": 2000}
    assert chip.chip_fields(chip.FAST, flash) == {
        "chat_template_kwargs": {"enable_thinking": False}}
    monkeypatch.setattr(settings, "self_hosted_thinking_budget_high", 0)
    assert "thinking_token_budget" not in chip.chip_fields(chip.DEEP, flash)
    deepseek = _model("local/deepseek-v4-flash", boundary="self_hosted", strict=True)
    assert chip.chip_fields(chip.DEEP, deepseek) == {"chat_template_kwargs": {"thinking": True}}


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (None, "default"),
        ({}, "default"),
        ({"reasoning": {"effort": "high"}}, "high"),
        ({"reasoning": {"enabled": False}}, "none"),
        ({"chat_template_kwargs": {"enable_thinking": True}}, "on"),
        ({"chat_template_kwargs": {"thinking": False}}, "none"),
    ],
)
def test_the_line_names_what_was_sent(fields, expected: str) -> None:
    assert chip.applied_effort(fields) == expected


# --- a hand-picked model ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "mode", "sent", "effort"),
    [
        # 자동 keeps the model's configured default: nothing is sent
        (DEEPSEEK, chip.AUTO, None, "default"),
        (DEEPSEEK, chip.FAST, {"reasoning": {"enabled": False}}, "none"),
        (DEEPSEEK, chip.DEEP, {"reasoning": {"effort": "max"}}, "max"),
        # reasoning that cannot be turned off: 빠르게 is its lowest level
        (GLM, chip.FAST, {"reasoning": {"effort": "low"}}, "low"),
        (GLM, chip.DEEP, {"reasoning": {"effort": "max"}}, "max"),
    ],
)
def test_a_hand_picked_model_takes_the_chips_effort(model, mode, sent, effort) -> None:
    fields, note = sessions_router.model_choice._turn_reasoning_fields(mode, model)
    assert (fields or {}).get(model["id"]) == sent
    assert note == {"mode": mode, "effort": effort}


@pytest.mark.parametrize("mode", [chip.FAST, chip.DEEP])
def test_a_model_without_reasoning_control_is_not_pretended(mode: str) -> None:
    fields, note = sessions_router.model_choice._turn_reasoning_fields(mode, PLAIN)
    assert fields is None
    assert note == {"mode": mode, "effort": "default", "unsupported": True}
    fields, note = sessions_router.model_choice._turn_reasoning_fields(
        mode, _model("local/qwen3.8-27b", boundary="self_hosted", strict=True))
    assert fields is None and note["unsupported"] is True


# --- document writers ---------------------------------------------------------------------


def test_document_writer_calls_take_the_turns_effort() -> None:
    model = DEEPSEEK["id"]
    assert thinking.writer_switch(model) == thinking.switch(model)
    token = thinking.TURN_REASONING.set({model: {"reasoning": {"effort": "high"}}})
    try:
        assert thinking.writer_switch(model) == {"reasoning": {"effort": "high"}}
        # thinking needs room on top of the answer
        assert thinking.writer_room(model, 1000) == 1000 + thinking.THINK_ROOM
        # other models keep thinking off
        assert thinking.writer_switch("other/model") == thinking.switch("other/model")
    finally:
        thinking.TURN_REASONING.reset(token)
    assert thinking.writer_room(model, 1000) == thinking.room(model, 1000)


# --- kept on the conversation -------------------------------------------------------------


class _Db:
    def __init__(self, session: ChatSession) -> None:
        self.session = session

    async def get(self, *_args):
        return self.session

    def add(self, _value) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, _value) -> None:
        return None


@pytest.mark.asyncio
async def test_the_conversation_keeps_the_chip_without_moving_up_the_list() -> None:
    user = User(email="r@example.test", password_hash="h", name="R")
    session = ChatSession(user_id=user.id, kind=SessionKind.chat)
    before = session.updated_at
    out = await sessions_router.crud.patch_session(
        session.id, SessionPatch(reasoning_mode="deep"), user, _Db(session))
    assert out.reasoning_mode == "deep" and session.reasoning_mode == "deep"
    assert session.updated_at == before
    out = await sessions_router.crud.patch_session(
        session.id, SessionPatch(reasoning_mode="auto"), user, _Db(session))
    # 자동 is stored as nothing: the behaviour before the chip
    assert out.reasoning_mode is None


def test_the_chip_is_a_turn_option_and_part_of_the_send() -> None:
    from app.schemas.chat import SendMessage

    assert SendMessage(content="질문", reasoning="fast").reasoning == "fast"
    with pytest.raises(ValueError):
        SendMessage(content="질문", reasoning="turbo")
    assert sessions_router.model_choice._stored_reasoning("auto") is None
    assert sessions_router.model_choice._stored_reasoning("deep") == "deep"


def test_migration_adds_the_column_and_takes_it_back() -> None:
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa_core
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).parents[1] / "alembic" / "versions" / "0088_reasoning_chip.py"
    spec = importlib.util.spec_from_file_location("reasoning_chip_0088", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert (migration.revision, migration.down_revision) == ("0088", "0087")
    engine = sa_core.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa_core.text("CREATE TABLE sessions (id VARCHAR PRIMARY KEY)"))
        conn.execute(sa_core.text("INSERT INTO sessions VALUES ('a')"))
        ops = Operations(MigrationContext.configure(conn))
        original = migration.op
        migration.op = ops
        try:
            migration.upgrade()
            assert conn.execute(sa_core.text(
                "SELECT reasoning_mode FROM sessions")).scalar_one() is None
            migration.downgrade()
        finally:
            migration.op = original
        columns = [row[1] for row in conn.execute(sa_core.text("PRAGMA table_info(sessions)"))]
    assert columns == ["id"]
