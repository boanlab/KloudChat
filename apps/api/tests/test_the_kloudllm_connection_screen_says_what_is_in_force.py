"""The admin's KloudLLM connection: where the address in force comes from, and a test that
says when the application key cannot make per-person users and keys."""

from __future__ import annotations

from app.routers import admin


async def test_the_environment_address_is_named_when_it_wins(monkeypatch):
    async def gateway():
        return "https://kloudllm.example"

    monkeypatch.setattr(admin.settings_store, "kloudllm_base", gateway)
    monkeypatch.setattr(admin.settings, "litellm_base_url", "http://litellm:4000")
    assert await admin._base_url_source("") == "environment"
    assert await admin._base_url_source("http://saved") == "database"
    monkeypatch.setattr(admin.settings, "litellm_base_url", "")
    assert await admin._base_url_source("") == "backend"


async def test_the_connection_test_names_a_key_without_admin(monkeypatch):
    async def up(quick=False):
        return True

    async def listing():
        return [{"model_name": "local/x"}]

    answers = iter([False, True, None])

    async def manages():
        return next(answers)

    monkeypatch.setattr(admin.litellm_service, "health", up)
    monkeypatch.setattr(admin.litellm_service, "model_info", listing)
    monkeypatch.setattr(admin.litellm_service, "manages_users", manages)
    plain = await admin.test_settings(None)
    assert plain["ok"] is False and "--admin" in plain["detail"]
    assert (await admin.test_settings(None)) == {"ok": True, "models": 1}
    # No clear answer from the gateway is no refusal.
    assert (await admin.test_settings(None))["ok"] is True
