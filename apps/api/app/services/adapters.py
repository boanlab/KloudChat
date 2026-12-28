"""Model facts missing from LiteLLM `/model/info`."""

from __future__ import annotations

from typing import Any

# keyed on `model_name`, merged over `/model/info`
MODEL_OVERRIDES: dict[str, dict[str, Any]] = {
    # What is sent is decided by `workspace_context.reads_pictures`: the privacy guard cannot
    # inspect images, so an attached picture goes only to a `local/` model, never its twin.
    "local/qwen3.8-27b": {"supports_vision": True},
    "local/qwen3.8-flash": {"supports_vision": True},
    # ids whose dots became dashes, or whose vendor writes the name with a hyphen
    "bytedance-seed/seedream-5-0-flash": {"label": "Seedream 5.0 Flash"},
    "openai/gpt-5.4-image-2": {"label": "GPT-5.4 Image 2"},
}

# own-hardware providers: zero price is real
FREE_PROVIDERS = {"hosted_vllm", "vllm", "local", "openai_like"}

# loopback/private ranges; dotless host = docker service
INTERNAL_HOST_PREFIXES = ("localhost", "127.", "10.", "192.168.", "172.", "host.docker.internal")


def is_internal_api_base(api_base: str | None) -> bool:
    if not api_base:
        return False
    host = api_base.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
    if not host:
        return False
    if host.startswith(INTERNAL_HOST_PREFIXES):
        return True
    return "." not in host
