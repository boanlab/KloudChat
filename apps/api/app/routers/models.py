"""Model catalogue and the caller's credit balance. Active accounts only."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.deps import AdminUser, CurrentUser
from app.services import models as model_service

router = APIRouter(tags=["models"])


async def _catalogue_for_user(user: CurrentUser, *, force: bool = False):
    """The catalogue as the account's allowlist leaves it."""
    catalogue = (
        await model_service.list_models(force=True) if force else await model_service.list_models()
    )
    allowed = set(user.allowed_models or [])
    return {**catalogue,
            "models": [m for m in catalogue["models"] if not allowed or m["id"] in allowed]}


@router.get("/models")
async def list_models(user: CurrentUser):
    """Allowlist-filtered catalogue (proxy enforces; this trims the picker)."""
    return await _catalogue_for_user(user)


@router.post("/models/refresh")
async def refresh_models(admin: AdminUser):
    """Drops the catalogue cache and re-reads LiteLLM."""
    model_service.invalidate_cache()
    return await _catalogue_for_user(admin, force=True)


@router.get("/credits")
async def credits(user: CurrentUser):
    return {
        "monthlyCredits": user.monthly_credits,
        "creditsUsed": user.credits_used,
        "creditsRemaining": user.credits_remaining,
        "cycleResetsAt": user.cycle_resets_at,
    }
