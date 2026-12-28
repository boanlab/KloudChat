"""Recordings are only ever sent to the internal Whisper, in every configuration."""

from __future__ import annotations

import httpx
import pytest

from app.core.config import Settings
from app.services import transcribe

#: KloudLLM's LiteLLM, where the internal Whisper (`settings.stt_model`) is served
WHISPER = "https://llm.example/litellm"


class _Response:
    def __init__(self, status_code: int, body: dict) -> None:
        self.status_code = status_code
        self._body = body
        self.text = ""

    def json(self) -> dict:
        return self._body


@pytest.fixture
def outbound(monkeypatch):
    """Every HTTP request any client makes."""
    seen: list[str] = []
    answer = {"status": 200}

    class _Client:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        async def post(self, url, *_args, **_kwargs):
            seen.append(str(url))
            return _Response(answer["status"], {"text": "안녕하세요", "language": "ko"})

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    # A leftover setting from the removed outside-model fallback must change nothing.
    monkeypatch.setenv("STT_OR_MODEL", "openrouter/voxtral")
    return seen, answer


def _with_whisper(monkeypatch, url: str) -> None:
    """KloudLLM at `url` with KloudChat's key; "" is no gateway configured."""
    async def litellm_config() -> tuple[str, str]:
        return (url, "sk-app") if url else ("", "")

    monkeypatch.setattr(transcribe.settings_store, "litellm_config", litellm_config)
    _serving(monkeypatch, [transcribe.settings.stt_model] if url else [])


def _serving(monkeypatch, transcribers: list[str]) -> None:
    from app.services import models as model_service

    async def listed(force: bool = False):
        return {"models": [], "transcriptionModels": transcribers}

    monkeypatch.setattr(model_service, "list_models", listed)


def test_there_is_no_outside_model_setting(monkeypatch):
    monkeypatch.setenv("STT_OR_MODEL", "openrouter/voxtral")
    assert not hasattr(Settings(), "stt_or_model")
    assert "stt_or_model" not in Settings.model_fields
    assert not hasattr(transcribe, "_transcribe_via_openrouter")


async def test_with_whisper_only_whisper_is_called(monkeypatch, outbound):
    seen, _ = outbound
    _with_whisper(monkeypatch, WHISPER)

    assert await transcribe.available()
    assert await transcribe.transcribe(b"\x00" * 64, "회의.wav") == "안녕하세요"
    assert seen and all(url.startswith(f"{WHISPER}/v1/audio/transcriptions") for url in seen)


async def test_a_whisper_failure_sends_nothing_elsewhere(monkeypatch, outbound):
    seen, answer = outbound
    answer["status"] = 500
    _with_whisper(monkeypatch, WHISPER)

    with pytest.raises(transcribe.TranscribeError):
        await transcribe.transcribe(b"\x00" * 64, "회의.wav")
    assert seen and all(url.startswith(WHISPER) for url in seen)


async def test_without_whisper_nothing_is_sent_and_dictation_is_off(monkeypatch, outbound):
    seen, _ = outbound
    _with_whisper(monkeypatch, "")

    assert not await transcribe.available()
    with pytest.raises(transcribe.TranscribeError, match="Whisper"):
        await transcribe.transcribe(b"\x00" * 64, "회의.wav")
    assert seen == []


async def test_an_outside_transcription_model_is_never_called(monkeypatch, outbound):
    seen, _ = outbound
    _with_whisper(monkeypatch, WHISPER)
    monkeypatch.setattr(transcribe.settings, "stt_model", "openai/whisper-1")

    assert not await transcribe.available()
    with pytest.raises(transcribe.TranscribeError):
        await transcribe.transcribe(b"\x00" * 64, "회의.wav")
    assert seen == []


async def test_a_gateway_without_a_whisper_model_turns_dictation_off(monkeypatch):
    _with_whisper(monkeypatch, WHISPER)
    _serving(monkeypatch, ["local/another-whisper"])
    # The microphone would show and every recording would fail.
    assert not await transcribe.available()
