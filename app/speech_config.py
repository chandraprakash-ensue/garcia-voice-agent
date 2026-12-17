"""Env switches for the scripted opening, before the live agent takes the call.

VOICE_PROVIDER still chooses who speaks after handoff.
INTENT_LLM_* still classifies unclear opening replies, and that call stays on Sarvam.
"""

from __future__ import annotations

import os

TTS_PROVIDERS = ("sarvam", "elevenlabs")
STT_PROVIDERS = ("sarvam", "elevenlabs", "groq")


def _choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
    raw = os.getenv(name, default).strip().lower() or default
    if raw not in allowed:
        raise RuntimeError(f"{name} must be one of: {', '.join(allowed)}.")
    return raw


def script_tts_provider() -> str:
    """Who synthesizes script/lines.json when SCRIPT_VOICE=tts."""
    return _choice("SCRIPT_TTS_PROVIDER", "sarvam", TTS_PROVIDERS)


def script_stt_provider() -> str:
    """Who transcribes the caller during the scripted opening."""
    return _choice("SCRIPT_STT_PROVIDER", "sarvam", STT_PROVIDERS)


def opening_tts():
    """Cache settings and synthesize function for the active clip TTS provider."""
    provider = script_tts_provider()
    if provider == "elevenlabs":
        from elevenlabs_tts import settings, synthesize
    else:
        from sarvam_tts import settings, synthesize
    return provider, settings(), synthesize


def missing_tts_requirement(provider: str, cfg: dict) -> str | None:
    if provider == "elevenlabs":
        if not cfg.get("api_key"):
            return "SCRIPT_TTS_PROVIDER=elevenlabs requires ELEVENLABS_API_KEY"
        if not cfg.get("voice_id"):
            return (
                "SCRIPT_TTS_PROVIDER=elevenlabs requires "
                "ELEVENLABS_TTS_VOICE_ID or ELEVENLABS_VOICE_ID"
            )
        return None
    if not cfg.get("api_key"):
        return "SCRIPT_TTS_PROVIDER=sarvam requires SARVAM_API_KEY"
    return None
