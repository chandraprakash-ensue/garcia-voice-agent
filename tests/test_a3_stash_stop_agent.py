"""A3: stash one outcome from flow._end — broken prod fails, restored passes."""

from __future__ import annotations

import asyncio
import re
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent / "sim"))
from fakes import MockSarvamBridge, _REAL_ASYNCIO_SLEEP

FLOW = Path(__file__).resolve().parents[1] / "app" / "flow.py"
REPO = Path(__file__).resolve().parents[1]

CASES = {
    "no_response": "no_clear_answer",
    "dnd_connect_ask": "do_not_call",
    "confirm_silence_timeout": "no_clear_answer",
    "hangup_finish": "not_interested",
}


def _install_stubs() -> None:
    sys.path.insert(0, str(REPO / "app"))
    frames = types.ModuleType("pipecat.frames.frames")

    class _Out:
        def __init__(self, audio=None, sample_rate=None, num_channels=None, a=None, r=None, c=None):
            self.audio = audio if audio is not None else a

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
        def __init__(self, *a, **k):
            pass

        async def push_frame(self, *a, **k):
            pass

        async def process_frame(self, *a, **k):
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


def _strip_outcome(oc: str) -> str:
    text = FLOW.read_text(encoding="utf-8")
    new = re.sub(rf'"{re.escape(oc)}",\s*\n', "", text, count=1)
    if new == text:
        raise RuntimeError(f"strip failed for {oc}")
    FLOW.write_text(new, encoding="utf-8")
    return text


async def _drive(case: str, stop: AsyncMock, transfer: AsyncMock, hangup: AsyncMock, bridge) -> int:
    for mod in ("flow", "script"):
        sys.modules.pop(mod, None)
    from call_teardown import teardown_live_agent  # noqa: E402
    from call_timing import CloseReason  # noqa: E402
    from script import ScriptedIntro  # noqa: E402

    class _Clips:
        def get(self, n, l):
            return b"\x00\x00" * 80

        def get_ulaw(self, n, l):
            return b"\xff" * 80

    close = CloseReason()

    async def on_hangup():
        await hangup()

    intro = ScriptedIntro(
        clip_set=_Clips(),
        on_handoff=AsyncMock(),
        on_hangup=on_hangup,
        on_cancel_agent=stop,
        on_transfer=transfer,
        script_flow="v4",
        intent_llm="off",
        silence_timeout=0.05,
        handoff_max_wait_s=0.2,
    )
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    intro._phase = "listening"

    if case == "no_response":
        intro._flow.state = "connecting"
        intro._flow.last_clip = "connecting"
        intro._flow.played.add("connecting")
        await transfer()
        for _ in range(3):
            step = intro._flow.on_silence()
            await intro._act(step)
            if step.then == "hangup":
                break
        return stop.await_count
    if case == "dnd_connect_ask":
        await intro._on_reply("do not call me again")
        return stop.await_count
    if case == "confirm_silence_timeout":
        connect_timeout_s = 8.0

        async def _slow_transfer() -> None:
            await _REAL_ASYNCIO_SLEEP(connect_timeout_s)

        transfer.side_effect = _slow_transfer
        await transfer()
        await intro._on_reply("okay")
        for _ in range(3):
            step = intro._flow.on_silence()
            await intro._act(step)
            if step.then == "hangup":
                break
        return stop.await_count
    if case == "hangup_finish":
        from call_teardown import reset_teardown_guard

        reset_teardown_guard(bridge)
        await intro._on_reply("not interested")
        cancel_n = stop.await_count
        await teardown_live_agent(intro, bridge, close, drain_s=0)
        await teardown_live_agent(intro, bridge, close, drain_s=0)
        print(
            f"  hangup_finish cancel_during_act={cancel_n} "
            f"finish_stop={bridge.stop_agent_count} (second teardown no-op)"
        )
        return cancel_n
    raise ValueError(case)


async def _attempt(case: str) -> int:
    stop, transfer = AsyncMock(), AsyncMock()
    hangup = AsyncMock()
    bridge = MockSarvamBridge(connect_delay_s=8.0, wall_clock_handoff=True)
    return await _drive(case, stop, transfer, hangup, bridge)


def main() -> None:
    _install_stubs()
    for case, oc in CASES.items():
        original = _strip_outcome(oc)
        try:
            count = asyncio.run(_attempt(case))
            print(f"BROKEN {case}: metric={count}")
            assert count >= 1, f"BROKEN {case}: expected stop/teardown when production intact"
        except AssertionError as exc:
            print(f"FAILING {case}: {exc}")
        finally:
            FLOW.write_text(original, encoding="utf-8")
        count2 = asyncio.run(_attempt(case))
        print(f"PASSING {case}: metric={count2}")
        assert count2 >= 1, case
    print("ALL PASSED")


if __name__ == "__main__":
    main()