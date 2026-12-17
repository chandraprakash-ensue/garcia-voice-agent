"""Hold cadence: real clip durations, sink overlap, release_audio once."""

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

from fakes import AudioSink, FakeClock, MockSarvamBridge, _REAL_ASYNCIO_SLEEP  # noqa: E402

frames = types.ModuleType("pipecat.frames.frames")


class _Out:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio = audio


class _Tx:
    def __init__(self, text):
        self.text = text


frames.OutputAudioRawFrame = _Out
frames.TranscriptionFrame = _Tx
frames.VADUserStartedSpeakingFrame = type("V", (), {})()
frames.VADUserStoppedSpeakingFrame = type("V", (), {})()
fp = types.ModuleType("pipecat.processors.frame_processor")


class FrameDirection:
    DOWNSTREAM = "down"


class FrameProcessor:
    def __init__(self, *args, **kwargs):
        pass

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
        "pipecat.frames.frames": frames,
        "pipecat.processors.frame_processor": fp,
        "loguru": types.ModuleType("loguru"),
    }
)
sys.modules["loguru"].logger = type(
    "L",
    (),
    {
        "info": lambda *a, **k: None,
        "error": lambda *a, **k: None,
        "warning": lambda *a, **k: None,
        "exception": lambda *a, **k: None,
    },
)()

from clip_set import SAMPLE_RATE, SAMPLE_WIDTH, clip_names_for_flow, load_clip_set  # noqa: E402
from script import HANDOFF_HOLD_CADENCE_S, ScriptedIntro  # noqa: E402

REPO_AUDIO = Path(__file__).resolve().parents[1] / "audio"


def _write_wav(path: Path, frames_n: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x01" * frames_n)


def _build_clip_dir(root: Path) -> None:
    en = root / "en"
    en.mkdir(parents=True)
    for src in (REPO_AUDIO / "en").glob("*.wav"):
        shutil.copy2(src, en / src.name)
    for name, frames_n in (
        ("one_moment", 6400),
        ("wait_2", 5600),
        ("pitch_value", 4800),
        ("pitch_demo", 4800),
        ("confirm_connect", 5200),
    ):
        if not (en / f"{name}.wav").is_file():
            _write_wav(en / f"{name}.wav", frames_n)


def _overlap(windows) -> bool:
    for i in range(len(windows) - 1):
        a, b = windows[i], windows[i + 1]
        if a.end is None or b.start is None:
            continue
        if b.start < a.end - 1e-6:
            return True
    return False


async def test_mid_hold_connect_release_once() -> None:
    with tempfile.TemporaryDirectory() as td:
        audio_root = Path(td) / "audio"
        _build_clip_dir(audio_root)
        names = clip_names_for_flow("v4")
        en_dir = audio_root / "en"
        allow_miss = frozenset(n for n in names if not (en_dir / f"{n}.wav").is_file())
        cs = load_clip_set(
            audio_root,
            allow_missing_hi=True,
            names=names,
            allow_missing_en=allow_miss,
        )

        clock = FakeClock()
        sink = AudioSink(clock=clock)
        bridge = MockSarvamBridge(
            connect_delay_s=4.0, wall_clock_handoff=True, clock=clock, sink=sink, agent_audio_s=1.0
        )
        hold_started: list[str] = []

        class Log:
            def event(self, kind, detail=""):
                if kind == "clip_ended" and sink.current is not None:
                    sink.clip_ended()

            def say(self, *a, **k):
                pass

            def stamp(self, *a, **k):
                pass

        async def on_handoff():
            await bridge.on_handoff()
            intro._cancel_handoff_hold_cadence()
            if intro.playing_clip in ("one_moment", "wait_2", "hold_2"):
                intro._play_gen += 1
                await intro._cut_recording()
            await bridge.release_audio()

        intro = ScriptedIntro(
            clip_set=cs,
            on_handoff=on_handoff,
            on_hangup=AsyncMock(),
            handoff_max_wait_s=10.0,
            script_flow="v4",
            intent_llm="off",
            sleep_fn=clock.sleep,
            call_log=Log(),
        )
        import time

        time.monotonic = clock.monotonic  # type: ignore[assignment]

        async def _async_sleep(seconds: float) -> None:
            await clock.sleep(seconds)

        asyncio.sleep = _async_sleep  # type: ignore[assignment]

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

        intro.push_frame = push  # type: ignore[method-assign]

        orig_say = intro.say

        async def say(name: str):
            hold_started.append(name)
            return await orig_say(name)

        intro.say = say  # type: ignore[method-assign]

        async def _cut_hold() -> None:
            intro._cancel_handoff_hold_cadence()
            if intro.playing_clip in ("one_moment", "wait_2", "hold_2"):
                intro._play_gen += 1
                await intro._cut_recording()

        bridge.on_before_agent_live = _cut_hold

        intro._pickup_heard = True
        intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
        intro._flow.state = "offer"
        step = intro._flow.on_reply("yes connect me")
        await intro._act(step)
        connecting_ends = [w for w in sink.windows if w.name == "connecting" and w.end is not None]
        assert connecting_ends, sink.windows
        connect_end = connecting_ends[-1].end
        await _REAL_ASYNCIO_SLEEP(HANDOFF_HOLD_CADENCE_S + 0.3)
        holds = [n for n in hold_started if n in ("one_moment", "wait_2")]
        assert len(holds) >= 1, f"holds_started={holds}"
        hold_windows = [w for w in sink.windows if w.name in ("one_moment", "wait_2")]
        assert hold_windows[0].start >= connect_end + HANDOFF_HOLD_CADENCE_S - 0.05
        await intro._on_reply("go ahead")
        if intro._handoff_task:
            await intro._handoff_task
        if sink.current:
            sink.clip_ended()
        agent_windows = [w for w in sink.windows if w.name == "agent_live"]
        hold_agent_overlap = _overlap(
            [w for w in sink.windows if w.name in ("one_moment", "wait_2", "agent_live")]
        )
        after_agent_holds = [
            w
            for w in hold_windows
            for a in agent_windows
            if a.start is not None and w.start is not None and w.start >= a.start - 1e-6
        ]
        all_windows = [(w.name, w.start, w.end) for w in sink.windows]
        print(
            f"holds_started={len(holds)} release_audio={bridge.release_count} "
            f"connect_at={bridge.connect_at} connect_end={connect_end} "
            f"hold_start={hold_windows[0].start} hold_agent_overlap={hold_agent_overlap} "
            f"all_windows={all_windows}"
        )
        assert bridge.release_count == 1
        assert not hold_agent_overlap
        assert agent_windows, "expected agent_live window after connect"
        assert hold_windows[0].start >= connect_end + HANDOFF_HOLD_CADENCE_S - 0.05
        assert not after_agent_holds, f"hold after agent_live: {after_agent_holds}"


if __name__ == "__main__":
    asyncio.run(test_mid_hold_connect_release_once())
    print("ALL PASSED")