"""A3: revert one _end outcome at a time — stop_agent must fail pre-fix, pass post-fix."""

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

frames = types.ModuleType("pipecat.frames.frames")
class _Out:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio = audio


frames.OutputAudioRawFrame = _Out
class _Tx:
    def __init__(self, text):
        self.text = text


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
    "L", (), {"info": lambda *a, **k: None, "error": lambda *a, **k: None, "warning": lambda *a, **k: None, "exception": lambda *a, **k: None}
)()

from flow import CallFlow, Step  # noqa: E402
from script import ScriptedIntro  # noqa: E402


class _EmptyClips:
    def get(self, name, lang):
        return b"\x00\x00" * 80

    def get_ulaw(self, name, lang):
        return b"\xff" * 80


def _preflow() -> CallFlow:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    return f


def _patch_end_without(outcome: str):
    """Pre-fix: cancel_pending_agent only for legacy outcomes except *outcome*."""
    base = (
        "do_not_call",
        "not_interested",
        "no_clear_answer",
        "wrong_person",
        "no_response",
        "callback_requested",
    )
    stripped = tuple(x for x in base if x != outcome)

    def _end(self, clips, oc):
        if oc in stripped:
            if self.state == "connecting":
                self.cancel_pending_agent = True
            elif self.last_clip in {"offer", "offer_short", "bridge_ai", "send_info"} or self.state in (
                "offer",
                "send_info",
                "pitch",
                "connecting",
                "busy",
            ):
                self.cancel_pending_agent = True
        self.finished = True
        self.outcome = oc
        return Step(clips, "hangup", oc)

    return _end


def _intro(stop: AsyncMock, transfer: AsyncMock) -> ScriptedIntro:
    return ScriptedIntro(
        clip_set=_EmptyClips(),
        on_handoff=AsyncMock(),
        on_hangup=AsyncMock(),
        on_cancel_agent=stop,
        on_transfer=transfer,
        handoff_max_wait_s=8.0,
        script_flow="v4",
        intent_llm="off",
        silence_timeout=0.05,
    )


async def _assert_pre_fix(path: str, outcome: str, run) -> None:
    f = _preflow()
    f._end = _patch_end_without(outcome).__get__(f, CallFlow)  # type: ignore[method-assign]
    await run(f)
    assert not f.cancel_pending_agent, f"PRE-FIX {path}: expected cancel_pending_agent=False"
    print(f"PRE-FIX {path}: cancel_pending_agent=False (stop_agent would NOT run)")


async def _assert_post_fix(path: str, run) -> None:
    stop = AsyncMock()
    transfer = AsyncMock()
    intro = _intro(stop, transfer)
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    intro._phase = "listening"
    await run(intro, transfer)
    stop.assert_awaited()
    print(f"POST-FIX {path}: stop_agent awaited")


async def path_no_response() -> None:
    async def pre(f: CallFlow) -> None:
        f.state = "connecting"
        f.last_clip = "connecting"
        f.on_silence()
        f.on_silence()
        f.on_silence()

    async def post(intro: ScriptedIntro, transfer: AsyncMock) -> None:
        intro._flow.state = "connecting"
        intro._flow.last_clip = "connecting"
        intro._flow.played.add("connecting")
        await transfer()
        for _ in range(3):
            step = intro._flow.on_silence()
            await intro._act(step)
            if step.then == "hangup":
                break

    await _assert_pre_fix("no_response", "no_clear_answer", pre)
    await _assert_post_fix("no_response", post)


async def path_dnd_connect_ask() -> None:
    async def pre(f: CallFlow) -> None:
        f.on_reply("do not call me again")

    async def post(intro: ScriptedIntro, transfer: AsyncMock) -> None:
        await intro._on_reply("yes connect me")
        await intro._on_reply("do not call me again")

    await _assert_pre_fix("dnd_connect_ask", "do_not_call", pre)
    await _assert_post_fix("dnd_connect_ask", post)


async def path_confirm_silence() -> None:
    async def pre(f: CallFlow) -> None:
        f.state = "connecting"
        f.last_clip = "connecting"
        f.confirm_connect_played = True
        f.on_silence()
        f.on_silence()
        f.on_silence()

    async def post(intro: ScriptedIntro, transfer: AsyncMock) -> None:
        await transfer()
        await intro._on_reply("okay")
        for _ in range(3):
            step = intro._flow.on_silence()
            await intro._act(step)
            if step.then == "hangup":
                break

    await _assert_pre_fix("confirm_silence_timeout", "no_clear_answer", pre)
    await _assert_post_fix("confirm_silence_timeout", post)


async def path_hangup() -> None:
    async def pre(f: CallFlow) -> None:
        f.on_reply("not interested")

    async def post(intro: ScriptedIntro, transfer: AsyncMock) -> None:
        await intro._on_reply("yes connect me")
        await intro._on_reply("not interested")

    await _assert_pre_fix("hangup_not_interested", "not_interested", pre)
    await _assert_post_fix("hangup_not_interested", post)


if __name__ == "__main__":
    asyncio.run(path_no_response())
    asyncio.run(path_dnd_connect_ask())
    asyncio.run(path_confirm_silence())
    asyncio.run(path_hangup())
    print("ALL PASSED")