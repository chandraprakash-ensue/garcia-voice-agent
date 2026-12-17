"""Documents pre-fix behavior: callback at offer did not cancel preconnect (reverted logic)."""

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

# pipecat stubs
frames = types.ModuleType("pipecat.frames.frames")


class OutputAudioRawFrame:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio = audio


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
for m in ("pipecat", "pipecat.frames", "pipecat.frames.frames", "pipecat.processors", "pipecat.processors.frame_processor", "loguru"):
    sys.modules.setdefault(m, types.ModuleType(m))
sys.modules["pipecat.frames.frames"] = frames
sys.modules["pipecat.processors.frame_processor"] = fp
sys.modules["loguru"].logger = type("L", (), {"info": lambda *a, **k: None, "error": lambda *a, **k: None, "warning": lambda *a, **k: None, "exception": lambda *a, **k: None})()

from flow import CallFlow  # noqa: E402
from script import ScriptedIntro  # noqa: E402


class _EmptyClips:
    def get(self, name, lang):
        return b"\x00\x00" * 80

    def get_ulaw(self, name, lang):
        return b"\xff" * 80


def _end_pre_fix(self, clips, outcome):
    """Copy of _end before callback_requested / no_response cancel (tranche 1)."""
    if outcome in ("do_not_call", "not_interested", "no_clear_answer", "wrong_person"):
        if self.state == "connecting":
            self.cancel_pending_agent = True
        elif self.last_clip in {"offer", "offer_short", "bridge_ai", "send_info"} or self.state in (
            "offer",
            "send_info",
            "pitch",
            "connecting",
        ):
            self.cancel_pending_agent = True
    self.finished = True
    self.outcome = outcome
    from flow import Step

    return Step(clips, "hangup", outcome)


async def test_callback_without_cancel_flag_is_pre_fix_baseline() -> None:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    f._end = _end_pre_fix.__get__(f, CallFlow)  # type: ignore[method-assign]
    f.on_reply("I'm busy call later")
    step = f.on_reply("call me later")
    assert step.outcome == "callback_requested"
    assert not f.cancel_pending_agent
    print("PRE-FIX baseline (callback): cancel_pending_agent=False")


async def test_callback_with_fix_sets_flag_and_stops() -> None:
    stop = AsyncMock()
    intro = ScriptedIntro(
        clip_set=_EmptyClips(),
        on_handoff=AsyncMock(),
        on_hangup=AsyncMock(),
        on_cancel_agent=stop,
        on_transfer=AsyncMock(),
        script_flow="v4",
        intent_llm="off",
    )
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    intro._phase = "listening"
    await intro._on_reply("I'm busy call later")
    await intro._on_reply("call me later")
    stop.assert_awaited()
    print("POST-FIX: stop_agent awaited on callback exit")


if __name__ == "__main__":
    asyncio.run(test_callback_without_cancel_flag_is_pre_fix_baseline())
    asyncio.run(test_callback_with_fix_sets_flag_and_stops())
    print("ALL PASSED")