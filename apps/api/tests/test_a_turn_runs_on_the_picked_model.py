"""A turn through the real send path runs on the picked model, inside where the policy says so
(synthetic model and database)."""

from __future__ import annotations

import json
import socket

import httpx
import pytest
from patching import patch_package
from test_privacy import _NoWriteDb, _patch_guard_dependencies, _request

from app.models.chat import ChatSession, Message, Role
from app.models.governance import Governance
from app.models.user import User
from app.routers import sessions as sessions_router
from app.schemas.chat import SendMessage
from app.services import settings_store
from app.services.tools.base import Tool


def _model(model_id: str, *, boundary: str, strict: bool = False, cost: int = 0,
           twin: str | None = None) -> dict:
    return {
        "id": model_id, "label": model_id, "kinds": ["chat", "report", "slides"],
        "dataBoundary": boundary, "strictLocal": strict, "privacyOnly": False,
        "openrouterTwin": twin,
        "inputCreditCost": cost, "creditCost": cost, "contextWindow": 128_000,
        "supportsTools": True,
        "reasoning": {"efforts": ["none", "low", "high"], "default": "high",
                      "mandatory": False} if boundary == "external" else None,
    }


#: a local model with an OpenRouter twin: it may leave when saturated, unless the turn is strict
FLASH = _model("local/qwen3.8-flash", boundary="hybrid", twin="openrouter/qwen/qwen3.8-flash")
#: a local model without a twin: strict everywhere
STRICT_27B = _model("local/qwen3.8-27b", boundary="self_hosted", strict=True)
DEEPSEEK = _model("deepseek/deepseek-v4.1-flash", boundary="external", cost=2)
TWIN = _model("openrouter/qwen/qwen3.8-flash", boundary="external")
CATALOGUE = [FLASH, STRICT_27B, DEEPSEEK, TWIN]


def _inside(call: dict) -> bool:
    """The writer ran on a `local/` model and was given no OpenRouter twin to move to."""
    return call["model"].startswith("local/") and call["twin_model"] is None


class _Db(_NoWriteDb):
    def __init__(self, session: ChatSession, user: User) -> None:
        super().__init__()
        self.session, self.user = session, user

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def is_modified(self, _value):
        return False

    async def get(self, kind, key):
        if kind is ChatSession and key == self.session.id:
            return self.session
        if kind is User and key == self.user.id:
            return self.user
        return next((row for row in self.added if isinstance(row, kind) and row.id == key), None)


async def _turn(monkeypatch, text: str, *, model: str, local_only: bool = False,
                policy: Governance | None = None, project: str | None = None) -> dict:
    def no_network(*_args, **_kwargs):
        pytest.fail("unexpected network access")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)

    async def no_stored_settings(force: bool = False) -> dict:
        return {}

    monkeypatch.setattr(settings_store, "all_values", no_stored_settings)
    user = User(email="p@example.test", password_hash="h", name="P", monthly_credits=10_000)
    session = ChatSession(user_id=user.id, model=model, project_id=project,
                          local_only=local_only)
    await _patch_guard_dependencies(monkeypatch, session=session, models=CATALOGUE, blocks=[])
    db = _Db(session, user)
    calls: list[dict] = []

    async def history_rows(*_args, **_kwargs):
        return []

    async def current(*_args, **_kwargs):
        return policy or Governance(external_data_guard=True)

    async def answer(model_id, messages, tools, _context, **kwargs):
        calls.append({"model": model_id, "tools": [t.name for t in tools],
                      "reasoning": sessions_router.answer.agent_service.TURN_REASONING.get(),
                      **{k: kwargs.get(k) for k in ("rescue_model", "twin_model")}})
        yield {"type": "model_route", "routedModel": model_id, "actualModel": model_id}
        yield {"type": "delta", "text": "답입니다."}
        yield {"type": "usage", "inputTokens": 10, "outputTokens": 5}

    async def tools(*_args, **_kwargs):
        async def run(_arguments):
            return None
        return [Tool(name="web_search", label="search", description="d",
                     parameters={"type": "object", "properties": {}}, run=run)]

    async def writer(writer, **_kwargs):
        return writer

    async def title(*_args, **_kwargs):
        return None, {"inputTokens": 0, "outputTokens": 0}

    async def nothing(**_kwargs):
        return None

    async def key(*_args, **_kwargs):
        return "virtual-key"

    async def credentials(*_args, **_kwargs):
        return "http://answer.invalid", "answer-key"

    monkeypatch.setattr(sessions_router.send.answer_plan, "wanted", lambda *_args: False)
    patch_package(monkeypatch, sessions_router, "_history", history_rows)
    monkeypatch.setattr(sessions_router.answer.governance, "current_for_egress", current)
    patch_package(monkeypatch, sessions_router, "SessionLocal", lambda: db)
    monkeypatch.setattr(sessions_router.send.litellm_service, "user_key", lambda _u: "virtual-key")
    monkeypatch.setattr(sessions_router.send.litellm_service, "ensure_key", key)
    monkeypatch.setattr(sessions_router.send.litellm_service, "credentials_for", credentials)
    patch_package(monkeypatch, sessions_router, "has_headroom", lambda *_args: True)
    monkeypatch.setattr(sessions_router.send, "build_tools", tools)
    monkeypatch.setattr(sessions_router.answer.agent_service, "run_turn", answer)
    patch_package(monkeypatch, sessions_router, "_enrichment_model", writer)
    monkeypatch.setattr(sessions_router.answer.chat_service, "generate_title", title)
    patch_package(monkeypatch, sessions_router, "_store_artifacts", nothing)
    patch_package(monkeypatch, sessions_router, "_enrich_memory", nothing)

    response = await sessions_router.send.send_message(
        session.id, SendMessage(content=text), _request(), user, db)
    events = [json.loads(chunk.removeprefix("data: ")) async for chunk in response.body_iterator]
    row = next(r for r in db.added if isinstance(r, Message) and r.role is Role.assistant)
    return {"events": events, "calls": calls, "answer": row}


@pytest.mark.asyncio
async def test_a_turn_runs_on_the_picked_model_whatever_the_question(monkeypatch) -> None:
    for text in ("안녕하세요!", "마이크로서비스로 쪼갤지 판단해 줘. 위험도 같이."):
        for picked in (DEEPSEEK, FLASH, STRICT_27B):
            out = await _turn(monkeypatch, text, model=picked["id"])
            assert [c["model"] for c in out["calls"]] == [picked["id"]]
            assert out["answer"].model == picked["id"]


@pytest.mark.asyncio
async def test_a_local_answer_costs_nothing(monkeypatch) -> None:
    out = await _turn(monkeypatch, "안녕하세요!", model=FLASH["id"])
    assert out["answer"].usage["credits"] == 0


@pytest.mark.asyncio
async def test_a_full_local_model_may_move_to_its_twin_unless_the_turn_stays_inside(
        monkeypatch) -> None:
    out = await _turn(monkeypatch, "안녕하세요!", model=FLASH["id"])
    assert out["calls"][0]["twin_model"] == TWIN["id"]
    kept = Governance(external_data_guard=True, internal_data_strict_local=True)
    for inside in ({"local_only": True}, {"project": "p1", "policy": kept}):
        out = await _turn(monkeypatch, "이 설계를 MSA로 바꿀지 판단해 줘.", model=FLASH["id"],
                          **inside)
        assert _inside(out["calls"][0])
