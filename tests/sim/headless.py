"""Drive ScriptedIntro headlessly (script.py path, no live LLM APIs)."""

from __future__ import annotations

import asyncio
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[2]
SIM = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(SIM))

from fake_intent import FAKE_LOG_LINE, build_fake_intent_map  # noqa: E402
from fakes import AudioSink, FakeClock, MockSarvamBridge  # noqa: E402
from mutations import MutationStack  # noqa: E402
from paths import advance_greet_yes_pitch_offer  # noqa: E402


def install_pipecat_stubs() -> None:
    if "pipecat.frames.frames" in sys.modules:
        return
    frames = types.ModuleType("pipecat.frames.frames")

    class OutputAudioRawFrame:
        def __init__(self, audio, sample_rate, num_channels):
            self.audio, self.sample_rate, self.num_channels = audio, sample_rate, num_channels

    class TranscriptionFrame:
        def __init__(self, text, finalized=True):
            self.text = text
            self.finalized = finalized

    frames.OutputAudioRawFrame = OutputAudioRawFrame
    frames.TranscriptionFrame = TranscriptionFrame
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


class _ClipSet:
    def __init__(self, nbytes: int = 160) -> None:
        self._b = b"\x00\x00" * nbytes
        self.clips = {"en": {}, "hi": {}}

    def get(self, name: str, lang: str) -> bytes:
        if name == "confirm_connect" and getattr(self, "drop_confirm", False):
            return None  # type: ignore[return-value]
        return self._b

    def get_ulaw(self, name, lang):
        return b"\xff" * 80


@dataclass
class HeadlessResult:
    persona: dict
    turns: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    handoff: bool = False
    terminated: bool = False
    stop_agent_calls: int = 0
    crashed: bool = False
    sink_windows: list = field(default_factory=list)
    clock_end: float = 0.0
    intent_hits: list[str] = field(default_factory=list)
    release_audio_calls: int = 0
    preconnect_at: float | None = None
    connect_at: float | None = None
    language: str = "en"

    def to_transcript(self) -> dict[str, Any]:
        return {
            "persona": self.persona,
            "turns": self.turns,
            "events": self.events,
            "handoff": self.handoff,
            "terminated": self.terminated,
            "stop_agent_calls": self.stop_agent_calls,
            "crashed": self.crashed,
            "sink_windows": self.sink_windows,
            "clock_end": self.clock_end,
            "intent_hits": self.intent_hits,
        }


def _install_fake_intent(fake_map: dict, res: HeadlessResult) -> Any:
    import intent_llm
    from intent_llm import flow_label

    _orig = intent_llm.classify_unclear

    async def _fake_classify_unclear(
        text: str, state: str, last_clip: str | None, **kwargs: Any
    ) -> dict[str, Any] | None:
        row = fake_map.get(text.strip())
        if not row:
            return None
        res.intent_hits.append(f"{text.strip()!r}:{row.get('source', 'map')}")
        return {
            "intent": row["intent"],
            "confidence": float(row["confidence"]),
            "flow_label": row.get("flow_label") or flow_label(row["intent"]),
            "model": "fake_recording_map",
            "latency_ms": 0,
        }

    intent_llm.classify_unclear = _fake_classify_unclear  # type: ignore[assignment]

    def _restore() -> None:
        intent_llm.classify_unclear = _orig  # type: ignore[assignment]

    return _restore


async def _drain_fragment_merge(intro: Any) -> None:
    """Wait for FRAGMENT_MERGE_MS flush (UNCLEAR finals act after merge in production)."""
    if intro._frag_task and not intro._frag_task.done():
        await intro._frag_task
        return
    if intro._frag_parts:
        await asyncio.sleep(intro._frag_merge_ms / 1000.0 + 0.02)
        if intro._frag_task and not intro._frag_task.done():
            await intro._frag_task


def run_fixture_isolated(persona: dict, *, mutations: dict[str, Any] | None = None) -> HeadlessResult:
    """Fresh process per fixture (no cross-run module leakage)."""
    import json as _json
    import subprocess

    payload = _json.dumps({"persona": persona, "mutations": mutations or {}})
    proc = subprocess.run(
        [sys.executable, str(SIM / "fixture_worker.py")],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(ROOT),
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"fixture_worker failed: {proc.stderr or proc.stdout}")
    data = _json.loads(proc.stdout.strip().splitlines()[-1])
    from types import SimpleNamespace

    res = HeadlessResult(persona=persona)
    res.handoff = bool(data.get("handoff"))
    res.crashed = bool(data.get("crashed"))
    res.intent_hits = list(data.get("intent_hits") or [])
    res.turns = list(data.get("turns") or [])
    res.events = list(data.get("events") or [])
    res.release_audio_calls = int(data.get("release_audio_calls") or 0)
    res.connect_at = data.get("connect_at")
    res.preconnect_at = data.get("preconnect_at")
    res.clock_end = float(data.get("clock_end") or 0)
    res.sink_windows = [
        SimpleNamespace(**w) for w in (data.get("sink_windows") or [])
    ]
    return res


async def run_fixture(
    persona: dict,
    *,
    mutations: dict[str, Any] | None = None,
    isolated: bool = False,
) -> HeadlessResult:
    if isolated:
        return run_fixture_isolated(persona, mutations=mutations)
    from reset_state import clear_pipecat_stubs, reset_app_modules

    clear_pipecat_stubs()
    reset_app_modules()
    install_pipecat_stubs()
    from clip_set import SAMPLE_RATE, SAMPLE_WIDTH  # noqa: E402
    from script import ScriptedIntro  # noqa: E402

    mut = dict(mutations or {})
    if persona.get("allow_phantom_script"):
        mut["allow_phantom_script"] = True
    mstack = MutationStack()
    mstack.apply(mut)

    clock = FakeClock()
    sink = AudioSink(clock=clock)
    fake_map = build_fake_intent_map(ROOT)
    for text, row in (persona.get("synthetic_fake") or {}).items():
        fake_map[text] = row
    stop = AsyncMock()
    transfer = AsyncMock()
    clip_set = _ClipSet()
    if mut.get("force_missing_confirm"):
        clip_set.drop_confirm = True

    class Log:
        def event(self, kind, detail=""):
            res.events.append({"kind": kind, "detail": detail})
            if kind == "clip_ended" and sink.current is not None:
                sink.clip_ended()

        def say(self, *a, **k):
            pass

        def stamp(self, *a, **k):
            pass

    res = HeadlessResult(persona=persona)
    res.events.append({"kind": "harness", "detail": FAKE_LOG_LINE})
    restore_intent = _install_fake_intent(fake_map, res)

    bridge = MockSarvamBridge(
        connect_delay_s=float(mut.get("connect_timeout_s", mut.get("slow_handoff_s", 0.05)))
    )
    bridge.clock = clock
    bridge.sink = sink
    if mut.get("handoff_fail"):
        bridge.fail = True

    _connect_task: asyncio.Task | None = None

    async def _await_connect() -> bool:
        try:
            if _connect_task is not None:
                await _connect_task
            else:
                await bridge.on_handoff()
        except TimeoutError:
            return False
        res.connect_at = bridge.connect_at
        if res.connect_at is not None:
            res.events.append({"kind": "agent_connect", "detail": f"t={res.connect_at}"})
        intro._cancel_handoff_hold_cadence()
        if intro.playing_clip in ("one_moment", "wait_2", "hold_2"):
            intro._play_gen += 1
            await intro._cut_recording()
        return True

    async def on_handoff_connect() -> bool:
        res.events.append({"kind": "handoff_connect_start", "detail": f"t={clock.t}"})
        return await _await_connect()

    async def on_handoff_release() -> None:
        res.events.append({"kind": "handoff_release", "detail": f"t={clock.t}"})
        await bridge.release_audio()

    async def on_handoff() -> None:
        if not await on_handoff_connect():
            return
        await on_handoff_release()

    async def on_transfer_wrapper() -> None:
        res.preconnect_at = clock.t
        res.events.append({"kind": "preconnect_start", "detail": f"t={clock.t}"})
        nonlocal _connect_task
        if _connect_task is None and not mut.get("skip_preconnect_task"):
            _connect_task = asyncio.create_task(bridge.on_handoff())
        await transfer()

    intro = ScriptedIntro(
        clip_set=clip_set,
        on_handoff=on_handoff,
        on_handoff_connect=on_handoff_connect,
        on_handoff_release=on_handoff_release,
        on_hangup=AsyncMock(),
        on_cancel_agent=stop,
        on_transfer=on_transfer_wrapper,
        handoff_max_wait_s=float(mut.get("handoff_max_wait_s", 15.0)),
        script_flow="v4",
        intent_llm=persona.get("intent_llm", "on"),
        line_router="off",
        language_lock="en",
        silence_timeout=0.2,
        sleep_fn=clock.sleep,
        tts_cache_dir=None,
        call_log=Log(),
    )
    if persona.get("zero_frag_merge"):
        intro._frag_merge_ms = 0.0

    import time

    time.monotonic = clock.monotonic  # type: ignore[assignment]

    async def _async_sleep(seconds: float) -> None:
        await clock.sleep(seconds)

    asyncio.sleep = _async_sleep  # type: ignore[assignment]

    async def _wait_for(coro, timeout=None):  # noqa: ANN001
        return await coro

    asyncio.wait_for = _wait_for  # type: ignore[assignment]

    orig_push = intro.push_frame

    async def push(frame, direction=None):
        from pipecat.frames.frames import OutputAudioRawFrame

        if isinstance(frame, OutputAudioRawFrame):
            if intro.playing_clip:
                if sink.current and sink.current.name != intro.playing_clip:
                    sink.clip_ended()
                if not sink.current or sink.current.name != intro.playing_clip:
                    sink.clip_started(intro.playing_clip or "?")
            sink.note_audio_bytes(len(frame.audio), SAMPLE_RATE, SAMPLE_WIDTH)
        await orig_push(frame, direction)

    intro.push_frame = push  # type: ignore[method-assign]

    if persona.get("path") == "greet_offer":
        try:
            await advance_greet_yes_pitch_offer(intro)
        except Exception as exc:
            res.crashed = True
            res.events.append({"kind": "path_error", "detail": repr(exc)})
    elif persona.get("seed_offer", False):
        intro._pickup_heard = True
        intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
        intro._flow.state = "offer"
        intro._flow.last_clip = "offer"
    else:
        intro._pickup_heard = True

    if persona.get("pre_transfer"):
        res.preconnect_at = clock.t
        await on_transfer_wrapper()

    seq = persona.get("sequence") or []

    try:
        for item in seq:
            if isinstance(item, str) and item.startswith("[silence:"):
                secs = float(item.split(":")[1].rstrip("]"))
                await clock.sleep(secs)
                step = intro._flow.on_silence()
                await intro._act(step)
            elif item == "[hangup]":
                break
            elif isinstance(item, str) and item.startswith("[noise:"):
                tok = item[7:-1]
                await intro._on_reply(tok)
            elif isinstance(item, str) and item.startswith("[delay:"):
                secs = float(item.split(":")[1].rstrip("]"))
                await clock.sleep(secs)
            else:
                await intro._on_reply(str(item))
            last = intro.turns[-1] if intro.turns else {}
            res.turns.append(
                {
                    "caller": str(item),
                    "clips": list(last.get("clips") or []),
                    "state": intro._flow.state,
                    "outcome": intro._flow.outcome,
                }
            )
            if intro._flow.finished:
                res.terminated = True
                break
        await _drain_fragment_merge(intro)
        if intro._handoff_task and not intro._handoff_task.done():
            try:
                await intro._handoff_task
            except Exception:
                pass
        intro._cancel_handoff_hold_cadence()
        res.handoff = intro._flow.state == "connecting" or (
            intro._handoff_task is not None
            and intro._handoff_task.done()
            and intro._flow.outcome
            and "handoff" in str(intro._flow.outcome)
        ) or "connecting" in {
            c
            for t in res.turns
            for c in (t.get("clips") or [])
        }
        if intro._flow.outcome in ("handoff_to_ai", "send_info"):
            res.handoff = res.handoff or (intro._phase in ("ai", "handoff_wait"))
        res.language = intro._flow.language
    except Exception as exc:
        res.crashed = True
        res.events.append({"kind": "exception", "detail": repr(exc)})

    res.stop_agent_calls = stop.await_count
    res.release_audio_calls = bridge.release_count
    if sink.current:
        sink.clip_ended()
    res.sink_windows = sink.windows
    res.clock_end = clock.t

    for task in list(intro._tasks):
        if not task.done():
            task.cancel()
    restore_intent()
    mstack.restore()

    return res