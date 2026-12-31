"""Titles and memory run on an internal helper model, never an outside one."""

from __future__ import annotations

import time

import pytest

from app.routers import sessions
from app.services import helper_models, settings_store
from app.services import models as model_service


def _seed(catalogue_ids: list[str]) -> dict:
    previous = dict(model_service._CACHE)
    model_service._CACHE.update(
        at=time.monotonic(),
        value={
            "models": [{"id": model_id, "kinds": ["chat"]} for model_id in catalogue_ids],
            "litellmAvailable": True,
            "defaultChatModel": "",
        },
    )
    return previous


async def _choose(monkeypatch, catalogue_ids, *, strict, writer_id):
    async def stored(force: bool = False):
        return {}

    monkeypatch.setattr(settings_store, "all_values", stored)
    previous = _seed(catalogue_ids)
    try:
        return await sessions.model_choice._enrichment_model(
            {"id": writer_id, "kinds": ["chat"]}, strict_local=strict, disable_fallbacks=False)
    finally:
        model_service._CACHE.update(previous)


def test_helpers_are_the_internal_defaults_first_and_never_outside():
    roles = settings_store.model_roles_from({
        "models.chat": "deepseek/deepseek-v4.1-flash", "models.report": "local/qwen3.8-27b",
        "models.slides": ""})
    assert helper_models.ranked(roles) == ["local/qwen3.8-27b", "local/qwen3.8-flash"]


@pytest.mark.asyncio
async def test_titles_use_the_internal_chat_default(monkeypatch):
    chosen = await _choose(
        monkeypatch, ["local/qwen3.8-flash", "local/qwen3.8-27b"],
        strict=False, writer_id="deepseek/deepseek-v4.1-flash")
    assert chosen["id"] == "local/qwen3.8-flash"


@pytest.mark.asyncio
async def test_a_strict_local_conversation_sees_its_helper_as_strict(monkeypatch):
    chosen = await _choose(
        monkeypatch, ["local/qwen3.8-flash", "local/qwen3.8-27b"],
        strict=True, writer_id="local/qwen3.8-27b")
    assert chosen["id"] == "local/qwen3.8-flash"


@pytest.mark.asyncio
async def test_a_pick_the_gateway_does_not_serve_moves_to_the_next(monkeypatch):
    chosen = await _choose(
        monkeypatch, ["local/qwen3.8-27b"], strict=True,
        writer_id="local/other")
    assert chosen["id"] == "local/qwen3.8-27b"


@pytest.mark.asyncio
async def test_nothing_served_leaves_the_writer(monkeypatch):
    chosen = await _choose(
        monkeypatch, [], strict=True, writer_id="local/other")
    assert chosen["id"] == "local/other"
