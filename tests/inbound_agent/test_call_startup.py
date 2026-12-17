"""Tests for inbound 0s greeting, parallel AI connect, hold cadence, and fallbacks."""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

# Pipecat stand-ins (same pattern as test_handoff_cancel / test_script_flow).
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
sys.modules.setdefault("pipecat", types.ModuleType("pipecat"))
sys.modules["pipecat.frames"] = types.ModuleType("pipecat.frames")
sys.modules["pipecat.frames.frames"] = frames
sys.modules["pipecat.processors"] = types.ModuleType("pipecat.processors")
sys.modules["pipecat.processors.frame_processor"] = fp
sys.modules["loguru"] = loguru

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"
for _p in (str(ROOT), str(APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from clip_set import CLIP_NAMES_INBOUND, clip_names_for_flow  # noqa: E402
from flow import CallFlow, outcome_if_hung_up, webhook_outcome  # noqa: E402
from inbound.config import INBOUND_CLIP_NAMES, INBOUND_LINES_PATH  # noqa: E402
from inbound.fallback import transfer_to_fallback  # noqa: E402
import script as script_mod  # noqa: E402
from script_voice import load_script_lines  # noqa: E402

script_mod.CLIP_TAIL_SECONDS = 0.0


class _FakeClips:
    def get(self, name, lang):
        # 1600 bytes @ 8kHz 16-bit = 0.1s clip
        return b"\x00\x00" * 800

    def get_ulaw(self, name, lang):
        return b"\xff" * 800


def test_inbound_clip_manifest_and_lines() -> None:
    names = clip_names_for_flow("inbound")
    assert names == CLIP_NAMES_INBOUND == INBOUND_CLIP_NAMES
    lines = load_script_lines(INBOUND_LINES_PATH, script_flow="inbound")
    for name in INBOUND_CLIP_NAMES:
        assert lines.text_for(name), name
    print("inbound manifest + lines ok")


def test_inbound_outcomes_mapping() -> None:
    f = CallFlow(script_flow="inbound")
    assert outcome_if_hung_up(f) == "inbound_no_speech"
    for outcome in ("inbound_handled", "inbound_no_speech", "human_transfer", "agent_unavailable"):
        wh, extra = webhook_outcome(outcome)
        assert wh in (
            "handoff_to_ai",
            "callback_requested",
            "not_interested",
            "do_not_call",
            "no_clear_answer",
            "no_response",
            "hung_up_early",
        ), (outcome, wh)
    print("inbound outcomes ok")


def test_inbound_parallel_connect_waits_for_welcome_clip() -> None:
    events: list[str] = []

    async def on_connect() -> bool:
        events.append("connect_start")
        await asyncio.sleep(0.02)
        events.append("connect_ready")
        return True

    async def on_release() -> None:
        events.append("release_audio")

    async def noop() -> None:
        pass

    async def run() -> None:
        intro = script_mod.ScriptedIntro(
            clip_set=_FakeClips(),
            on_handoff=noop,
            on_handoff_connect=on_connect,
            on_handoff_release=on_release,
            on_hangup=noop,
            call_direction="inbound",
            script_flow="inbound",
            handoff_max_wait_s=5.0,
            intent_llm="off",
        )
        assert "inbound_greet" in intro._uninterruptible
        await intro.start_inbound()
        await asyncio.sleep(0.05)
        assert intro._phase == "ai", intro._phase
        assert intro.outcome == "inbound_handled", intro.outcome
        assert intro.turns[0]["state"] == "inbound_greet"
        assert events == ["connect_start", "connect_ready", "release_audio"], events

    asyncio.run(run())
    print("inbound parallel connect ok")


def test_inbound_slow_connect_triggers_hold_cadence_and_timeout_fallback() -> None:
    played_clips: list[str] = []
    hangup_called = [False]
    canceled = [False]

    async def slow_connect() -> bool:
        await asyncio.sleep(5.0)
        return True

    async def on_release() -> None:
        pass

    async def on_cancel() -> None:
        canceled[0] = True

    async def on_hangup() -> None:
        hangup_called[0] = True

    async def fallback_yes() -> bool:
        return True

    async def noop() -> None:
        pass

    async def fast_sleep(_secs: float) -> None:
        await asyncio.sleep(0.01)

    # First: slow connect -> hold cadence plays -> timeout triggers human fallback
    async def run_with_fallback() -> None:
        played_clips.clear()
        hangup_called[0] = False
        canceled[0] = False
        intro = script_mod.ScriptedIntro(
            clip_set=_FakeClips(),
            on_handoff=noop,
            on_handoff_connect=slow_connect,
            on_handoff_release=on_release,
            on_hangup=on_hangup,
            on_cancel_agent=on_cancel,
            on_handoff_unavailable=fallback_yes,
            call_direction="inbound",
            script_flow="inbound",
            handoff_max_wait_s=0.25,
            sleep_fn=fast_sleep,
            intent_llm="off",
        )
        intro._handoff_max_wait_s = 0.25
        orig_play = intro._play

        async def spy_play(names):
            played_clips.extend(names)
            return await orig_play(names)

        intro._play = spy_play  # type: ignore[method-assign]
        await intro.start_inbound()
        await asyncio.sleep(0.45)
        assert canceled[0] is True
        assert hangup_called[0] is True
        assert intro.outcome == "human_transfer", intro.outcome
        assert "inbound_greet" in played_clips
        assert any(c in ("one_moment", "wait_2") for c in played_clips), played_clips
        assert "agent_down" not in played_clips

    # Second: no human fallback -> plays agent_down on timeout
    async def fallback_no() -> bool:
        return False

    async def run_without_fallback() -> None:
        played_clips.clear()
        hangup_called[0] = False
        canceled[0] = False
        intro = script_mod.ScriptedIntro(
            clip_set=_FakeClips(),
            on_handoff=noop,
            on_handoff_connect=slow_connect,
            on_handoff_release=on_release,
            on_hangup=on_hangup,
            on_cancel_agent=on_cancel,
            on_handoff_unavailable=fallback_no,
            call_direction="inbound",
            script_flow="inbound",
            handoff_max_wait_s=0.25,
            sleep_fn=fast_sleep,
            intent_llm="off",
        )
        intro._handoff_max_wait_s = 0.25
        orig_play = intro._play

        async def spy_play(names):
            played_clips.extend(names)
            return await orig_play(names)

        intro._play = spy_play  # type: ignore[method-assign]
        await intro.start_inbound()
        await asyncio.sleep(0.45)
        assert canceled[0] is True
        assert hangup_called[0] is True
        assert intro.outcome == "agent_unavailable", intro.outcome
        assert "agent_down" in played_clips, played_clips

    asyncio.run(run_with_fallback())
    asyncio.run(run_without_fallback())
    print("inbound hold cadence + timeout fallback ok")


def test_inbound_fallback_without_number_returns_false() -> None:
    class _DummyBridge:
        async def push_frame(self, _frame):
            pass

    async def run() -> None:
        ok = await transfer_to_fallback(
            fallback_number="",
            call_sid="CA" + "1" * 32,
            clips=_FakeClips(),
            lang="en",
            clip_wire=None,
            bridge=_DummyBridge(),
            playback_rate=8000,
        )
        assert ok is False

    asyncio.run(run())
    print("inbound fallback empty number ok")


if __name__ == "__main__":
    test_inbound_clip_manifest_and_lines()
    test_inbound_outcomes_mapping()
    test_inbound_parallel_connect_waits_for_welcome_clip()
    test_inbound_slow_connect_triggers_hold_cadence_and_timeout_fallback()
    test_inbound_fallback_without_number_returns_false()
    print("ALL PASSED")
