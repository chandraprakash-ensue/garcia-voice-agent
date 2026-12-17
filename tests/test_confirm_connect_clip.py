"""Missing confirm_connect WAV must not crash and must still advance dialog."""

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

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
sys.modules["pipecat"] = types.ModuleType("pipecat")
sys.modules["pipecat.frames"] = types.ModuleType("pipecat.frames")
sys.modules["pipecat.frames.frames"] = frames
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
sys.modules["pipecat.processors"] = types.ModuleType("pipecat.processors")
sys.modules["pipecat.processors.frame_processor"] = fp
loguru = types.ModuleType("loguru")
loguru.logger = type("L", (), {"info": lambda *a, **k: None, "error": lambda *a, **k: None, "warning": lambda *a, **k: None, "exception": lambda *a, **k: None})()
sys.modules["loguru"] = loguru

from flow import CallFlow  # noqa: E402
from script import ScriptedIntro  # noqa: E402


class _ClipsMissingConfirm:
    script_lines = None

    def get(self, name, lang):
        if name == "confirm_connect":
            return None
        return b"\x00\x00" * 160

    def get_ulaw(self, name, lang):
        return None


async def test_missing_confirm_connect_fallback_pcm() -> None:
    events: list[str] = []

    class Log:
        def event(self, kind, detail=""):
            events.append(f"{kind}:{detail}")

        def say(self, *a, **k):
            pass

        def stamp(self, *a, **k):
            pass

    intro = ScriptedIntro(
        clip_set=_ClipsMissingConfirm(),
        on_handoff=AsyncMock(),
        on_hangup=AsyncMock(),
        call_log=Log(),
        script_flow="v4",
        intent_llm="off",
    )
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    step = intro._flow.on_reply("okay")
    assert "confirm_connect" in step.clips
    await intro._act(step)
    assert any(
        "clip_missing_tts_runtime" in e or "clip_missing_skip" in e for e in events
    ), events
    assert intro._flow.confirm_connect_played
    assert intro._phase == "listening" or intro._phase == "deciding"
    print("missing confirm_connect fallback ok")


if __name__ == "__main__":
    asyncio.run(test_missing_confirm_connect_fallback_pcm())
    print("ALL PASSED")