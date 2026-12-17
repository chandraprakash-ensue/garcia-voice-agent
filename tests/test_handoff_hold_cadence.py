"""Timer hold cadence during handoff_wait (~2s cadence, capped)."""

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

frames = types.ModuleType("pipecat.frames.frames")


class OutputAudioRawFrame:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio = audio
        self.sample_rate = sample_rate
        self.num_channels = num_channels


class TranscriptionFrame:
    def __init__(self, text):
        self.text = text


class VADUserStartedSpeakingFrame:
    pass


class VADUserStoppedSpeakingFrame:
    pass


frames.OutputAudioRawFrame = OutputAudioRawFrame
frames.TranscriptionFrame = TranscriptionFrame
frames.VADUserStartedSpeakingFrame = VADUserStartedSpeakingFrame
frames.VADUserStoppedSpeakingFrame = VADUserStoppedSpeakingFrame
fp = types.ModuleType("pipecat.processors.frame_processor")


class FrameDirection:
    DOWNSTREAM = "down"


class FrameProcessor:
    async def push_frame(self, frame, direction=FrameDirection.DOWNSTREAM):
        pass

    async def process_frame(self, frame, direction):
        pass

    async def broadcast_interruption(self):
        pass


fp.FrameDirection = FrameDirection
fp.FrameProcessor = FrameProcessor
sys.modules.update(
    {
        "pipecat": types.ModuleType("pipecat"),
        "pipecat.frames": types.ModuleType("pipecat.frames"),
        "pipecat.frames.frames": frames,
        "pipecat.processors": types.ModuleType("pipecat.processors"),
        "pipecat.processors.frame_processor": fp,
        "loguru": types.ModuleType("loguru"),
    }
)
sys.modules["loguru"].logger = type(
    "L",
    (),
    {"info": lambda *a, **k: None, "error": lambda *a, **k: None, "warning": lambda *a, **k: None, "exception": lambda *a, **k: None},
)()

from script import CLIP_TAIL_SECONDS, HANDOFF_HOLD_CADENCE_S, HANDOFF_HOLD_MAX_PLAYS, ScriptedIntro  # noqa: E402

CLIP_NOMINAL_S = 0.01  # _EmptyClips payload ~80 samples @ 8kHz


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


class _EmptyClips:
    def get(self, name, lang):
        return b"\x00\x00" * 80

    def get_ulaw(self, name, lang):
        return b"\xff" * 80


async def test_cadence_fires_within_budget() -> None:
    played: list[str] = []
    clock = FakeClock()

    async def slow_handoff():
        await asyncio.sleep(60)

    intro = ScriptedIntro(
        clip_set=_EmptyClips(),
        on_handoff=slow_handoff,
        on_hangup=AsyncMock(),
        handoff_max_wait_s=30.0,
        script_flow="v4",
        intent_llm="off",
        sleep_fn=clock.sleep,
    )
    orig_say = intro.say

    async def track(name: str):
        played.append(name)
        phase = intro._phase
        await orig_say(name)
        intro._phase = "handoff_wait" if phase == "handoff_wait" else intro._phase

    intro.say = track  # type: ignore[method-assign]
    intro._pickup_heard = True
    intro._flow.played.add("greet")
    intro._flow.on_reply("yes")
    intro._flow.on_reply("yes")
    intro._phase = "handoff_wait"
    await intro._handoff_hold_cadence()
    hold_count = sum(1 for c in played if c in ("one_moment", "wait_2"))
    assert hold_count == HANDOFF_HOLD_MAX_PLAYS, (played, hold_count, clock.sleeps)
    # After connecting: wait CADENCE, then (clip+CADENCE)*max_plays, then silence until HANDOFF_MAX_WAIT_S.
    worst_after = (
        HANDOFF_HOLD_CADENCE_S
        + HANDOFF_HOLD_MAX_PLAYS * (CLIP_NOMINAL_S + CLIP_TAIL_SECONDS + HANDOFF_HOLD_CADENCE_S)
    )
    worst_before = 15.0  # HANDOFF_MAX_WAIT_S with zero hold clips (prior dead air until timeout/agent_down)
    cadence_sleeps = sum(1 for s in clock.sleeps if abs(s - HANDOFF_HOLD_CADENCE_S) < 0.01)
    assert cadence_sleeps == HANDOFF_HOLD_MAX_PLAYS, clock.sleeps
    print(
        f"cadence ok holds={hold_count} worst_cap_exhaustion_s={worst_after:.2f} "
        f"before_no_hold_s={worst_before:.1f} fake_clock_sleeps={cadence_sleeps}"
    )


if __name__ == "__main__":
    asyncio.run(test_cadence_fires_within_budget())
    print("ALL PASSED")