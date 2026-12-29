"""Self-hosted models for the work around a turn: titles, memory, the `run_code` writer,
tie-breaks, spoken rewrites and rescue writers. No setting of its own: the surfaces' default
models that run inside, then the built-in ones. Never an outside model, so a helper call
cannot carry conversation text out."""

from __future__ import annotations

from app.services import settings_store
from app.services.models import is_local

_FALLBACKS: tuple[str, ...] = ("local/qwen3.8-flash", "local/qwen3.8-27b")


def ranked(roles: settings_store.ModelRoles | None = None) -> list[str]:
    """Helper models, best first; without `roles`, the ones last read (sync callers)."""
    roles = roles or settings_store.cached_model_roles()
    wanted = (roles.chat, roles.report, roles.slides, *_FALLBACKS)
    return list(dict.fromkeys(model for model in wanted if is_local(model)))
