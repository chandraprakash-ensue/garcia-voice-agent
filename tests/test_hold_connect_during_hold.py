"""Connect arrives while a hold clip is playing (fake-clock bridge)."""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
import types
import wave
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "sim"))

from fakes import AudioSink, FakeClock, MockSarvamBridge  # noqa: E402

frames = types.ModuleType("pipecat.frames.frames")


class _Out:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio = audio


class _Tx:
    def __init__(self, text):
        self.text = text


frames.OutputAudioRawFrame = _Out
frames.TranscriptionFrame = _Tx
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

from clip_set import SAMPLE_RATE, SAMPLE_WIDTH, clip_names_for_flow, load_clip_set  # noqa: E402
from script import HANDOFF_HOLD_CADENCE_S, ScriptedIntro  # noqa: E402

REPO_AUDIO = Path(__file__).resolve().parents[1] / "audio"


def _wav_secs(name: str) -> float:
    p = REPO_AUDIO / "en" / f"{name}.wav"
    if not p.is_file():
        return 0.8
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _build_clip_dir(root: Path) -> None:
    en = root / "en"
    en.mkdir(parents=True)
    for src in (REPO_AUDIO / "en").glob("*.wav"):
        shutil.copy2(src, en / src.name)


def _overlap(a_start, a_end, b_start, b_end) -> bool:
    if a_end is None or b_end is None:
        return False
    return b_start < a_end - 1e-6 and a_start < b_end - 1e-6


async def test_connect_during_hold() -> None:
    connecting_s = _wav_secs("connecting")
    one_moment_s = _wav_secs("one_moment")
  # connect after connecting + cadence, during first one_moment
    connect_delay = connecting_s + HANDOFF_HOLD_CADENCE_S + min(one_moment_s * 0.25, 0.25)

    with tempfile.TemporaryDirectory() as td:
        audio_root = Path(td) / "audio"
        _build_clip_dir(audio_root)
        names = clip_names_for_flow("v4")
        allow_miss = frozenset(
            n for n in names if not (audio_root / "en" / f"{n}.wav").is_file()
        )
        cs = load_clip_set(
            audio_root, allow_missing_hi=True, names=names, allow_missing_en=allow_miss
        )
        clock = FakeClock()
        sink = AudioSink(clock=clock)
        hold_names: list[str] = []

        bridge = MockSarvamBridge(
            connect_delay_s=connect_delay,
            wall_clock_handoff=False,
            clock=clock,
            sink=sink,
            agent_audio_s=_wav_secs("offer") or 0.5,
        )

        class Log:
            def event(self, kind, detail=""):
                if kind == "clip_ended" and sink.current:
                    sink.clip_ended()

            def say(self, *a, **k):
                pass

            def stamp(self, *a, **k):
                pass

        async def on_handoff():
            await bridge.on_handoff()
            await bridge.release_audio()

        intro = ScriptedIntro(
            clip_set=cs,
            on_handoff=on_handoff,
            on_hangup=AsyncMock(),
            handoff_max_wait_s=20.0,
            script_flow="v4",
            intent_llm="off",
            sleep_fn=clock.sleep,
            call_log=Log(),
        )
        import time

        time.monotonic = clock.monotonic

        async def _async_sleep(seconds: float) -> None:
            await clock.sleep(seconds)

        asyncio.sleep = _async_sleep

        orig_push = intro.push_frame
        orig_say = intro.say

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

        async def say(name: str):
            hold_names.append(name)
            return await orig_say(name)

        intro.say = say

        intro._pickup_heard = True
        intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
        intro._flow.state = "offer"
        step = intro._flow.on_reply("yes connect me")
        await intro._act(step)
        await clock.sleep(HANDOFF_HOLD_CADENCE_S + 0.05)
        await clock.sleep(min(one_moment_s * 0.2, 0.2))
        if intro._handoff_task and not intro._handoff_task.done():
            pass
        elif intro._handoff_task:
            await intro._handoff_task
        if sink.current:
            sink.clip_ended()

        hold_windows = [w for w in sink.windows if w.name in ("one_moment", "wait_2")]
        agent_windows = [w for w in sink.windows if w.name == "agent_live"]
        connect_at = bridge.connect_at
        assert connect_at is not None
        assert hold_windows, sink.windows
        hw = hold_windows[0]
        assert hw.start <= connect_at <= (hw.end or connect_at), (
            f"connect_at={connect_at} not in hold window [{hw.start},{hw.end}]"
        )
        hold_agent_overlap = any(
            _overlap(w.start, w.end, a.start, a.end)
            for w in hold_windows
            for a in agent_windows
        )
        holds_started = [n for n in hold_names if n in ("one_moment", "wait_2")]
        after_agent_holds = [
            w
            for w in hold_windows
            for a in agent_windows
            if a.start is not None and w.start is not None and w.start >= a.start - 1e-6
        ]
        all_windows = [(w.name, round(w.start or 0, 3), round(w.end or 0, 3)) for w in sink.windows]
        print(
            f"connect_at={connect_at} hold0=[{hw.start:.3f},{hw.end}] "
            f"holds_started={holds_started} holds_started_count={len(hold_windows)} "
            f"release_audio={bridge.release_count} hold_agent_overlap={hold_agent_overlap} "
            f"hold_after_agent_live={after_agent_holds} all_windows={all_windows}"
        )
        assert bridge.release_count == 1
        assert not hold_agent_overlap
        assert len(hold_windows) == len(holds_started)
        assert not after_agent_holds, "hold must not start after agent_live"


if __name__ == "__main__":
    asyncio.run(test_connect_during_hold())
    print("ALL PASSED")