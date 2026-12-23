"""Small WAV/PCM helpers built on the Python standard library."""

from __future__ import annotations

import array
import wave
from pathlib import Path


def write_wav(path: Path, pcm: bytes, sample_rate: int) -> None:
    """Write 16-bit mono PCM bytes as a WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)


def read_wav(path: Path) -> tuple[bytes, int]:
    """Return (pcm_bytes, sample_rate) for a 16-bit mono WAV file."""
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError(f"{path} must be 16-bit mono PCM")
        return wf.readframes(wf.getnframes()), wf.getframerate()


def samples(pcm: bytes) -> array.array:
    data = array.array("h")
    data.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    return data


def speech_bounds_ms(pcm: bytes, sample_rate: int, frame_ms: int = 10) -> tuple[float, float]:
    """Estimate where speech starts and ends using a simple energy threshold.

    Returns (speech_start_ms, speech_end_ms) offsets from the start of the audio.
    The threshold is 6% of the peak frame RMS, with a floor, which works well for
    clean synthetic speech from Amazon Polly.
    """
    data = samples(pcm)
    frame = max(1, int(sample_rate * frame_ms / 1000))
    rms: list[float] = []
    for i in range(0, len(data) - frame + 1, frame):
        chunk = data[i : i + frame]
        rms.append((sum(s * s for s in chunk) / len(chunk)) ** 0.5)
    if not rms:
        return 0.0, 0.0
    threshold = max(300.0, 0.06 * max(rms))
    voiced = [i for i, v in enumerate(rms) if v >= threshold]
    if not voiced:
        return 0.0, len(data) / sample_rate * 1000
    return voiced[0] * frame_ms, (voiced[-1] + 1) * frame_ms


def duration_ms(pcm: bytes, sample_rate: int) -> float:
    return len(pcm) / 2 / sample_rate * 1000


def chunk_bytes(sample_rate: int, chunk_ms: int) -> int:
    return int(sample_rate * chunk_ms / 1000) * 2


def silence(ms: int, sample_rate: int) -> bytes:
    return b"\x00\x00" * int(sample_rate * ms / 1000)
