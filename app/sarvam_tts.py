"""Sarvam Bulbul TTS for the English scripted opener (8 kHz phone PCM).

Docs: https://docs.sarvam.ai/api-reference/text-to-speech/convert
- POST /text-to-speech with header api-subscription-key
- language_code required (we always send en-IN)
- Response audios[] are base64 WAV strings
- bulbul:v3 / bulbul:v4-flash text limit: 2500 characters
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
import re
import time
import wave
from typing import Any

import httpx
import soxr
from loguru import logger

from clip_set import SAMPLE_RATE, SAMPLE_WIDTH

LANGUAGE_CODE = "en-IN"
CHAR_LIMIT = 2500
DEFAULT_MODEL = "bulbul:v4-flash"
DEFAULT_SPEAKER = "simran_en_customer"
DEFAULT_PACE = 1.0
DEFAULT_TEMPERATURE = 0.6
DEFAULT_TIMEOUT_S = 15.0
MAX_RETRIES = 3
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

_CLIENT: httpx.AsyncClient | None = None


class SarvamTTSError(RuntimeError):
    """Final TTS failure after retries."""


def settings() -> dict[str, Any]:
    """Current TTS knobs from the environment (used for cache keys too)."""
    speaker = (
        os.getenv("SARVAM_TTS_SPEAKER", "").strip()
        or os.getenv("SARVAM_TTS_SPEAKER_EN", "").strip()
        or DEFAULT_SPEAKER
    )
    return {
        "api_key": os.getenv("SARVAM_API_KEY", "").strip(),
        "model": os.getenv("SARVAM_TTS_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
        "speaker": speaker,
        "pace": float(os.getenv("SARVAM_TTS_PACE", str(DEFAULT_PACE)) or DEFAULT_PACE),
        "temperature": float(
            os.getenv("SARVAM_TTS_TEMPERATURE", str(DEFAULT_TEMPERATURE)) or DEFAULT_TEMPERATURE
        ),
        "sample_rate": SAMPLE_RATE,
        "timeout_s": float(os.getenv("SARVAM_TTS_TIMEOUT_S", str(DEFAULT_TIMEOUT_S)) or DEFAULT_TIMEOUT_S),
    }


def split_for_api(text: str, limit: int = CHAR_LIMIT) -> list[str]:
    """Split long copy at sentence boundaries under the API character limit."""
    text = " ".join(text.split())
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    sentences = _SENTENCE_SPLIT.split(text)
    buf = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > limit:
            if buf:
                parts.append(buf)
                buf = ""
            for i in range(0, len(sentence), limit):
                parts.append(sentence[i : i + limit])
            continue
        candidate = f"{buf} {sentence}".strip() if buf else sentence
        if len(candidate) <= limit:
            buf = candidate
        else:
            parts.append(buf)
            buf = sentence
    if buf:
        parts.append(buf)
    return parts


def wav_bytes_to_pcm(data: bytes, target_rate: int = SAMPLE_RATE) -> bytes:
    """Decode a WAV (any common rate) to 8 kHz mono int16 PCM."""
    with wave.open(io.BytesIO(data), "rb") as w:
        rate = w.getframerate()
        channels = w.getnchannels()
        width = w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if width != SAMPLE_WIDTH:
        raise ValueError(f"WAV sample width {width * 8}-bit; need 16-bit")
    if channels not in (1, 2):
        raise ValueError(f"WAV channels={channels}; need mono or stereo")
    if channels == 2:
        # Downmix stereo to mono.
        import array

        samples = array.array("h")
        samples.frombytes(frames)
        mono = array.array("h")
        for i in range(0, len(samples), 2):
            if i + 1 < len(samples):
                mono.append((samples[i] + samples[i + 1]) // 2)
            else:
                mono.append(samples[i])
        frames = mono.tobytes()
    if rate == target_rate:
        return frames
    import array
    import numpy as np

    samples = array.array("h")
    samples.frombytes(frames)
    arr = np.frombuffer(samples.tobytes(), dtype=np.int16).astype(np.float32)
    resampled = soxr.resample(arr, rate, target_rate)
    out = np.clip(np.rint(resampled), -32768, 32767).astype(np.int16)
    return out.tobytes()


def decode_audios(audios: list[str], target_rate: int = SAMPLE_RATE) -> bytes:
    """Join base64 WAV chunks into one PCM buffer."""
    if not audios:
        raise ValueError("TTS response had empty audios[]")
    chunks: list[bytes] = []
    for item in audios:
        raw = base64.b64decode(item)
        chunks.append(wav_bytes_to_pcm(raw, target_rate))
    return b"".join(chunks)


def _client(timeout_s: float) -> httpx.AsyncClient:
    global _CLIENT
    if _CLIENT is None or _CLIENT.is_closed:
        _CLIENT = httpx.AsyncClient(
            base_url="https://api.sarvam.ai",
            timeout=httpx.Timeout(timeout_s),
        )
    return _CLIENT


async def _post_once(text: str, cfg: dict[str, Any]) -> bytes:
    if not cfg["api_key"]:
        raise SarvamTTSError("SARVAM_API_KEY is empty")
    payload = {
        "text": text,
        "target_language_code": LANGUAGE_CODE,  # some SDKs use this alias
        "language_code": LANGUAGE_CODE,
        "speaker": cfg["speaker"],
        "model": cfg["model"],
        "pace": cfg["pace"],
        "temperature": cfg["temperature"],
        "speech_sample_rate": cfg["sample_rate"],
        "output_audio_codec": "wav",
    }
    # Official REST field is language_code (docs). Drop the alias if API rejects it —
    # we send language_code as required; remove target_language_code to match docs exactly.
    payload.pop("target_language_code", None)
    headers = {
        "api-subscription-key": cfg["api_key"],
        "Content-Type": "application/json",
    }
    client = _client(cfg["timeout_s"])
    resp = await client.post("/text-to-speech", json=payload, headers=headers)
    if resp.status_code >= 400:
        raise SarvamTTSError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    body = resp.json()
    audios = body.get("audios")
    if not isinstance(audios, list) or not audios:
        raise SarvamTTSError("response missing audios[]")
    return decode_audios([str(a) for a in audios], cfg["sample_rate"])


async def synthesize(
    text: str,
    *,
    clip_name: str = "",
    language_code: str = LANGUAGE_CODE,
) -> bytes:
    """Synthesize English script text to 8 kHz mono int16 PCM. Raises on failure."""
    if language_code != LANGUAGE_CODE:
        raise SarvamTTSError(
            f"scripted TTS is English-only; got language_code={language_code!r}"
        )
    cfg = settings()
    pieces = split_for_api(text)
    if not pieces:
        raise SarvamTTSError(f"clip {clip_name or '?'}: empty text")

    pcm_parts: list[bytes] = []
    for piece in pieces:
        last_exc: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            started = time.perf_counter()
            try:
                pcm_parts.append(await _post_once(piece, cfg))
                latency_ms = int(round((time.perf_counter() - started) * 1000))
                logger.info(
                    f"Sarvam TTS ok clip={clip_name or '?'} chars={len(piece)} "
                    f"attempt={attempt} {latency_ms}ms"
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    f"Sarvam TTS attempt {attempt}/{MAX_RETRIES} failed "
                    f"clip={clip_name or '?'}: {exc.__class__.__name__}: {exc}"
                )
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(0.4 * attempt)
        if last_exc is not None:
            raise SarvamTTSError(
                f"clip {clip_name or '?'}: TTS failed after {MAX_RETRIES} attempts: {last_exc}"
            ) from last_exc
    return b"".join(pcm_parts)
