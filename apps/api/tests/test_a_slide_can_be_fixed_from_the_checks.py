"""`deck.rewrite.rewrite_slide` replaces a slide that failed to be written."""

from __future__ import annotations

import pytest
from patching import patch_package

from app.services import deck as deck_service


@pytest.mark.asyncio
async def test_retry_removes_the_old_failure_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """A successful retry removes the failure placeholder."""

    async def complete(*_args, **_kwargs):
        return '{"body":"이번에는 정상적으로 작성됐습니다.","notes":"발표 노트"}', {
            "inputTokens": 10,
            "outputTokens": 8,
        }

    patch_package(monkeypatch, deck_service, "_complete", complete)
    result, _ = await deck_service.rewrite.rewrite_slide(
        request="분기 실적 발표",
        slides=[
            {
                "id": "sl1",
                "layout": "bullets",
                "title": "핵심 성과",
                "bullets": [deck_service.facts.UNWRITTEN],
            }
        ],
        target_id="sl1",
        model="test-model",
        api_key="test-key",
    )

    assert result["body"] == "이번에는 정상적으로 작성됐습니다."
    assert "bullets" not in result
