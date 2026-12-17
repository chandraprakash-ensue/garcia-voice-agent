"""Verify SarvamAgentBridge resampler continuity, utterance prebuffer, and barge-in reset."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

# Avoid hitting TTS synthesis during unit tests; audio/en WAVs load locally.
os.environ.setdefault("SCRIPT_VOICE", "recorded")
os.environ.setdefault("SCRIPT_FLOW", "v3")
os.environ.setdefault("ALLOW_MISSING_HI", "true")
os.environ.setdefault("AGENT_UTTERANCE_PREBUFFER_MS", "160")

import agent  # noqa: E402
from pipecat.frames.frames import TTSAudioRawFrame, TTSStartedFrame  # noqa: E402


async def _run_tests() -> None:
    bridge = agent.SarvamAgentBridge([])
    bridge._live = True
    pushed = []
    interrupted = {"count": 0}

    async def fake_push(frame, direction=None):
        pushed.append(frame)

    async def fake_broadcast():
        interrupted["count"] += 1

    bridge.push_frame = fake_push  # type: ignore[method-assign]
    bridge.broadcast_interruption = fake_broadcast  # type: ignore[method-assign]

    # 1. Input and output resamplers keep clear_after_secs=None (no mid-utterance resets).
    assert bridge._resampler._clear_after_secs is None
    pcm_16k = b"\x00\x01" * 1600  # 100 ms @ 16 kHz
    out_first = await bridge._to_playback_rate(pcm_16k, 16000)
    resampler = bridge._out_resamplers[16000]
    assert resampler._clear_after_secs is None
    stream_obj = resampler._soxr_stream
    assert stream_obj is not None
    # Simulate a >200 ms gap; _maybe_clear_internal_state must NOT clear the stream.
    resampler._last_resample_time -= 0.35
    out_second = await bridge._to_playback_rate(pcm_16k, 16000)
    out_third = await bridge._to_playback_rate(pcm_16k, 16000)
    assert out_first or out_second or out_third
    assert resampler._soxr_stream is stream_obj

    # 2. Prebuffer holds first 100 ms (1600 B @ 8 kHz) until >= 160 ms (2560 B) arrives.
    chunk_100ms_8k = b"\x01\x00" * 800  # 1600 bytes = 100 ms @ 8 kHz
    await bridge._on_utterance_audio(chunk_100ms_8k)
    assert pushed == []
    assert len(bridge._turn_prebuffer) == 1

    await bridge._on_utterance_audio(chunk_100ms_8k)
    assert isinstance(pushed[0], TTSStartedFrame)
    assert isinstance(pushed[1], TTSAudioRawFrame)
    assert len(pushed[1].audio) == 3200  # 200 ms combined burst
    assert bridge._speaking is True

    # Subsequent chunks stream immediately while _speaking is True.
    await bridge._on_utterance_audio(chunk_100ms_8k)
    assert isinstance(pushed[2], TTSAudioRawFrame)
    assert len(pushed[2].audio) == 1600

    # 3. Barge-in clears pending tasks, prebuffer, speaking flag, and broadcasts once.
    await bridge._handle_barge_interrupt()
    assert bridge._speaking is False
    assert bridge._turn_prebuffer == []
    assert bridge._idle_task is None
    assert bridge._prebuffer_task is None
    assert interrupted["count"] == 1

    # 4. Short single chunk flushes via fallback timer (~0.25s) even below 160 ms.
    pushed.clear()
    await bridge._on_utterance_audio(chunk_100ms_8k)
    assert pushed == []
    await asyncio.sleep(0.32)
    assert len(pushed) == 2
    assert isinstance(pushed[0], TTSStartedFrame)
    assert isinstance(pushed[1], TTSAudioRawFrame)
    assert len(pushed[1].audio) == 1600

    await bridge.stop_agent()
    print("sarvam bridge audio tests passed")


if __name__ == "__main__":
    asyncio.run(_run_tests())
