"""Barge-in behavior (text approximation — not live VAD/offset timing)."""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import AudioSink, FakeClock  # noqa: E402


def _install_stubs() -> None:
    if "pipecat.frames.frames" in sys.modules:
        return
    frames = types.ModuleType("pipecat.frames.frames")

    class OutputAudioRawFrame:
        def __init__(self, audio, sample_rate, num_channels):
            self.audio = audio

    class TranscriptionFrame:
        def __init__(self, text, finalized=True):
            self.text = text
            self.finalized = finalized

    frames.OutputAudioRawFrame = OutputAudioRawFrame
    frames.TranscriptionFrame = TranscriptionFrame
    frames.VADUserStartedSpeakingFrame = type("V", (), {})
    frames.VADUserStoppedSpeakingFrame = type("W", (), {})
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
    sys.modules["loguru"].logger = type("L", (), {"info": lambda *a, **k: None, "error": lambda *a, **k: None, "warning": lambda *a, **k: None, "exception": lambda *a, **k: None})()


class _ClipSet:
    def get(self, name: str, lang: str) -> bytes:
        return b"\x00\x00" * 800

    def get_ulaw(self, name, lang):
        return b"\xff" * 80


async def main() -> None:
    _install_stubs()
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.processors.frame_processor import FrameDirection
    from script import ScriptedIntro

    clock = FakeClock()
    sink = AudioSink(clock=clock)
    events: list[str] = []

    class Log:
        def event(self, kind, detail=""):
            events.append(kind)

        def say(self, *a, **k):
            pass

        def stamp(self, *a, **k):
            pass

    intro = ScriptedIntro(
        clip_set=_ClipSet(),
        on_handoff=AsyncMock(),
        on_hangup=AsyncMock(),
        on_cancel_agent=AsyncMock(),
        script_flow="v4",
        intent_llm="off",
        language_lock="en",
        barge_in_min_speech_secs=0.0,
        sleep_fn=clock.sleep,
        uninterruptible_clips=frozenset({"connecting"}),
        call_log=Log(),
    )
    import time

    time.monotonic = clock.monotonic
    asyncio.sleep = clock.sleep  # type: ignore[assignment]

    # Interruptible clip window (offer): VAD+transcript path stops playback.
    intro._phase = "playing"
    intro.playing_clip = "offer"
    sink.clip_started("offer")
    await intro._barge_in()
    offer_end = clock.t
    sink.clip_ended()
    barged_offer = "barge_in" in events

    events.clear()
    intro._phase = "playing"
    intro.playing_clip = "connecting"
    sink.clip_started("connecting")
    await intro.process_frame(TranscriptionFrame("hello"), FrameDirection.DOWNSTREAM)
    protected = intro.playing_clip == "connecting" and intro._pending_text == "hello" and "barge_in" not in events

    print(
        f"PERSONA_TYPE=text_approximation "
        f"sink_offer_window=('offer', 0.0, {offer_end}) "
        f"sink_connecting_window=('connecting', {offer_end}, {clock.t}) "
        f"interruptible_offer_barged={barged_offer} "
        f"uninterruptible_connecting_protected={protected} events={events}"
    )
    assert barged_offer
    assert protected


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL PASSED")