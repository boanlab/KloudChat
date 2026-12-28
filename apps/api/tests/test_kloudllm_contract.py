"""The KloudLLM contract as KloudChat reads it: `local/` names, twins, saturation, local-only."""

import json

import pytest

from app.routers import llm
from app.services import agent, models


def _row(model_id: str, twin: str | None = None) -> dict:
    boundary, strict = models._data_boundary(model_id, twin)
    return {"id": model_id, "dataBoundary": boundary, "strictLocal": strict,
            "openrouterTwin": twin}


def test_a_local_model_without_a_twin_is_strict():
    assert models._data_boundary("local/qwen3.8-27b", None) == ("self_hosted", True)


def test_a_local_model_with_a_twin_may_leave_unless_the_conversation_is_local_only():
    row = _row("local/qwen3.8-flash", "openrouter/qwen/qwen3.8-flash")
    assert (row["dataBoundary"], row["strictLocal"]) == ("hybrid", False)
    seen = models.local_only_view(row)
    assert (seen["dataBoundary"], seen["strictLocal"]) == ("self_hosted", True)
    assert row["dataBoundary"] == "hybrid"  # the catalogue row itself is untouched


def test_an_outside_model_is_external_everywhere():
    row = _row("openrouter/qwen/qwen3.8-flash")
    assert row["dataBoundary"] == "external"
    assert models.local_only_view(row) is row
    assert models.strict_choices([row]) == []


def test_strict_choices_are_every_local_model_as_strict():
    rows = [_row("local/a", "openrouter/a"), _row("local/b"), _row("openrouter/c")]
    assert [(m["id"], m["strictLocal"]) for m in models.strict_choices(rows)] == [
        ("local/a", True), ("local/b", True)]


def test_the_twin_is_read_from_kloudllm_model_info():
    assert models.openrouter_twin({"kloudllm_openrouter_twin": " openrouter/x "}) == "openrouter/x"
    assert models.openrouter_twin({"kloudllm_openrouter_twin": ""}) is None
    assert models.openrouter_twin({}) is None


@pytest.mark.parametrize(
    ("headers", "body", "expected"),
    [
        ({"x-kloudllm-error": "local_saturated"}, None, True),
        ({}, {"error": {"type": "local_saturated", "code": "429"}}, True),
        # LiteLLM's own rpm/tpm limit, also a 429 with code "429"
        ({}, {"error": {"type": "rate_limit_error", "code": "429"}}, False),
        ({}, {"error": {"code": "local_saturated"}}, False),
    ],
)
def test_only_kloudllms_saturation_counts(headers, body, expected):
    assert agent.saturated(headers, body) is expected


def test_retry_after_is_bounded():
    assert agent._retry_after({"retry-after": "3"}) == 3.0
    assert agent._retry_after({"retry-after": "0"}) == 1.0
    assert agent._retry_after({"retry-after": "600"}) == 30.0
    assert agent._retry_after({"retry-after": "soon"}) == 3.0
    assert agent._retry_after({}) == 3.0


def test_the_api_proxy_maps_the_old_strict_local_name():
    payload = {"model": "strict-local/qwen3.8-27b"}
    assert llm._current_name(payload)
    assert payload == {"model": "local/qwen3.8-27b"}
    assert not llm._current_name({"model": "local/qwen3.8-27b"})


@pytest.mark.asyncio
async def test_the_renamed_body_is_sent(monkeypatch):
    async def unknown(_model):
        return None

    monkeypatch.setattr(llm, "_reasoning_of", unknown)
    body = json.dumps({"model": "strict-local/x", "messages": []}).encode()
    assert json.loads(await llm._settled(body))["model"] == "local/x"
    same = json.dumps({"model": "local/x"}).encode()
    assert await llm._settled(same) is same


def test_a_twinned_local_models_own_tokens_count_as_the_houses():
    from app.services import doc_stages

    rows = {"local/qwen3.8-27b": _row("local/qwen3.8-27b", "qwen/qwen3.8-27b"),
            "qwen/qwen3.8-27b": _row("qwen/qwen3.8-27b")}
    assert doc_stages.self_hosted("local/qwen3.8-27b", rows)
    assert not doc_stages.self_hosted("qwen/qwen3.8-27b", rows)


# --- saturated helper calls go to the twin only on a turn that may leave ---

from app.services import saturation  # noqa: E402

_TWINNED = {"id": "local/qwen3.8-flash", "dataBoundary": "hybrid",
            "openrouterTwin": "openrouter/qwen/qwen3.8-flash"}
_SOLO = {"id": "local/solo", "dataBoundary": "self_hosted", "openrouterTwin": None}


def _gateway(sent: list[str], twin_status: int = 200):
    import httpx

    def handle(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        sent.append(model)
        if model.startswith("local/"):
            return httpx.Response(429, headers={"X-KloudLLM-Error": "local_saturated",
                                                "Retry-After": "3"}, json={"error": {}})
        return httpx.Response(twin_status, json={"choices": [{"message": {"content": "ok"}}]})

    return httpx.MockTransport(handle)


@pytest.fixture
def catalogue(monkeypatch):
    async def listed(force: bool = False):
        return {"models": [_TWINNED, _SOLO]}

    monkeypatch.setattr(models, "list_models", listed)


async def _ask(model: str, sent: list[str], *, leave: bool, twin_status: int = 200, **extra):
    import httpx

    token = models.TURN_MAY_LEAVE.set(leave)
    try:
        async with httpx.AsyncClient(base_url="http://gw",
                                     transport=saturation.TwinTransport(
                                         _gateway(sent, twin_status))) as client:
            return await client.post("/v1/chat/completions",
                                     json={"model": model, "messages": [], **extra})
    finally:
        models.TURN_MAY_LEAVE.reset(token)


async def test_a_saturated_helper_call_goes_to_the_twin_on_a_turn_that_may_leave(catalogue):
    sent: list[str] = []
    response = await _ask("local/qwen3.8-flash", sent, leave=True)
    assert response.status_code == 200
    assert sent == ["local/qwen3.8-flash", "openrouter/qwen/qwen3.8-flash"]
    assert response.headers[saturation.TWIN_HEADER] == "openrouter/qwen/qwen3.8-flash"


async def test_a_saturated_helper_call_stays_inside_otherwise(catalogue):
    sent: list[str] = []
    # routing not yet decided, or a strict-local turn
    assert (await _ask("local/qwen3.8-flash", sent, leave=False)).status_code == 429
    token = models.TURN_LOCAL_ONLY.set(True)
    try:
        assert (await _ask("local/qwen3.8-flash", sent, leave=True)).status_code == 429
    finally:
        models.TURN_LOCAL_ONLY.reset(token)
    # the call itself asks for no fallback; a model with no twin
    assert (await _ask("local/qwen3.8-flash", sent, leave=True,
                       disable_fallbacks=True)).status_code == 429
    assert (await _ask("local/solo", sent, leave=True)).status_code == 429
    assert all(m.startswith("local/") for m in sent)


async def test_a_twin_that_refuses_leaves_the_saturated_answer(catalogue):
    sent: list[str] = []
    response = await _ask("local/qwen3.8-flash", sent, leave=True, twin_status=403)
    assert response.status_code == 429
    assert response.headers["x-kloudllm-error"] == "local_saturated"


def test_the_api_keeps_a_strict_local_name_inside():
    assert llm._asked_strict(json.dumps({"model": "strict-local/qwen3.8-27b"}).encode())
    assert not llm._asked_strict(json.dumps({"model": "local/qwen3.8-27b"}).encode())
    assert not llm._asked_strict(b"not json")


@pytest.mark.parametrize(("mode", "cost"), [("image_generation", "output_cost_per_image"),
                                            ("audio_speech", "output_cost_per_character"),
                                            ("chat", "output_cost_per_token")])
def test_a_local_model_on_a_dotted_host_costs_nothing_and_is_listed(mode, cost):
    entry = {"model_name": "local/node-model",
             "litellm_params": {"api_base": "http://gpu1.lab.example:8000/v1"},
             "model_info": {"mode": mode, "litellm_provider": "openai", cost: 0.0}}
    shaped = models._shape(entry)
    assert shaped is not None and shaped["creditCost"] == 0
    assert shaped["inputCreditCost"] == 0 and shaped["creditPerCall"] == 0
    # The same row from an outside provider, priced at 0, is held back as unpriced.
    outside = {**entry, "model_name": "vendor/node-model"}
    assert models._shape(outside) is None


@pytest.mark.parametrize(("path", "model", "leave"), [
    ("/llm/v1/messages", "local/qwen3.8-flash", True),
    ("/llm/v1/responses", "local/qwen3.8-flash", True),
    ("/llm/v1/chat/completions", "local/qwen3.8-flash", True),
    ("/llm/v1/messages", "strict-local/qwen3.8-flash", False),
])
def test_every_generating_route_may_hand_over_unless_asked_strict(monkeypatch, path, model,
                                                                   leave):
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    seen: list[bool] = []

    async def config():
        return "http://gw", "sk-app"

    async def unknown(_model):
        return None

    def client(*, wait_saturated=True, **kwargs):
        assert wait_saturated is False  # the API answers a refusal at once
        seen.append(models.TURN_MAY_LEAVE.get())
        return httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, headers={"content-type": "application/json"},
                                      stream=httpx.ByteStream(b"{}"))), **kwargs)

    async def yes(*_args):
        return True

    async def nobody(_secret):
        return False

    monkeypatch.setattr(llm.settings_store, "litellm_config", config)
    # the account, its credits and the body's data have their own tests
    monkeypatch.setattr(llm.super_api, "owner_inactive", nobody)
    for check in ("affordable", "twin_affordable", "body_may_leave"):
        monkeypatch.setattr(llm.super_api, check, yes)
    monkeypatch.setattr(llm, "_reasoning_of", unknown)
    monkeypatch.setattr(llm.saturation, "client", client)
    app = FastAPI()
    app.include_router(llm.router)
    out = TestClient(app).post(path, json={"model": model, "messages": []},
                               headers={"Authorization": "Bearer sk-x"})
    assert out.status_code == 200 and seen == [leave]


async def test_an_anthropic_messages_call_hands_over_like_a_chat_completion(catalogue):
    import httpx

    sent: list[str] = []
    token = models.TURN_MAY_LEAVE.set(True)
    try:
        async with httpx.AsyncClient(base_url="http://gw", transport=saturation.TwinTransport(
                _gateway(sent), wait=False)) as client:
            response = await client.post("/v1/messages",
                                         json={"model": "local/qwen3.8-flash", "messages": []})
    finally:
        models.TURN_MAY_LEAVE.reset(token)
    assert response.status_code == 200
    assert sent == ["local/qwen3.8-flash", "openrouter/qwen/qwen3.8-flash"]
