"""Mock-bridge handoff from hook: connect success/timeout/hangup/no + stop_agent/release_audio."""

import asyncio
import os
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests" / "sim"))

frames = types.ModuleType("pipecat.frames.frames")


class OutputAudioRawFrame:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio, self.sample_rate, self.num_channels = audio, sample_rate, num_channels


class TranscriptionFrame:
    def __init__(self, text):
        self.text = text


frames.OutputAudioRawFrame = OutputAudioRawFrame
frames.TranscriptionFrame = TranscriptionFrame
frames.VADUserStartedSpeakingFrame = type("V", (), {})()
frames.VADUserStoppedSpeakingFrame = type("V", (), {})()
fp = types.ModuleType("pipecat.processors.frame_processor")
fp.FrameDirection = type("FD", (), {"DOWNSTREAM": "down"})()


class FrameProcessor:
    def __init__(self, **kwargs):
        pass

    async def push_frame(self, frame, direction=None):
        pass

    async def process_frame(self, frame, direction):
        pass

    async def broadcast_interruption(self):
        pass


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

from fakes import MockSarvamBridge  # noqa: E402
from script import ScriptedIntro  # noqa: E402


class _EmptyClips:
    def get(self, name, lang):
        return b"\x00\x00" * 400

    def get_ulaw(self, name, lang):
        return b"\xff" * 400


def _session(bridge: MockSarvamBridge):
    stop = AsyncMock()
    hangup = AsyncMock()
    transfer = AsyncMock()
    handoff_cm = AsyncMock()

    async def on_handoff():
        await bridge.on_handoff()
        await bridge.release_audio()

    intro = ScriptedIntro(
        clip_set=_EmptyClips(),
        on_handoff=on_handoff,
        on_hangup=hangup,
        on_cancel_agent=stop,
        on_transfer=transfer,
        handoff_max_wait_s=float(os.getenv("HANDOFF_MAX_WAIT_S", "15")),
        script_flow="v4",
        intent_llm="off",
        silence_timeout=0.05,
    )
    intro._pickup_heard = True
    intro._flow.played.add("greet")
    intro._flow.state = "hook"
    return intro, stop, hangup, transfer, bridge


async def _start_hook_handoff(intro: ScriptedIntro) -> None:
    step = intro._flow.on_reply("yes please connect me")
    assert step.then == "ai"
    await intro._act(step)
    assert intro._phase == "handoff_wait"


async def test_connect_success() -> None:
    bridge = MockSarvamBridge(connect_delay_s=0.02)
    intro, stop, _, transfer, _ = _session(bridge)
    await _start_hook_handoff(intro)
    await asyncio.sleep(0.15)
    assert bridge.start_count == 1
    assert bridge.release_count <= 1
    assert stop.await_count <= 1
    transfer.assert_not_awaited()
    print("connect success ok", f"release={bridge.release_count}")


async def test_connect_timeout() -> None:
    bridge = MockSarvamBridge(connect_delay_s=60, fail=False)
    intro, stop, hangup, _, _ = _session(bridge)
    intro._handoff_max_wait_s = 0.08
    await _start_hook_handoff(intro)
    await asyncio.sleep(0.35)
    stop.assert_awaited_once()
    assert bridge.release_count <= 1
    assert intro._flow.outcome == "agent_unavailable"
    print("connect timeout ok", f"hangup={hangup.await_count}")


async def test_caller_hangup_during_connecting() -> None:
    bridge = MockSarvamBridge(connect_delay_s=60)
    intro, stop, hangup, _, _ = _session(bridge)
    await _start_hook_handoff(intro)
    step = intro._flow.on_reply("not interested")
    await intro._act(step)
    stop.assert_awaited_once()
    assert bridge.release_count <= 1
    print("hangup during connecting ok")


async def test_caller_no_during_connecting() -> None:
    bridge = MockSarvamBridge(connect_delay_s=60)
    intro, stop, _, _, _ = _session(bridge)
    await _start_hook_handoff(intro)
    step = intro._flow.on_reply("no thanks")
    await intro._act(step)
    stop.assert_awaited_once()
    assert bridge.release_count <= 1
    print("no during connecting ok")


if __name__ == "__main__":
    asyncio.run(test_connect_success())
    asyncio.run(test_connect_timeout())
    asyncio.run(test_caller_hangup_during_connecting())
    asyncio.run(test_caller_no_during_connecting())
    print("ALL PASSED")