"""stop_agent (on_cancel_agent) on every exit after on_transfer."""

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

# Minimal pipecat stubs (same as test_handoff_cancel).
frames = types.ModuleType("pipecat.frames.frames")


class OutputAudioRawFrame:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio, self.sample_rate, self.num_channels = audio, sample_rate, num_channels


frames.OutputAudioRawFrame = OutputAudioRawFrame


class TranscriptionFrame:
    def __init__(self, text):
        self.text = text


class VADUserStartedSpeakingFrame:
    pass


class VADUserStoppedSpeakingFrame:
    pass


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

from script import ScriptedIntro  # noqa: E402


class _EmptyClips:
    def get(self, name, lang):
        return b"\x00\x00" * 80

    def get_ulaw(self, name, lang):
        return b"\xff" * 80


def _intro(stop: AsyncMock, hangup: AsyncMock, transfer: AsyncMock) -> ScriptedIntro:
    return ScriptedIntro(
        clip_set=_EmptyClips(),
        on_handoff=AsyncMock(),
        on_hangup=hangup,
        on_cancel_agent=stop,
        on_transfer=transfer,
        handoff_max_wait_s=8.0,
        script_flow="v4",
        intent_llm="off",
        silence_timeout=0.05,
    )


async def _prep_offer(intro: ScriptedIntro) -> None:
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    await intro._act(intro._flow.on_reply("yes connect me"))


async def test_no_response_after_transfer() -> None:
    stop, hangup, transfer = AsyncMock(), AsyncMock(), AsyncMock()
    intro = _intro(stop, hangup, transfer)
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    intro._phase = "listening"
    await transfer()
    for _ in range(3):
        step = intro._flow.on_silence()
        await intro._act(step)
        if step.then == "hangup":
            break
    stop.assert_awaited()
    assert intro._flow.outcome == "no_clear_answer"
    print("no_response stop ok")


async def test_dnd_at_connect_ask() -> None:
    stop, hangup, transfer = AsyncMock(), AsyncMock(), AsyncMock()
    intro = _intro(stop, hangup, transfer)
    await _prep_offer(intro)
    await intro._on_reply("do not call me again")
    stop.assert_awaited()
    print("dnd connect-ask stop ok")


async def test_callback_after_transfer() -> None:
    stop, hangup, transfer = AsyncMock(), AsyncMock(), AsyncMock()
    intro = _intro(stop, hangup, transfer)
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    intro._phase = "listening"
    await transfer()
    await intro._on_reply("I'm busy call later")
    await intro._on_reply("call me later")
    stop.assert_awaited()
    assert intro._flow.outcome == "callback_requested"
    print("callback stop ok")


async def test_confirm_then_silence_timeout() -> None:
    stop, hangup, transfer = AsyncMock(), AsyncMock(), AsyncMock()
    intro = _intro(stop, hangup, transfer)
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    intro._phase = "listening"
    await transfer()
    await intro._on_reply("okay")
    for _ in range(3):
        step = intro._flow.on_silence()
        await intro._act(step)
        if step.then == "hangup":
            break
    stop.assert_awaited()
    print("confirm path silence stop ok")


async def test_hangup_not_interested() -> None:
    stop, hangup, transfer = AsyncMock(), AsyncMock(), AsyncMock()
    intro = _intro(stop, hangup, transfer)
    await _prep_offer(intro)
    await intro._on_reply("not interested")
    stop.assert_awaited()
    hangup.assert_awaited()
    print("hangup stop ok")


if __name__ == "__main__":
    asyncio.run(test_no_response_after_transfer())
    asyncio.run(test_dnd_at_connect_ask())
    asyncio.run(test_callback_after_transfer())
    asyncio.run(test_confirm_then_silence_timeout())
    asyncio.run(test_hangup_not_interested())
    print("ALL PASSED")