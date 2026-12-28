"""Sole LiteLLM client; best-effort; KloudChat's KloudLLM application key stays here, no key
reaches a browser."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import time
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import httpx

from app.core.config import settings
from app.models.user import User, utcnow
from app.services import settings_store

log = logging.getLogger(__name__)

#: KST monthly cycle; LiteLLM reset differs (one reason for budget headroom)
_BUDGET_DURATION = "1mo"


class LiteLLMError(RuntimeError):
    """Failure the caller must surface (model listing)."""


async def _configured() -> bool:
    base, key = await settings_store.litellm_config()
    return bool(base and key)


async def _client() -> httpx.AsyncClient:
    """Built per call so admin changes apply without restart."""
    base, key = await settings_store.litellm_config()
    return httpx.AsyncClient(
        base_url=base.rstrip("/"),
        headers={"Authorization": f"Bearer {key}"},
        timeout=settings.litellm_timeout_sec,
    )


async def ensure_user(user: User) -> str | None:
    """Create the LiteLLM user record (no key)."""
    if not await _configured():
        return None
    try:
        async with await _client() as client:
            response = await client.post(
                "/user/new",
                json={
                    "user_id": user.id,
                    "user_email": user.email,
                    "user_alias": user.name,
                    "user_role": "internal_user",
                    "auto_create_key": False,
                },
            )
            # already provisioned = success; adopt proxy's id (one person, one proxy user)
            if response.status_code in (400, 409) and _is_duplicate(response.text):
                user.litellm_user_id = await _find_user_id(client, user.email) or user.id
                return user.litellm_user_id
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("litellm user provisioning failed for %s: %s", user.email, exc)
        return None

    litellm_id = data.get("user_id") or user.id
    user.litellm_user_id = litellm_id
    return litellm_id


async def provision_user(user: User) -> str | None:
    """Create LiteLLM user and key; mutates user; None if unconfigured/unreachable."""
    litellm_id = await ensure_user(user)
    if litellm_id is None:
        return None
    if user_key(user):
        # no second key on re-provision
        await sync_budget(user)
    else:
        await issue_key(user)
    return litellm_id


def user_key(user: User) -> str | None:
    """User's plaintext virtual key, or None."""
    if not user.litellm_key:
        return None
    return settings_store.decrypt_secret(user.litellm_key) or None


async def credentials_for(user: User) -> tuple[str, str]:
    """(base_url, key) for model calls; the application key when the person has none."""
    base, master = await settings_store.litellm_config()
    key = user_key(user)
    if key:
        return base, key
    log.info("no virtual key for %s — falling back to the application key", user.email)
    return base, master


async def issue_named_key(user: User, name: str) -> tuple[str, str] | None:
    """Mint an extra key: (plaintext, alias); proxy default per-key budget cleared."""
    if not await _configured():
        return None
    alias = f"KloudChat:user:{user.email}:{uuid.uuid4().hex[:8]}"
    try:
        async with await _client() as client:
            team = await _team_id(client)
            response = await client.post(
                "/key/generate",
                json={
                    "user_id": user.litellm_user_id or user.id,
                    "key_alias": alias,
                    "models": list(user.allowed_models or []),
                    **({"team_id": team} if team else {}),
                    "metadata": {"kchat_user_id": user.id, "email": user.email, "kind": "user"},
                },
            )
            response.raise_for_status()
            key = response.json().get("key")
            if key:
                response = await client.post("/key/update", json={"key": key, "max_budget": None})
                response.raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("user key issuance failed for %s: %s", user.email, exc)
        return None
    return (key, alias) if key else None


_STT_KEY_ALIAS = "KloudChat:service:stt"
_stt_lock = asyncio.Lock()
#: seconds between checks that the kept transcription key still works
_STT_CHECK_EVERY = 600.0
_stt_checked: dict[str, float] = {}


async def _gateway_fingerprint() -> str:
    """Which gateway and application key are in force: a key minted under others is dropped."""
    base, key = await settings_store.litellm_config()
    raw = "\n".join((base.rstrip("/"), key, await settings_store.kloudllm_base()))
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


async def _key_alive(client: httpx.AsyncClient, secret: str) -> bool:
    """False only when the gateway says the key is gone (401/403/404); unreachable counts as
    alive, so a blip never mints a second key."""
    try:
        response = await client.get("/key/info", params={"key": secret})
    except httpx.HTTPError:
        return True
    return response.status_code not in (401, 403, 404)


async def stt_key(*, refused: bool = False) -> str | None:
    """A key limited to `settings.stt_model`, for a connector process that transcribes (the
    YouTube connector): minted once with the application key and kept encrypted in settings.
    Minted again when the gateway, its address or the application key changed, when the gateway
    no longer knows it, or when the caller saw it refused (`refused`, after a 401)."""
    if not await _configured():
        return None
    fingerprint = await _gateway_fingerprint()
    values = await settings_store.all_values()
    found = (values.get(settings_store.LITELLM_STT_KEY) or "").strip()
    now = time.monotonic()
    if (found and not refused
            and values.get(settings_store.LITELLM_STT_KEY_FOR) == fingerprint
            and _stt_checked.get(found, 0.0) > now):
        return found
    async with _stt_lock:
        values = await settings_store.all_values(force=True)
        found = (values.get(settings_store.LITELLM_STT_KEY) or "").strip()
        current = values.get(settings_store.LITELLM_STT_KEY_FOR) == fingerprint
        try:
            async with await _client() as client:
                if found and current and not refused and await _key_alive(client, found):
                    _stt_checked[found] = now + _STT_CHECK_EVERY
                    return found
                team = await _team_id(client)
                response = await client.post(
                    "/key/generate",
                    json={"key_alias": f"{_STT_KEY_ALIAS}:{uuid.uuid4().hex[:8]}",
                          "models": [settings.stt_model],
                          **({"team_id": team} if team else {}),
                          "metadata": {"kind": "service", "purpose": "stt"}},
                )
                response.raise_for_status()
                key = str(response.json().get("key") or "")
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("transcription key issuance failed: %s", exc)
            return None
        if not key:
            return None
        from app.core.db import SessionLocal

        async with SessionLocal() as db:
            await settings_store.put(db, settings_store.LITELLM_STT_KEY, key, "system")
            await settings_store.put(db, settings_store.LITELLM_STT_KEY_FOR, fingerprint,
                                     "system")
            await db.commit()
        _stt_checked.clear()
        _stt_checked[key] = now + _STT_CHECK_EVERY
        if found and found != key and current:
            # the old one, refused or unknown here, goes too
            await delete_key(found)
        return key


#: application key fingerprint → its KloudLLM team id ("" = none)
_teams: dict[str, str] = {}


async def _team_id(client: httpx.AsyncClient) -> str:
    """The team per-person keys join, so the application's budget and limits (`app create
    --budget/--rpm`) cover them: the `litellm.team_id` setting, else the application key's own
    team (its `/key/info`); "" when it has none or the gateway cannot say."""
    values = await settings_store.all_values()
    if chosen := (values.get(settings_store.LITELLM_TEAM_ID) or "").strip():
        return chosen
    fingerprint = await _gateway_fingerprint()
    if fingerprint in _teams:
        return _teams[fingerprint]
    try:
        response = await client.get("/key/info")
        response.raise_for_status()
        info = (response.json() or {}).get("info") or {}
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        log.info("application key's team unread: %s", exc)
        return ""
    team = str(info.get("team_id") or "") if isinstance(info, dict) else ""
    _teams[fingerprint] = team
    return team


def forget_team() -> None:
    """Drop the remembered team (settings changed; tests)."""
    _teams.clear()


async def delete_key(secret: str) -> bool:
    """Retire one key by value."""
    if not secret or not await _configured():
        return False
    try:
        async with await _client() as client:
            response = await client.post("/key/delete", json={"keys": [secret]})
            # already gone at the gateway: nothing left to retire
            if response.status_code != 404:
                response.raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("key deletion failed: %s", exc)
        return False
    return True


async def retire_key(secret: str) -> bool:
    """`delete_key`; False only when a configured gateway may still accept the key."""
    return await delete_key(secret) or not await _configured()


async def sync_allowed_models(user: User, secrets: list[str]) -> bool:
    """Push the model allowlist onto every key; False when a push may still land later. A key
    the gateway refuses by itself (unknown, deleted) is skipped."""
    if not await _configured():
        return False
    models = list(user.allowed_models or [])
    keys = [k for k in [user_key(user), *secrets] if k]
    ok = True
    try:
        async with await _client() as client:
            for key in keys:
                response = await client.post("/key/update", json={"key": key, "models": models})
                if response.status_code in (400, 404, 422):
                    log.warning("model allowlist: the gateway refused a key of %s (%s)",
                                user.email, response.status_code)
                    continue
                response.raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("model allowlist sync failed for %s: %s", user.email, exc)
        ok = False
    return ok


async def resync_allowlists_once(session_factory) -> bool:
    """Push every account's allowlist onto its keys once: keys minted before the rename may
    still allow only `strict-local/<id>`, which KloudLLM no longer serves. Done when every push
    landed; the gateway down → retried at the next start."""
    from sqlmodel import col, select

    from app.models.user import ApiKey

    async with session_factory() as db:
        if (await settings_store.stored(db)).get(
                settings_store.LITELLM_ALLOWLISTS_RESYNCED) == "1":
            return True
        if not await _configured():
            return False
        users = [u for u in (await db.exec(select(User))).all() if u.allowed_models]
        keys = (await db.exec(select(ApiKey).where(
            col(ApiKey.user_id).in_([u.id for u in users]),
            col(ApiKey.revoked_at).is_(None)))).all() if users else []
        held: dict[str, list[str]] = {}
        for key in keys:
            if secret := settings_store.decrypt_secret(key.secret):
                held.setdefault(key.user_id, []).append(secret)
        for user in users:
            if (user_key(user) or held.get(user.id)) and not await sync_allowed_models(
                    user, held.get(user.id, [])):
                # gateway down: no use trying the rest now
                return False
        await settings_store.put(db, settings_store.LITELLM_ALLOWLISTS_RESYNCED, "1", "system")
        await db.commit()
    return True


async def issue_key(user: User) -> str | None:
    """Mint and store (encrypted) a key; plaintext or None."""
    if not await _configured():
        return None

    alias = f"KloudChat:{user.email}"
    for attempt in range(2):
        try:
            async with await _client() as client:
                team = await _team_id(client)
                response = await client.post(
                    "/key/generate",
                    json={
                        "user_id": user.litellm_user_id or user.id,
                        "key_alias": alias,
                        # the application's team: its budget and limits cover this key too
                        **({"team_id": team} if team else {}),
                        # empty = everything the proxy serves
                        "models": list(user.allowed_models or []),
                        "metadata": {"kchat_user_id": user.id, "email": user.email},
                    },
                )
                # leftover alias from a failed rotation would block the account
                if response.status_code >= 400 and _is_duplicate(response.text):
                    if attempt == 0:
                        alias = f"KloudChat:{user.email}#{uuid.uuid4().hex[:6]}"
                        continue
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("litellm key issuance failed for %s: %s", user.email, exc)
            return None
        break
    else:
        return None

    key = data.get("key")
    if not key:
        log.warning("litellm returned no key for %s", user.email)
        return None

    user.litellm_key = settings_store.encrypt_secret(key)
    user.litellm_key_preview = settings_store.preview(key)
    user.litellm_key_issued_at = utcnow()
    # else inherits the proxy default budget
    await sync_budget(user)
    return key


def budget_usd(monthly_credits: int) -> float:
    """Proxy ceiling: headroom applied, rounded up to the cent."""
    usd = monthly_credits / settings.credits_per_usd * (1 + settings.litellm_budget_headroom)
    return math.ceil(usd * 100) / 100


def _next_month(now: datetime) -> datetime:
    return (now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            + timedelta(days=32)).replace(day=1)


async def _membership(client: httpx.AsyncClient, team: str, user_id: str) -> dict | None:
    """The person's membership of the application's team, budget included."""
    response = await client.get("/team/info", params={"team_id": team})
    response.raise_for_status()
    rows = (response.json() or {}).get("team_memberships") or []
    return next((r for r in rows if isinstance(r, dict) and r.get("user_id") == user_id), None)


async def _member_budget(
    client: httpx.AsyncClient, team: str, user_id: str, limit: float
) -> None:
    """The person's monthly ceiling within the application's team."""
    held = await _membership(client, team, user_id)
    if held is None or not held.get("budget_id"):
        # joins with a budget of its own; LiteLLM gives it no reset, set below
        response = await client.post("/team/member_add", json={
            "team_id": team, "member": {"user_id": user_id, "role": "user"},
            "max_budget_in_team": limit})
        if response.is_error:
            response = await client.post("/team/member_update", json={
                "team_id": team, "user_id": user_id, "max_budget_in_team": limit})
        response.raise_for_status()
        held = await _membership(client, team, user_id)
    budget = (held or {}).get("budget_id")
    if not budget:
        raise ValueError("no budget on the team membership")
    # the update sets the reset date only as given
    response = await client.post("/budget/update", json={
        "budget_id": budget, "max_budget": limit, "budget_duration": _BUDGET_DURATION,
        "budget_reset_at": _next_month(datetime.now(UTC)).isoformat()})
    response.raise_for_status()


async def sync_budget(user: User) -> bool:
    """Mirror the allowance as one ceiling per person; key budgets cleared (all are enforced)."""
    if not await _configured():
        return False

    limit = budget_usd(user.monthly_credits)
    ok = True
    try:
        async with await _client() as client:
            if user.litellm_user_id:
                # ceiling first: no unlimited window
                response = await client.post(
                    "/user/update",
                    json={
                        "user_id": user.litellm_user_id,
                        "max_budget": limit,
                        "budget_duration": _BUDGET_DURATION,
                    },
                )
                response.raise_for_status()
                # LiteLLM skips the user ceiling on a team's key: the team membership holds it
                if team := await _team_id(client):
                    await _member_budget(client, team, user.litellm_user_id, limit)
            # from the proxy: forgotten keys still spend
            for token in await _user_key_tokens(client, user):
                response = await client.post("/key/update", json={"key": token, "max_budget": None})
                response.raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("litellm budget sync failed for %s: %s", user.email, exc)
        ok = False
    return ok


async def revoke_key(user: User) -> bool:
    """Delete the key on the proxy; cleared locally regardless."""
    key = user_key(user)
    user.litellm_key = None
    user.litellm_key_preview = None
    user.litellm_key_issued_at = None
    if not key or not await _configured():
        return False
    try:
        async with await _client() as client:
            response = await client.post("/key/delete", json={"keys": [key]})
            response.raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("litellm key deletion failed for %s: %s", user.email, exc)
        return False
    return True


async def set_key_blocked(user: User, blocked: bool, secrets: Iterable[str] = ()) -> bool:
    """Suspend or restore the account's key and the `secrets` it issued; False when any failed."""
    keys = [k for k in (user_key(user), *secrets) if k]
    if not keys or not await _configured():
        return False
    verb = "block" if blocked else "unblock"
    done = True
    try:
        async with await _client() as client:
            for key in keys:
                response = await client.post(f"/key/{verb}", json={"key": key})
                if response.status_code == 404:
                    continue
                if response.is_error:
                    log.warning("litellm key %s refused for %s: %s", verb, user.email,
                                response.status_code)
                    done = False
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("litellm key %s failed for %s: %s", verb, user.email, exc)
        return False
    return done


async def ensure_key(user: User) -> str | None:
    """Key for user, provisioning first (unknown user_id → unattributed spend)."""
    if not user.litellm_user_id:
        await ensure_user(user)
    return user_key(user) or await issue_key(user)


async def _find_user_id(client: httpx.AsyncClient, email: str) -> str | None:
    """Proxy id for email, if known."""
    try:
        response = await client.get("/user/list", params={"user_email": email, "page_size": 2})
        response.raise_for_status()
        users = response.json().get("users") or []
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        log.warning("litellm user lookup failed for %s: %s", email, exc)
        return None
    return users[0].get("user_id") if users else None


async def _user_key_tokens(client: httpx.AsyncClient, user: User) -> list[str]:
    """Hashed tokens of every account key (/key/update accepts hashes)."""
    if not user.litellm_user_id:
        return []
    try:
        response = await client.get("/user/info", params={"user_id": user.litellm_user_id})
        response.raise_for_status()
        keys = response.json().get("keys") or []
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        log.warning("litellm key listing failed for %s: %s", user.email, exc)
        return []
    return [t for k in keys if (t := k.get("token"))]


def _is_duplicate(body: str) -> bool:
    lowered = body.lower()
    return any(s in lowered for s in ("already exists", "duplicate", "unique"))


async def key_spend(secret: str) -> dict[str, float] | None:
    """Spend and budget for one key, or None."""
    if not await _configured():
        return None
    try:
        async with await _client() as client:
            response = await client.get("/key/info", params={"key": secret})
            response.raise_for_status()
            info = (response.json() or {}).get("info") or {}
    except (httpx.HTTPError, ValueError) as exc:
        log.info("key spend unreadable: %s", exc)
        return None
    return {
        "spend": float(info.get("spend") or 0.0),
        "maxBudget": float(info.get("max_budget") or 0.0),
    }


async def health(quick: bool = False) -> bool:
    """Liveness probe; quick = shorter timeout."""
    if not await _configured():
        return False
    base, key = await settings_store.litellm_config()
    timeout = settings.litellm_probe_timeout_sec if quick else settings.litellm_timeout_sec
    try:
        async with httpx.AsyncClient(
            base_url=base.rstrip("/"),
            headers={"Authorization": f"Bearer {key}"},
            timeout=timeout,
        ) as client:
            response = await client.get("/health/liveliness")
            return response.is_success
    except httpx.HTTPError:
        return False


async def manages_users() -> bool | None:
    """Whether the application key may create people's users and keys (`app create --admin`):
    a plain app key is refused `/user/*`. None when the gateway gave no clear answer."""
    if not await _configured():
        return None
    try:
        async with await _client() as client:
            response = await client.get("/user/list", params={"page": 1, "page_size": 1})
    except httpx.HTTPError:
        return None
    if response.status_code in (401, 403):
        return False
    return True if response.is_success else None


async def model_info() -> list[dict]:
    """Raw /model/info rows (shaped in services/models.py)."""
    if not await _configured():
        raise LiteLLMError("litellm_not_configured")
    try:
        async with await _client() as client:
            response = await client.get("/model/info")
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LiteLLMError(f"model_info_failed: {exc}") from exc
    return payload.get("data", [])
