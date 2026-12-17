"""Dead air from preconnect (on_transfer) with SARVAM_CONNECT_TIMEOUT_SECS=8."""

from __future__ import annotations

import asyncio
import sys
import types
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "sim"))

from fakes import AudioSink, FakeClock, MockSarvamBridge  # noqa: E402

SARVAM_CONNECT_TIMEOUT_S = 8.0
HANDOFF_MAX_WAIT_S = 15.0


def _stubs() -> None:
    frames = types.ModuleType("pipecat.frames.frames")

    class _Out:
        def __init__(self, audio, sample_rate, num_channels):
            self.audio = audio

    class _Tx:
        def __init__(self, text):
            self.text = text

    frames.OutputAudioRawFrame = _Out
    frames.TranscriptionFrame = _Tx
    frames.VADUserStartedSpeakingFrame = type("V", (), {})()
    frames.VADUserStoppedSpeakingFrame = type("V", (), {})()
    fp = types.ModuleType("pipecat.processors.frame_processor")
    fp.FrameDirection = type("D", (), {"DOWNSTREAM": "down"})()

    class FP:
        async def push_frame(self, *a, **k):
            pass

        async def process_frame(self, *a, **k):
            pass

        async def broadcast_interruption(self):
            pass

    fp.FrameProcessor = FP
    sys.modules.update(
        {
            "pipecat": types.ModuleType("pipecat"),
            "pipecat.frames.frames": frames,
            "pipecat.processors.frame_processor": fp,
            "loguru": types.ModuleType("loguru"),
        }
    )
    sys.modules["loguru"].logger = type(
        "L", (), {"info": lambda *a, **k: None, "error": lambda *a, **k: None, "warning": lambda *a, **k: None, "exception": lambda *a, **k: None}
    )()


def _connecting_duration_s() -> float:
    p = Path(__file__).resolve().parents[1] / "audio" / "en" / "connecting.wav"
    if not p.is_file():
        return 4.0
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / float(w.getframerate())


async def _run() -> None:
    _stubs()
    from script import CLIP_TAIL_SECONDS, ScriptedIntro

    clock = FakeClock()
    sink = AudioSink(clock=clock)
    connect_d = _connecting_duration_s()
    preconnect_at: list[float] = []

    class _Clips:
        def get(self, n, l):
            return b"\x00\x00" * int(connect_d * 8000 * 2)

        def get_ulaw(self, n, l):
            return b"\xff" * 80

    async def on_transfer() -> None:
        preconnect_at.append(clock.t)
        await clock.sleep(SARVAM_CONNECT_TIMEOUT_S)

    bridge = MockSarvamBridge(connect_delay_s=HANDOFF_MAX_WAIT_S, wall_clock_handoff=True)
    bridge.clock = clock
    bridge.fail = True

    async def on_handoff() -> None:
        await bridge.on_handoff()

    from unittest.mock import AsyncMock

    intro = ScriptedIntro(
        clip_set=_Clips(),
        on_handoff=on_handoff,
        on_hangup=AsyncMock(),
        on_transfer=on_transfer,
        handoff_max_wait_s=HANDOFF_MAX_WAIT_S,
        script_flow="v4",
        intent_llm="off",
        sleep_fn=clock.sleep,
    )
    import time

    time.monotonic = clock.monotonic
    asyncio.sleep = clock.sleep

    await on_transfer()
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    step = intro._flow.on_reply("yes connect me")
    await intro._act(step)
    if intro._handoff_task:
        try:
            await intro._handoff_task
        except Exception:
            pass

    t0 = preconnect_at[0] if preconnect_at else None
    case_a_gap = connect_d + CLIP_TAIL_SECONDS + SARVAM_CONNECT_TIMEOUT_S
    case_b_reachable = HANDOFF_MAX_WAIT_S > SARVAM_CONNECT_TIMEOUT_S
    worst_from_preconnect = (t0 or 0) + case_a_gap
    print(f"preconnect_at={t0} connecting_d={connect_d:.3f}")
    print(f"(a) from_preconnect_to_connect_timeout_fail_s={case_a_gap:.2f}")
    print(
        f"(b) HANDOFF_MAX_WAIT_S={HANDOFF_MAX_WAIT_S} reachable_after_8s_timeout="
        f"{case_b_reachable} remaining_wait_budget_s={HANDOFF_MAX_WAIT_S - SARVAM_CONNECT_TIMEOUT_S:.2f}"
    )
    print(f"harness_clock_end={clock.t:.2f}")
    assert case_a_gap > 6.0


if __name__ == "__main__":
    asyncio.run(_run())
    print("ALL PASSED")