"""Model calls of the checks."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

Complete = Callable[..., Any]

#: thinking settle-read time cap (seconds) and token budget
DELIBERATE_SEC = 360.0
DELIBERATE_TOKENS = 12000


def _failure(exc: Exception) -> str:
    """Pre-pass failure reason, user-facing."""
    if isinstance(exc, KeyError):
        return f"값 {exc} 없음"
    if isinstance(exc, (ValueError, ArithmeticError, TypeError)) and str(exc):
        return str(exc)[:120]
    return type(exc).__name__


def _json(text: str) -> dict:
    start, end = (text or "").find("{"), (text or "").rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
