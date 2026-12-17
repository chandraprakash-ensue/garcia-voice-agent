"""ElevenLabs Scribe for the scripted opening only.

The conversational agent is a different product and still starts at handoff.
This service transcribes one VAD segment at a time, the same way Groq Whisper does.
"""

from __future__ import annotations

import os

import aiohttp
from loguru import logger

_SESSION: aiohttp.ClientSession | None = None


def _session() -> aiohttp.ClientSession:
    global _SESSION
    if _SESSION is None or _SESSION.closed:
        _SESSION = aiohttp.ClientSession()
    return _SESSION


def build_opening_stt():
    """Pipecat STT service. Raises when ELEVENLABS_API_KEY is missing."""
    from pipecat.services.elevenlabs.stt import ElevenLabsSTTService
    from pipecat.transcriptions.language import Language

    key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("SCRIPT_STT_PROVIDER=elevenlabs requires ELEVENLABS_API_KEY")
    model = os.getenv("ELEVENLABS_STT_MODEL", "scribe_v2").strip() or "scribe_v2"
    raw_language = os.getenv("ELEVENLABS_STT_LANGUAGE", "eng").strip().lower()
    # auto omits language_code. eng forces English, which is the call language.
    language_code = None if raw_language in ("", "auto", "detect") else raw_language

    class OpeningElevenLabsSTT(ElevenLabsSTTService):
        """Sends an ElevenLabs language code, or nothing when detection is on."""

        def __init__(self, *args, language_code: str | None, **kwargs):
            super().__init__(*args, **kwargs)
            self._language_code = language_code

        async def _transcribe_audio(self, audio_data: bytes) -> dict:
            saved = self._settings.language
            self._settings.language = self._language_code
            try:
                return await super()._transcribe_audio(audio_data)
            finally:
                self._settings.language = saved

    logger.info(f"Opening STT: ElevenLabs {model} language={language_code or 'auto'}")
    return OpeningElevenLabsSTT(
        api_key=key,
        aiohttp_session=_session(),
        sample_rate=8000,
        language_code=language_code,
        settings=ElevenLabsSTTService.Settings(
            model=model,
            language=Language.EN,
            tag_audio_events=False,
        ),
    )
