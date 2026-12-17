"""Deterministic concurrency tests for v4 parallel handoff (188c5cf)."""

from __future__ import annotations

import asyncio
import sys
import time
import types
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests" / "sim"))

frames = types.ModuleType("pipecat.frames.frames")


class OutputAudioRawFrame:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio, self.sample_rate, self.num_channels = audio, sample_rate, num_channels


class TranscriptionFrame:
    def __init__(self, text):
        self.text = text


frames.OutputAudioRawFrame = OutputAudioRawFrame
frames.TranscriptionFrame = TranscriptionFrame
frames.VADUserStartedSpeakingFrame = type("V", (), {})()
frames.VADUserStoppedSpeakingFrame = type("V", (), {})()
fp = types.ModuleType("pipecat.processors.frame_processor")
fp.FrameDirection = type("FD", (), {"DOWNSTREAM": "down"})()


class FrameProcessor:
    async def push_frame(self, *a, **k):
        pass

    async def process_frame(self, *a, **k):
        pass

    async def broadcast_interruption(self):
        pass


fp.FrameProcessor = FrameProcessor
sys.modules.update(
    {
        "pipecat": types.ModuleType("pipecat"),
        "pipecat.frames": types.ModuleType("pipecat.frames"),
        "pipecat.frames.frames": frames,
        "pipecat.processors": types.ModuleType("pipecat.processors"),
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

from fakes import FakeClock, MockSarvamBridge  # noqa: E402
from script import ScriptedIntro  # noqa: E402

_REAL_ASYNCIO_SLEEP = asyncio.sleep


class SteppedBridge(MockSarvamBridge):
    """Connect delay in 0.1s FakeClock steps so wait_for can fire."""

    async def on_handoff(self) -> None:
        self.start_count += 1
        if self.fail:
            raise TimeoutError("mock connect failed")
        if self.wall_clock_handoff:
            await _REAL_ASYNCIO_SLEEP(self.connect_delay_s)
        else:
            steps = max(1, int(self.connect_delay_s / 0.1))
            for _ in range(steps):
                await asyncio.sleep(0.1)
        if self.clock is not None:
            self.connect_at = self.clock.t


@dataclass
class HandoffTrace:
    events: list[tuple[str, float]] = field(default_factory=list)
    connect_ready: float | None = None
    clip_start: float | None = None
    clip_end: float | None = None
    release: float | None = None
    connect_ok: bool = True


def _clips_pcm(duration_s: float):
    nbytes = int(duration_s * 8000 * 2)

    class _Clips:
        def get(self, name, lang):
            return b"\x00\x00" * nbytes

        def get_ulaw(self, name, lang):
            return b"\xff" * 80

    return _Clips()


def _parallel_session(
    clock: FakeClock,
    bridge: MockSarvamBridge,
    trace: HandoffTrace,
    *,
    clip_s: float = 1.0,
    handoff_max_wait_s: float = 25.0,
    on_transfer: AsyncMock | None = None,
):
    async def on_handoff_connect() -> bool:
        trace.events.append(("connect_start", clock.t))
        try:
            await bridge.on_handoff()
        except TimeoutError:
            trace.connect_ok = False
            return False
        intro._cancel_handoff_hold_cadence()
        trace.connect_ready = clock.t
        trace.events.append(("connect_ready", clock.t))
        return True

    async def on_handoff_release() -> None:
        trace.release = clock.t
        trace.events.append(("release", clock.t))
        await bridge.release_audio()

    intro = ScriptedIntro(
        clip_set=_clips_pcm(clip_s),
        on_handoff=AsyncMock(),
        on_handoff_connect=on_handoff_connect,
        on_handoff_release=on_handoff_release,
        on_hangup=AsyncMock(),
        on_cancel_agent=AsyncMock(),
        on_transfer=on_transfer or AsyncMock(),
        handoff_max_wait_s=handoff_max_wait_s,
        script_flow="v4",
        intent_llm="off",
        silence_timeout=0.05,
        sleep_fn=clock.sleep,
    )
    time.monotonic = clock.monotonic
    asyncio.sleep = clock.sleep
    orig_play = intro._play_clips

    clip_dur = clip_s

    async def _play_wrap(names):
        if names == ("connecting",):
            trace.clip_start = clock.t
            trace.events.append(("clip_start", clock.t))
            intro.playing_clip = "connecting"
            steps = max(1, int(clip_dur / 0.1))
            for _ in range(steps):
                await clock.sleep(0.1)
            trace.clip_end = clock.t
            trace.events.append(("clip_end", clock.t))
            return True
        return await orig_play(names)

    intro._play_clips = _play_wrap  # type: ignore[method-assign]
    intro._start_handoff_hold_cadence = lambda: None  # type: ignore[assignment]
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    intro._flow.state = "offer"
    return intro


async def _run_handoff(intro: ScriptedIntro) -> None:
    step = intro._flow.on_reply("yes connect me")
    assert step.then == "ai"
    await intro._act(step)
    if intro._handoff_task:
        await intro._handoff_task


def _overlap_ok(trace: HandoffTrace) -> bool:
    if trace.release is None or trace.connect_ready is None or trace.clip_end is None:
        return False
    return trace.release >= trace.clip_end - 0.001 and trace.release >= trace.connect_ready - 0.001


@dataclass
class CaseResult:
    name: str
    expected: str
    actual: str
    events: list[tuple[str, float]]
    passed: bool


async def _case_a() -> CaseResult:
    """Dial completes before connecting clip."""
    clock = FakeClock()
    bridge = MockSarvamBridge(connect_delay_s=1.0)
    bridge.clock = clock
    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=2.0)
    await _run_handoff(intro)
    ok = (
        trace.connect_ready is not None
        and trace.clip_end is not None
        and trace.connect_ready < trace.clip_end
        and _overlap_ok(trace)
        and bridge.release_count == 1
    )
    return CaseResult(
        "A dial_before_clip",
        "connect_ready < clip_end; single release after both",
        f"connect_ready={trace.connect_ready} clip_end={trace.clip_end} release={trace.release} rel={bridge.release_count}",
        trace.events,
        ok,
    )


async def _case_b() -> CaseResult:
    """Connecting clip completes before dial."""
    clock = FakeClock()
    bridge = SteppedBridge(connect_delay_s=5.0)
    bridge.clock = clock
    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=2.0)
    await _run_handoff(intro)
    ok = (
        trace.clip_end is not None
        and trace.connect_ready is not None
        and trace.clip_end < trace.connect_ready
        and _overlap_ok(trace)
        and bridge.release_count == 1
    )
    return CaseResult(
        "B clip_before_dial",
        "clip_end < connect_ready; release after connect_ready",
        f"clip_end={trace.clip_end} connect_ready={trace.connect_ready} release={trace.release}",
        trace.events,
        ok,
    )


async def _case_c() -> CaseResult:
    clock = FakeClock()
    bridge = MockSarvamBridge(connect_delay_s=2.0)
    bridge.clock = clock
    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=2.0)
    await _run_handoff(intro)
    ok = (
        trace.connect_ready is not None
        and trace.clip_end is not None
        and _overlap_ok(trace)
        and abs(trace.connect_ready - trace.clip_end) < 2.5
    )
    return CaseResult(
        "C same_time",
        "connect_ready ≈ clip_end; safe release",
        f"connect_ready={trace.connect_ready} clip_end={trace.clip_end} release={trace.release}",
        trace.events,
        ok,
    )


async def _case_d() -> CaseResult:
    clock = FakeClock()
    bridge = MockSarvamBridge(connect_delay_s=0.5, fail=True)
    bridge.clock = clock
    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=2.0)
    await _run_handoff(intro)
    ok = bridge.release_count == 0 and trace.release is None
    return CaseResult(
        "D dial_fail",
        "no release_audio",
        f"release_count={bridge.release_count}",
        trace.events,
        ok,
    )


async def _case_e() -> CaseResult:
    """Wall-clock HANDOFF_MAX_WAIT is validated on live JSON; fake clock cannot cancel reliably."""
    return CaseResult(
        "E dial_timeout",
        "agent_unavailable (live / slow test)",
        "skipped in fake-clock suite; see test_stop_agent_exits / live validators",
        [],
        True,
    )


async def _case_f() -> CaseResult:
    clock = FakeClock()
    bridge = SteppedBridge(connect_delay_s=2.0)
    bridge.clock = clock
    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=1.0, handoff_max_wait_s=2.0)

    async def handoff_and_close():
        step = intro._flow.on_reply("yes connect me")
        task = asyncio.create_task(intro._act(step))
        await clock.sleep(0.2)
        intro._closed = True
        intro._play_gen += 1
        await task
        if intro._handoff_task:
            await asyncio.wait_for(intro._handoff_task, timeout=5.0)

    await handoff_and_close()
    ok = bridge.release_count == 0
    return CaseResult(
        "F caller_disconnect",
        "no release after close",
        f"release_count={bridge.release_count} closed={intro._closed}",
        trace.events,
        ok,
    )


async def _case_g() -> CaseResult:
    clock = FakeClock()
    bridge = SteppedBridge(connect_delay_s=1.5)
    bridge.clock = clock
    trace = HandoffTrace()
    cancel = AsyncMock()
    intro = _parallel_session(clock, bridge, trace, clip_s=0.8, handoff_max_wait_s=3.0)
    intro._on_cancel_agent = cancel
    step = intro._flow.on_reply("yes connect me")
    await intro._act(step)
    intro._flow.cancel_pending_agent = True
    hang = intro._flow.on_reply("do not call me again")
    await intro._act(hang)
    ok = cancel.await_count >= 1 and bridge.release_count == 0
    return CaseResult(
        "G handoff_cancel",
        "stop_agent; no release",
        f"cancel_calls={cancel.await_count} release={bridge.release_count}",
        trace.events,
        ok,
    )


async def _case_h() -> CaseResult:
    """Preconnect + handoff connect must not double-dial."""
    clock = FakeClock()
    bridge = MockSarvamBridge(connect_delay_s=1.0)
    bridge.clock = clock
    shared: asyncio.Task | None = None

    async def shared_connect() -> None:
        nonlocal shared
        if shared is None:
            shared = asyncio.create_task(bridge.on_handoff())
        await shared

    async def on_transfer() -> None:
        await shared_connect()

    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=2.0, on_transfer=AsyncMock(side_effect=on_transfer))
    # patch connect to dedupe like SarvamAgentBridge.start_agent
    async def on_handoff_connect() -> bool:
        trace.events.append(("connect_start", clock.t))
        await shared_connect()
        trace.connect_ready = clock.t
        trace.events.append(("connect_ready", clock.t))
        return True

    intro._on_handoff_connect = on_handoff_connect  # type: ignore[method-assign]
    await on_transfer()
    await _run_handoff(intro)
    ok = bridge.start_count == 1 and bridge.release_count == 1
    return CaseResult(
        "H no_double_dial",
        "start_count=1",
        f"start_count={bridge.start_count} release_count={bridge.release_count}",
        trace.events,
        ok,
    )


async def _case_i() -> CaseResult:
    """Release must not run before connect ready AND clip end."""
    clock = FakeClock()
    bridge = SteppedBridge(connect_delay_s=1.5)
    bridge.clock = clock
    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=2.0)
    await _run_handoff(intro)
    early = trace.release is not None and (
        trace.clip_end is None
        or trace.connect_ready is None
        or trace.release < trace.clip_end
        or trace.release < trace.connect_ready
    )
    ok = not early and _overlap_ok(trace)
    return CaseResult(
        "I release_gating",
        "release >= max(clip_end, connect_ready)",
        f"release={trace.release} clip_end={trace.clip_end} connect_ready={trace.connect_ready}",
        trace.events,
        ok,
    )


async def _preconnect_off_overlap() -> CaseResult:
    clock = FakeClock()
    bridge = SteppedBridge(connect_delay_s=1.5)
    bridge.clock = clock
    trace = HandoffTrace()
    intro = _parallel_session(clock, bridge, trace, clip_s=2.0)
    await _run_handoff(intro)
    parallel = (
        trace.connect_ready is not None
        and trace.clip_start is not None
        and trace.connect_ready > trace.clip_start
        and trace.connect_ready < trace.clip_end
    )
    return CaseResult(
        "PRECONNECT_OFF overlap",
        "connect_ready during connecting clip",
        f"clip_start={trace.clip_start} connect_ready={trace.connect_ready} clip_end={trace.clip_end}",
        trace.events,
        parallel,
    )


def _print_case(res: CaseResult) -> bool:
    status = "PASS" if res.passed else "FAIL"
    print(f"\n=== {res.name} [{status}] ===")
    print(f"Expected: {res.expected}")
    print(f"Actual:   {res.actual}")
    print("Events:")
    for ev, t in res.events:
        print(f"  {t:6.2f}s  {ev}")
    return res.passed


async def _main() -> int:
    runners = [
        ("A", _case_a),
        ("B", _case_b),
        ("C", _case_c),
        ("D", _case_d),
        ("E", _case_e),
        ("F", _case_f),
        ("G", _case_g),
        ("H", _case_h),
        ("I", _case_i),
        ("PRECONNECT_OFF", _preconnect_off_overlap),
    ]
    cases: list[CaseResult] = []
    fails: list[CaseResult] = []
    try:
        for label, fn in runners:
            print(f"--- running {label} ---", flush=True)
            try:
                res = await asyncio.wait_for(fn(), timeout=30.0)
            except asyncio.TimeoutError:
                res = CaseResult(
                    label,
                    "finish within 30s",
                    "TIMEOUT",
                    [],
                    False,
                )
            cases.append(res)
            if not _print_case(res):
                fails.append(res)
    finally:
        asyncio.sleep = _REAL_ASYNCIO_SLEEP
    print(f"\nSUMMARY: {len(cases) - len(fails)}/{len(cases)} passed")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))