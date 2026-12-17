"""Inbound call-connect orchestration: welcome clip, parallel AI connect, hold cadence."""

from __future__ import annotations

import asyncio
import time

from loguru import logger


def load_inbound_clips(
    *,
    script_voice: str,
    script_flow: str,
    script_lines_path,
    tts_cache_dir,
    audio_dir,
    allow_missing_hi: bool,
    names: tuple[str, ...],
):
    """Best-effort clip loading for inbound direct_ai mode (PLAY_RECORDINGS=false)."""
    from clip_set import ClipSet, load_clip_set

    try:
        if script_voice == "tts":
            from tts_clip_set import build_tts_clip_set_sync

            return build_tts_clip_set_sync(
                script_lines_path,
                tts_cache_dir,
                script_flow=script_flow,
                names=names,
            )
        clips = load_clip_set(
            audio_dir,
            allow_missing_hi=allow_missing_hi,
            names=names,
            allow_missing_en=frozenset(names),
        )
        clips.prepare_ulaw()
        return clips
    except Exception as exc:
        logger.warning(f"Inbound direct_ai running without local clips: {exc}")
        return ClipSet(clips={"en": {}, "hi": {}})


async def run_inbound_opening(intro) -> None:
    """Inbound 0s pickup: play inbound_greet while connecting live AI in parallel."""
    if intro._closed:
        return
    intro._flow.state = "inbound_greet"
    intro._flow.last_state = "inbound_greet"
    opening = {
        "state": "inbound_greet",
        "caller": None,
        "intent": None,
        "clips": ["inbound_greet"],
        "language": intro._flow.language,
    }
    if intro._call_log is not None:
        intro._call_log.stamp(opening)
    intro.turns.append(opening)

    intro._handoff_clips_done.clear()
    intro._handoff_connect_elapsed_ms = None
    intro._phase = "handoff_wait"
    intro._handoff_started_at = time.monotonic()
    intro._handoff_task = asyncio.create_task(intro._complete_handoff())
    intro._tasks.add(intro._handoff_task)
    intro._handoff_task.add_done_callback(intro._tasks.discard)
    intro._cancel_timer()

    try:
        await intro._play(("inbound_greet",))
    finally:
        if not intro._closed:
            intro._handoff_clips_done.set()

    if intro._closed:
        return
    if intro._handoff_task is not None and not intro._handoff_task.done():
        intro._phase = "handoff_wait"
        intro._start_handoff_hold_cadence()


def begin_inbound_call(*, intro, bridge, clock, provider: str, play_recordings: bool) -> None:
    """Start the inbound call flow when Twilio Media Streams connects."""
    if play_recordings:
        clock.mark("caller connected; inbound starting")
        logger.info("Inbound caller connected; starting welcome + AI connect")
        if provider in ("sarvam", "elevenlabs"):
            bridge._hold_audio = True
        asyncio.create_task(run_inbound_opening(intro))
        return

    clock.mark("caller connected; recordings off, voice agent starting")
    logger.info("Inbound caller connected; PLAY_RECORDINGS is off")
    intro._phase = "ai"
    if provider in ("sarvam", "elevenlabs"):
        bridge.handoff = True
    asyncio.create_task(intro.begin_without_recordings())
