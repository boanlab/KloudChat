"""Saturated `local/` model → its OpenRouter twin, for direct gateway calls.

KloudLLM refuses a full local model with 429 `local_saturated` and never falls back itself;
a chat completion whose model has a twin (`openrouterTwin`, boundary `hybrid`) is sent once
more to the twin. Only on a turn resolved as one that may leave (`models.TURN_MAY_LEAVE`),
never on a strict-local one or a call asking `disable_fallbacks`. Twin refused: the original
429 stands. A call that may not leave waits `Retry-After` for room instead (bounded,
`WAIT_BUDGET`). Streamed turns of `agent.run_turn` handle this themselves
(`twin_model`), with a step the person sees.

Twin tokens are the twin's, at its price: with a turn ledger open (`open_ledger`), a twin's
JSON answer has its `usage` moved into the ledger (the caller sees none, so neither the
self-hosted model's counters nor `doc_stages` count it as house-run) and `moved_into` puts
them on the usage as `model:<twin>:` counters, billed at that model's price.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

import httpx

from app.services import models as model_service
from app.services import usage_fields

log = logging.getLogger(__name__)

SATURATED = "local_saturated"
#: header naming the twin that answered in place of the requested model
TWIN_HEADER = "x-kloudchat-twin"
#: header of a saturated answer already waited for here: the caller retries no more
WAITED_HEADER = "x-kloudchat-waited"
#: most seconds a call that may not leave waits for a saturated model to have room
WAIT_BUDGET = 60.0
#: the real client class, kept when a test stands in for `httpx.AsyncClient`
_ASYNC_CLIENT = httpx.AsyncClient

#: the running turn's twin tokens by twin id, until billed (`moved_into`); None: no ledger,
#: a twin's usage is left in its answer
_LEDGER: ContextVar[dict[str, dict[str, int]] | None] = ContextVar("twin_ledger", default=None)


def is_saturated(response: httpx.Response) -> bool:
    return (response.status_code == 429
            and str(response.headers.get("x-kloudllm-error") or "").strip() == SATURATED)


def waited(response: httpx.Response) -> bool:
    """A saturated answer this transport already waited (or handed over) for."""
    return is_saturated(response) and bool(response.headers.get(WAITED_HEADER))


def retry_after(headers: Any) -> float:
    try:
        return min(30.0, max(1.0, float(str((headers or {}).get("retry-after") or "3"))))
    except ValueError:
        return 3.0


async def twin_of(model_id: object) -> str | None:
    """The twin a saturated `model_id` may go to; None for a strict-local model or none."""
    if not isinstance(model_id, str) or not model_id.startswith("local/"):
        return None
    try:
        catalogue = (await model_service.list_models()).get("models") or []
    except Exception:  # noqa: BLE001 — no catalogue, no twin
        return None
    row = model_service.find(catalogue, model_id) or {}
    twin = str(row.get("openrouterTwin") or "")
    return twin if twin and row.get("dataBoundary") == "hybrid" else None


def may_leave() -> bool:
    return model_service.TURN_MAY_LEAVE.get() and not model_service.turn_local_only()


# --- the turn's twin ledger -----------------------------------------------------------------


def open_ledger() -> dict[str, dict[str, int]]:
    """Starts the running turn's twin ledger (where the turn's routing is set)."""
    ledger: dict[str, dict[str, int]] = {}
    _LEDGER.set(ledger)
    return ledger


def ledger() -> dict[str, dict[str, int]] | None:
    return _LEDGER.get()


def _record(twin: str, spent: dict[str, int]) -> None:
    held = _LEDGER.get()
    if held is None:
        return
    row = held.setdefault(twin, {"inputTokens": 0, "outputTokens": 0})
    row["inputTokens"] += spent.get("inputTokens", 0)
    row["outputTokens"] += spent.get("outputTokens", 0)
    usage_fields.add_cached(row, spent)


def moved_into(usage: dict[str, Any]) -> list[str]:
    """Moves the ledger's twin tokens onto `usage` as `model:<twin>:` counters (emptying the
    ledger, so nothing is billed twice); the twins that answered."""
    held = _LEDGER.get()
    if not held:
        return []
    twins = list(held)
    for twin, spent in held.items():
        for key, value in spent.items():
            counter = f"model:{twin}:{key}"
            usage[counter] = int(usage.get(counter) or 0) + int(value)
    held.clear()
    return twins


async def charges(usage: dict[str, Any],
                  charge: Callable[[dict[str, Any], int, int], int]) -> list[tuple[dict, int]]:
    """`moved_into` and each twin's credits at its own price: `(catalogue row, credits)`, for
    the turn's bill (a twin missing from the catalogue is left uncharged and logged)."""
    twins = moved_into(usage)
    if not twins:
        return []
    try:
        catalogue = (await model_service.list_models()).get("models") or []
    except Exception:  # noqa: BLE001 — no catalogue, no price
        catalogue = []
    out: list[tuple[dict, int]] = []
    for twin in twins:
        row = model_service.find(catalogue, twin)
        if row is None:
            log.warning("twin %s answered but is not listed: not charged", twin)
            continue
        out.append((row, charge(row, int(usage.get(f"model:{twin}:inputTokens") or 0),
                                int(usage.get(f"model:{twin}:outputTokens") or 0))))
    return out


# --- the transport ----------------------------------------------------------------------------


#: generating routes whose JSON body names a model (OpenAI chat, Anthropic messages, responses)
_RESENDABLE = ("/chat/completions", "/messages", "/responses")


def _payload(request: httpx.Request) -> dict[str, Any] | None:
    if request.method != "POST" or not request.url.path.endswith(_RESENDABLE):
        return None
    try:
        payload = json.loads(request.content)
    except (ValueError, httpx.RequestNotRead):
        return None
    return payload if isinstance(payload, dict) else None


def _again(request: httpx.Request, payload: dict[str, Any]) -> httpx.Request:
    headers = {k: v for k, v in request.headers.items() if k.lower() != "content-length"}
    return httpx.Request(request.method, request.url, headers=headers,
                         content=json.dumps(payload).encode(), extensions=request.extensions)


def _held(response: httpx.Response, body: bytes, request: httpx.Request) -> httpx.Response:
    """`response` over an already-read `body`, still unread to a caller that streams it."""
    headers = {k: v for k, v in response.headers.items()
               if k.lower() not in ("content-length", "content-encoding", "transfer-encoding")}
    headers["content-length"] = str(len(body))
    return httpx.Response(response.status_code, headers=headers, stream=httpx.ByteStream(body),
                          request=request, extensions=response.extensions)


class TwinTransport(httpx.AsyncBaseTransport):
    """Transport that resends a saturated chat completion to the model's twin, or (`wait`)
    waits for room when the call may not leave."""

    def __init__(self, inner: httpx.AsyncBaseTransport | None = None, *,
                 wait: bool = False) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()
        self._wait = wait

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        if not is_saturated(response):
            return response
        payload = _payload(request)
        if payload is None:
            return response
        twin = None
        if may_leave() and not payload.get("disable_fallbacks"):
            twin = await twin_of(payload.get("model"))
        if twin is None:
            return await self._waited(request, response) if self._wait else response
        refused = await response.aread()
        await response.aclose()
        log.info("saturated %s: sent to %s", payload.get("model"), twin)
        answer = await self._inner.handle_async_request(_again(request, {**payload,
                                                                         "model": twin}))
        if answer.status_code >= 400:
            await answer.aclose()
            # the caller's own 429 retry may still try again later
            return _held(response, refused, request)
        answer.headers[TWIN_HEADER] = twin
        if _LEDGER.get() is None or payload.get("stream"):
            return answer
        return await self._ledgered(answer, twin, request)

    async def _waited(self, request: httpx.Request,
                      response: httpx.Response) -> httpx.Response:
        """A call that may not leave: asked again after each `Retry-After`, `WAIT_BUDGET`
        seconds in all."""
        spent = 0.0
        while is_saturated(response):
            delay = retry_after(response.headers)
            if spent + delay > WAIT_BUDGET:
                break
            await response.aread()
            await response.aclose()
            await asyncio.sleep(delay)
            spent += delay
            response = await self._inner.handle_async_request(_again(request,
                                                                      _payload(request) or {}))
        if is_saturated(response):
            response.headers[WAITED_HEADER] = str(int(spent))
        return response

    @staticmethod
    async def _ledgered(answer: httpx.Response, twin: str,
                        request: httpx.Request) -> httpx.Response:
        """The twin's JSON answer with its `usage` moved into the turn's ledger."""
        body = await answer.aread()
        await answer.aclose()
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("usage"), dict):
            _record(twin, usage_fields.spent(data["usage"]))
            data["usage"] = {"prompt_tokens": 0, "completion_tokens": 0}
            body = json.dumps(data).encode()
        return _held(answer, body, request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def client(*, wait_saturated: bool = True, **kwargs: Any) -> httpx.AsyncClient:
    """`httpx.AsyncClient` whose chat completions go to the twin when saturated, or (a call
    that may not leave, `wait_saturated`) wait a bounded while for room."""
    made = httpx.AsyncClient(**kwargs)
    inner = getattr(made, "_transport", None)
    if isinstance(made, _ASYNC_CLIENT) and isinstance(inner, httpx.AsyncBaseTransport):
        made._transport = TwinTransport(inner, wait=wait_saturated)
    return made
