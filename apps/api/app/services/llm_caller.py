"""Who a /llm proxy request belongs to, whether they can pay for it, and whether its body may
leave to an outside twin."""

from __future__ import annotations

import hashlib
import time
from typing import Any

import httpx
from sqlalchemy import or_
from sqlmodel import select

from app.core.db import SessionLocal
from app.core.request_id import name_user
from app.models.user import User, UserStatus
from app.services import credits, governance, saturation, settings_store
from app.services import models as model_service

#: seconds a key's owner is remembered; a revoked key stops working within this
_CALLER_TTL = 60.0
_callers: dict[str, tuple[float, str, bool]] = {}
_MAX_CALLERS = 4096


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
    if user is not None:
        name_user(user.id)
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
    if user is not None:
        name_user(user.id)
    return owner[1] if user is None else user.status is not UserStatus.active


def forget_callers() -> None:
    """Drop every remembered key owner (tests)."""
    _callers.clear()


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


__all__ = [
    "affordable",
    "bearer_of",
    "body_may_leave",
    "caller_of",
    "forget_callers",
    "owner_inactive",
    "twin_affordable",
]
