"""Whisper writes words for silence ("감사합니다.", "you"); a quiet recording is measured first,
so nothing becomes text where nothing was said, and a long quiet tail is not read at all."""

from __future__ import annotations

import io
import math
import random
import wave

import pytest

from app.services import speech_presence, transcribe

RATE = 16_000


def _wav(samples: list[float], rate: int = RATE) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(
            b"".join(
                int(max(-32768, min(32767, s))).to_bytes(2, "little", signed=True)
                for s in samples
            )
        )
    return out.getvalue()


def _quiet(sec: float, hiss: float = 0.0, seed: int = 1) -> list[float]:
    noise = random.Random(seed)
    return [noise.gauss(0, hiss) if hiss else 0.0 for _ in range(int(RATE * sec))]


def _voice(sec: float) -> list[float]:
    """Syllable-like bursts: a voiced tone that rises and falls four times a second."""
    return [
        9000
        * max(0.0, math.sin(2 * math.pi * 4 * i / RATE))
        * math.sin(2 * math.pi * 180 * i / RATE)
        for i in range(int(RATE * sec))
    ]


@pytest.mark.parametrize(
    "samples",
    [_quiet(3), _quiet(3, hiss=30), _quiet(0.5, hiss=20)],
    ids=["digital silence", "faint hiss", "a short breath"],
)
def test_a_quiet_recording_has_nothing_to_hear(samples):
    found = speech_presence.measure(_wav(samples))
    assert found is not None and found.spans == []


def test_a_loud_steady_noise_is_left_to_whisper():
    """Loudness cannot tell a word from a noisy room's floor: no judgement either way."""
    assert speech_presence.measure(_wav(_quiet(3, hiss=1500))) is None


def test_anything_but_16_bit_pcm_wav_is_left_to_whisper():
    assert speech_presence.measure(b"OggS\x00\x02 not a wav") is None


def test_speech_is_found_and_a_long_quiet_tail_cut_off():
    data = _wav(_quiet(0.8) + _voice(1.2) + _quiet(40))
    found = speech_presence.measure(data)
    assert found is not None and found.spans
    start, end = found.spans[0][0], found.spans[-1][1]
    # the voice sits near the start of what is kept, and the forty quiet seconds are gone
    assert start <= speech_presence.PAD_BEFORE_SEC + 0.05
    with wave.open(io.BytesIO(found.data)) as kept:
        kept_sec = kept.getnframes() / kept.getframerate()
    pads = speech_presence.PAD_BEFORE_SEC + speech_presence.PAD_AFTER_SEC
    assert end <= kept_sec <= 1.2 + pads + 0.1


def test_speech_softly_over_a_quiet_floor_is_still_found():
    voice = [v * 0.05 for v in _voice(1.0)]
    found = speech_presence.measure(_wav(_quiet(0.5, hiss=15) + voice + _quiet(1, hiss=15)))
    assert found is not None and found.spans


@pytest.fixture
def whisper(monkeypatch):
    sent: list[bytes] = []
    answer: dict = {}

    async def stt_ready(data):
        return "http://stt.invalid"

    async def whisper_pass(stt_url, data, filename, language, prompt="", *, segments=False):
        sent.append(data)
        return answer

    monkeypatch.setattr(transcribe, "_ready", stt_ready)
    monkeypatch.setattr(transcribe, "_whisper", whisper_pass)
    return sent, answer


@pytest.mark.asyncio
async def test_silence_is_never_sent_to_whisper(whisper):
    sent, answer = whisper
    answer.update({"text": "감사합니다.", "language": "ko"})
    with pytest.raises(transcribe.TranscribeError) as err:
        await transcribe.transcribe_with_duration(_wav(_quiet(3)), "a.wav", "ko")
    assert err.value.code == "no_speech"
    assert sent == []


@pytest.mark.asyncio
async def test_words_placed_where_nothing_sounded_are_dropped(whisper):
    sent, answer = whisper
    answer.update({
        "text": "오늘 날씨 어때? 감사합니다.",
        "language": "ko",
        "segments": [
            {"start": 0.2, "end": 1.6, "text": " 오늘 날씨 어때?"},
            # Whisper's words for the quiet after the question
            {"start": 30.0, "end": 32.0, "text": " 감사합니다."},
        ],
    })
    text, _ = await transcribe.transcribe_with_duration(
        _wav(_quiet(0.5) + _voice(1.2) + _quiet(1.5) + [0.0] * RATE * 40), "a.wav", "ko"
    )
    assert text == "오늘 날씨 어때?"
    # what Whisper heard was the cut recording, not forty quiet seconds
    assert len(sent[0]) < RATE * 2 * 5


@pytest.mark.asyncio
async def test_other_formats_go_to_whisper_as_they_are(whisper):
    sent, answer = whisper
    answer.update({"text": "안녕하세요", "language": "ko"})
    text, _ = await transcribe.transcribe_with_duration(b"webm bytes", "a.webm", "ko")
    assert text == "안녕하세요" and sent == [b"webm bytes"]
