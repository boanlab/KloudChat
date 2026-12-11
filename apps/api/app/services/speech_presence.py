"""Where a recording has sound worth hearing, from its loudness alone.

Whisper writes words for silence and steady noise ("감사합니다.", "you", "시청해 주셔서
감사합니다.") and gives no no-speech probability here, and its own confidence is lower for a
short real answer ("네.") than for those. So the recording is measured first: 30 ms frames,
each one's loudness against the recording's own quiet floor. A frame clearly above the floor
is active; speech rises and falls, while silence, hum and hiss stay level. Only 16-bit PCM WAV
is read (what the app's recorder sends); anything else is left to Whisper as before.

Loudness tells speech from quiet, not from loud noise: in a noisy room a real word is barely
above the floor. So it only judges a recording whose floor is quiet; a louder one is left to
Whisper whole, since dropping someone's words is worse than a stray phrase."""

from __future__ import annotations

import io
import math
import wave
from array import array
from dataclasses import dataclass

FRAME_SEC = 0.03
#: a frame is active this far above the quiet floor (the 10th percentile frame)
ABOVE_FLOOR_DB = 12.0
#: and at least this loud: digital silence and a far-off hum never count
LOUDEST_QUIET_DB = -50.0
#: a floor louder than this is a noisy room, where loudness cannot tell words from noise
QUIET_FLOOR_DB = -45.0
#: active sound needed in all to call it speech
MIN_ACTIVE_SEC = 0.12
#: kept around the active part when the edges are cut
PAD_BEFORE_SEC = 0.3
PAD_AFTER_SEC = 0.6
#: active frames closer than this are one stretch
JOIN_GAP_SEC = 0.6


@dataclass(frozen=True)
class Presence:
    #: the recording cut to its active part (a WAV), or the original when nothing was cut
    data: bytes
    #: active stretches `(start, end)` in seconds, in `data`'s time
    spans: list[tuple[float, float]]


def _pcm(data: bytes) -> tuple[array, int] | None:
    """Mono 16-bit samples and the rate, or None when this is no 16-bit PCM WAV."""
    try:
        with wave.open(io.BytesIO(data)) as clip:
            if clip.getsampwidth() != 2 or clip.getcomptype() != "NONE":
                return None
            channels, rate = clip.getnchannels(), clip.getframerate()
            raw = clip.readframes(clip.getnframes())
    except (wave.Error, EOFError, ValueError):
        return None
    if rate <= 0 or channels <= 0:
        return None
    samples = array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    if channels > 1:
        samples = array("h", samples[::channels])
    return samples, rate


def _loudness(samples: array, size: int) -> list[float]:
    """Each frame's loudness in dB against full scale."""
    out: list[float] = []
    for start in range(0, len(samples) - size + 1, size):
        frame = samples[start : start + size]
        power = sum(s * s for s in frame) / size
        out.append(10 * math.log10(power / (32768.0**2)) if power > 0 else -120.0)
    return out


def measure(data: bytes) -> Presence | None:
    """The active part of a 16-bit PCM WAV, or None when it cannot tell (no such file, or a
    floor too loud to judge). `spans` is empty when nothing in it is speech-like."""
    read = _pcm(data)
    if read is None:
        return None
    samples, rate = read
    size = max(1, int(rate * FRAME_SEC))
    levels = _loudness(samples, size)
    if not levels:
        return Presence(data=data, spans=[])
    floor = sorted(levels)[len(levels) // 10]
    if floor > QUIET_FLOOR_DB:
        return None
    threshold = max(floor + ABOVE_FLOOR_DB, LOUDEST_QUIET_DB)
    active = [i for i, level in enumerate(levels) if level >= threshold]
    if len(active) * FRAME_SEC < MIN_ACTIVE_SEC:
        return Presence(data=data, spans=[])

    spans: list[tuple[float, float]] = []
    for i in active:
        start, end = i * FRAME_SEC, (i + 1) * FRAME_SEC
        if spans and start - spans[-1][1] <= JOIN_GAP_SEC:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))

    total = len(samples) / rate
    cut_from = max(0.0, spans[0][0] - PAD_BEFORE_SEC)
    cut_to = min(total, spans[-1][1] + PAD_AFTER_SEC)
    if cut_from <= 0.05 and cut_to >= total - 0.05:
        return Presence(data=data, spans=spans)
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(samples[int(cut_from * rate) : int(cut_to * rate)].tobytes())
    return Presence(
        data=out.getvalue(), spans=[(s - cut_from, e - cut_from) for s, e in spans]
    )


def overlaps(spans: list[tuple[float, float]], start: float, end: float) -> bool:
    """Whether `[start, end]` meets any active stretch."""
    return any(s < end and start < e for s, e in spans)
