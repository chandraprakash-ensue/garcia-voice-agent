"""Tests for server version/details, audio noise gating, and real latency tracking."""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "app"))
sys.path.insert(0, str(_ROOT))


def _tone_pcm(freq_hz: float, amplitude: float, duration_s: float = 0.02, rate: int = 8000) -> bytes:
    n = int(rate * duration_s)
    t = np.arange(n, dtype=np.float32) / float(rate)
    samples = np.clip(amplitude * np.sin(2.0 * math.pi * freq_hz * t), -32768.0, 32767.0).astype(np.int16)
    return samples.tobytes()


def test_server_info_and_no_secret_leaks() -> None:
    import server_info

    with patch.dict(
        os.environ,
        {
            "VOICE_PROVIDER": "sarvam",
            "SCRIPT_STT_PROVIDER": "sarvam",
            "SCRIPT_TTS_PROVIDER": "sarvam",
            "SARVAM_API_KEY": "super-secret-sarvam-key-123",
            "TWILIO_AUTH_TOKEN": "super-secret-twilio-token-456",
            "ADMIN_PASSWORD": "super-secret-admin-pw-789",
            "SARVAM_APP_ID": "app_demo_01",
            "SARVAM_AGENT_VERSION": "3",
        },
        clear=False,
    ):
        details = server_info.server_details(
            server_id="chandra",
            server_name="Chandra-server",
            direction="outbound",
        )
        assert details["version"], "version must be populated"
        assert details["code_hash"] and len(details["code_hash"]) == 8
        assert details["voice_agent"]["provider"] == "sarvam"
        assert details["voice_agent"]["agent_id"] == "app_demo_01"
        assert details["voice_agent"]["agent_version"] == "3"
        assert "saaras:v4" in details["models"]["stt"]
        assert details["audio_noise"]["audio_noise_filter"] is True
        blob = json.dumps(details)
        assert "super-secret-sarvam-key-123" not in blob
        assert "super-secret-twilio-token-456" not in blob
        assert "super-secret-admin-pw-789" not in blob


def test_caller_audio_noise_filter() -> None:
    from audio_noise_gate import CallerAudioNoiseFilter
    from pipecat.frames.frames import InputAudioRawFrame
    from pipecat.processors.frame_processor import FrameDirection

    flt = CallerAudioNoiseFilter(highpass_hz=120.0, rms_threshold=250.0, hangover_ms=40.0)

    # Low-level ambient noise (amplitude 80) -> gated to silence.
    quiet = _tone_pcm(400.0, 80.0, 0.02)
    out_quiet = flt.filter_pcm(quiet, 8000)
    assert out_quiet == bytes(len(quiet)), "quiet noise should be gated to silence"
    assert flt.frames_gated == 1

    # Loud speech-band signal (amplitude 4000 at 800 Hz) -> passes through.
    loud = _tone_pcm(800.0, 4000.0, 0.02)
    out_loud = flt.filter_pcm(loud, 8000)
    loud_rms = float(np.sqrt(np.mean(np.frombuffer(out_loud, dtype=np.int16).astype(np.float32) ** 2)))
    assert loud_rms > 1500.0, f"speech should pass through, got rms={loud_rms}"

    # Immediately following quiet frame stays open during hangover (40 ms).
    out_tail = flt.filter_pcm(quiet, 8000)
    assert out_tail != bytes(len(quiet)), "hangover should keep gate open briefly for word tails"

    # Metadata preservation through process_frame.
    pushed = []

    async def _run() -> None:
        async def _capture(frame, direction=FrameDirection.DOWNSTREAM):
            pushed.append(frame)

        flt.push_frame = _capture  # type: ignore[method-assign]
        frame = InputAudioRawFrame(audio=loud, sample_rate=8000, num_channels=1)
        frame.metadata = {"capture_s": 12.34, "received_mono": 56.78}
        await flt.process_frame(frame, FrameDirection.DOWNSTREAM)

    asyncio.run(_run())
    assert len(pushed) == 1
    assert pushed[0].metadata == {"capture_s": 12.34, "received_mono": 56.78}


def test_vad_aware_stt_gate() -> None:
    from audio_noise_gate import VADAwareSTTGate
    from pipecat.frames.frames import (
        InputAudioRawFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.processors.frame_processor import FrameDirection

    gate = VADAwareSTTGate(pre_roll_ms=100.0, post_roll_ms=100.0)
    pushed = []

    async def _run() -> None:
        async def _capture(frame, direction=FrameDirection.DOWNSTREAM):
            pushed.append(frame)

        gate.push_frame = _capture  # type: ignore[method-assign]
        loud = _tone_pcm(700.0, 3500.0, 0.02)

        # 1. Before VAD start: frame is silenced for STT, stored in pre-roll.
        await gate.process_frame(InputAudioRawFrame(audio=loud, sample_rate=8000, num_channels=1), FrameDirection.DOWNSTREAM)
        assert isinstance(pushed[-1], InputAudioRawFrame)
        assert pushed[-1].audio == bytes(len(loud))
        assert gate.frames_silenced == 1

        # 2. VAD start: pre-roll frame is flushed with real audio, followed by VAD frame.
        await gate.process_frame(VADUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        assert any(isinstance(f, InputAudioRawFrame) and f.audio == loud for f in pushed)
        assert isinstance(pushed[-1], VADUserStartedSpeakingFrame)

        # 3. During speech: audio passes through unmodified.
        await gate.process_frame(InputAudioRawFrame(audio=loud, sample_rate=8000, num_channels=1), FrameDirection.DOWNSTREAM)
        assert isinstance(pushed[-1], InputAudioRawFrame)
        assert pushed[-1].audio == loud

        # 4. Immediately after VAD stop: post-roll still passes through.
        await gate.process_frame(VADUserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await gate.process_frame(InputAudioRawFrame(audio=loud, sample_rate=8000, num_channels=1), FrameDirection.DOWNSTREAM)
        assert isinstance(pushed[-1], InputAudioRawFrame)
        assert pushed[-1].audio == loud

    asyncio.run(_run())


def test_script_latency_no_stale_timestamp_and_fallback() -> None:
    from clip_set import ClipSet
    from flow import Step
    from script import ScriptedIntro

    clips = ClipSet({"en": {"greet": b"\x00\x00" * 160, "purpose": b"\x00\x00" * 160}})

    async def _noop() -> None:
        return None

    intro = ScriptedIntro(clip_set=clips, on_handoff=_noop, on_hangup=_noop)

    # Case 1: Transcript arrives without VADUserStoppedSpeakingFrame -> uses transcript_received_at.
    intro._speech_ended_at = 0.0
    intro._transcript_received_at = time.monotonic() - 0.12
    intro._record("hook", "yes sure", "YES_EXPLICIT", Step(clips=("purpose",), then="listen"))
    intro._stamp_reply_latency()
    lat1 = intro.turns[-1]["reply_latency_ms"]
    assert lat1 is not None and 80 <= lat1 <= 500, f"unexpected lat1={lat1}"

    # Case 2: Turn 2 has fresh VADUserStoppedSpeakingFrame -> never reuses stale timestamp.
    intro._speech_ended_at = time.monotonic() - 0.08
    intro._record("offer", "okay", "YES_WEAK", Step(clips=("purpose",), then="listen"))
    assert intro._speech_ended_at == 0.0, "_speech_ended_at must be consumed/reset"
    intro._stamp_reply_latency()
    lat2 = intro.turns[-1]["reply_latency_ms"]
    assert lat2 is not None and 50 <= lat2 <= 400, f"unexpected lat2={lat2}"

    # Case 3: SILENCE turn does not fabricate caller response latency.
    intro._record("offer", None, "SILENCE", Step(clips=("purpose",), then="listen"))
    assert intro._pending_turn_for_latency is None


def test_call_store_route_average_not_diluted_by_zero_turns() -> None:
    import call_store

    sid = "CA_test_latency_rollup"
    with call_store._lock:
        call_store._state[sid] = call_store.CallState(call_id="uuid-1")

    with patch.object(call_store, "_enabled", return_value=True), \
         patch.object(call_store, "_client") as mock_client, \
         patch.object(call_store, "_patch_call") as mock_patch:
        mock_resp = mock_client.return_value.__enter__.return_value.post.return_value
        mock_resp.status_code = 201

        # Turn 1: rule turn (route_ms = 0), response_seconds = 0.45
        call_store.persist_turn_from_latency({
            "call_sid": sid,
            "response_seconds": 0.45,
            "route_ms": 0.0,
            "user_text": "yes",
            "agent_text": "purpose",
        })
        # Turn 2: intent LLM turn (route_ms = 320.0), response_seconds = 0.85
        call_store.persist_turn_from_latency({
            "call_sid": sid,
            "response_seconds": 0.85,
            "route_ms": 320.0,
            "user_text": "what does this cost",
            "agent_text": "pricing",
        })

        snap = call_store.latency_metrics_snapshot()
        assert snap["avg_response_seconds"] == 0.65
        assert snap["avg_route_ms"] == 320.0, f"expected 320.0 (undiluted), got {snap['avg_route_ms']}"
        assert mock_patch.called

    with call_store._lock:
        call_store._state.pop(sid, None)


if __name__ == "__main__":
    test_server_info_and_no_secret_leaks()
    test_caller_audio_noise_filter()
    test_vad_aware_stt_gate()
    test_script_latency_no_stale_timestamp_and_fallback()
    test_call_store_route_average_not_diluted_by_zero_turns()
    print("ALL TESTS PASSED")
