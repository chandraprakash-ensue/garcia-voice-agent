"""Hard exit during CONNECTING cancels the pending agent session."""

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

# Pipecat stand-ins (same pattern as test_script_flow).
frames = types.ModuleType("pipecat.frames.frames")


class OutputAudioRawFrame:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio, self.sample_rate, self.num_channels = audio, sample_rate, num_channels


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
    def __init__(self, **kwargs):
        self.pushed = []

    async def process_frame(self, frame, direction):
        pass

    async def push_frame(self, frame, direction=FrameDirection.DOWNSTREAM):
        self.pushed.append(frame)

    async def broadcast_interruption(self):
        pass


fp.FrameDirection = FrameDirection
fp.FrameProcessor = FrameProcessor

loguru = types.ModuleType("loguru")


class _Logger:
    def info(self, *a, **k):
        pass

    def error(self, *a, **k):
        pass

    def warning(self, *a, **k):
        pass

    def exception(self, *a, **k):
        pass


loguru.logger = _Logger()
sys.modules["pipecat"] = types.ModuleType("pipecat")
sys.modules["pipecat.frames"] = types.ModuleType("pipecat.frames")
sys.modules["pipecat.frames.frames"] = frames
sys.modules["pipecat.processors"] = types.ModuleType("pipecat.processors")
sys.modules["pipecat.processors.frame_processor"] = fp
sys.modules["loguru"] = loguru

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from flow import CallFlow  # noqa: E402
from script import ScriptedIntro  # noqa: E402


def test_dnd_during_connecting_sets_cancel_flag() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    f.on_reply("yes")
    f.on_reply("yes")
    step = f.on_reply("yes")
    assert step.then == "ai" and f.state == "connecting" and not f.finished
    step = f.on_reply("do not call me again")
    assert step.then == "hangup" and step.outcome == "do_not_call"
    assert f.cancel_pending_agent is True
    print("dnd during connecting sets cancel flag ok")


def test_wait_bank_in_connecting_no_hear_no_cap() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    f.on_reply("yes")
    f.on_reply("yes")
    f.on_reply("yes")
    s1 = f.on_reply("hello")
    assert s1.clips == ("one_moment",)
    s2 = f.on_reply("can you hear me")
    assert s2.clips == ("wait_2",)
    s3 = f.on_reply("hello")
    assert s3.clips == () and s3.then == "listen"
    assert f.hear_count == 0 and f.hold_count == 0
    assert not f.finished
    print("wait bank in connecting ok")


class _EmptyClips:
    def get(self, name, lang):
        return b"\x00\x00" * 80

    def get_ulaw(self, name, lang):
        return b"\xff" * 80


async def test_dnd_during_connecting_cancels_mocked_agent() -> None:
    stop = AsyncMock()
    hangup = AsyncMock()

    async def slow_handoff():
        await asyncio.sleep(60)

    intro = ScriptedIntro(
        clip_set=_EmptyClips(),
        on_handoff=slow_handoff,
        on_hangup=hangup,
        on_cancel_agent=stop,
        handoff_max_wait_s=25.0,
        script_flow="v4",
        intent_llm="off",
        silence_timeout=7.0,
    )
    intro._pickup_heard = True
    intro._flow.played.add("greet")
    intro._flow.on_reply("yes")
    intro._flow.on_reply("yes")
    step = intro._flow.on_reply("yes")
    assert step.then == "ai"

    await intro._act(step)
    assert intro._phase == "handoff_wait"
    await intro._on_reply("do not call me again")
    await asyncio.sleep(0.1)

    stop.assert_awaited()
    hangup.assert_awaited()
    assert intro._flow.outcome == "do_not_call"
    print("dnd during connecting cancels mocked agent ok")


async def test_not_interested_at_offer_after_preconnect_cancels_agent() -> None:
    stop = AsyncMock()
    hangup = AsyncMock()
    transfer = AsyncMock()

    intro = ScriptedIntro(
        clip_set=_EmptyClips(),
        on_handoff=AsyncMock(),
        on_hangup=hangup,
        on_cancel_agent=stop,
        on_transfer=transfer,
        handoff_max_wait_s=15.0,
        script_flow="v4",
        intent_llm="off",
    )
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    intro._flow.last_clip = "offer"

    step = intro._flow.on_reply("not interested")
    assert step.then == "hangup"
    assert intro._flow.cancel_pending_agent is True
    await intro._act(step)
    stop.assert_awaited_once()
    hangup.assert_awaited()
    print("not interested at offer cancels preconnect ok")


if __name__ == "__main__":
    test_dnd_during_connecting_sets_cancel_flag()
    test_wait_bank_in_connecting_no_hear_no_cap()
    asyncio.run(test_dnd_during_connecting_cancels_mocked_agent())
    asyncio.run(test_not_interested_at_offer_after_preconnect_cancels_agent())
    print("ALL PASSED")
