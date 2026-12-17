"""Runtime missing clip: TTS branch vs skip branch (no placeholder tone)."""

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
for m in (
    "pipecat",
    "pipecat.frames",
    "pipecat.frames.frames",
    "pipecat.processors",
    "pipecat.processors.frame_processor",
    "loguru",
):
    sys.modules[m] = types.ModuleType(m)
sys.modules["pipecat.frames.frames"] = frames
sys.modules["pipecat.processors.frame_processor"] = fp
sys.modules["loguru"].logger = type(
    "L",
    (),
    {"info": lambda *a, **k: None, "error": lambda *a, **k: None, "warning": lambda *a, **k: None, "exception": lambda *a, **k: None},
)()

from script import ScriptedIntro  # noqa: E402


class _ClipsNoConfirm:
    def get(self, name, lang):
        if name == "confirm_connect":
            return None
        return b"\x00\x00" * 160

    def get_ulaw(self, name, lang):
        return None

    clips = {"en": {}}


async def test_skip_when_no_tts() -> None:
    events: list[str] = []

    class Log:
        def event(self, kind, detail=""):
            events.append(kind)

        def say(self, *a, **k):
            pass

        def stamp(self, *a, **k):
            pass

    intro = ScriptedIntro(
        clip_set=_ClipsNoConfirm(),
        on_handoff=AsyncMock(),
        on_hangup=AsyncMock(),
        call_log=Log(),
        script_flow="v4",
        intent_llm="off",
        tts_cache_dir=None,
    )
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    step = intro._flow.on_reply("ok")
    await intro._act(step)
    assert "clip_missing_skip" in events
    assert "clip_missing_fallback" not in events
    print("skip branch ok")


async def test_runtime_tts_when_cache_configured(monkeypatch=None) -> None:
    async def fake_synth(tts_string: str, clip_name: str = "") -> bytes:
        return b"\x02\x00" * 400

    import tts_clip_set as tcs

    orig = tcs.synthesize_clip_runtime

    async def wrap(name, lines, cache_dir, synthesize_fn=None):
        return await fake_synth("x", name)

    tcs.synthesize_clip_runtime = wrap
    events: list[str] = []

    class Log:
        def event(self, kind, detail=""):
            events.append(kind)

        def say(self, *a, **k):
            pass

        def stamp(self, *a, **k):
            pass

    intro = ScriptedIntro(
        clip_set=_ClipsNoConfirm(),
        on_handoff=AsyncMock(),
        on_hangup=AsyncMock(),
        call_log=Log(),
        script_flow="v4",
        intent_llm="off",
        tts_cache_dir="/tmp/tts_cache_test",
    )
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    step = intro._flow.on_reply("ok")
    await intro._act(step)
    assert "clip_missing_tts_runtime" in events
    tcs.synthesize_clip_runtime = orig
    print("tts runtime branch ok")


if __name__ == "__main__":
    asyncio.run(test_skip_when_no_tts())
    asyncio.run(test_runtime_tts_when_cache_configured())
    print("ALL PASSED")