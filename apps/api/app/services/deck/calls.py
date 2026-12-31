"""Model calls of the deck writer."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx

from app.core.config import settings
from app.services import (
    hangul,
    model_retry,
    ratelimit,
    saturation,
    settings_store,
    thinking,
    usage_fields,
)
from app.services.deck.common import log

#: 429 backoff (s) without a reset hint; ~70 s total, past a TPM window.
_BACKOFF = (2.0, 6.0, 12.0, 20.0, 30.0)


async def _complete(
    model: str,
    messages: list[dict[str, str]],
    api_key: str,
    max_tokens: int,
) -> tuple[str, dict]:
    """One non-streaming call → `(text, usage)`; retries 429, and a dropped connection once."""
    return await model_retry.once_more(
        lambda: _complete_once(model, messages, api_key, max_tokens), "deck call")


async def _complete_once(
    model: str,
    messages: list[dict[str, str]],
    api_key: str,
    max_tokens: int,
) -> tuple[str, dict]:
    base, _ = await settings_store.litellm_config()
    async with saturation.client(
        base_url=base.rstrip("/"),
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=httpx.Timeout(settings.chat_timeout_sec, connect=10.0),
    ) as client:
        for attempt in range(len(_BACKOFF) + 1):
            response = await client.post(
                "/v1/chat/completions",
                json={
                    "model": model,
                    "messages": messages,
                    "max_tokens": thinking.writer_room(model, max_tokens),
                    # off where allowed; `thinking.switch` learns where not
                    **thinking.writer_switch(model),
                },
            )
            if thinking.refused(model, response):
                response = await client.post(
                    "/v1/chat/completions",
                    json={
                        "model": model, "messages": messages,
                        "max_tokens": thinking.writer_room(model, max_tokens),
                        **thinking.writer_switch(model),
                    },
                )
            if response.status_code != 429 or attempt == len(_BACKOFF) \
                    or saturation.waited(response):
                # a saturated model already waited for by the transport is not asked again
                break
            # TPM 429 names its reset time
            delay = ratelimit.retry_delay(response.text, dict(response.headers), _BACKOFF[attempt])
            log.info("deck call rate limited, retrying in %.0fs", delay)
            await asyncio.sleep(delay)
        response.raise_for_status()
        payload = response.json()

    # reasoning may eat the whole budget (`services/thinking.py`)
    if bigger := thinking.starved(payload, max_tokens):
        log.info("%s: answer starved by reasoning, re-asking with %s tokens", model, bigger)
        async with saturation.client(
            base_url=base.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(settings.chat_timeout_sec, connect=10.0),
        ) as client:
            again = await client.post(
                "/v1/chat/completions",
                json={
                    "model": model,
                    "messages": messages,
                    "max_tokens": bigger,
                    **thinking.writer_switch(model),
                },
            )
            if again.status_code >= 400:
                # gateway rejects `reasoning`: retry with ceiling only
                again = await client.post(
                    "/v1/chat/completions",
                    json={"model": model, "messages": messages, "max_tokens": bigger},
                )
        if again.status_code == 200:
            retried = again.json()
            spent = retried.get("usage") or {}
            first = payload.get("usage") or {}
            # both calls charged and counted
            payload = retried
            payload["usage"] = usage_fields.merged_raw(first, spent)

    text = (payload["choices"][0]["message"]["content"] or "").strip()
    if thinking.turn_fields(model):
        # reasoning on for this turn: a template that inlines its thinking keeps it out
        text = thinking.THINK_BLOCK.sub("", text).strip()
    raw = payload.get("usage") or {}
    return text, usage_fields.spent(raw)


def _json_object(text: str) -> dict[str, Any]:
    """First JSON object or `{}`, strings read back to Hangul (on parsed values, not raw JSON)."""
    match = re.search(r"\{.*\}", text, re.S)
    block = match.group(0) if match else text[text.find("{") :] if "{" in text else ""
    if not block:
        return {}
    try:
        data = json.loads(block)
    except json.JSONDecodeError:
        data = _repair_json(block)
    return _read_back_values(data) if isinstance(data, dict) else {}


def _repair_json(block: str) -> Any:
    """Truncated object closed after its last complete value; `None` when hopeless."""
    for end in range(len(block), 0, -1):
        head = block[:end].rstrip().rstrip(",")
        if not head.endswith(("]", "}", '"')) and not re.search(r"\d$", head):
            continue
        depth: list[str] = []
        quoted = False
        escaped = False
        for ch in head:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quoted = not quoted
            elif not quoted and ch in "[{":
                depth.append("]" if ch == "[" else "}")
            elif not quoted and ch in "]}":
                if depth:
                    depth.pop()
        if quoted:
            continue
        try:
            return json.loads(head + "".join(reversed(depth)))
        except json.JSONDecodeError:
            continue
    return None


def _rows_from_text(text: str) -> list[list[str]]:
    """Markdown pipe table from a reply without `rows`."""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            rows.append(cells)
    return rows


def _read_back_values(value: Any) -> Any:
    """Same structure with strings read back to Hangul."""
    if isinstance(value, str):
        return hangul.tidy_spacing(hangul.read_back(value)[0])
    if isinstance(value, list):
        return [_read_back_values(item) for item in value]
    if isinstance(value, dict):
        return {key: _read_back_values(item) for key, item in value.items()}
    return value
