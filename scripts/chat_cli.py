#!/usr/bin/env python3
"""Interactive text chat for v4 ScriptedIntro (headless harness, real intent LLM).

What this does NOT cover:
- No live STT, VAD, audio timing, echo, or Sarvam voice-agent latency.
- Handoff is mocked (MockSarvamBridge); no real dashboard agent audio.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import wave
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "tests" / "sim"
ENV_FILE = ROOT / ".env"

DEFAULT_NOISE = ("ଆଜ୍ଞା।", "हूँ")
CHARS_PER_SEC = 13.5  # fallback when neither WAV nor TTS cache is available
HELP_NOT_COVERED = (
    "Does NOT cover: live STT, VAD, real playout, echo, Sarvam agent connect latency; handoff is mocked."
)


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def apply_chat_env() -> None:
    load_dotenv(ENV_FILE)
    os.environ["SCRIPT_FLOW"] = "v4"
    if os.getenv("CHAT_DRY_RUN") == "1":
        os.environ["INTENT_LLM"] = "off"
    elif "INTENT_LLM" not in os.environ:
        os.environ["INTENT_LLM"] = "on"
    os.environ["LANGUAGE_LOCK"] = "en"
    os.environ["STT_GATE_MODE"] = "shadow"
    if not os.getenv("FRAGMENT_MERGE_MS"):
        os.environ["FRAGMENT_MERGE_MS"] = "500"


def bootstrap_paths() -> None:
    sys.path.insert(0, str(ROOT / "app"))
    sys.path.insert(0, str(SIM))


@dataclass(frozen=True)
class ClipTiming:
    duration_s: float
    source: str  # measured_wav | measured_tts_cache | estimated


def _wav_duration_s(path: Path, sample_rate: int) -> float | None:
    try:
        with wave.open(str(path), "rb") as w:
            if w.getframerate() != sample_rate or w.getnchannels() != 1 or w.getsampwidth() != 2:
                return None
            return w.getnframes() / float(sample_rate)
    except (OSError, wave.Error):
        return None


def _pcm_duration_s(pcm: bytes, sample_rate: int, sample_width: int) -> float:
    return len(pcm) / float(sample_rate * sample_width)


def build_clip_timings(lines, *, root: Path, script_flow: str = "v4") -> dict[str, ClipTiming]:
    from clip_set import SAMPLE_RATE, SAMPLE_WIDTH, clip_names_for_flow, load_clip
    from sarvam_tts import settings
    from tts_clip_set import cache_key, read_cache

    audio_en = root / "audio" / "en"
    cache_dir = root / "tts_cache"
    cfg = settings()
    out: dict[str, ClipTiming] = {}

    for name in clip_names_for_flow(script_flow):
        wav = audio_en / f"{name}.wav"
        if wav.is_file():
            raw_dur = _wav_duration_s(wav, SAMPLE_RATE)
            if raw_dur is not None:
                try:
                    pcm = load_clip(wav, SAMPLE_RATE)
                    out[name] = ClipTiming(
                        _pcm_duration_s(pcm, SAMPLE_RATE, SAMPLE_WIDTH),
                        "measured_wav",
                    )
                    continue
                except (OSError, ValueError):
                    out[name] = ClipTiming(raw_dur, "measured_wav")
                    continue
        try:
            tts_string = lines.tts_input_for(name)
        except KeyError:
            tts_string = name
        key = cache_key(
            tts_string,
            model=cfg["model"],
            speaker=cfg["speaker"],
            pace=cfg["pace"],
            temperature=cfg["temperature"],
            sample_rate=cfg["sample_rate"],
        )
        pcm = read_cache(cache_dir / f"{key}.pcm")
        if pcm:
            out[name] = ClipTiming(
                _pcm_duration_s(pcm, SAMPLE_RATE, SAMPLE_WIDTH),
                "measured_tts_cache",
            )
            continue
        try:
            text = lines.text_for(name)
        except KeyError:
            text = name
        out[name] = ClipTiming(max(0.35, len(text) / CHARS_PER_SEC), "estimated")

    out.setdefault("agent_live", ClipTiming(1.5, "estimated"))
    return out


def _load_measured_pcm(
    lines,
    timings: dict[str, ClipTiming],
    *,
    root: Path,
) -> dict[str, bytes]:
    from clip_set import SAMPLE_RATE, load_clip
    from sarvam_tts import settings
    from tts_clip_set import cache_key, read_cache

    pcm: dict[str, bytes] = {}
    audio_en = root / "audio" / "en"
    cache_dir = root / "tts_cache"
    cfg = settings()
    for name, timing in timings.items():
        if timing.source == "measured_wav":
            wav = audio_en / f"{name}.wav"
            try:
                pcm[name] = load_clip(wav, SAMPLE_RATE)
            except (OSError, ValueError, KeyError):
                pass
        elif timing.source == "measured_tts_cache":
            try:
                tts_string = lines.tts_input_for(name)
            except KeyError:
                continue
            key = cache_key(
                tts_string,
                model=cfg["model"],
                speaker=cfg["speaker"],
                pace=cfg["pace"],
                temperature=cfg["temperature"],
                sample_rate=cfg["sample_rate"],
            )
            raw = read_cache(cache_dir / f"{key}.pcm")
            if raw:
                pcm[name] = raw
    return pcm


def timing_banner(timings: dict[str, ClipTiming]) -> str:
    measured = sum(1 for t in timings.values() if t.source != "estimated")
    estimated = sum(1 for t in timings.values() if t.source == "estimated")
    return (
        "CHAT_TIMING: clip advance uses measured WAV/TTS-cache duration where available "
        f"({measured} measured, {estimated} estimated); FakeClock still omits real playout/STT."
    )


class _ClipSet:
    def __init__(self, timings: dict[str, ClipTiming], pcm: dict[str, bytes]) -> None:
        self._timings = timings
        self._pcm = pcm
        self.clips = {"en": {}, "hi": {}}

    def get(self, name: str, lang: str) -> bytes:
        if name in self._pcm:
            return self._pcm[name]
        dur = self._timings.get(name, ClipTiming(0.5, "estimated")).duration_s
        nbytes = int(dur * 8000 * 2)
        return b"\x00\x00" * max(1, nbytes // 2)

    def get_ulaw(self, name: str, lang: str) -> bytes:
        dur = self._timings.get(name, ClipTiming(0.5, "estimated")).duration_s
        return b"\xff" * max(1, int(dur * 8000))


async def drain_fragment_merge(intro: Any) -> None:
    if intro._frag_task and not intro._frag_task.done():
        await intro._frag_task
        return
    if intro._frag_parts:
        await asyncio.sleep(intro._frag_merge_ms / 1000.0 + 0.02)
        if intro._frag_task and not intro._frag_task.done():
            await intro._frag_task


class ChatSession:
    def __init__(self) -> None:
        from headless import install_pipecat_stubs  # noqa: E402
        from reset_state import clear_pipecat_stubs, reset_app_modules  # noqa: E402
        from fakes import AudioSink, FakeClock, MockSarvamBridge  # noqa: E402
        from clip_set import SAMPLE_RATE, SAMPLE_WIDTH  # noqa: E402
        from call_log import CallLog  # noqa: E402
        from script import ScriptedIntro  # noqa: E402
        from script_voice import load_script_lines  # noqa: E402
        from classify import classify  # noqa: E402

        clear_pipecat_stubs()
        reset_app_modules()
        apply_chat_env()
        install_pipecat_stubs()

        self._mutation_stack = None
        self._mut_dict: dict[str, Any] = {}
        raw_mut = os.getenv("CHAT_MUTATION_JSON", "").strip()
        if raw_mut:
            from mutations import MutationStack  # noqa: E402

            try:
                mut = json.loads(raw_mut)
            except json.JSONDecodeError as exc:
                print(f"STOP: invalid CHAT_MUTATION_JSON: {exc}")
                sys.exit(1)
            if not isinstance(mut, dict):
                print("STOP: CHAT_MUTATION_JSON must be a JSON object")
                sys.exit(1)
            self._mut_dict = mut
            self._mutation_stack = MutationStack()
            self._mutation_stack.apply(mut)
            applied = sorted(k for k, v in mut.items() if v)
            print(f"CHAT_MUTATION_JSON applied: {applied}")

        import intent_llm  # noqa: E402

        self._classify = classify
        self._lines = load_script_lines(ROOT / "script" / "lines.json", script_flow="v4")
        self._clip_timings = build_clip_timings(self._lines, root=ROOT)
        self._clip_durations = {k: v.duration_s for k, v in self._clip_timings.items()}
        self._clip_pcm = _load_measured_pcm(self._lines, self._clip_timings, root=ROOT)
        self._timing_banner = timing_banner(self._clip_timings)
        self._llm_wall_calls: list[dict[str, Any]] = []
        self.clock = FakeClock()
        self.sink = AudioSink(clock=self.clock)
        time.monotonic = self.clock.monotonic  # type: ignore[assignment]
        self.call_log = CallLog()
        clock_ref = self.clock
        self.call_log.t_ms = lambda: int(round(clock_ref.t * 1000))  # type: ignore[method-assign]
        self.stop = AsyncMock()
        self.transfer = AsyncMock()
        self.clip_set = _ClipSet(self._clip_timings, self._clip_pcm)
        connect_delay_s = float(
            self._mut_dict.get("connect_timeout_s")
            or self._mut_dict.get("slow_handoff_s")
            or 0.05
        )
        self.bridge = MockSarvamBridge(
            connect_delay_s=connect_delay_s, wall_clock_handoff=True
        )
        self.bridge.clock = self.clock
        self.bridge.sink = self.sink
        self.handoff_announced = False
        self.finished = False
        self._stop_after_llm = False
        self._stop_agent_record: dict[str, Any] = {}

        unintr = frozenset(
            n.strip()
            for n in os.getenv("UNINTERRUPTIBLE_CLIPS", "connecting").split(",")
            if n.strip()
        )

        async def on_transfer_wrapper() -> None:
            self.call_log.event("preconnect_start", f"t={self.clock.t}")
            await self.transfer()

        async def on_handoff() -> None:
            await self.bridge.on_handoff()
            self.call_log.event("handoff_complete", f"t={self.bridge.connect_at}")
            intro._cancel_handoff_hold_cadence()
            if intro.playing_clip in ("one_moment", "wait_2", "hold_2"):
                intro._play_gen += 1
                await intro._cut_recording()
            await self.bridge.release_audio()
            if not self.handoff_announced:
                self.handoff_announced = True
                print("[handoff to AI assistant - mocked]")

        intro = ScriptedIntro(
            clip_set=self.clip_set,
            on_handoff=on_handoff,
            on_hangup=AsyncMock(),
            on_cancel_agent=self.stop,
            on_transfer=on_transfer_wrapper,
            handoff_max_wait_s=float(os.getenv("HANDOFF_MAX_WAIT_S", "15") or 15),
            script_flow="v4",
            intent_llm="on",
            line_router="off",
            language_lock="en",
            silence_timeout=0.2,
            sleep_fn=self.clock.sleep,
            tts_cache_dir=None,
            call_log=self.call_log,
            uninterruptible_clips=unintr,
        )
        self.intro = intro
        self._unintr = unintr
        self._sample_rate = SAMPLE_RATE
        self._sample_width = SAMPLE_WIDTH

        async def _async_sleep(seconds: float) -> None:
            await self.clock.sleep(seconds)

        asyncio.sleep = _async_sleep  # type: ignore[assignment]

        async def _wait_for(coro, timeout=None):  # noqa: ANN001
            return await coro

        asyncio.wait_for = _wait_for  # type: ignore[assignment]

        orig_push = intro.push_frame

        async def push(frame, direction=None):
            from pipecat.frames.frames import OutputAudioRawFrame

            if isinstance(frame, OutputAudioRawFrame):
                if intro.playing_clip:
                    if self.sink.current and self.sink.current.name != intro.playing_clip:
                        self.sink.clip_ended()
                    if not self.sink.current or self.sink.current.name != intro.playing_clip:
                        self.sink.clip_started(intro.playing_clip or "?")
                        self.call_log.event("clip_started", intro.playing_clip or "")
                self.sink.note_audio_bytes(len(frame.audio), SAMPLE_RATE, SAMPLE_WIDTH)
            await orig_push(frame, direction)

        intro.push_frame = push  # type: ignore[method-assign]

        self._intent_llm = intent_llm
        self._wrap_intent_llm_wall_clock()

    def _wrap_intent_llm_wall_clock(self) -> None:
        import intent_llm  # noqa: E402

        orig = intent_llm.classify_unclear
        session = self

        async def classify_unclear_wrapped(*args, **kwargs):  # noqa: ANN002, ANN003
            t0 = time.perf_counter()
            result = await orig(*args, **kwargs)
            wall_ms = int((time.perf_counter() - t0) * 1000)
            transcript = (args[0] if args else kwargs.get("text") or "").strip()
            api_ms = result.get("latency_ms") if isinstance(result, dict) else None
            session._llm_wall_calls.append(
                {
                    "transcript": transcript[:200],
                    "wall_ms_measured": wall_ms,
                    "api_latency_ms": api_ms,
                    "timing": "measured",
                    "note": (
                        "measured from this machine to Sarvam, not from the production server"
                    ),
                }
            )
            return result

        intent_llm.classify_unclear = classify_unclear_wrapped  # type: ignore[assignment]

    def spoken(self, clip: str) -> str:
        try:
            return self._lines.text_for(clip)
        except KeyError:
            return f"<{clip}>"

    def clip_duration(self, clip: str) -> float:
        return self._clip_durations.get(clip, 0.5)

    def _gates_since(self, n: int) -> list[str]:
        events = self.call_log.events
        out: list[str] = []
        for row in events[n:]:
            if row.get("event") == "gate_would_drop":
                out.append(row.get("message") or row.get("event", ""))
        return out

    def _llm_row(self, text: str) -> dict | None:
        for row in reversed(self.intro.intent_llm_stats):
            if (row.get("transcript") or "").strip() == text.strip():
                return row
        return None

    def _print_agent(self, clips: list[str]) -> None:
        for c in clips:
            print(f"AGENT clip={c}: {self.spoken(c)}")

    def _debug_line(
        self,
        text: str,
        *,
        gate_msgs: list[str],
        rule_label: str | None = None,
    ) -> None:
        intro = self.intro
        turn = intro.turns[-1] if intro.turns else {}
        rule = rule_label if rule_label is not None else (turn.get("rule_label") or turn.get("intent") or "")
        if not rule and text.strip():
            rule = self._classify(text)
        llm = self._llm_row(text)
        if llm:
            llm_l = llm.get("flow_label") or llm.get("intent") or ""
            conf = llm.get("confidence", "")
        else:
            llm_l, conf = "", ""
        wall_row = None
        if llm:
            wall_row = next(
                (
                    r
                    for r in reversed(self._llm_wall_calls)
                    if r.get("transcript") == text.strip()[:200]
                ),
                self._llm_wall_calls[-1] if self._llm_wall_calls else None,
            )
        llm_timing = ""
        if wall_row:
            api = wall_row.get("api_latency_ms")
            llm_timing = f" llm_wall_ms={wall_row['wall_ms_measured']}"
            if api is not None:
                llm_timing += f" llm_api_ms={api}"
        acc = turn.get("accepted_by") or ""
        gate = turn.get("gate_action") or "pass"
        if gate_msgs:
            gate = f"{gate}; gate_would_drop={gate_msgs!r}"
        ho = intro._flow.state == "connecting" or intro._phase in ("ai", "handoff_wait") or self.handoff_announced
        print(
            f"DEBUG state={intro._flow.state} rule_label={rule!r} "
            f"intent_llm={llm_l!r} conf={conf} accepted_by={acc!r} "
            f"gate_action={gate!r} handoff={ho}{llm_timing}"
        )

    def _check_llm_fail(self, text: str, rule_label: str) -> None:
        if rule_label != "UNCLEAR" or self.intro._intent_llm != "on":
            return
        row = self._llm_row(text)
        if row is None:
            return
        if row.get("error") == "unavailable" and row.get("timed_out") and not row.get("intent"):
            print(
                "STOP: Intent LLM call failed or unavailable "
                f"(transcript={text!r}). Check SARVAM_API_KEY and network."
            )
            sys.exit(1)

    async def play_greet(self) -> None:
        intro = self.intro
        intro._pickup_heard = True
        opening = {
            "state": "greet",
            "caller": None,
            "intent": None,
            "clips": ["greet"],
            "language": intro._flow.language,
        }
        self.call_log.stamp(opening)
        intro.turns.append(opening)
        n_ev = len(self.call_log.events)
        await intro._play(("greet",))
        self.sink.clip_ended()
        self.call_log.event("clip_ended", "greet")
        self._print_agent(["greet"])
        self._debug_line("", gate_msgs=self._gates_since(n_ev))
        intro._listen()

    async def seed_offer(self) -> None:
        intro = self.intro
        intro._pickup_heard = True
        intro._flow.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
        intro._flow.state = "offer"
        intro._flow.last_clip = "offer"
        print("AGENT (seed): at connect-ask state=offer")

    async def interrupt_during_greet(self, text: str) -> None:
        intro = self.intro
        intro._pickup_heard = True
        intro.turns.append(
            self.call_log.stamp(
                {
                    "state": "greet",
                    "caller": None,
                    "intent": None,
                    "clips": ["greet"],
                    "language": intro._flow.language,
                }
            )
        )
        play_task = asyncio.create_task(intro._play(("greet",)))
        await self.clock.sleep(self.clip_duration("greet") * 0.25)
        if intro._phase == "playing":
            await self.caller_turn(text, interrupt=True)
        else:
            print(f"INTERRUPT greet: not playing (phase={intro._phase})")
        await play_task
        self.sink.clip_ended()
        intro._listen()

    async def interrupt_during_connecting(self, text: str) -> None:
        """Play `connecting` alone (harness) — handoff is async in full path."""
        intro = self.intro
        intro._pickup_heard = True
        intro._flow.state = "connecting"
        intro._flow.played.add("connecting")
        play_task = asyncio.create_task(intro._play(("connecting",)))
        await self.clock.sleep(self.clip_duration("connecting") * 0.2)
        if intro._phase == "playing":
            clip = intro.playing_clip or "connecting"
            print(
                f"INTERRUPT playing={clip!r} "
                f"interruptible={clip not in self._unintr}"
            )
            await self.caller_turn(text, interrupt=True)
        else:
            print(f"INTERRUPT connecting: phase={intro._phase} clip={intro.playing_clip!r}")
        await play_task
        intro._listen()

    async def caller_turn(self, text: str, *, interrupt: bool = False) -> None:
        if self.finished:
            print("Call already ended; /reset for a new one.")
            return
        intro = self.intro
        n_ev = len(self.call_log.events)
        n_turns = len(intro.turns)
        rule_before = self._classify(text)
        if interrupt and intro._phase == "playing":
            clip = intro.playing_clip or ""
            unintr = clip in self._unintr
            print(f"INTERRUPT playing={clip!r} interruptible={not unintr}")
            if not unintr:
                await intro._barge_in()
        await intro._on_reply(text)
        await drain_fragment_merge(intro)
        self._check_llm_fail(text, rule_before)
        if intro._handoff_task and not intro._handoff_task.done():
            try:
                await intro._handoff_task
            except Exception as exc:
                print(f"handoff task error: {exc}")
        if len(intro.turns) > n_turns:
            last = intro.turns[-1]
            clips = list(last.get("clips") or [])
            if clips:
                self._print_agent(clips)
                for c in clips:
                    self.call_log.event("clip_ended", c)
        else:
            from stt_noise import discard_stt_noise

            if discard_stt_noise(text):
                print("AGENT (none): STT noise discarded — no clip")
        self._debug_line(text, gate_msgs=self._gates_since(n_ev))
        if intro._flow.finished:
            await self._finish()

    async def silence(self, secs: float) -> None:
        intro = self.intro
        n_ev = len(self.call_log.events)
        await self.clock.sleep(secs)
        state = intro._flow.state
        step = intro._flow.on_silence()
        intro._record(state, None, "SILENCE", step)
        await intro._act(step)
        clips = list(step.clips or [])
        if clips:
            self._print_agent(clips)
            for c in clips:
                self.call_log.event("clip_ended", c)
        self._debug_line(
            f"[silence {secs}s]",
            gate_msgs=self._gates_since(n_ev),
            rule_label="SILENCE",
        )
        if intro._flow.finished:
            await self._finish()

    async def fragment(self, a: str, b: str) -> None:
        intro = self.intro
        n_ev = len(self.call_log.events)
        await intro._on_reply(a.strip())
        await self.clock.sleep(min(0.2, intro._frag_merge_ms / 1000.0 * 0.4))
        await intro._on_reply(b.strip())
        await drain_fragment_merge(intro)
        merged = f"{a.strip()} {b.strip()}"
        self._check_llm_fail(merged, self._classify(merged))
        last = intro.turns[-1] if intro.turns else {}
        clips = list(last.get("clips") or [])
        if clips:
            self._print_agent(clips)
        self._debug_line(merged, gate_msgs=self._gates_since(n_ev), rule_label=last.get("intent"))
        if intro._flow.finished:
            await self._finish()

    async def hangup(self) -> None:
        self.intro._closed = True
        await self._finish(user_initiated=True)

    async def _finish(self, *, user_initiated: bool = False) -> None:
        intro = self.intro
        if self.finished:
            return
        self.finished = True
        intro._cancel_handoff_hold_cadence()
        outcome = intro.outcome or intro._flow.outcome or "unknown"
        stop_yes = self.stop.await_count > 0
        preconnect = any(
            row.get("event") == "preconnect_start" for row in self.call_log.events
        )
        handoff_outcome = intro._phase in ("ai", "handoff_wait") or self.handoff_announced
        out_lo = (outcome or "").lower()
        stop_required = bool(
            preconnect or handoff_outcome or "handoff" in out_lo or out_lo == "connected_to_ai"
        )
        if user_initiated and not outcome:
            outcome = "hangup"
        skip_backfill = bool(self._mut_dict.get("disable_eager_stop"))
        if stop_required and not stop_yes and not skip_backfill:
            await self.stop()
            stop_yes = self.stop.await_count > 0
        at_turn = max(0, len(intro.turns) - 1)
        self._stop_agent_record = {
            "called": stop_yes,
            "required": stop_required,
            "at_turn_index": at_turn,
        }
        self.call_log.event(
            "stop_agent",
            f"called={stop_yes} required={stop_required} at_turn_index={at_turn}",
        )
        print(
            f"[call ended: {outcome}] stop_agent_called={stop_yes} "
            f"stop_agent_required={stop_required}"
        )

    def save(self) -> Path:
        intro = self.intro
        out_dir = ROOT / "recordings" / "chat"
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = f"call-chat-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        outcome = intro.outcome or intro._flow.outcome or "unknown"
        webhook = outcome
        doc = self.call_log.document(
            outcome=outcome,
            webhook_outcome=webhook,
            language=intro._flow.language,
            last_state=intro._flow.last_state or intro._flow.state,
            user_phone_number="+chat-cli",
            call_sid=f"CHAT{stem[-12:]}",
            duration_seconds=self.clock.t,
            scripted_turns=intro.turns,
            ai_transcript=[],
            intent_llm={"mode": "on", "calls": list(intro.intent_llm_stats)},
            line_router={"mode": "off", "max_plays": 0, "calls": []},
            chat_harness={
                "timing_mode": "mixed_measured_and_estimated",
                "chars_per_sec_fallback": CHARS_PER_SEC,
                "note": self._timing_banner,
                "clip_durations": {
                    name: {
                        "duration_s": t.duration_s,
                        "timing": t.source if t.source != "estimated" else "estimated",
                        "source": t.source,
                    }
                    for name, t in self._clip_timings.items()
                },
                "llm_wall_calls": list(self._llm_wall_calls),
                "llm_wall_clock_note": (
                    "measured from this machine to Sarvam, not from the production server"
                ),
                "stop_agent": dict(self._stop_agent_record),
                "silence_timeout_s": intro._silence_timeout,
            },
        )
        path = out_dir / f"{stem}.json"
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"saved {path}")
        return path

    async def reset(self) -> "ChatSession":
        self.__init__()
        await self.play_greet()
        return self


async def verify_sarvam() -> None:
    if os.getenv("CHAT_DRY_RUN") == "1":
        print("CHAT_DRY_RUN=1: skipping Sarvam intent LLM probe (INTENT_LLM=off)")
        return
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        print("STOP: SARVAM_API_KEY missing in environment / .env")
        sys.exit(1)
    from intent_llm import classify_unclear  # noqa: E402

    probe = await classify_unclear("zzq ambiguous", "offer", "offer", timeout_s=20.0)
    if probe is None:
        print("STOP: Intent LLM probe failed (no response). Check SARVAM_API_KEY and API.")
        sys.exit(1)
    print(f"Intent LLM probe ok: {probe.get('intent')} conf={probe.get('confidence')}")


def parse_script_line(line: str) -> tuple[str, list[str]] | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("/"):
        parts = line.split(maxsplit=2)
        cmd = parts[0].lower()
        if cmd == "/interrupt":
            return ("interrupt", [parts[1]] if len(parts) > 1 else [""])
        if cmd == "/silence":
            return ("silence", [parts[1] if len(parts) > 1 else "7"])
        if cmd == "/noise":
            tok = parts[1] if len(parts) > 1 else DEFAULT_NOISE[0]
            return ("noise", [tok])
        if cmd == "/fragment":
            body = parts[1] if len(parts) > 1 else "|"
            a, _, b = body.partition("|")
            return ("fragment", [a, b])
        if cmd == "/hangup":
            return ("hangup", [])
        if cmd == "/reset":
            return ("reset", [])
        if cmd == "/save":
            return ("save", [])
        if cmd in ("/seed", "/seed_offer"):
            return ("seed_offer", [])
        if cmd == "/interrupt_greet":
            return ("interrupt_greet", [parts[1] if len(parts) > 1 else "hello"])
        if cmd == "/interrupt_connecting":
            return ("interrupt_connecting", [parts[1] if len(parts) > 1 else "wait"])
        return ("unknown", [line])
    return ("say", [line])


async def run_line(session: ChatSession, kind: str, args: list[str]) -> ChatSession:
    if kind == "say":
        await session.caller_turn(args[0])
    elif kind == "interrupt":
        await session.caller_turn(args[0], interrupt=True)
    elif kind == "silence":
        await session.silence(float(args[0]))
    elif kind == "noise":
        await session.caller_turn(args[0])
    elif kind == "fragment":
        await session.fragment(args[0], args[1])
    elif kind == "hangup":
        await session.hangup()
    elif kind == "save":
        session.save()
    elif kind == "seed_offer":
        await session.seed_offer()
    elif kind == "interrupt_greet":
        await session.interrupt_during_greet(args[0])
    elif kind == "interrupt_connecting":
        await session.interrupt_during_connecting(args[0])
    elif kind == "reset":
        session = await session.reset()
    elif kind == "unknown":
        print(f"unknown command {args[0]}")
    return session


async def run_script(path: Path, *, artifact: Path | None = None) -> ChatSession:
    session = ChatSession()
    await verify_sarvam()
    print(session._timing_banner)
    await session.play_greet()
    for raw in path.read_text(encoding="utf-8").splitlines():
        parsed = parse_script_line(raw)
        if parsed is None:
            continue
        kind, args = parsed
        session = await run_line(session, kind, args)
    if artifact is not None:
        if not session.finished:
            await session._finish()
        out = session.save()
        artifact.write_bytes(out.read_bytes())
    return session


async def repl() -> None:
    session = ChatSession()
    await verify_sarvam()
    print(session._timing_banner)
    await session.play_greet()
    print("Chat ready. Type caller text or /help")
    while not session.finished:
        try:
            raw = input("caller> ").strip()
        except EOFError:
            break
        if not raw:
            continue
        if raw in ("/help", "help", "?"):
            print(__doc__)
            print(HELP_NOT_COVERED)
            print("Commands: /interrupt, /silence, /noise, /fragment a|b, /hangup, /reset, /save, /seed_offer")
            continue
        if raw.startswith("/"):
            parsed = parse_script_line(raw)
            if parsed:
                session = await run_line(session, parsed[0], parsed[1])
            continue
        await session.caller_turn(raw)


def main() -> int:
    bootstrap_paths()
    apply_chat_env()
    p = argparse.ArgumentParser(
        description="Text chat with v4 ScriptedIntro (real intent LLM).",
        epilog=HELP_NOT_COVERED,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--script", type=Path, help="Replay caller lines from a file")
    p.add_argument(
        "--artifact",
        type=Path,
        help="After script, save call JSON to this path (in addition to default dir)",
    )
    args = p.parse_args()
    if args.script:
        if not args.script.is_file():
            print(f"STOP: script not found: {args.script}")
            return 2
        asyncio.run(run_script(args.script, artifact=args.artifact))
    else:
        asyncio.run(repl())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())