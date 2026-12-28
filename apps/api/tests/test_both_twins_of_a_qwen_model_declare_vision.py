"""A Qwen3.8 `local/` model takes pictures with or without an OpenRouter twin; what is sent is
still the privacy guard's decision (`reads_pictures`): a `local/` model reads attached pictures
whether or not it has a twin; a turn carrying them is then kept off the twin."""

from __future__ import annotations

import pytest

from app.services import models
from app.services.workspace_context import reads_pictures


def _entry(model_id: str, *, twin: str | None = None) -> dict:
    return {
        "model_name": model_id,
        "model_info": {
            "mode": "chat",
            "litellm_provider": "hosted_vllm",
            "supports_function_calling": True,
            "max_input_tokens": 131072,
            **({"kloudllm_openrouter_twin": twin} if twin else {}),
        },
    }


@pytest.mark.parametrize("name", ["qwen3.8-27b", "qwen3.8-flash"])
def test_a_local_model_declares_vision_with_or_without_a_twin(name: str) -> None:
    twinned = models._shape(_entry(f"local/{name}", twin=f"qwen/{name}"))
    alone = models._shape(_entry(f"local/{name}"))
    assert twinned is not None and alone is not None
    assert twinned["supportsVision"] is True and alone["supportsVision"] is True


def test_a_model_that_does_not_declare_vision_still_does_not() -> None:
    coder = models._shape(_entry("local/qwen3-coder-next"))
    assert coder is not None and coder["supportsVision"] is False


def test_a_local_model_is_sent_the_attached_pictures_with_or_without_a_twin() -> None:
    twinned = models._shape(_entry("local/qwen3.8-flash", twin="qwen/qwen3.8-flash"))
    alone = models._shape(_entry("local/qwen3.8-27b"))
    assert twinned is not None and alone is not None
    assert reads_pictures(twinned)
    assert reads_pictures(models.local_only_view(twinned))
    assert reads_pictures(alone)
