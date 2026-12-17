"""finish/teardown must not double-invoke stop_agent."""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "sim"))

from call_teardown import reset_teardown_guard, teardown_live_agent  # noqa: E402
from call_timing import CloseReason  # noqa: E402
from fakes import MockSarvamBridge  # noqa: E402


def _stubs() -> None:
    frames = types.ModuleType("pipecat.frames.frames")
    class _Out:
        def __init__(self, audio, sample_rate, num_channels):
            pass

    class _Tx:
        def __init__(self, text, finalized=True):
            self.text = text
            self.finalized = finalized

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


async def _run() -> None:
    _stubs()
    from script import ScriptedIntro

    class _Clips:
        def get(self, n, l):
            return b"\x00\x00" * 80

        def get_ulaw(self, n, l):
            return b"\xff" * 80

    bridge = MockSarvamBridge()
    close = CloseReason()
    intro = ScriptedIntro(
        clip_set=_Clips(),
        on_handoff=AsyncMock(),
        on_hangup=AsyncMock(),
        intent_llm="off",
        script_flow="v4",
    )
    await teardown_live_agent(intro, bridge, close, drain_s=0)
    await teardown_live_agent(intro, bridge, close, drain_s=0)
    print(f"mock_bridge stop_agent_count={bridge.stop_agent_count}")
    assert bridge.stop_agent_count == 1
    reset_teardown_guard(bridge)
    print("idempotent_teardown ok")


if __name__ == "__main__":
    asyncio.run(_run())
    print("ALL PASSED")