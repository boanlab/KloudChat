"""Super Agent as a model on the /llm proxy: `kloudchat/super-agent` and its strict-local variant.

One chat turn per request, sent under the caller's own key so budget, allowlist and credits apply.
No reports or slides (long jobs).
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import or_
from sqlmodel import select

from app.core.db import SessionLocal
from app.models.user import AuditEvent, User, UserStatus
from app.services import (
    adaptive_routing,
    credits,
    governance,
    model_health,
    saturation,
    settings_store,
    super_agent,
)
from app.services import models as model_service

log = logging.getLogger(__name__)

SUPER_ID = "kloudchat/super-agent"
STRICT_ID = "kloudchat/super-agent-strict-local"
#: the ids the proxy answers itself, and the entry each stands for
MODE_OF = {SUPER_ID: super_agent.SUPER, STRICT_ID: super_agent.SUPER_STRICT}

#: seconds a key's owner is remembered; a revoked key stops working within this
_CALLER_TTL = 60.0
_callers: dict[str, tuple[float, str, bool]] = {}
_MAX_CALLERS = 4096


class ApiRouteError(Exception):
    """A refusal the caller gets as an OpenAI-shaped error."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


@dataclass(slots=True)
class Resolved:
    """What a Super Agent request becomes: where it goes and what is said about it."""

    model: dict[str, Any]
    route: dict[str, Any]
    #: reasoning fields to add to the request body ({} = the deployment's own setting)
    fields: dict[str, Any]
    #: the request carries personal data that must be masked on its way out
    mask: bool
    strict: bool
    #: carries pictures, which the detector cannot read
    pictures: bool = False


def bearer_of(header: str) -> str:
    """The key in an `Authorization: Bearer ...` header, or an empty string."""
    scheme, _, value = (header or "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


async def _user_of(user_id: str) -> User | None:
    async with SessionLocal() as db:
        return (
            await db.exec(
                select(User).where(or_(User.id == user_id, User.litellm_user_id == user_id))
            )
        ).first()


async def _owner_of(secret: str, *, fresh: bool = False) -> tuple[str, bool] | None:
    """(owner id, minted by KloudChat) of a gateway key; None for an unknown or blocked key.

    Authority: the gateway's `/key/info`, cached for `_CALLER_TTL` by key hash."""
    if not secret:
        return None
    hashed = _digest(secret)
    now = time.monotonic()
    hit = None if fresh else _callers.get(hashed)
    if hit is not None and hit[0] > now:
        return hit[1], hit[2]
    base, master = await settings_store.litellm_config()
    if not base or not master:
        return None
    try:
        async with httpx.AsyncClient(
            base_url=base.rstrip("/"),
            headers={"Authorization": f"Bearer {master}"},
            timeout=httpx.Timeout(5.0, connect=3.0),
        ) as client:
            response = await client.get("/key/info", params={"key": secret})
        if response.status_code != 200:
            return None
        info = (response.json() or {}).get("info") or {}
    except (httpx.HTTPError, ValueError):
        return None
    if info.get("blocked"):
        return None
    meta = info.get("metadata") if isinstance(info.get("metadata"), dict) else {}
    ours = bool(meta.get("kchat_user_id"))
    owner = str(meta.get("kchat_user_id") or info.get("user_id") or "")
    if not owner:
        return None
    if len(_callers) >= _MAX_CALLERS:
        _callers.clear()
    _callers[hashed] = (now + _CALLER_TTL, owner, ours)
    return owner, ours


async def caller_of(secret: str, *, fresh: bool = False) -> User | None:
    """The active account a gateway key belongs to, or None for an unknown or unusable key.

    `fresh` skips the cache, for routes the gateway never sees the caller's key on (so it cannot
    refuse a revoked one)."""
    owner = await _owner_of(secret, fresh=fresh)
    user = await _user_of(owner[0]) if owner else None
    return user if user is not None and user.status is UserStatus.active else None


async def affordable(secret: str, model_id: object) -> bool:
    """Whether the key's owner has credits for one call of the model; the gateway judges keys
    and models KloudChat does not know."""
    owner = await caller_of(secret)
    if owner is None or not isinstance(model_id, str):
        return True
    try:
        listed = (await model_service.list_models()).get("models") or []
    except Exception:  # noqa: BLE001 — no catalogue, no price
        return True
    row = model_service.find(listed, model_id)
    if row is None or credits.has_headroom(owner, row):
        return True
    # a cycle ends without a sign-in too
    async with SessionLocal() as db:
        fresh = await db.get(User, owner.id)
        if fresh is None or not credits.refill_if_due(db, fresh):
            return False
        db.add(fresh)
        await db.commit()
        return credits.has_headroom(fresh, row)


async def twin_affordable(secret: str, model_id: object) -> bool:
    """`affordable` for the OpenRouter twin a saturated `local/` model hands over to."""
    twin = await saturation.twin_of(model_id)
    return twin is None or await affordable(secret, twin)


async def owner_inactive(secret: str) -> bool:
    """The key's account is suspended, pending or deleted. The gateway judges keys it does not
    know or that KloudChat did not mint."""
    owner = await _owner_of(secret)
    if owner is None:
        return False
    user = await _user_of(owner[0])
    return owner[1] if user is None else user.status is not UserStatus.active


def forget_callers() -> None:
    """Drop every remembered key owner (tests)."""
    _callers.clear()


async def _catalogue_for(user: User) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """`(usable chat models for this account, whole catalogue)`, rows as listed: a hybrid
    `local/` row may hand over to its twin when saturated; the strict column (`super_agent.pick`
    with `strict`) reads every `local/` row as strict-local."""
    catalogue = await model_service.list_models_for_egress()
    allowed = set(user.allowed_models or [])
    usable = [
        m
        for m in catalogue.get("models") or []
        if "chat" in m.get("kinds", []) and (not allowed or m.get("id") in allowed)
    ]
    return usable, catalogue


async def listed(user: User) -> list[dict[str, Any]]:
    """The model ids this account may call, as `/v1/models` rows; none when the switch is off
    or no model of the entry is usable for the account."""
    if not await settings_store.api_super_agent_enabled():
        return []
    try:
        policy = await governance.current_for_egress()
        usable, _ = await _catalogue_for(user)
    except Exception:  # noqa: BLE001 — a listing never fails for its extra rows
        return []
    rules = super_agent.normalise_rules(policy.super_agent_rules)
    allowed = set(user.allowed_models or [])
    rows = []
    for model_id, mode in MODE_OF.items():
        strict = mode == super_agent.SUPER_STRICT
        if super_agent.estimate(rules, usable, strict=strict, allowed=allowed):
            rows.append({"id": model_id, "object": "model", "created": 0, "owned_by": "kloudchat"})
    return rows


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(p.get("text") or "")
            for p in content
            if isinstance(p, dict) and p.get("type") in ("text", "input_text")
        )
    return ""


def _has_pictures(messages: list[dict[str, Any]]) -> bool:
    return any(
        isinstance(m.get("content"), list)
        and any(
            isinstance(p, dict) and p.get("type") in ("image_url", "input_image")
            for p in m["content"]
        )
        for m in messages
        if isinstance(m, dict)
    )


def _call_arguments(message: dict[str, Any]) -> str:
    """Arguments of the tool calls a message carries."""
    return "\n".join(
        str((call.get("function") or {}).get("arguments") or "")
        for call in message.get("tool_calls") or [] if isinstance(call, dict)
    )


#: parts whose content the detector cannot read
_UNREADABLE = {"image_url", "input_image", "image", "file", "input_file", "document"}


def _readable(payload: Any) -> tuple[list[str], bool]:
    """(every text in a request body, whether it carries a picture or file)."""
    texts: list[str] = []
    opaque = False
    stack = [payload]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if item[:5].lower() == "data:":
                opaque = True
            else:
                texts.append(item)
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            opaque = opaque or item.get("type") in _UNREADABLE
            stack.extend(item.values())
    return texts, opaque


async def body_may_leave(payload: Any) -> bool:
    """Whether a request naming a `local/` model may be answered by its outside twin: no
    personal data the policy guards, no picture or file the detector cannot read."""
    texts, opaque = _readable(payload)
    if opaque:
        return False
    try:
        policy = await governance.current_for_egress()
    except governance.GovernanceUnavailable:
        return False
    if not (policy.pii_masking or policy.external_data_guard):
        return True
    return not governance.findings({"request": texts}, legacy=policy.pii_masking)


def _masked(messages: list[dict[str, Any]], *, legacy: bool) -> list[dict[str, Any]]:
    """`messages` with personal data masked in every text the model would read."""
    masker = governance.mask_legacy if legacy else governance.mask

    def clean(value: str) -> str:
        return masker(value)[0] if value else value

    out: list[dict[str, Any]] = []
    for message in messages:
        message = dict(message)
        content = message.get("content")
        if isinstance(content, str):
            message["content"] = clean(content)
        elif isinstance(content, list):
            message["content"] = [
                {**part, "text": clean(part["text"])}
                if isinstance(part, dict) and isinstance(part.get("text"), str)
                else part
                for part in content
            ]
        if message.get("tool_calls"):
            message["tool_calls"] = [
                {**call, "function": {
                    **call["function"],
                    "arguments": clean(str(call["function"].get("arguments") or ""))}}
                if isinstance(call, dict) and isinstance(call.get("function"), dict) else call
                for call in message["tool_calls"]
            ]
        out.append(message)
    return out


async def _blocked(user: User, hit: str) -> None:
    async with SessionLocal() as db:
        db.add(
            AuditEvent(
                actor_id=user.id,
                action="filter.blocked",
                target=user.email,
                detail=hit,
                severity="warn",
            )
        )
        await db.commit()


async def resolve(
    user: User,
    mode: str,
    payload: dict[str, Any],
    *,
    secret: str,
    skip: frozenset[str] = frozenset(),
) -> Resolved:
    """Route one chat request; raises `ApiRouteError` where nothing may answer it."""
    messages = [m for m in (payload.get("messages") or []) if isinstance(m, dict)]
    last_user = next(
        (i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"), None
    )
    if last_user is None:
        raise ApiRouteError(400, "invalid_request", "messages need a user message.")
    try:
        policy = await governance.current_for_egress()
    except governance.GovernanceUnavailable:
        raise ApiRouteError(
            503, "governance_unavailable", "The data policy could not be read."
        ) from None
    texts = [_text(m.get("content")) for m in messages]
    content = texts[last_user]
    if policy.intent_filter and (
        hit := governance.blocked_by("\n".join(texts), policy.blocked_categories)
    ):
        await _blocked(user, hit)
        raise ApiRouteError(422, f"blocked_category:{hit}", "This request is blocked by policy.")

    usable, catalogue = await _catalogue_for(user)
    default = model_service.pick_default(usable, catalogue, "chat")
    if default is None:
        raise ApiRouteError(503, "no_models_available", "No model is available.")
    rules = super_agent.normalise_rules(policy.super_agent_rules)
    allowed = set(user.allowed_models or [])
    tools = bool(payload.get("tools") or payload.get("functions"))
    pictures = _has_pictures(messages)
    history = tuple(
        (str(m.get("role") or ""), t, None)
        for m, t in zip(messages[:last_user], texts[:last_user], strict=True)
    )
    turn = super_agent.Turn(
        text=content,
        kind="chat",
        history=history,
        pictures=pictures,
        tool_bound=tools,
        context_bytes=adaptive_routing.estimated_context_tokens(texts),
    )
    decision = super_agent.classify(turn)
    personal = governance.findings(
        {
            "current_input": content,
            "conversation_history": texts[:last_user],
            # results and calls of the tools the caller ran since the question
            "tool_output": [*texts[last_user + 1:], *(_call_arguments(m) for m in messages)],
        },
        legacy=policy.pii_masking,
    )
    strict_variant = mode == super_agent.SUPER_STRICT
    strict = strict_variant or bool(personal)

    classified: super_agent.Classified | None = None
    classifier_id: str | None = None
    if decision.ambiguous and not personal:
        classifier_id = (
            str(policy.adaptive_classifier_model_id or "") or rules["simple"]["strictModel"]
        )
        classifier = model_service.find(usable, classifier_id)
        if adaptive_routing.classifier_is_usable(classifier, allowed_model_ids=allowed):
            classified = await super_agent.classify_with_model(
                turn, model_id=classifier_id, user_id=user.id, api_key=secret
            )
            if (
                classified is not None
                and classified.confidence >= super_agent.CLASSIFIER_MIN_CONFIDENCE
            ):
                # the classifier knows `code` only: code that draws data is `visual`
                decision = super_agent.visual_class(super_agent.Decision(
                    classified.task_class,
                    "classifier",
                    "classified",
                    confidence=classified.confidence,
                    signals=decision.signals,
                ))
    row, effort = super_agent.steer(rules, decision, super_agent.AUTO, strict=strict)

    def pick(strict_column: bool):
        return super_agent.pick(
            rules,
            row,
            usable,
            kind="chat",
            strict=strict_column,
            allowed=allowed,
            context_bytes=turn.context_bytes,
            needs_tools=tools,
            needs_vision=pictures,
            default=default,
            skip=skip | model_health.unhealthy(),
        )

    chosen, how = pick(strict)
    if chosen is None and strict and not strict_variant:
        # personal data and no strict-local model here: privacy masking carries the turn
        chosen, how = pick(False)
    if chosen is None and strict:
        raise ApiRouteError(
            503, "strict_local_unavailable", "No strict-local model can answer this request."
        )
    if chosen is None:
        raise ApiRouteError(503, "no_models_available", "No model can answer this request.")
    chosen_strict = super_agent.strict_model(chosen)
    if strict_variant and not chosen_strict:
        raise ApiRouteError(
            503, "strict_local_unavailable", "No strict-local model can answer this request."
        )
    # a strict-local model reads the words as given; masking is for what leaves
    mask = bool(personal) and not chosen_strict and (
        policy.pii_masking or policy.external_data_guard
    )
    fields = super_agent.reasoning_fields(str(chosen["id"]), effort, chosen)
    route = {
        "model": chosen["id"],
        "row": row,
        "effort": super_agent.applied_effort(fields),
        "strictLocal": chosen_strict,
        "fallback": how != "rule",
    }
    return Resolved(chosen, route, fields, mask, strict, pictures)


def may_leave(resolved: Resolved) -> bool:
    """Whether a saturated pick may hand over to its OpenRouter twin: not for the strict entry,
    personal data kept inside, pictures, or a strict-local pick."""
    return not (resolved.strict or resolved.pictures or resolved.route["strictLocal"])


def apply(payload: dict[str, Any], resolved: Resolved, *, legacy: bool) -> dict[str, Any]:
    """The body the gateway gets: the chosen model, its reasoning fields (unless the caller
    set its own), masked text where needed, and no gateway fallback out of strict-local."""
    body = dict(payload)
    body["model"] = resolved.model["id"]
    own = ("reasoning", "reasoning_effort", "chat_template_kwargs", "thinking")
    for key, value in resolved.fields.items():
        if not any(k in body for k in own):
            body[key] = value
    if resolved.mask:
        body["messages"] = _masked(list(body.get("messages") or []), legacy=legacy)
    if not may_leave(resolved):
        body["disable_fallbacks"] = True
    return body


__all__ = [
    "MODE_OF",
    "STRICT_ID",
    "SUPER_ID",
    "ApiRouteError",
    "Resolved",
    "affordable",
    "apply",
    "bearer_of",
    "body_may_leave",
    "caller_of",
    "forget_callers",
    "listed",
    "may_leave",
    "owner_inactive",
    "resolve",
    "twin_affordable",
]
