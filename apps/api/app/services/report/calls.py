"""Model calls of the report writer."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx

from app.core.config import settings
from app.services import (
    helper_models,
    ratelimit,
    saturation,
    settings_store,
    thinking,
    usage_fields,
)
from app.services.report.common import log

#: 429 backoff without reset time; ~70 s covers a TPM window
_BACKOFF = (2.0, 6.0, 12.0, 20.0, 30.0)


def _json_object_of(text: str) -> dict[str, Any]:
    block = text[text.find("{") : text.rfind("}") + 1] if "{" in (text or "") else ""
    try:
        data = json.loads(block)
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


_MOST_TOKENS = 16000


def _tiebreak_model(model: str) -> str:
    """Self-hosted model for tie-breaking."""
    return next(iter(helper_models.ranked()), model)


async def _complete(
    model: str,
    messages: list[dict[str, str]],
    api_key: str,
    max_tokens: int,
) -> tuple[str, dict]:
    """Non-streaming call returning `(text, usage)`; retries 429."""
    base, _ = await settings_store.litellm_config()
    async with saturation.client(
        base_url=base.rstrip("/"),
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=httpx.Timeout(settings.chat_timeout_sec, connect=10.0),
    ) as client:
        transient_retried = False
        for attempt in range(len(_BACKOFF) + 1):
            try:
                response = await client.post(
                    "/v1/chat/completions",
                    json={
                        "model": model,
                        "messages": messages,
                        "max_tokens": thinking.writer_room(model, max_tokens),
                        # thinking off where allowed (`thinking.switch`)
                        **thinking.writer_switch(model),
                    },
                )
            except httpx.TimeoutException:
                # transient timeout: one retry
                if transient_retried or attempt == len(_BACKOFF):
                    raise
                transient_retried = True
                log.info("report call timed out, retrying once")
                await asyncio.sleep(3)
                continue
            if (
                response.status_code in (502, 503, 504)
                and not transient_retried
                and attempt < len(_BACKOFF)
            ):
                transient_retried = True
                log.info("report call got %s, retrying once", response.status_code)
                await asyncio.sleep(5)
                continue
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
            log.info("report call rate limited, retrying in %.0fs", delay)
            await asyncio.sleep(delay)
        response.raise_for_status()
        payload = response.json()

    # reasoning model may exhaust the ceiling thinking; asked twice, the second time with
    # what the first re-ask thought on top
    asked = thinking.writer_room(model, max_tokens)
    for _ in range(2):
        bigger = min(thinking.starved(payload, asked), _MOST_TOKENS)
        if bigger <= asked:
            break
        asked = bigger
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
                # gateway rejecting `reasoning` refuses the whole call
                again = await client.post(
                    "/v1/chat/completions",
                    json={"model": model, "messages": messages, "max_tokens": bigger},
                )
        if again.status_code == 200:
            retried = again.json()
            spent = retried.get("usage") or {}
            first = payload.get("usage") or {}
            # both calls billed and counted
            payload = retried
            payload["usage"] = usage_fields.merged_raw(first, spent)

    # cut-off answer re-asked once with more room
    choice = (payload.get("choices") or [{}])[0]
    roomier = min(max_tokens * 2, _MOST_TOKENS)
    if (choice.get("finish_reason") == "length" and (choice.get("message") or {}).get("content")
            and roomier > max_tokens):
        log.info("%s: answer cut at %s tokens, re-asking with %s", model, max_tokens, roomier)
        async with saturation.client(
            base_url=base.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(settings.chat_timeout_sec, connect=10.0),
        ) as client:
            again = await client.post(
                "/v1/chat/completions",
                json={"model": model, "messages": messages, "max_tokens": roomier,
                      **thinking.writer_switch(model)},
            )
        if again.status_code == 200:
            first = payload.get("usage") or {}
            payload = again.json()
            spent = payload.get("usage") or {}
            payload["usage"] = usage_fields.merged_raw(first, spent)

    text = (payload["choices"][0]["message"]["content"] or "").strip()
    if thinking.turn_fields(model):
        # reasoning on for this turn: a template that inlines its thinking keeps it out
        text = thinking.THINK_BLOCK.sub("", text).strip()
    raw = payload.get("usage") or {}
    return text, usage_fields.spent(raw)


_THINK_BLOCK = re.compile(r"<think>[\s\S]*?</think>", re.I)


async def _complete_thinking(
    model: str,
    messages: list[dict[str, str]],
    api_key: str,
    max_tokens: int,
) -> tuple[str, dict]:
    """Thinking-on call for self-hosted models; no retries."""
    switch = thinking.template_switch_on(model)
    if not switch:
        raise ValueError(f"{model} has no thinking switch")
    base, _ = await settings_store.litellm_config()
    async with saturation.client(
        base_url=base.rstrip("/"),
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=httpx.Timeout(settings.chat_timeout_sec, connect=10.0),
    ) as client:
        response = await client.post(
            "/v1/chat/completions",
            json={"model": model, "messages": messages, "max_tokens": max_tokens, **switch},
        )
        response.raise_for_status()
        payload = response.json()
    message = (payload.get("choices") or [{}])[0].get("message") or {}
    text = _THINK_BLOCK.sub("", message.get("content") or "").strip()
    raw = payload.get("usage") or {}
    return text, usage_fields.spent(raw)
