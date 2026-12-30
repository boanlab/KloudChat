"""Reasoning effort as `/llm` callers see it: per-model levels, and no-reasoning asks made
answerable; and the composer's reasoning choice as request fields.

Levels come from LiteLLM `model_info` (`kloudllm_reasoning_*`, written from the OpenRouter catalogue
by KloudLLM's config generator).
"""

from __future__ import annotations

from typing import Any

from app.core.config import settings

#: The composer's reasoning choice (`SendMessage.reasoning`), per conversation: `auto` leaves the
#: deployment's setting; `fast` turns reasoning off (its lowest level where it cannot be off);
#: `deep` asks for the model's highest level.
AUTO = "auto"
FAST = "fast"
DEEP = "deep"
REASONING_MODES: tuple[str, ...] = (AUTO, FAST, DEEP)

#: Effort names from least to most; OpenRouter maps a name a model lacks to a near one.
ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def of(info: dict[str, Any]) -> dict[str, Any] | None:
    """`{efforts, default, mandatory}` for a model that takes an effort, else None."""
    efforts = info.get("kloudllm_reasoning_efforts")
    if not info.get("supports_reasoning") or not isinstance(efforts, list):
        return None
    named = [e for e in efforts if isinstance(e, str) and e in ORDER]
    if not named:
        return None
    default = info.get("kloudllm_reasoning_default")
    return {
        "efforts": sorted(named, key=ORDER.index),
        "default": default if isinstance(default, str) else None,
        "mandatory": bool(info.get("kloudllm_reasoning_mandatory")),
    }


def controllable(model_id: str, reasoning: dict[str, Any] | None) -> bool:
    """Whether this model's reasoning can be steered per turn (the composer's 빠르게/깊게):
    an external model with effort levels, or a self-hosted one with a thinking switch."""
    from app.services import thinking

    if model_id.startswith("local/"):
        return "deepseek" in model_id or thinking.thinks_by_default(model_id)
    return bool(reasoning and [e for e in reasoning.get("efforts") or [] if e != "none"])


def least(reasoning: dict[str, Any]) -> str:
    """The lowest effort above none the model takes."""
    above = [e for e in reasoning["efforts"] if e != "none"]
    return above[0] if above else "low"


def settle(body: dict[str, Any], reasoning: dict[str, Any] | None) -> bool:
    """Turn a no-reasoning ask into the least reasoning when the model cannot disable it (OpenRouter
    returns 400 otherwise).

    True when `body` changed. Covers chat completions (`reasoning_effort`, OpenRouter `reasoning`),
    the Responses API (`reasoning.effort`) and Anthropic messages (`thinking.type: disabled`)."""
    if not reasoning or not reasoning["mandatory"]:
        return False
    low = least(reasoning)
    changed = False
    if body.get("reasoning_effort") == "none":
        body["reasoning_effort"] = low
        changed = True
    asked = body.get("reasoning")
    if isinstance(asked, dict) and (asked.get("effort") == "none" or asked.get("enabled") is False):
        body["reasoning"] = {**{k: v for k, v in asked.items() if k != "enabled"}, "effort": low}
        changed = True
    thinking = body.get("thinking")
    if isinstance(thinking, dict) and thinking.get("type") == "disabled":
        # LiteLLM maps no "disabled" the model could keep, and its default may be the highest.
        body.pop("thinking")
        body["reasoning_effort"] = low
        changed = True
    return changed


def chip_fields(mode: str, model: dict[str, Any]) -> dict[str, Any]:
    """Request fields the chip asks of `model`; {} keeps the deployment's setting (`auto`, or a
    model whose reasoning cannot be steered)."""
    from app.services import thinking

    model_id = str(model.get("id") or "")
    levels = model.get("reasoning")
    if mode not in (FAST, DEEP) or not controllable(model_id, levels):
        return {}
    deep = mode == DEEP
    if model_id.startswith("local/"):
        if "deepseek" in model_id:
            return {"chat_template_kwargs": {"thinking": deep}}
        if not deep:
            return thinking.template_switch(model_id)
        fields = thinking.template_switch_on(model_id)
        if fields and settings.self_hosted_thinking_budget_high > 0:
            # vLLM caps the thinking at this many tokens, then closes it and answers
            fields["thinking_token_budget"] = settings.self_hosted_thinking_budget_high
        return fields
    offered = list((levels or {}).get("efforts") or [])
    if deep:
        return {"reasoning": {"effort": offered[-1] if offered else "high"}}
    if (levels or {}).get("mandatory") and offered:
        return {"reasoning": {"effort": offered[0]}}
    return thinking.switch(model_id)


def applied_effort(fields: dict[str, Any] | None) -> str:
    """What `fields` ask of the model, for the answer's line: a level (`high`, `low`, …),
    `on` (a self-hosted thinking switch), `none`, or `default` (nothing sent: the
    deployment's own setting)."""
    if not fields:
        return "default"
    asked = fields.get("reasoning")
    if isinstance(asked, dict):
        if asked.get("enabled") is False:
            return "none"
        if isinstance(asked.get("effort"), str):
            return asked["effort"]
    template = fields.get("chat_template_kwargs")
    if isinstance(template, dict):
        switch = template.get("enable_thinking", template.get("thinking"))
        if isinstance(switch, bool):
            return "on" if switch else "none"
    return "default"
