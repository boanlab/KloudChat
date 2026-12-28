"""A `local/` model hands over to its OpenRouter twin only when KloudLLM refuses it as
saturated, only on a turn that may leave; a call that may not leave waits a bounded while for
room. Whatever answers is billed and counted as itself (the twin at its own price, outside)."""

from __future__ import annotations

import json
import types

import httpx
import pytest
import test_strict_material_route as strict_route

from app.pipeline import compose
from app.pipeline.bundle import Bundle, Request
from app.services import (
    agent,
    critique,
    doc_stages,
    model_health,
    models,
    report,
    revise,
    saturation,
    settings_store,
)
from app.services.tools import sandbox_tools
from app.services.tools.base import ToolContext

LOCAL = "local/qwen3.8-flash"
TWIN = "openrouter/qwen/qwen3.8-flash"
_TWINNED = {"id": LOCAL, "dataBoundary": "hybrid", "openrouterTwin": TWIN,
            "inputCreditCost": 0, "creditCost": 0}
_TWIN_ROW = {"id": TWIN, "dataBoundary": "external", "openrouterTwin": None,
             "inputCreditCost": 2, "creditCost": 8, "kinds": ["chat"]}
_SOLO = {"id": "local/solo", "dataBoundary": "self_hosted", "strictLocal": True,
         "openrouterTwin": None}


@pytest.fixture(autouse=True)
def _catalogue(monkeypatch):
    async def listed(force: bool = False):
        return {"models": [_TWINNED, _TWIN_ROW, _SOLO]}

    monkeypatch.setattr(models, "list_models", listed)
    model_health.reset()
    yield
    model_health.reset()


@pytest.fixture
def no_sleep(monkeypatch):
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(saturation.asyncio, "sleep", sleep)
    return slept


def _leaving(leave: bool):
    return models.TURN_MAY_LEAVE.set(leave)


# ── 1. the chat writer: the twin only for saturation ───────────────────────────────────


async def _writer(monkeypatch, local) -> tuple[list[dict], list[dict]]:
    seen: list[dict] = []

    class Client(strict_route._Client):
        def stream(self, _method, _path, *, json):
            seen.append(json)
            if json["model"] == LOCAL:
                return local(len([s for s in seen if s["model"] == LOCAL]))
            return strict_route._Response([strict_route._said(strict_route.ANSWER),
                                           strict_route._USAGE, "data: [DONE]"])

    async def client(*_args, **_kwargs):
        return Client(seen, None)

    monkeypatch.setattr(agent, "_client", client)
    monkeypatch.setattr(agent, "_retry_after", lambda _headers: 0.01)
    monkeypatch.setattr(agent, "_DROP_RETRY_AFTER", 0.0)
    events: list[dict] = []
    try:
        async for event in agent.run_turn(
                LOCAL, [{"role": "user", "content": "안녕"}], [],
                ToolContext(user_id="u", session_id="s", api_key="k", request="안녕"),
                twin_model=TWIN):
            events.append(event)
    except Exception as exc:  # noqa: BLE001 — the test reads what reached the person
        events.append({"type": "raised", "error": str(exc)})
    return events, seen


@pytest.mark.asyncio
async def test_a_saturated_writer_hands_the_turn_to_its_twin(monkeypatch) -> None:
    saturated = {"x-kloudllm-error": "local_saturated", "retry-after": "3"}
    events, seen = await _writer(
        monkeypatch, lambda _n: strict_route._Response([], status=429, headers=saturated))
    assert [s["model"] for s in seen] == [LOCAL, TWIN]
    switch = next(e for e in events if e["type"] == "writer_fallback")
    assert switch["to"] == TWIN and switch["reason"] == "busy"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 500, 502])
async def test_a_writer_that_fails_otherwise_never_leaves(monkeypatch, status) -> None:
    events, seen = await _writer(monkeypatch, lambda _n: strict_route._Response([],
                                                                               status=status))
    assert all(s["model"] == LOCAL for s in seen)
    assert not any(e["type"] == "writer_fallback" for e in events)
    assert events[-1]["type"] == "raised"


# ── 2. a pipeline step whose writer the twin carried on ────────────────────────────────


class _Db:
    def __init__(self, added: list) -> None:
        self.added = added

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args) -> None:
        return None

    def add(self, row) -> None:
        self.added.append(row)

    async def commit(self) -> None:
        return None

    async def get(self, _cls, key):
        return types.SimpleNamespace(id=key)


def _host(added: list, settled: list | None = None):
    from app.routers import sessions

    return types.SimpleNamespace(
        SessionLocal=lambda: _Db(added), _strict_model=sessions._strict_model,
        charge_for_tokens=sessions.charge_for_tokens,
        settle=lambda _db, _user, cost, **kw: (settled if settled is not None else []).append(
            (cost, kw["model"])))


@pytest.mark.asyncio
async def test_a_pipeline_answer_written_by_the_twin_is_marked_and_billed_as_the_twin(
        monkeypatch) -> None:
    from app.pipeline import registry
    from app.pipeline.stage import Base as BaseStage

    added: list = []
    monkeypatch.setattr(compose, "_host", lambda: _host(added))

    async def run_turn(model_id, *_args, **kwargs):
        assert model_id == LOCAL and kwargs["twin_model"] == TWIN
        yield {"type": "writer_fallback", "from": LOCAL, "to": TWIN, "reason": "busy"}
        yield {"type": "delta", "text": "답입니다."}
        yield {"type": "usage", "inputTokens": 100, "outputTokens": 10,
               f"model:{LOCAL}:inputTokens": 5}

    async def none(*_args, **_kwargs):
        return []

    async def twin(*_args, **_kwargs):
        return _TWIN_ROW

    monkeypatch.setattr(agent, "run_turn", run_turn)

    class Mends(BaseStage):
        """A finish stage that asks the answering model once more."""

        name = title = "mend"
        kind = "model"

        async def run(self, bundle, _ctx):
            assert bundle.request.model == TWIN
            bundle.usage["inputTokens"] += 20
            return
            yield

    pipe = types.SimpleNamespace(stages=lambda _phase: [Mends()], name="chat", options={})
    monkeypatch.setattr(registry, "for_chat", lambda _key=None: pipe)
    step = compose.AgentStep(0, {"kind": "agent", "ref": "a"}, "t", output="answer",
                             after_outline=False, final=True)
    monkeypatch.setattr(step, "_tools", none)
    monkeypatch.setattr(step, "_twin", twin)
    bundle = Bundle(request=Request(text="질문", model=LOCAL, api_key="k", session_id="s",
                                    turn={"user_id": "u", "model": _TWINNED,
                                          "routing": {"mode": "auto"}}))
    events = [e async for e in step._answer(bundle, compose.AgentInfo(id="a", name="a",
                                                                       output="answer"))]
    route = next(e for e in events if e["type"] == "privacy_route")
    assert route["fallback"]["servedBy"] == TWIN and route["fallback"]["external"]
    assert bundle.request.turn["routing"]["fallback"]["requestedModel"] == LOCAL
    assert [a.action for a in added] == ["model.fallback"]
    # the twin's tokens on its own line; the turn's own counters (the local price) hold none
    assert bundle.usage[f"model:{TWIN}:inputTokens"] == 120
    assert bundle.usage[f"model:{TWIN}:outputTokens"] == 10
    assert bundle.usage["inputTokens"] == 0 and bundle.usage["outputTokens"] == 0
    settled: list = []
    monkeypatch.setattr(compose, "_host", lambda: _host(added, settled))
    await compose._bill_other_models(bundle, saved := {})
    assert settled and settled[0][1] == TWIN and saved["credits"] == settled[0][0]


# ── 3. a strict turn's review stays inside ─────────────────────────────────────────────


def test_a_strict_turns_review_never_goes_to_a_model_outside(monkeypatch) -> None:
    monkeypatch.setattr(compose, "_host", lambda: _host([]))
    strict_turn = {"model": _SOLO, "models": {}}
    bundle = Bundle(request=Request(text="", model=_SOLO["id"], api_key="k",
                                    turn=strict_turn))
    assert compose._review_model(bundle, "openai/gpt-5") == _SOLO["id"]
    inside = {"id": "local/judge", "dataBoundary": "self_hosted", "strictLocal": True}
    bundle.request.turn["models"] = {"local/judge": inside}
    assert compose._review_model(bundle, "local/judge") == "local/judge"
    # an ordinary turn reviews where it was told
    open_turn = Bundle(request=Request(text="", model=LOCAL, api_key="k",
                                       turn={"model": _TWINNED}))
    assert compose._review_model(open_turn, "openai/gpt-5") == "openai/gpt-5"


# ── 4. helpers hand over or wait, bounded ──────────────────────────────────────────────


def _gateway(sent: list[str], *, room_after: int | None = None, twin_status: int = 200):
    def handle(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        sent.append(model)
        local_calls = sum(1 for m in sent if m.startswith("local/"))
        if model.startswith("local/") and (room_after is None or local_calls <= room_after):
            return httpx.Response(429, headers={"X-KloudLLM-Error": "local_saturated",
                                                "Retry-After": "20"}, json={"error": {}})
        return httpx.Response(twin_status if not model.startswith("local/") else 200, json={
            "choices": [{"message": {"content": f"from {model}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 4}})

    return httpx.MockTransport(handle)


@pytest.fixture
def gateway(monkeypatch):
    """Every `saturation.client` of the helpers talks to the given mock gateway."""
    box: dict = {}

    async def config():
        return "http://gw", "app-key"

    monkeypatch.setattr(settings_store, "litellm_config", config)
    real = httpx.AsyncClient

    def made(**kwargs):
        return real(transport=box["transport"], **kwargs)

    monkeypatch.setattr(saturation.httpx, "AsyncClient", made)
    monkeypatch.setattr(saturation, "_ASYNC_CLIENT", real)

    def use(transport):
        box["transport"] = transport

    return use


@pytest.mark.asyncio
async def test_helpers_send_a_saturated_call_to_the_twin_on_a_turn_that_may_leave(
        gateway, no_sleep) -> None:
    async def via(call):
        sent: list[str] = []
        gateway(_gateway(sent))
        token = _leaving(True)
        try:
            await call()
        finally:
            models.TURN_MAY_LEAVE.reset(token)
        return sent

    msgs = [{"role": "user", "content": "x"}]
    assert await via(lambda: report._complete_on(LOCAL, msgs, "k", 100)) == [LOCAL, TWIN]
    assert await via(lambda: sandbox_tools.write_code(LOCAL, msgs, "k")) == [LOCAL, TWIN]
    assert await via(lambda: critique._complete(LOCAL, "x", "k")) == [LOCAL, TWIN]
    assert await via(lambda: revise.plan(message="고쳐 줘", title="제목", parts=["개요"],
                                         model=LOCAL, api_key="k")) == [LOCAL, TWIN]
    assert no_sleep == []  # neither the transport nor report's own 429 backoff waited


@pytest.mark.asyncio
async def test_a_call_that_may_not_leave_waits_for_room(gateway, no_sleep) -> None:
    sent: list[str] = []
    gateway(_gateway(sent, room_after=2))
    text, _ = await report._complete_on(LOCAL, [{"role": "user", "content": "x"}], "k", 100)
    assert text == f"from {LOCAL}" and sent == [LOCAL, LOCAL, LOCAL]
    assert no_sleep == [20.0, 20.0]


@pytest.mark.asyncio
async def test_the_wait_is_bounded_and_the_caller_does_not_wait_again(gateway,
                                                                       no_sleep) -> None:
    sent: list[str] = []
    gateway(_gateway(sent))
    with pytest.raises(httpx.HTTPStatusError):
        await report._complete_on(LOCAL, [{"role": "user", "content": "x"}], "k", 100)
    # 60 s at most in the transport, and report's own 429 backoff does not start over
    assert sum(no_sleep) <= saturation.WAIT_BUDGET
    assert sent == [LOCAL] * (len(no_sleep) + 1)


# ── 5. twin tokens are the twin's ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_twins_helper_tokens_go_to_the_twins_own_line(gateway, no_sleep) -> None:
    sent: list[str] = []
    gateway(_gateway(sent))
    leaving = _leaving(True)
    try:
        saturation.open_ledger()
        text, spent = await report._complete_on(LOCAL, [{"role": "user", "content": "x"}],
                                                "k", 100)
    finally:
        models.TURN_MAY_LEAVE.reset(leaving)
    assert text == f"from {TWIN}"
    # not on the local writer's counters, so neither free nor counted as the house's
    assert spent == {"inputTokens": 0, "outputTokens": 0}
    usage = {"inputTokens": 500, "outputTokens": 50,
             "stageUsage": {"plan": {"model": LOCAL, "inputTokens": 10, "outputTokens": 1}}}
    info = doc_stages.run_info(usage, LOCAL, "", {LOCAL: _TWINNED})
    assert info["selfHostedShare"] < 1
    assert saturation.moved_into(usage) == [TWIN]
    assert usage[f"model:{TWIN}:inputTokens"] == 40 and usage[f"model:{TWIN}:outputTokens"] == 4
    assert saturation.moved_into(usage) == []  # billed once
    assert doc_stages.run_info(usage, LOCAL, "", {LOCAL: _TWINNED}) == info


@pytest.mark.asyncio
async def test_without_a_ledger_the_twins_answer_is_left_as_it_came(gateway, no_sleep) -> None:
    sent: list[str] = []
    gateway(_gateway(sent))
    leaving = _leaving(True)
    try:
        _, spent = await report._complete_on(LOCAL, [{"role": "user", "content": "x"}], "k",
                                             100)
    finally:
        models.TURN_MAY_LEAVE.reset(leaving)
    assert spent == {"inputTokens": 40, "outputTokens": 4}


# ── 6. the trace hides the app key saved in the admin screen ──────────────────────────


def test_the_trace_hides_the_app_key_saved_in_the_admin_screen(monkeypatch) -> None:
    saved = "sk-admin-saved-app-key-123"
    monkeypatch.setitem(settings_store._cache, "values",
                        {settings_store.LITELLM_APP_KEY: saved})
    ctx = ToolContext(user_id="u", session_id="s", api_key="k", request="")
    trace = sandbox_tools._trace(f"print('{saved}')", saved, "", ctx)
    assert saved not in json.dumps(trace, ensure_ascii=False)


@pytest.mark.asyncio
async def test_the_turns_bill_charges_each_twin_at_its_own_price() -> None:
    from app.services.credits import charge_for_tokens

    ledger = saturation.open_ledger()
    ledger[TWIN] = {"inputTokens": 1000, "outputTokens": 1000}
    usage = {"inputTokens": 7, "outputTokens": 7}
    billed = await saturation.charges(usage, charge_for_tokens)
    assert billed == [(_TWIN_ROW, charge_for_tokens(_TWIN_ROW, 1000, 1000))]
    assert billed[0][1] > 0 and usage["inputTokens"] == 7
    assert await saturation.charges(usage, charge_for_tokens) == []


@pytest.mark.asyncio
async def test_short_helper_calls_are_skipped_rather_than_waited_for(gateway, no_sleep) -> None:
    from app.services import adaptive_routing, chat, spoken_rewrite, super_agent

    sent: list[str] = []
    gateway(_gateway(sent))
    turn = super_agent.Turn(text="정리해 줘")
    assert await super_agent.classify_with_model(
        turn, model_id=LOCAL, user_id="u", api_key="k") is None
    assert await adaptive_routing.classify(
        model_id=LOCAL, context="x", user_id="u", api_key="k") is None
    assert (await chat.generate_title(LOCAL, "질문", "답", "k", strict_local=True))[0] is None
    assert (await spoken_rewrite.rewrite("표를 읽어 줘", LOCAL, "k"))[0] is None
    assert no_sleep == [] and sent == [LOCAL] * 4


@pytest.mark.asyncio
async def test_a_deck_or_page_call_does_not_restart_the_transports_wait(gateway,
                                                                        no_sleep) -> None:
    from app.services import deck, page

    for call in (deck._complete, page._complete):
        no_sleep.clear()
        gateway(_gateway([]))
        with pytest.raises(httpx.HTTPStatusError):
            await call(LOCAL, [{"role": "user", "content": "x"}], "k", 100)
        assert sum(no_sleep) <= saturation.WAIT_BUDGET


@pytest.mark.asyncio
async def test_a_stopped_document_bills_the_twin_that_answered(monkeypatch) -> None:
    from app.routers import sessions
    from app.services.credits import charge_for_tokens

    settled: list[tuple[str, int]] = []

    class Rows:
        def first(self):
            return None

    class Db(_Db):
        async def exec(self, _query):
            return Rows()

    monkeypatch.setattr(sessions, "SessionLocal", lambda: Db([]))
    monkeypatch.setattr(sessions, "settle",
                        lambda _db, _user, paid, *, model, **_kw: settled.append((model, paid)))
    saturation.open_ledger()[TWIN] = {"inputTokens": 1000, "outputTokens": 1000}
    events = [e async for e in sessions._settle_stopped_document(
        session_id="s", user_id="u", model=_TWINNED, outline_model=None,
        usage={"inputTokens": 0, "outputTokens": 0}, reason="report.generate")]
    paid = charge_for_tokens(_TWIN_ROW, 1000, 1000)
    assert paid > 0 and (TWIN, paid) in settled
    assert f'"credits": {paid}' in events[0]


@pytest.mark.asyncio
async def test_a_step_stopped_mid_document_counts_the_calls_it_made(monkeypatch) -> None:
    async def writing(_bundle, _info, *, request, approved, built):
        built.append((types.SimpleNamespace(usage={"inputTokens": 300, "outputTokens": 40}),
                      "report", "write"))
        yield {"type": "section", "sectionId": "a"}
        yield {"type": "section", "sectionId": "b"}

    async def plan(*_args, **_kwargs):
        return {"sections": []}

    monkeypatch.setattr(compose, "write_pass", writing)
    monkeypatch.setattr(compose, "plan_for", plan)
    step = compose.AgentStep(0, {"kind": "agent", "ref": "a"}, "t", output="document",
                             after_outline=False, final=True)
    bundle = Bundle(request=Request(text="보고서", model=LOCAL, api_key="k", session_id="s",
                                    turn={"user_id": "u", "model": _TWINNED}))
    stream = step._document(bundle, compose.AgentInfo(id="a", name="a", output="document"))
    assert (await anext(stream))["sectionId"] == "a"
    await stream.aclose()
    assert (bundle.usage["inputTokens"], bundle.usage["outputTokens"]) == (300, 40)
