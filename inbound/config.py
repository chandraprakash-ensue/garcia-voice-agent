"""Inbound runtime configuration, clip manifest, and environment defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

INBOUND_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = INBOUND_ROOT.parent
INBOUND_LINES_PATH = INBOUND_ROOT / "script" / "lines.json"

INBOUND_CLIP_NAMES = (
    "inbound_greet",
    "one_moment",
    "wait_2",
    "agent_down",
    "transferring",
    "goodbye",
)

DEFAULT_HANDOFF_MAX_WAIT_S = 20.0


@dataclass(frozen=True)
class InboundSettings:
    """Validated runtime settings for inbound calls."""

    opening_mode: str
    fallback_number: str
    play_recordings: bool
    record_calls: bool
    lines_path: Path


def resolve_inbound_lines_path() -> Path:
    """Return SCRIPT_LINES_PATH override when set, else inbound/script/lines.json."""
    raw = os.getenv("SCRIPT_LINES_PATH", "").strip()
    if raw:
        return Path(raw)
    return INBOUND_LINES_PATH


def runtime_environment() -> str:
    """Return normalized runtime environment ('development' or 'production').

    Accepts ENVIRONMENT (plus common ENVIROMENT spelling), falling back to
    APP_ENV / ENV, and defaulting safely to 'production'.
    """
    for key in ("ENVIRONMENT", "ENVIROMENT", "APP_ENV", "ENV"):
        raw = os.getenv(key, "").strip().lower()
        if not raw:
            continue
        if raw in ("dev", "development", "local"):
            return "development"
        if raw in ("prod", "production"):
            return "production"
        raise RuntimeError(f"{key} must be development or production, got {raw!r}.")
    return "production"


def load_inbound_settings() -> InboundSettings:
    """Read and validate inbound-specific environment variables."""
    opening_mode = os.getenv("INBOUND_OPENING_MODE", "welcome_clip").strip().lower()
    if opening_mode not in ("welcome_clip", "direct_ai"):
        raise RuntimeError("INBOUND_OPENING_MODE must be welcome_clip or direct_ai.")

    fallback_number = os.getenv("INBOUND_FALLBACK_NUMBER", "").strip()

    raw_play = os.getenv("PLAY_RECORDINGS", "").strip().lower()
    if not raw_play:
        play_recordings = opening_mode == "welcome_clip"
    elif raw_play in ("1", "true", "yes", "on"):
        play_recordings = True
    elif raw_play in ("0", "false", "no", "off"):
        play_recordings = False
    else:
        raise RuntimeError("PLAY_RECORDINGS must be true or false.")

    record_calls = os.getenv("TWILIO_RECORD_CALLS", "true").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )
    return InboundSettings(
        opening_mode=opening_mode,
        fallback_number=fallback_number,
        play_recordings=play_recordings,
        record_calls=record_calls,
        lines_path=resolve_inbound_lines_path(),
    )


def apply_inbound_env_defaults() -> None:
    """Load inbound env files and apply hardened inbound defaults before `agent` import.

    Precedence (highest to lowest):
      1. Already-set process env vars (and `INBOUND_*` overrides)
      2. `inbound/.env` and `.env.inbound`
      3. Hardened inbound defaults (prevents outbound `.env` values like
         `SCRIPT_FLOW=v4` or `VOICE_AGENT_SLUG=chandra-server` from leaking in)
      4. Shared credentials in root `.env` (API keys, Twilio SID/token, Supabase)
    """
    _inbound_overrides = {
        "INBOUND_ENVIRONMENT": "ENVIRONMENT",
        "INBOUND_APP_ENV": "APP_ENV",
        "INBOUND_ENV": "ENV",
        "INBOUND_ENABLE_PLAYGROUND": "ENABLE_PLAYGROUND",
        "INBOUND_WS_AUTH_REQUIRED": "WS_AUTH_REQUIRED",
        "INBOUND_STRICT_TWILIO_SIGNATURE": "STRICT_TWILIO_SIGNATURE",
        "INBOUND_REQUIRE_ADMIN_AUTH": "REQUIRE_ADMIN_AUTH",
        "INBOUND_VOICE_PROVIDER": "VOICE_PROVIDER",
        "INBOUND_PLAY_RECORDINGS": "PLAY_RECORDINGS",
        "INBOUND_SCRIPT_VOICE": "SCRIPT_VOICE",
        "INBOUND_SCRIPT_FLOW": "SCRIPT_FLOW",
        "INBOUND_SCRIPT_LINES_PATH": "SCRIPT_LINES_PATH",
        "INBOUND_HANDOFF_MAX_WAIT_S": "HANDOFF_MAX_WAIT_S",
        "INBOUND_SARVAM_CONNECT_TIMEOUT_SECS": "SARVAM_CONNECT_TIMEOUT_SECS",
        "INBOUND_SARVAM_PRECONNECT": "SARVAM_PRECONNECT",
        "INBOUND_SARVAM_AGENT_API_KEY": "SARVAM_AGENT_API_KEY",
        "INBOUND_SARVAM_ORG_ID": "SARVAM_ORG_ID",
        "INBOUND_SARVAM_WORKSPACE_ID": "SARVAM_WORKSPACE_ID",
        "INBOUND_SARVAM_APP_ID": "SARVAM_APP_ID",
        "INBOUND_SARVAM_AGENT_VERSION": "SARVAM_AGENT_VERSION",
        "INBOUND_ELEVENLABS_API_KEY": "ELEVENLABS_API_KEY",
        "INBOUND_ELEVENLABS_AGENT_ID": "ELEVENLABS_AGENT_ID",
        "INBOUND_SCRIPT_TTS_PROVIDER": "SCRIPT_TTS_PROVIDER",
        "INBOUND_SCRIPT_STT_PROVIDER": "SCRIPT_STT_PROVIDER",
        "INBOUND_ELEVENLABS_TTS_VOICE_ID": "ELEVENLABS_TTS_VOICE_ID",
        "INBOUND_ELEVENLABS_TTS_MODEL": "ELEVENLABS_TTS_MODEL",
        "INBOUND_ELEVENLABS_STT_MODEL": "ELEVENLABS_STT_MODEL",
        "INBOUND_ELEVENLABS_VOICE_ID": "ELEVENLABS_VOICE_ID",
        "INBOUND_TWILIO_PUBLIC_URL": "TWILIO_PUBLIC_URL",
        "INBOUND_LOCAL_SERVER_URL": "LOCAL_SERVER_URL",
        "INBOUND_VOICE_AGENT_SLUG": "VOICE_AGENT_SLUG",
        "INBOUND_VOICE_AGENT_NAME": "VOICE_AGENT_NAME",
        "INBOUND_ADMIN_USERNAME": "ADMIN_USERNAME",
        "INBOUND_ADMIN_PASSWORD": "ADMIN_PASSWORD",
        "INBOUND_N8N_WEBHOOK_URL": "N8N_WEBHOOK_URL",
    }
    for src, dst in _inbound_overrides.items():
        val = os.getenv(src, "").strip()
        if val:
            os.environ.setdefault(dst, val)

    load_dotenv = None
    try:
        from dotenv import load_dotenv as _load_dotenv

        load_dotenv = _load_dotenv
    except Exception:
        load_dotenv = None

    if load_dotenv is not None:
        for env_file in (INBOUND_ROOT / ".env", PROJECT_ROOT / ".env.inbound"):
            if env_file.is_file():
                load_dotenv(env_file, override=False)

    opening_mode = os.getenv("INBOUND_OPENING_MODE", "welcome_clip").strip().lower()
    defaults = {
        "APP_ENV": "production",
        "ENV": "production",
        "CALL_DIRECTION": "inbound",
        "INBOUND_OPENING_MODE": opening_mode or "welcome_clip",
        "PLAY_RECORDINGS": "true" if opening_mode != "direct_ai" else "false",
        "TWILIO_FROM_NUMBER": "",
        "ENABLE_PLAYGROUND": "false",
        "WS_AUTH_REQUIRED": "true",
        "STRICT_TWILIO_SIGNATURE": "true",
        "REQUIRE_ADMIN_AUTH": "true",
        "VOICE_PROVIDER": "sarvam",
        "SCRIPT_VOICE": "tts",
        "SCRIPT_FLOW": "inbound",
        "SCRIPT_LINES_PATH": str(INBOUND_LINES_PATH),
        "HANDOFF_MAX_WAIT_S": str(int(DEFAULT_HANDOFF_MAX_WAIT_S)),
        "SARVAM_PRECONNECT": "true",
        "SARVAM_CONNECT_TIMEOUT_SECS": "15",
        "VOICE_AGENT_SLUG": "inbound-server",
        "VOICE_AGENT_NAME": "Inbound-TollFree",
        "UNINTERRUPTIBLE_CLIPS": "inbound_greet,connecting",
    }
    for key, value in defaults.items():
        os.environ.setdefault(key, value)

    if load_dotenv is not None and (PROJECT_ROOT / ".env").is_file():
        load_dotenv(PROJECT_ROOT / ".env", override=False)
