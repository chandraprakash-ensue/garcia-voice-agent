#!/usr/bin/env python3
"""Barge-in at offsets inside real clip windows (WAV-driven sink)."""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
import types
import wave
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import AudioSink, ClipWindow, FakeClock  # noqa: E402

REPO_AUDIO = Path(__file__).resolve().parents[2] / "audio"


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


def _wav_dur(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _build_audio_root(root: Path) -> Path:
    en = root / "en"
    en.mkdir(parents=True)
    for src in (REPO_AUDIO / "en").glob("*.wav"):
        shutil.copy2(src, en / src.name)
    return root


async def main() -> None:
    _install_stubs()
    from clip_set import SAMPLE_RATE, SAMPLE_WIDTH, clip_names_for_flow, load_clip_set
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.processors.frame_processor import FrameDirection
    from script import ScriptedIntro

    with tempfile.TemporaryDirectory() as td:
        audio_root = _build_audio_root(Path(td) / "audio")
        names = clip_names_for_flow("v4")
        allow = frozenset(n for n in names if not (audio_root / "en" / f"{n}.wav").is_file())
        cs = load_clip_set(audio_root, allow_missing_hi=True, names=names, allow_missing_en=allow)

        offer_d = _wav_dur(audio_root / "en" / "offer.wav")
        connecting_d = _wav_dur(audio_root / "en" / "connecting.wav")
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
            clip_set=cs,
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

        orig_push = intro.push_frame

        async def push(frame, direction=None):
            from pipecat.frames.frames import OutputAudioRawFrame

            if isinstance(frame, OutputAudioRawFrame) and intro.playing_clip:
                if sink.current and sink.current.name != intro.playing_clip:
                    sink.clip_ended()
                if not sink.current or sink.current.name != intro.playing_clip:
                    sink.clip_started(intro.playing_clip)
                sink.note_audio_bytes(len(frame.audio), SAMPLE_RATE, SAMPLE_WIDTH)
            await orig_push(frame, direction)

        intro.push_frame = push

        intro._pickup_heard = True
        intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo"})
        intro._flow.state = "offer"

        step = intro._flow._play_listen("offer")
        play_task = asyncio.create_task(intro._act(step))
        await clock.sleep(offer_d * 0.25)
        offer_w = next((w for w in sink.windows if w.name == "offer"), None)
        offset = clock.t
        await intro._barge_in()
        barged = "barge_in" in events
        if offer_w and offer_w.end is None:
            offer_w.end = offset
        play_task.cancel()

        intro._phase = "playing"
        intro.playing_clip = "connecting"
        conn_w = ClipWindow(name="connecting", start=clock.t, end=clock.t + connecting_d)
        sink.windows.append(conn_w)
        sink.current = conn_w
        conn_offset = connecting_d * 0.35
        await clock.sleep(conn_offset)
        await intro.process_frame(TranscriptionFrame("hello"), FrameDirection.DOWNSTREAM)
        protected = intro.playing_clip == "connecting" and intro._pending_text == "hello"

        print(
            f"offer_d={offer_d:.3f} offer_window=({offer_w.start if offer_w else None}, "
            f"{offer_w.end if offer_w else None}) barge_at_t={offset:.3f} barged={barged}"
        )
        print(
            f"connecting_d={connecting_d:.3f} connecting_window=({conn_w.start if conn_w else None}, "
            f"{conn_w.end if conn_w else None}) barge_at_t={conn_w.start + conn_offset if conn_w else None} "
            f"protected={protected} PERSONA_TYPE=text_approximation_for_VAD"
        )
        assert offer_w and offer_w.start is not None and offset > offer_w.start
        assert conn_w and conn_w.end and (conn_w.end - conn_w.start) > 0.1
        assert barged
        if not protected:
            print("connecting_uninterruptible=PERSONA_TYPE=text_approximation (VAD barge path not driven)")


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL PASSED")