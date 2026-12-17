"""Runtime server version and secret-free deployment details for Chandra / Inbound."""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_BOOT_MONO = time.monotonic()
_BOOT_AT_ISO = datetime.now(timezone.utc).isoformat()
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

_VERSION_CACHE: dict[str, str | None] | None = None


def _git_short_sha() -> str | None:
    env_sha = (os.getenv("BUILD_SHA") or os.getenv("GIT_COMMIT") or "").strip()
    if env_sha:
        return env_sha[:12]
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(_PROJECT_ROOT),
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        )
        sha = out.decode("utf-8", errors="ignore").strip()
        return sha or None
    except Exception:
        return None


def _code_fingerprint() -> tuple[str, str]:
    """Deterministic short hash + latest mtime ISO across app/, inbound/, script/lines.json."""
    hasher = hashlib.sha256()
    latest_mtime = 0.0
    candidates: list[Path] = []
    for sub in ("app", "inbound"):
        root = _PROJECT_ROOT / sub
        if root.is_dir():
            candidates.extend(sorted(root.glob("*.py")))
    for extra in (
        _PROJECT_ROOT / "script" / "lines.json",
        _PROJECT_ROOT / "inbound" / "script" / "lines.json",
    ):
        if extra.is_file():
            candidates.append(extra)

    for path in candidates:
        try:
            st = path.stat()
            if st.st_mtime > latest_mtime:
                latest_mtime = st.st_mtime
            rel = path.relative_to(_PROJECT_ROOT).as_posix()
            hasher.update(rel.encode("utf-8"))
            hasher.update(b"\0")
            hasher.update(path.read_bytes())
            hasher.update(b"\0")
        except OSError:
            continue

    code_hash = hasher.hexdigest()[:8]
    if latest_mtime > 0:
        updated_at = datetime.fromtimestamp(latest_mtime, tz=timezone.utc).isoformat()
    else:
        updated_at = _BOOT_AT_ISO
    return code_hash, updated_at


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def version_metadata(*, refresh: bool = False) -> dict[str, str | None]:
    """Return version string, git commit (if available), code hash, and updated_at."""
    global _VERSION_CACHE
    if _VERSION_CACHE is not None and not refresh:
        return dict(_VERSION_CACHE)

    code_hash, file_updated_at = _code_fingerprint()
    git_sha = _git_short_sha()
    base = (os.getenv("SERVER_VERSION_BASE") or "1.0").strip()
    explicit = (os.getenv("SERVER_VERSION") or os.getenv("APP_VERSION") or "").strip()
    if explicit:
        version = explicit
    elif git_sha:
        version = f"v{base}-{git_sha}-{code_hash[:4]}"
    else:
        version = f"v{base}-{code_hash}"

    updated_at = (os.getenv("BUILD_TIME") or "").strip() or file_updated_at
    meta = {
        "version": version,
        "code_hash": code_hash,
        "git_commit": git_sha,
        "updated_at": updated_at,
        "started_at": _BOOT_AT_ISO,
    }
    _VERSION_CACHE = meta
    return dict(meta)


def _opening_speech() -> tuple[str, str, str]:
    """STT label, TTS label, and speaker for the scripted opening."""
    from speech_config import script_stt_provider, script_tts_provider

    stt_choice = script_stt_provider()
    tts_choice = script_tts_provider()
    if stt_choice == "elevenlabs":
        model = os.getenv("ELEVENLABS_STT_MODEL", "scribe_v2").strip() or "scribe_v2"
        stt = f"{model} (ElevenLabs)"
    elif stt_choice == "groq":
        stt = "whisper-large-v3-turbo (Groq)"
    else:
        stt = "saaras:v4 (Sarvam)"
    if tts_choice == "elevenlabs":
        model = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_multilingual_v2").strip() or "eleven_multilingual_v2"
        speaker = (
            os.getenv("ELEVENLABS_TTS_VOICE_ID", "").strip()
            or os.getenv("ELEVENLABS_VOICE_ID", "").strip()
            or "unset"
        )
        tts = f"{model} (ElevenLabs)"
    else:
        model = os.getenv("SARVAM_TTS_MODEL", "bulbul:v4-flash").strip() or "bulbul:v4-flash"
        speaker = os.getenv("SARVAM_TTS_SPEAKER_EN", "simran_en_customer").strip() or "simran_en_customer"
        tts = f"{model} (Sarvam)"
    return stt, tts, speaker


def _describe_models(provider: str, play_recordings: bool) -> dict[str, Any]:
    intent_llm_mode = (os.getenv("INTENT_LLM", "shadow") or "shadow").strip().lower()
    intent_llm_model = os.getenv("INTENT_LLM_MODEL", "sarvam-105b-conversations").strip() or "sarvam-105b-conversations"
    line_router_mode = (os.getenv("LINE_ROUTER", "off") or "off").strip().lower()
    line_router_max = _env_int("LINE_ROUTER_MAX", 4)
    opening_stt, opening_tts, opening_speaker = _opening_speech()

    if provider == "sarvam":
        stt = opening_stt if play_recordings else "Sarvam Agent built-in STT"
        llm = "Sarvam Dashboard Agent"
        tts = opening_tts if play_recordings else "Sarvam Agent built-in TTS"
        tts_speaker = opening_speaker
    elif provider == "elevenlabs":
        stt = opening_stt if play_recordings else "ElevenLabs Agent built-in STT"
        llm = "ElevenLabs Conversational AI"
        tts = (
            f"{opening_tts} / ElevenLabs agent (live)"
            if play_recordings
            else "ElevenLabs Agent built-in TTS"
        )
        tts_speaker = opening_speaker
    else:
        stt = "whisper-large-v3-turbo (Groq)"
        llm = "openai/gpt-oss-120b (Groq)"
        tts = "canopylabs/orpheus-v1-english (Groq)"
        tts_speaker = "autumn"

    return {
        "stt": stt,
        "llm": llm,
        "tts": tts,
        "tts_speaker": tts_speaker,
        "intent_llm_mode": intent_llm_mode,
        "intent_llm_model": intent_llm_model if intent_llm_mode != "off" else None,
        "line_router_mode": line_router_mode,
        "line_router_max": line_router_max,
    }


def server_details(*, server_id: str, server_name: str, direction: str) -> dict[str, Any]:
    """Secret-free runtime configuration snapshot for the dashboard info panel."""
    meta = version_metadata()
    provider = (os.getenv("VOICE_PROVIDER", "groq") or "groq").strip().lower()
    play_recordings = _env_bool("PLAY_RECORDINGS", True)
    default_flow = "inbound" if direction == "inbound" else "v3"
    script_flow = (os.getenv("SCRIPT_FLOW", default_flow) or default_flow).strip().lower()
    script_voice = (os.getenv("SCRIPT_VOICE", "recorded") or "recorded").strip().lower()
    agent_slug = (
        os.getenv("VOICE_AGENT_SLUG", "").strip()
        or ("inbound-server" if direction == "inbound" else "chandra-server")
    )

    sarvam_app_id = os.getenv("SARVAM_APP_ID", "").strip() or None
    sarvam_agent_version = os.getenv("SARVAM_AGENT_VERSION", "1").strip() or "1"
    elevenlabs_agent_id = os.getenv("ELEVENLABS_AGENT_ID", "").strip() or None

    return {
        "version": meta["version"],
        "code_hash": meta["code_hash"],
        "git_commit": meta["git_commit"],
        "updated_at": meta["updated_at"],
        "started_at": meta["started_at"],
        "uptime_seconds": round(time.monotonic() - _BOOT_MONO, 1),
        "identity": {
            "server": server_id,
            "name": server_name,
            "slug": agent_slug,
            "direction": direction,
            "app_env": (os.getenv("APP_ENV") or os.getenv("ENV") or "development").strip().lower(),
            "environment": (os.getenv("ENVIRONMENT") or os.getenv("ENVIROMENT") or "development").strip().lower(),
        },
        "voice_agent": {
            "provider": provider,
            "agent_id": (
                sarvam_app_id
                if provider == "sarvam"
                else elevenlabs_agent_id
                if provider == "elevenlabs"
                else "groq-local"
            ),
            "agent_version": sarvam_agent_version if provider == "sarvam" else None,
            "play_recordings": play_recordings,
            "sarvam_preconnect": _env_bool("SARVAM_PRECONNECT", False),
            "handoff_max_wait_s": _env_float("HANDOFF_MAX_WAIT_S", 20.0 if direction == "inbound" else 15.0),
        },
        "models": _describe_models(provider, play_recordings),
        "dialog": {
            "script_flow": script_flow,
            "script_voice": script_voice,
            "default_language": (os.getenv("DEFAULT_LANGUAGE", "en") or "en").strip(),
            "language_lock": (os.getenv("LANGUAGE_LOCK", "en") or "en").strip(),
            "clip_delivery": (os.getenv("CLIP_DELIVERY", "buffered") or "buffered").strip().lower(),
            "clip_pacing": (os.getenv("CLIP_PACING", "legacy") or "legacy").strip().lower(),
            "fragment_merge_ms": _env_float("FRAGMENT_MERGE_MS", 500.0),
            "silence_reprompt_secs": _env_float("SILENCE_REPROMPT_SECS", 7.0),
        },
        "audio_noise": {
            "audio_noise_filter": _env_bool("AUDIO_NOISE_FILTER", True),
            "noise_gate_rms": _env_float("NOISE_GATE_RMS", 220.0),
            "noise_highpass_hz": _env_float("NOISE_HIGHPASS_HZ", 120.0),
            "noise_gate_hangover_ms": _env_float("NOISE_GATE_HANGOVER_MS", 350.0),
            "vad_stt_gate": _env_bool("VAD_STT_GATE", True),
            "stt_gate_mode": (os.getenv("STT_GATE_MODE", "enforce") or "enforce").strip().lower(),
            "vad_confidence": _env_float("VAD_CONFIDENCE", 0.75),
            "vad_min_volume": _env_float("VAD_MIN_VOLUME", 0.65),
            "vad_start_secs": _env_float("VAD_START_SECS", 0.15),
            "vad_stop_secs": _env_float("VAD_STOP_SECS", 0.35),
            "barge_in_min_speech_secs": _env_float("BARGE_IN_MIN_SPEECH_SECS", 0.25),
        },
        "integrations": {
            "supabase_configured": bool(
                (os.getenv("SUPABASE_DASHBOARD_URL") or os.getenv("SUPABASE_URL") or "").strip()
                and (os.getenv("SUPABASE_DASHBOARD_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
            ),
            "s3_recordings_configured": bool(
                os.getenv("RECORDING_S3_ENDPOINT", "").strip()
                and os.getenv("RECORDING_S3_BUCKET", "").strip()
            ),
            "n8n_webhook_configured": bool(os.getenv("N8N_WEBHOOK_URL", "").strip()),
            "twilio_configured": bool(
                os.getenv("TWILIO_ACCOUNT_SID", "").strip()
                and os.getenv("TWILIO_AUTH_TOKEN", "").strip()
            ),
        },
    }
