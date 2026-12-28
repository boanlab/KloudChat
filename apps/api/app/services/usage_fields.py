"""Token counts read from a provider's `usage` object, cached prompt tokens included.

Cached-part names differ: OpenAI-style `prompt_tokens_details.cached_tokens`, DeepSeek
`prompt_cache_hit_tokens`, Anthropic via LiteLLM `cache_read_input_tokens`. Cached tokens are part
of `prompt_tokens`. `cachedInputTokens` is kept only when non-zero."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

CACHED = "cachedInputTokens"


#: helper calls of the running request, `(model id, spent)`, for whoever bills them
_TALLY: ContextVar[list[tuple[str, dict[str, int]]] | None] = ContextVar("helper_tally",
                                                                        default=None)


def open_tally() -> list[tuple[str, dict[str, int]]]:
    """Starts noting helper calls (`note`)."""
    tally: list[tuple[str, dict[str, int]]] = []
    _TALLY.set(tally)
    return tally


def note(model: str, spent: dict[str, int]) -> None:
    """One helper call's tokens, kept when a tally is open."""
    if (tally := _TALLY.get()) is not None:
        tally.append((model, dict(spent)))


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def cached_tokens(raw: dict[str, Any] | None) -> int:
    """Cached prompt tokens in one `usage` object, 0 when the provider reports none."""
    if not isinstance(raw, dict):
        return 0
    details = raw.get("prompt_tokens_details")
    nested = _int(details.get("cached_tokens")) if isinstance(details, dict) else 0
    return max(nested, _int(raw.get("prompt_cache_hit_tokens")),
               _int(raw.get("cache_read_input_tokens")))


def spent(raw: dict[str, Any] | None) -> dict[str, int]:
    """`usage` object → `{"inputTokens", "outputTokens"[, "cachedInputTokens"]}`."""
    raw = raw if isinstance(raw, dict) else {}
    out = {"inputTokens": _int(raw.get("prompt_tokens")),
           "outputTokens": _int(raw.get("completion_tokens"))}
    if cached := cached_tokens(raw):
        out[CACHED] = cached
    return out


def add_cached(total: dict[str, Any], part: dict[str, Any] | None, key: str = CACHED) -> None:
    """Adds `part`'s cached prompt tokens into `total[key]` (nothing when there are none)."""
    if isinstance(part, dict) and (cached := _int(part.get(CACHED))):
        total[key] = _int(total.get(key)) + cached


def merged_raw(first: dict[str, Any] | None, again: dict[str, Any] | None) -> dict[str, Any]:
    """Two calls' `usage` objects as one (a re-asked call is charged and counted with the
    first), cached tokens kept."""
    first = first if isinstance(first, dict) else {}
    again = again if isinstance(again, dict) else {}
    out: dict[str, Any] = {
        "prompt_tokens": _int(first.get("prompt_tokens")) + _int(again.get("prompt_tokens")),
        "completion_tokens": (_int(first.get("completion_tokens"))
                              + _int(again.get("completion_tokens"))),
    }
    if cached := cached_tokens(first) + cached_tokens(again):
        out["prompt_tokens_details"] = {"cached_tokens": cached}
    return out
