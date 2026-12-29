"""An API key reaches speech in the OpenAI shape, and only inside the deployment: the internal
Whisper for transcripts, strict-local speech models for reading aloud."""

from __future__ import annotations

import io
import wave
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import llm, llm_audio, speak
from app.services import audiogen

KEY = "sk-issued"

LOCAL_TTS = {
    "id": "local/qwen3-tts", "kinds": ["av"], "speechEndpoint": True,
    "dataBoundary": "self_hosted", "strictLocal": True, "voices": ["sohee", "vivian"],
    "creditCost": 0, "inputCreditCost": 0, "creditPerCall": 0,
}
OUTSIDE_TTS = {
    "id": "openai/gpt-4o-mini-tts", "kinds": ["av"], "speechEndpoint": True,
    "dataBoundary": "external", "strictLocal": False, "voices": ["alloy"],
    "creditCost": 5, "inputCreditCost": 5,
}


def _wav(frames: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(24_000)
        clip.writeframes(frames)
    return out.getvalue()


class FakeDb:
    def __init__(self, book: list) -> None:
        self.book = book

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def merge(self, value):
        return value

    def is_modified(self, _value) -> bool:
        return False

    def add(self, value) -> None:
        self.book.append(value)

    async def commit(self) -> None:
        pass


@pytest.fixture
def world(monkeypatch):
    user = SimpleNamespace(id="u1", allowed_models=[], credits_remaining=100)
    book: list = []
    calls: dict[str, list] = {"whisper": [], "speech": []}

    async def caller_of(secret, *, fresh=False):
        # the gateway is asked every time: a revoked key must stop at once
        assert fresh is True
        return user if secret == KEY else None

    async def available():
        return True

    async def transcribe(data, filename, language, prompt):
        calls["whisper"].append((data, language))
        if data == b"silence":
            raise llm_audio.transcribe_service.TranscribeError(
                "인식된 음성이 없습니다.", "no_speech")
        return "오늘 날씨 어때?", 3

    async def list_models():
        return {"models": [LOCAL_TTS, OUTSIDE_TTS], "defaultModelByKind": {}}

    async def ensure_key(_user):
        return None

    async def credentials_for(_user):
        return "http://litellm.invalid", "sk-account"

    async def generate(**kwargs):
        calls["speech"].append(kwargs)
        # each piece's sound is its own number, so the order of the joined clip shows
        return audiogen.GeneratedAudio(
            data=_wav(len(calls["speech"]).to_bytes(2, "little") * 4), mime="audio/wav",
            extension="wav", input_tokens=0, output_tokens=0, transcript="",
        )

    monkeypatch.setattr(llm_audio.llm_caller, "caller_of", caller_of)
    monkeypatch.setattr(llm_audio.transcribe_service, "available", available)
    monkeypatch.setattr(llm_audio.transcribe_service, "transcribe_with_duration", transcribe)
    monkeypatch.setattr(llm_audio.model_service, "list_models", list_models)
    monkeypatch.setattr(llm_audio.litellm_service, "ensure_key", ensure_key)
    monkeypatch.setattr(llm_audio.litellm_service, "credentials_for", credentials_for)
    monkeypatch.setattr(llm_audio.audiogen, "generate", generate)
    monkeypatch.setattr(llm_audio.audiogen, "duration_seconds", lambda _audio: 2)
    monkeypatch.setattr(llm_audio, "SessionLocal", lambda: FakeDb(book))
    speak._recent.clear()
    speak._inflight.clear()

    app = FastAPI()
    app.include_router(llm_audio.router)
    app.include_router(llm.router)
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {KEY}"
    return SimpleNamespace(client=client, calls=calls, book=book, user=user)


def _listen(client, model="whisper-1", **form):
    return client.post(
        "/llm/v1/audio/transcriptions",
        files={"file": ("a.wav", b"voice", "audio/wav")},
        data={"model": model, **form},
    )


@pytest.mark.parametrize(
    ("code", "status", "answered_code"),
    [("too_long", 413, "too_long"), ("no_sound", 400, "no_sound"), ("failed", 502, "stt_failed")],
)
def test_a_failed_transcription_answers_its_own_words(
    world, monkeypatch, code, status, answered_code
):
    async def refuse(*_args):
        raise llm_audio.transcribe_service.TranscribeError("inner detail", code)

    monkeypatch.setattr(llm_audio.transcribe_service, "transcribe_with_duration", refuse)
    answered = _listen(world.client)
    assert answered.status_code == status
    assert answered.json()["error"]["code"] == answered_code
    assert "inner detail" not in answered.text


def test_a_failed_reading_answers_its_own_words(world, monkeypatch):
    async def fail(**_kwargs):
        raise audiogen.AudioError("inner detail")

    monkeypatch.setattr(llm_audio.audiogen, "read_aloud", fail)
    answered = world.client.post(
        "/llm/v1/audio/speech", json={"model": "local/qwen3-tts", "input": "안녕하세요"}
    )
    assert answered.status_code == 502
    assert answered.json()["error"]["code"] == "tts_failed"
    assert "inner detail" not in answered.text


def test_a_recording_becomes_text_by_the_internal_whisper(world):
    answered = _listen(world.client, language="ko")
    assert answered.status_code == 200
    assert answered.json() == {"text": "오늘 날씨 어때?"}
    assert world.calls["whisper"] == [(b"voice", "ko")]
    # the seconds heard are written to the account's API usage, free
    (row,) = world.book
    assert (row.reason, row.surface, row.units, row.unit, row.delta) == (
        "api.transcribe", "api", 3, "seconds", 0,
    )
    assert _listen(world.client, response_format="text").text == "오늘 날씨 어때?"
    # the path without /v1, as the proxy takes it
    assert world.client.post(
        "/llm/audio/transcriptions", files={"file": ("a.wav", b"voice")}, data={"model": "whisper"}
    ).status_code == 200


def test_another_transcription_model_is_never_reached(world):
    answered = _listen(world.client, model="gpt-4o-transcribe")
    assert answered.status_code == 404
    assert answered.json()["error"]["code"] == "model_not_found"
    assert world.calls["whisper"] == []


def test_silence_is_an_empty_transcript(world):
    answered = world.client.post(
        "/llm/v1/audio/transcriptions",
        files={"file": ("a.wav", b"silence")}, data={"model": "whisper-1"},
    )
    assert answered.status_code == 200
    assert answered.json() == {"text": ""}


def test_text_is_read_aloud_by_a_strict_local_model(world):
    answered = world.client.post(
        "/llm/v1/audio/speech",
        json={"model": "local/qwen3-tts", "input": "안녕하세요.", "voice": "vivian"},
    )
    assert answered.status_code == 200
    assert answered.headers["content-type"] == "audio/wav"
    assert answered.content.startswith(b"RIFF")
    (sent,) = world.calls["speech"]
    assert (sent["model"], sent["prompt"], sent["voice"]) == (
        "local/qwen3-tts", "안녕하세요.", "vivian",
    )
    # the account's own gateway key, settled here: never the issued key the gateway reads back
    assert sent["api_key"] == "sk-account"
    (row,) = world.book
    assert (row.reason, row.surface, row.units, row.unit) == ("api.speech", "api", 2, "seconds")
    assert speak._inflight == {}


def test_a_long_text_is_read_in_pieces_of_whole_sentences_and_joined(world):
    sentences = [f"{i}번째 문장입니다. " for i in range(1, 41)]
    text = "".join(sentences).strip()
    answered = world.client.post(
        "/llm/v1/audio/speech", json={"model": "local/qwen3-tts", "input": text}
    )
    assert answered.status_code == 200
    sent = [c["prompt"] for c in world.calls["speech"]]
    assert len(sent) > 1
    assert all(len(piece) <= audiogen.PIECE_MAX for piece in sent)
    # nothing is dropped and every piece ends on a whole sentence
    assert " ".join(sent) == text
    assert all(piece.endswith("입니다.") for piece in sent)
    with wave.open(io.BytesIO(answered.content)) as joined:
        frames = joined.readframes(joined.getnframes())
    assert frames == b"".join(i.to_bytes(2, "little") * 4 for i in range(1, len(sent) + 1))


def test_pieces_never_drop_or_reorder_text():
    long_word = "가" * 700
    text = f"짧은 문장. {long_word}\n다음 줄 {'단어 ' * 120}끝."
    got = audiogen.pieces(text)
    assert all(0 < len(p) <= audiogen.PIECE_MAX for p in got)
    assert "".join(got).replace(" ", "") == text.replace(" ", "").replace("\n", "")


@pytest.mark.parametrize("model", ["openai/gpt-4o-mini-tts", "tts-1", "local/whatever"])
def test_a_model_outside_the_deployment_is_never_asked(world, model):
    answered = world.client.post("/llm/v1/audio/speech", json={"model": model, "input": "비밀"})
    assert answered.status_code == 404
    error = answered.json()["error"]
    assert error["code"] == "model_not_found"
    assert "local/qwen3-tts" in error["message"]
    assert world.calls["speech"] == []


def test_a_model_the_account_may_not_use_is_refused(world):
    world.user.allowed_models = ["fixture/chat"]
    answered = world.client.post(
        "/llm/v1/audio/speech", json={"model": "local/qwen3-tts", "input": "안녕"}
    )
    assert answered.status_code == 404
    assert world.calls["speech"] == []


@pytest.mark.parametrize(
    "body,code",
    [
        ({"model": "local/qwen3-tts", "input": "안녕", "response_format": "mp3"},
         "unsupported_response_format"),
        ({"model": "local/qwen3-tts", "input": "가" * 2001}, "input_too_long"),
    ],
)
def test_what_cannot_be_made_is_refused_plainly(world, body, code):
    answered = world.client.post("/llm/v1/audio/speech", json=body)
    assert answered.status_code == 400
    assert answered.json()["error"]["code"] == code
    assert world.calls["speech"] == []


@pytest.mark.parametrize("header", [None, "Bearer sk-unknown"])
def test_no_valid_key_no_speech(world, header):
    world.client.headers.pop("Authorization")
    headers = {"Authorization": header} if header else {}
    for answered in (
        world.client.post(
            "/llm/v1/audio/speech", json={"model": "local/qwen3-tts", "input": "안녕"},
            headers=headers,
        ),
        world.client.post(
            "/llm/v1/audio/transcriptions", files={"file": ("a.wav", b"voice")},
            data={"model": "whisper-1"}, headers=headers,
        ),
    ):
        assert answered.status_code == 401
        assert answered.json()["error"]["code"] == "invalid_api_key"
    assert world.calls == {"whisper": [], "speech": []}


def test_audio_parts_in_a_chat_request_stay_refused(world, monkeypatch):
    """The proxy still refuses audio inside a chat body: those models may be outside."""

    async def config():
        return "http://litellm.invalid", ""

    monkeypatch.setattr(llm.settings_store, "litellm_config", config)
    answered = world.client.post(
        "/llm/v1/chat/completions",
        json={"model": "x", "messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": "", "format": "wav"}}]}]},
    )
    assert answered.status_code == 400


def test_a_revoked_key_stops_at_once_though_its_owner_was_remembered(monkeypatch):
    """The owner cache must not carry a key the gateway no longer knows into these routes."""
    import asyncio

    import httpx

    from app.services import llm_caller

    live = {"revoked": False}
    owner = SimpleNamespace(id="u1", status=llm_caller.UserStatus.active)

    def gateway(request: httpx.Request) -> httpx.Response:
        if live["revoked"]:
            return httpx.Response(404, json={"detail": "key not found"})
        return httpx.Response(200, json={"info": {"metadata": {"kchat_user_id": "u1"}}})

    real_client = httpx.AsyncClient

    async def config():
        return "http://litellm.invalid", "sk-master"

    async def user_of(user_id):
        return owner if user_id == "u1" else None

    monkeypatch.setattr(llm_caller.settings_store, "litellm_config", config)
    monkeypatch.setattr(llm_caller, "_user_of", user_of)
    monkeypatch.setattr(
        llm_caller.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(gateway), **kw),
    )
    llm_caller.forget_callers()

    async def run():
        assert await llm_caller.caller_of(KEY) is owner
        live["revoked"] = True
        # the chat path's cache still answers within its minute; the speech routes do not
        assert await llm_caller.caller_of(KEY) is owner
        assert await llm_caller.caller_of(KEY, fresh=True) is None

    asyncio.run(run())
    llm_caller.forget_callers()
