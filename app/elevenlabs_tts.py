"""ElevenLabs TTS for the English scripted opener (8 kHz phone PCM).

POST /v1/text-to-speech/{voice_id}?output_format=pcm_8000
Uses ELEVENLABS_API_KEY. The speaker is ELEVENLABS_TTS_VOICE_ID, or
ELEVENLABS_VOICE_ID when the TTS-specific id is unset.
This is not the conversational agent. That agent still starts at handoff.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any
from urllib.parse import quote

import httpx
from loguru import logger

from clip_set import SAMPLE_RATE
from sarvam_tts import split_for_api, wav_bytes_to_pcm

DEFAULT_MODEL = "eleven_multilingual_v2"
CHAR_LIMIT = 9000
DEFAULT_TIMEOUT_S = 30.0
MAX_RETRIES = 3

_CLIENT: httpx.AsyncClient | None = None


class ElevenLabsTTSError(RuntimeError):
    """Final TTS failure after retries."""


def voice_id() -> str:
    return (
        os.getenv("ELEVENLABS_TTS_VOICE_ID", "").strip()
        or os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    )


def settings() -> dict[str, Any]:
    """Knobs that also feed the clip cache key."""
    model = os.getenv("ELEVENLABS_TTS_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    speaker = voice_id()
    return {
        "api_key": os.getenv("ELEVENLABS_API_KEY", "").strip(),
        "model": model,
        "speaker": speaker or "unset",
        "voice_id": speaker,
        "pace": 1.0,
        "temperature": 0.0,
        "sample_rate": SAMPLE_RATE,
        "timeout_s": float(
            os.getenv("ELEVENLABS_TTS_TIMEOUT_S", str(DEFAULT_TIMEOUT_S)) or DEFAULT_TIMEOUT_S
        ),
    }


def _client(timeout_s: float) -> httpx.AsyncClient:
    global _CLIENT
    if _CLIENT is None or _CLIENT.is_closed:
        _CLIENT = httpx.AsyncClient(
            base_url="https://api.elevenlabs.io",
            timeout=httpx.Timeout(timeout_s),
        )
    return _CLIENT


async def _post_once(text: str, cfg: dict[str, Any]) -> bytes:
    if not cfg["api_key"]:
        raise ElevenLabsTTSError("ELEVENLABS_API_KEY is empty")
    if not cfg["voice_id"]:
        raise ElevenLabsTTSError("ELEVENLABS_TTS_VOICE_ID is empty")
    path = f"/v1/text-to-speech/{quote(cfg['voice_id'], safe='')}"
    headers = {
        "xi-api-key": cfg["api_key"],
        "Content-Type": "application/json",
    }
    client = _client(cfg["timeout_s"])
    resp = await client.post(
        path,
        params={"output_format": "pcm_8000"},
        json={"text": text, "model_id": cfg["model"]},
        headers=headers,
    )
    body = resp.content
    if resp.status_code >= 400 or body[:1] == b"{":
        detail = body.decode("utf-8", errors="replace")[:300]
        raise ElevenLabsTTSError(f"HTTP {resp.status_code}: {detail}")
    if body.startswith(b"RIFF"):
        return wav_bytes_to_pcm(body, cfg["sample_rate"])
    return body


async def synthesize(
    text: str,
    *,
    clip_name: str = "",
    language_code: str = "en-IN",
) -> bytes:
    """Synthesize English script text to 8 kHz mono int16 PCM."""
    del language_code  # clip copy is already English; the voice id carries the accent
    cfg = settings()
    pieces = split_for_api(text, CHAR_LIMIT)
    if not pieces:
        raise ElevenLabsTTSError(f"clip {clip_name or '?'}: empty text")

    pcm_parts: list[bytes] = []
    for piece in pieces:
        last_exc: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            started = time.perf_counter()
            try:
                pcm_parts.append(await _post_once(piece, cfg))
                latency_ms = int(round((time.perf_counter() - started) * 1000))
                logger.info(
                    f"ElevenLabs TTS ok clip={clip_name or '?'} model={cfg['model']} "
                    f"voice={cfg['voice_id']} chars={len(piece)} "
                    f"attempt={attempt} {latency_ms}ms"
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    f"ElevenLabs TTS attempt {attempt}/{MAX_RETRIES} failed "
                    f"clip={clip_name or '?'}: {exc.__class__.__name__}: {exc}"
                )
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(0.4 * attempt)
        if last_exc is not None:
            raise ElevenLabsTTSError(
                f"clip {clip_name or '?'}: TTS failed after {MAX_RETRIES} attempts: {last_exc}"
            ) from last_exc
    return b"".join(pcm_parts)
