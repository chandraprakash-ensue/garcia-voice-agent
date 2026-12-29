"""The scripted (recorded-human) opening of the call.

Plays a clip, listens, and asks flow.py which clip comes next. A yes to the
transfer question is the only thing that starts the voice agent. Clips come
from clip_set.ClipSet, in the call's language (audio/{lang}/{name}.wav).

While this processor is in the scripted phase it swallows the caller's
transcripts, so nothing talks over the recordings. Caller speech during a clip
stops playback (barge-in) and uses the same CallFlow path as when listening.
Once the phase is "ai" it is a transparent pass-through.
"""

import asyncio
import os
import sys
import time
from asyncio import CancelledError
from pathlib import Path
from typing import Awaitable, Callable

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from loguru import logger
from pipecat.frames.frames import (
    OutputAudioRawFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from classify import classify, normalise
from clip_set import SAMPLE_RATE, SAMPLE_WIDTH, ClipSet
from flow import POST_HEAR_SILENCE_S, CallFlow, Step
from send_schedule import SendSchedule, pacing_is_monotonic

# Hold short/UNCLEAR STT finals this long for a continuation before classifying.
FRAGMENT_MERGE_MS = float(os.getenv("FRAGMENT_MERGE_MS", "500") or 500)
# Barge-cancel within this window does not consume played/bank caps.
EARLY_BARGE_MS = 300.0
_HARD_IMMEDIATE = frozenset(
    {"DND", "NOT_INTERESTED", "OBJECT", "WRONG_PERSON", "VOICEMAIL"}
)

# A bare pickup word while greet/hook is still playing. It is not a reply.
_PICKUP = {
    "hello", "hi", "hey", "haan", "han", "haa", "ji", "yes", "yeah", "yep",
    "haan ji", "namaste", "haanji",
    "हेलो", "हैलो", "नमस्ते", "हाँ", "हां", "जी", "हाँजी",
}
# These may cut the opening, and only once the caller has heard it start.
_HARD_STOP = {"DND", "BUSY", "NOT_INTERESTED", "NO"}
# Clips that are protected by the opening greeting guard.
_OPENING_CLIPS = frozenset({"greet", "hook"})
# Clips that ask the caller to connect; preconnect may start on these.
_CONNECT_ASK = frozenset({"offer", "offer_short", "bridge_ai", "send_info"})

CLIP_TAIL_SECONDS = 0.1  # cushion after a clip, long enough to finish the last word
HANDOFF_HOLD_CADENCE_S = 2.0
HANDOFF_HOLD_MAX_PLAYS = 3
# Twilio plays 20 ms telephony frames. Larger chunks are buffered and the
# caller hears the voice a few seconds after we started sending it.
CHUNK_SECONDS = 0.02
# How long to wait for the caller's first "hello" before greeting anyway.
PICKUP_WAIT_SECONDS = 3.0


class ScriptedIntro(FrameProcessor):
    def __init__(
        self,
        clip_set: ClipSet,
        on_handoff: Callable[[], Awaitable[None]],
        on_hangup: Callable[[], Awaitable[None]],
        default_language: str = "en",
        language_lock: str = "",
        max_turns: int = 8,
        silence_timeout: float = 7.0,
        recorder=None,
        playback_rate: int = SAMPLE_RATE,
        opening_guard_seconds: float = 0.0,
        monotonic_pacing: bool = False,
        barge_in_min_speech_secs: float = 0.0,
        uninterruptible_clips: frozenset = frozenset(),
        on_transfer: Callable[[], Awaitable[None]] | None = None,
        on_yes: Callable[[], None] | None = None,
        on_handoff_connect: Callable[[], Awaitable[bool]] | None = None,
        on_handoff_release: Callable[[], Awaitable[None]] | None = None,
        send_lead_s: float = 0.0,
        close=None,
        call_log=None,
        wire=None,
        on_clip_queued: Callable[[str], None] | None = None,
        intent_llm: str = "off",
        line_router: str = "off",
        line_router_max: int = 4,
        script_flow: str = "v3",
        soft_rebuttal: bool = False,
        on_cancel_agent: Callable[[], Awaitable[None]] | None = None,
        on_handoff_unavailable: Callable[[], Awaitable[bool]] | None = None,
        call_direction: str = "outbound",
        handoff_max_wait_s: float = 25.0,
        tts_cache_dir: str | Path | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._call_direction = call_direction if call_direction in ("outbound", "inbound") else "outbound"
        self._on_cancel_agent = on_cancel_agent
        self._on_handoff_unavailable = on_handoff_unavailable
        self._handoff_max_wait_s = max(1.0, float(handoff_max_wait_s))
        self._handoff_task: asyncio.Task | None = None
        self._handoff_clips_done = asyncio.Event()
        self._handoff_connect_elapsed_ms: int | None = None
        self._speech_ended_at: float = 0.0
        self._transcript_received_at: float = 0.0
        self._pending_turn_origin_mono: float = 0.0
        self._barge_in_interrupted: bool = False
        self._handoff_started_at: float = 0.0
        self._handoff_hold_task: asyncio.Task | None = None
        self._handoff_hold_plays: int = 0
        self._tts_cache_dir = Path(tts_cache_dir) if tts_cache_dir else None
        self._sleep = sleep_fn or asyncio.sleep
        self._clip_skip_logged: set[str] = set()
        self._pending_turn_for_latency: dict | None = None
        self._frag_parts: list[str] = []
        self._frag_task: asyncio.Task | None = None
        self._frag_llm_task: asyncio.Task | None = None
        self._frag_first_text: str = ""
        self._frag_merge_ms = max(0.0, FRAGMENT_MERGE_MS)
        self._clip_started_mono: float = 0.0
        self._barge_in_cause: str | None = None
        # A ClipWire hands whole clips to Twilio, which plays them at real
        # time. None paces every 20 ms packet from here, as the browser and
        # Exotel paths do.
        self._wire = wire
        self._on_clip_queued = on_clip_queued
        # off | shadow | on — Sarvam fallback when classify returns UNCLEAR.
        self._intent_llm = intent_llm if intent_llm in ("off", "shadow", "on") else "off"
        self._line_router = (
            line_router if line_router in ("off", "shadow", "on") else "off"
        )
        self._line_router_max = max(0, int(line_router_max))
        self.intent_llm_stats: list[dict] = []
        self.line_router_stats: list[dict] = []
        self._router_shadow_tasks: set[asyncio.Task] = set()
        self._frag_router_task: asyncio.Task | None = None
        self._frag_router_key: str = ""
        lines = getattr(clip_set, "script_lines", None)
        self._clip_lines: dict = lines.clips if lines is not None else {}
        # 0 stops a clip on the first VAD start, as before. Above 0, speech
        # must last that long. Clips in uninterruptible_clips always finish;
        # a reply during one is applied after it.
        self._barge_in_min_speech = barge_in_min_speech_secs
        self._barge_task: asyncio.Task | None = None
        base_uninterruptible = set(uninterruptible_clips)
        if self._call_direction == "inbound":
            base_uninterruptible.add("inbound_greet")
        self._uninterruptible = frozenset(base_uninterruptible)
        # Legacy pacing restarts the 20 ms deadline from each send, so every
        # sleep overshoot adds up and the phone runs dry mid-clip. Monotonic
        # pacing keeps one schedule per clip.
        self._monotonic_pacing = monotonic_pacing
        # For the send-timing log in agent.py.
        self.playing_clip: str | None = None
        self.clip_first_push = 0.0
        # Pickup greetings ("hello") during greet/hook are not replies. Hold
        # a hard stop until the greeting has actually been playing.
        self._opening_guard_seconds = opening_guard_seconds
        self._opening_guard_until = 0.0
        self._opening_started = False
        self._pending_text: str | None = None
        self._pending_hard = False
        self._rate = playback_rate
        self._clip_set = clip_set
        self._on_handoff = on_handoff
        self._on_handoff_connect = on_handoff_connect
        self._on_handoff_release = on_handoff_release
        self._on_hangup = on_hangup
        self._on_transfer = on_transfer
        self._on_yes = on_yes
        self._send_lead_s = send_lead_s
        self._close = close
        self._call_log = call_log
        # Milliseconds of the current clip handed to the output, including a send lead.
        self.sent_ms = 0.0
        # How long the caller may stay quiet after a clip has finished playing.
        self._silence_timeout = silence_timeout
        self._last_ahead = 0.0
        self._holding_playout = False
        self._speech = False
        self._silence_remaining = silence_timeout
        self._silence_deadline = 0.0
        self._recorder = recorder
        # Set when the caller's first speech arrives before greet, or on timeout.
        self._pickup_event = asyncio.Event()
        self._pickup_heard = False
        self._flow = CallFlow(
            default_language=default_language,
            language_lock=language_lock,
            max_turns=max_turns,
            about_available=clip_set.get("about", "en") is not None,
            script_flow=script_flow if script_flow in ("v3", "v4", "inbound") else "v3",
            soft_rebuttal=bool(soft_rebuttal),
            clip_lines=self._clip_lines,
            line_router_max=self._line_router_max,
        )

        # armed: the clip was stopped because speech started, and the
        # transcript has not arrived yet.
        self._phase = "idle"  # idle | playing | listening | armed | deciding | ai | done
        self._timer: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._play_gen: int = 0
        self._closed = False

        self.outcome: str | None = None
        # One entry per turn for the call record: state, caller text, intent,
        # clips played and the call language.
        self.turns: list[dict] = []

    @property
    def flow(self) -> CallFlow:
        return self._flow

    # ---------------------------------------------------------------- control

    async def start(self) -> None:
        """Wait for the caller's pickup hello, then greet. Silence also greets."""
        self._phase = "listening"
        try:
            await asyncio.wait_for(self._pickup_event.wait(), PICKUP_WAIT_SECONDS)
            logger.info("Caller spoke first; playing greet")
            if self._call_log is not None:
                self._call_log.event("pickup_hello_detected", "")
        except asyncio.TimeoutError:
            logger.info(f"No pickup in {PICKUP_WAIT_SECONDS:.0f}s; playing greet")
            if self._call_log is not None:
                self._call_log.event("pickup_timeout", f"{PICKUP_WAIT_SECONDS:.0f}s")
        if self._closed:
            return
        opening = {
            "state": "greet",
            "caller": None,
            "intent": None,
            "clips": ["greet"],
            "language": self._flow.language,
        }
        if self._call_log is not None:
            self._call_log.stamp(opening)
        self.turns.append(opening)
        if await self._play(("greet",)):
            pending = self._pending_text
            self._pending_text = None
            if pending:
                await self._on_reply(pending)
            else:
                self._listen()

    async def start_inbound(self) -> None:
        """Inbound 0s pickup: delegate welcome + parallel connect + hold cadence to inbound.startup."""
        from inbound.startup import run_inbound_opening

        await run_inbound_opening(self)

    async def begin_without_recordings(self) -> None:
        """Skip every clip. The live voice agent speaks from the start."""
        if self._closed:
            return
        self._phase = "ai"
        self._flow.finished = True
        self._flow.last_state = self._flow.state
        default_outcome = "inbound_handled" if self._call_direction == "inbound" else "handoff_to_ai"
        self._flow.outcome = default_outcome
        self.outcome = default_outcome
        logger.info("PLAY_RECORDINGS is off; starting the voice agent")
        await self._on_handoff()

    def _opening_protected(self) -> bool:
        # greet and hook: ignore a pickup "hello" and hold hard stops briefly.
        if self.playing_clip not in _OPENING_CLIPS:
            return False
        if not self._opening_started:
            return True
        return time.monotonic() < self._opening_guard_until

    def _pickup_greeting(self, text: str) -> bool:
        """True for opening pickup words. Bare hello is HEAR_CHECK now."""
        label = classify(text)
        if label in ("GREETING", "HEAR_CHECK"):
            return True
        return normalise(text) in _PICKUP

    def _mark_opening_audible(self, sent_at: float) -> None:
        if self._opening_started:
            return
        self._opening_started = True
        self._opening_guard_until = sent_at + self._send_lead_s + self._opening_guard_seconds
        logger.info(
            f"Opening audible; greeting guard for {self._opening_guard_seconds * 1000:.0f} ms "
            f"plus {self._send_lead_s * 1000:.0f} ms send lead"
        )

    def _clip_protected(self) -> bool:
        return self._phase == "playing" and self.playing_clip in self._uninterruptible

    async def _release_pending(self) -> bool:
        """Cut the opening once the guard is over. True if it took over.

        After the greeting guard, any real (non-pickup) reply stops the clip
        immediately and routes on intent. Hard stops still wait out the guard.
        """
        if not self._pending_text or self._clip_protected():
            return False
        if self._opening_protected():
            return False
        text = self._pending_text
        self._pending_text = None
        self._pending_hard = False
        self._play_gen += 1
        await self._cut_recording()
        await self.broadcast_interruption()
        self._phase = "deciding"
        self._spawn(self._on_reply(text))
        return True

    async def say(self, name: str) -> None:
        """Play one clip in the current call language, with no reply handling."""
        await self._play((name,))

    def _log_tts_line(self, name: str, lang: str) -> None:
        """When SCRIPT_VOICE=tts, also log the spoken script text."""
        if self._call_log is None:
            return
        lines = getattr(self._clip_set, "script_lines", None)
        if lines is None:
            return
        try:
            text = lines.text_for(name)
        except KeyError:
            return
        self._call_log.say("assistant", text, "tts", language=lang)

    async def drain_router_shadow(self, timeout_s: float = 1.0) -> None:
        """Wait for async line-router shadow tasks before writing call JSON."""
        tasks = [t for t in self._router_shadow_tasks if not t.done()]
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=timeout_s)
        for t in pending:
            t.cancel()
            self._note_router_shadow_timeout()
        self._router_shadow_tasks -= pending

    def shutdown(self) -> None:
        """Cancel timers and background tasks (call on disconnect)."""
        self._closed = True
        self._play_gen += 1
        self._cancel_timer()
        for t in list(self._tasks):
            t.cancel()

    # ------------------------------------------------------------- frame flow

    async def process_frame(self, frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        # Speech itself stops a clip. The transcript decides what plays next,
        # and it often arrives half a second later.
        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._speech = True
            if self._call_log is not None:
                self._call_log.event("caller_speech_start", self._phase)
            if not self._pickup_heard:
                self._pickup_heard = True
                self._pickup_event.set()
            if self._phase == "listening" and not self._holding_playout:
                self._pause_silence()
        if isinstance(frame, VADUserStartedSpeakingFrame) and self._phase == "playing":
            # Opening clips are cut from a transcript, not from VAD alone.
            if self.playing_clip in _OPENING_CLIPS:
                return
            if not self._opening_protected() and not self._clip_protected():
                if self._barge_in_min_speech > 0:
                    # Only speech that lasts stops the clip; a cough or an
                    # "mm" ends with a VAD stop before the timer fires.
                    self._cancel_barge_in()
                    self._barge_task = asyncio.create_task(
                        self._barge_in_after(self._barge_in_min_speech, self._play_gen)
                    )
                else:
                    await self._barge_in()

        if isinstance(frame, VADUserStoppedSpeakingFrame):
            self._speech = False
            self._speech_ended_at = time.monotonic()
            if self._call_log is not None:
                self._call_log.event("caller_speech_end", self._phase)
            self._cancel_barge_in()
            if self._phase == "listening":
                self._resume_silence()

        if isinstance(frame, TranscriptionFrame) and self._phase not in ("ai", "done"):
            if getattr(frame, "finalized", True) is False:
                return
            self._transcript_received_at = time.monotonic()
            from stt_noise import stt_gate_discard_reason, stt_gate_log_message

            discard_reason = stt_gate_discard_reason(frame.text)
            if discard_reason:
                logger.debug(f"STT noise during {self._phase}; ignored")
                if self._call_log is not None:
                    self._call_log.event(
                        "stt_gate",
                        stt_gate_log_message("drop", discard_reason, context="barge"),
                    )
                    self._call_log.event("stt_noise_discard", frame.text[:120])
                    self._call_log.say(
                        "user", frame.text, "script", intent="NOISE", ignored=True
                    )
                return
            if not self._pickup_heard:
                self._pickup_heard = True
                self._pickup_event.set()
            # Bare hello ignored only while greet is playing (not after it ends).
            if self._phase == "playing" and self.playing_clip == "greet":
                if self._pickup_greeting(frame.text):
                    logger.info(
                        f"Pickup greeting ignored; {self.playing_clip} continues"
                    )
                    if self._call_log is not None:
                        self._call_log.say(
                            "user", frame.text, "script", intent="GREETING", ignored=True
                        )
                    return
                label = classify(frame.text)
                self._pending_text = frame.text
                self._pending_hard = label in _HARD_STOP
                if not self._opening_protected():
                    await self._release_pending()
                else:
                    why = "after the guard" if self._pending_hard else f"after {self.playing_clip}"
                    logger.info(
                        f"Caller intent ({label}) during {self.playing_clip}; "
                        f"applied {why}"
                    )
                return
            if self._phase == "playing" and self.playing_clip == "hook":
                if self._pickup_greeting(frame.text) and classify(frame.text) != "HEAR_CHECK":
                    logger.info(
                        f"Pickup greeting ignored; {self.playing_clip} continues"
                    )
                    if self._call_log is not None:
                        self._call_log.say(
                            "user", frame.text, "script", intent="GREETING", ignored=True
                        )
                    return
                label = classify(frame.text)
                self._pending_text = frame.text
                self._pending_hard = label in _HARD_STOP
                if not self._opening_protected():
                    await self._release_pending()
                else:
                    why = "after the guard" if self._pending_hard else f"after {self.playing_clip}"
                    logger.info(
                        f"Caller intent ({label}) during {self.playing_clip}; "
                        f"applied {why}"
                    )
                return
            if self._phase == "playing" and self._clip_protected():
                self._pending_text = frame.text
                return
            # Scripted + handoff_wait: act on transcript.
            if self._phase in ("listening", "playing", "armed", "handoff_wait"):
                self._cancel_timer()
                if self._phase == "playing":
                    self._barge_in_interrupted = True
                    from java_api import java_mode
                    if java_mode() and self.turns and self.turns[-1].get("turn_index"):
                        from java_history import history
                        history().turn({"call_sid": self._call_log._dashboard_call_sid, "interrupted": True},
                                       self.turns[-1]["turn_index"])
                        self.turns[-1]["barge_in_interrupted"] = True
                        self._barge_in_interrupted = False
                    self._play_gen += 1
                    await self._cut_recording()
                    await self.broadcast_interruption()
                self._phase = "deciding"
                self._spawn(self._on_reply(frame.text))
            return

        await self.push_frame(frame, direction)

    # --------------------------------------------------------------- internals

    async def _barge_in(self) -> None:
        self._cancel_timer()
        clip = self.playing_clip
        early = (
            clip
            and self._clip_started_mono
            and (time.monotonic() - self._clip_started_mono) * 1000 < EARLY_BARGE_MS
        )
        if early and clip:
            self._flow.revert_clip(clip)
            self._barge_in_cause = "continuation"
        else:
            self._barge_in_cause = "new_answer"
        self._play_gen += 1
        await self._cut_recording()
        self._phase = "armed"
        if self._call_log is not None:
            cause = self._barge_in_cause or ""
            self._call_log.event("barge_in", f"{clip or ''} cause={cause}")
            self._call_log.event("barge_in_cause", cause)
        await self.broadcast_interruption()

    async def _barge_in_after(self, seconds: float, gen: int) -> None:
        try:
            await asyncio.sleep(seconds)
        except CancelledError:
            return
        if self._phase == "playing" and self._play_gen == gen and not self._clip_protected():
            await self._barge_in()

    def _cancel_barge_in(self) -> None:
        if self._barge_task and not self._barge_task.done():
            self._barge_task.cancel()
        self._barge_task = None

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _cut_recording(self) -> None:
        """Stop the recording where the caller cut the clip off."""
        if self._recorder is not None:
            await self._recorder.drop_unplayed()

    def _cancel_timer(self) -> None:
        if self._timer and not self._timer.done():
            self._timer.cancel()
        self._timer = None

    def _listen(self) -> None:
        self._phase = "listening"
        self._cancel_timer()
        # Post-HEAR uses a shorter silence before short_ask.
        if self._flow.after_hear:
            self._silence_remaining = POST_HEAR_SILENCE_S
        else:
            self._silence_remaining = self._silence_timeout
        self._timer = asyncio.create_task(self._silence_after_playout())

    def _pause_silence(self) -> None:
        """Hold the remaining quiet time while the caller is speaking."""
        if self._silence_deadline:
            self._silence_remaining = max(0.0, self._silence_deadline - time.monotonic())
        self._cancel_timer()

    def _resume_silence(self) -> None:
        if self._holding_playout or self._speech or self._phase != "listening":
            return
        if self._closed or self._flow.finished:
            return
        self._arm_silence(self._silence_remaining)

    def _arm_silence(self, seconds: float) -> None:
        if self._flow.after_hear:
            seconds = min(seconds, POST_HEAR_SILENCE_S) if seconds else POST_HEAR_SILENCE_S
        self._silence_remaining = seconds
        self._silence_deadline = time.monotonic() + seconds
        current = asyncio.current_task()
        if self._timer is not None and self._timer is not current and not self._timer.done():
            self._timer.cancel()
        self._timer = asyncio.create_task(self._silence_watch())

    async def _silence_after_playout(self) -> None:
        """The quiet wait starts when the phone finishes the clip.

        `_last_ahead` is audio still in the send buffer (the lead, plus one
        chunk). The tail sleep already covered part of that.
        """
        buffered = max(0.0, self._last_ahead - CLIP_TAIL_SECONDS)
        self._last_ahead = 0.0
        self._holding_playout = True
        try:
            if buffered > 0:
                logger.info(f"Silence timer waits {buffered * 1000:.0f} ms for playout to finish")
                await asyncio.sleep(buffered)
        except CancelledError:
            return
        finally:
            self._holding_playout = False
        if self._closed or self._phase != "listening" or self._flow.finished:
            return
        if self._speech or self._pending_text:
            self._silence_remaining = (
                POST_HEAR_SILENCE_S if self._flow.after_hear else self._silence_timeout
            )
            self._silence_deadline = 0.0
            return
        self._arm_silence(
            POST_HEAR_SILENCE_S if self._flow.after_hear else self._silence_timeout
        )

    async def _silence_watch(self) -> None:
        try:
            await asyncio.sleep(max(0.0, self._silence_remaining))
        except CancelledError:
            return
        if self._closed or self._flow.finished:
            return
        # Speech, or a transcript that has not been applied yet, is not silence.
        if self._phase != "listening" or self._speech or self._pending_text:
            return
        self._phase = "deciding"
        state = self._flow.state
        step = self._flow.on_silence()
        if self._call_log is not None:
            self._call_log.event("silence", f"step {self._flow.silence_steps}")
        logger.info(
            f"Transition: {state} + SILENCE step {self._flow.silence_steps} -> "
            f"clips {list(step.clips)} then {step.then} outcome {step.outcome} "
            f"next {self._flow.state}"
        )
        self._record(state, None, "SILENCE", step)
        await self._act(step)

    async def _on_reply(self, text: str) -> None:
        if self._closed or self._flow.finished:
            return  # the call is already ending or handing off
        if not text.strip():
            self._listen()
            return
        from stt_noise import stt_gate_discard_reason, stt_gate_log_message

        discard_reason = stt_gate_discard_reason(text)
        if discard_reason:
            logger.debug("STT noise discarded")
            if self._call_log is not None:
                self._call_log.event(
                    "stt_gate",
                    stt_gate_log_message("drop", discard_reason, context="reply"),
                )
                self._call_log.event("stt_noise_discard", text[:120])
                self._call_log.say(
                    "user", text, "script", intent="NOISE", ignored=True
                )
            self._listen()
            return
        if self._speech_ended_at and self._call_log is not None:
            lag_ms = int(round((time.monotonic() - self._speech_ended_at) * 1000))
            self._call_log.event("stt_final", f"{text!r} lag_ms={lag_ms}")
        rule_label = classify(text)
        words = normalise(text).split()
        # Hard exits and clear YES_EXPLICIT act now. Short / UNCLEAR wait for merge
        # (so "Ha." + "No." can combine). YES_WEAK / NO on short text still wait.
        needs_merge = (
            self._frag_merge_ms > 0
            and rule_label not in _HARD_IMMEDIATE
            and rule_label != "YES_EXPLICIT"
            and (rule_label == "UNCLEAR" or len(words) <= 2)
        )
        if needs_merge:
            await self._queue_fragment(text, rule_label)
            return
        await self._apply_reply(text)

    async def _queue_fragment(self, text: str, rule_label: str) -> None:
        """Buffer short/UNCLEAR finals for FRAGMENT_MERGE_MS, then classify once."""
        state = self._flow.state
        last_clip = self._flow.last_clip
        if not self._frag_parts:
            self._frag_first_text = text.strip()
            self._frag_parts = [text.strip()]
            if rule_label == "UNCLEAR" and self._intent_llm == "on":
                self._frag_llm_task = asyncio.create_task(
                    self._prefetch_intent(text, state, last_clip)
                )
                self._tasks.add(self._frag_llm_task)
                self._frag_llm_task.add_done_callback(self._tasks.discard)
            elif rule_label == "UNCLEAR" and self._intent_llm == "shadow":
                self._spawn(self._shadow_intent(text, state, last_clip))
            if rule_label == "UNCLEAR" and self._line_router == "on":
                allowed = self._allowed_clips_snapshot()
                self._frag_router_key = text.strip()
                self._frag_router_task = asyncio.create_task(
                    self._prefetch_router(text, state, last_clip, allowed)
                )
                self._tasks.add(self._frag_router_task)
                self._frag_router_task.add_done_callback(self._tasks.discard)
            self._frag_task = asyncio.create_task(self._flush_fragments())
            self._tasks.add(self._frag_task)
            self._frag_task.add_done_callback(self._tasks.discard)
            return
        # Continuation within the window — merge and discard prefetch LLM.
        self._frag_parts.append(text.strip())
        if self._frag_llm_task is not None and not self._frag_llm_task.done():
            self._frag_llm_task.cancel()
            self._frag_llm_task = None
        if self._frag_router_task is not None and not self._frag_router_task.done():
            self._frag_router_task.cancel()
            self._frag_router_task = None
            self._frag_router_key = ""
        if self._frag_task is not None and not self._frag_task.done():
            self._frag_task.cancel()
        self._frag_task = asyncio.create_task(self._flush_fragments())
        self._tasks.add(self._frag_task)
        self._frag_task.add_done_callback(self._tasks.discard)

    async def _prefetch_intent(self, text: str, state: str, last_clip: str | None):
        from intent_llm import classify_unclear

        return await classify_unclear(text, state, last_clip)

    def _allowed_clips_snapshot(self) -> list[str]:
        from flow import allowed_clips

        f = self._flow
        return allowed_clips(
            script_flow=f.script_flow,
            state=f.state,
            played=set(f.played),
            hear_count=f.hear_count,
            hold_count=f.hold_count,
            bank_cursors=dict(f.bank_cursors),
            handler_count=f.handler_count,
            clip_lines=self._clip_lines,
        )

    async def _prefetch_router(
        self,
        text: str,
        state: str,
        last_clip: str | None,
        allowed: list[str],
    ):
        from line_router import route_unclear

        return await route_unclear(
            text,
            state,
            last_clip,
            allowed,
            self._clip_lines,
            recent_turns=self.turns[-2:],
        )

    async def _live_router(
        self,
        text: str,
        state: str,
        last_clip: str | None,
        allowed: list[str],
    ):
        return await self._prefetch_router(text, state, last_clip, allowed)

    def _router_clip_from_route(
        self, route: dict | None, allowed: list[str], transcript: str = ""
    ) -> str | None:
        from line_router import ROUTER_CONF_MIN, validate_route_result
        from stt_noise import router_accept_allowed, stt_gate_log_message

        if route is None:
            return None
        validated = validate_route_result(route, allowed, self._clip_lines)
        if validated is None:
            return None
        if validated["confidence"] < ROUTER_CONF_MIN:
            return None
        intent = str(validated.get("intent") or "").upper()
        if intent == "ACCEPT" and transcript:
            ok, reason = router_accept_allowed(transcript, float(validated["confidence"]))
            if not ok:
                if self._call_log is not None:
                    self._call_log.event(
                        "stt_gate",
                        stt_gate_log_message("drop", reason, context="line_router"),
                    )
                return None
        return validated["clip_id"]

    def _spawn_router_shadow(
        self,
        text: str,
        state: str,
        last_clip: str | None,
        allowed: list[str],
        actual_clips: list[str],
    ) -> None:
        task = asyncio.create_task(
            self._router_shadow_run(text, state, last_clip, allowed, actual_clips)
        )
        self._router_shadow_tasks.add(task)
        task.add_done_callback(self._router_shadow_tasks.discard)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _router_shadow_run(
        self,
        text: str,
        state: str,
        last_clip: str | None,
        allowed: list[str],
        actual_clips: list[str],
    ) -> None:
        from line_router import route_unclear, validate_route_result

        route = await route_unclear(
            text,
            state,
            last_clip,
            allowed,
            self._clip_lines,
            recent_turns=self.turns[-2:],
        )
        validated = validate_route_result(route, allowed, self._clip_lines)
        would = validated["clip_id"] if validated else None
        self._note_router_guess(
            text,
            state,
            last_clip,
            validated,
            allowed=allowed,
            actual_clips=actual_clips,
            would_have_played=would,
            mode="shadow",
            used=False,
        )

    def _note_router_shadow_timeout(self) -> None:
        self.line_router_stats.append(
            {"mode": "shadow", "shadow_timeout": True, "used": False}
        )

    def _note_router_guess(
        self,
        text: str,
        state: str,
        last_clip: str | None,
        route: dict | None,
        *,
        allowed: list[str],
        actual_clips: list[str],
        would_have_played: str | None,
        mode: str,
        used: bool,
        timed_out: bool = False,
    ) -> None:
        row = {
            "transcript": text,
            "state": state,
            "last_clip": last_clip,
            "mode": mode,
            "used": used,
            "timed_out": timed_out,
            "shadow_timeout": False,
            "actual_clips": actual_clips,
            "would_have_played": would_have_played,
            "allowed_count": len(allowed),
        }
        if route is not None:
            row.update(
                {
                    "clip_id": route.get("clip_id"),
                    "intent": route.get("intent"),
                    "confidence": route.get("confidence"),
                    "reason": route.get("reason"),
                    "latency_ms": route.get("latency_ms"),
                }
            )
        self.line_router_stats.append(row)
        if self._call_log is not None:
            detail = (
                f"would={would_have_played} actual={actual_clips} mode={mode}"
                if would_have_played is not None
                else f"no_pick actual={actual_clips} mode={mode}"
            )
            self._call_log.event("line_router", detail)

    async def _flush_fragments(self) -> None:
        try:
            await asyncio.sleep(self._frag_merge_ms / 1000.0)
        except CancelledError:
            return
        if self._closed or self._flow.finished:
            self._frag_parts.clear()
            return
        parts = [p for p in self._frag_parts if p]
        self._frag_parts = []
        self._frag_task = None
        if not parts:
            return
        merged = " ".join(parts)
        changed = merged.strip() != self._frag_first_text.strip()
        if changed and self._frag_llm_task is not None:
            if not self._frag_llm_task.done():
                self._frag_llm_task.cancel()
            self._frag_llm_task = None
        if changed or merged.strip() != self._frag_router_key.strip():
            if self._frag_router_task is not None and not self._frag_router_task.done():
                self._frag_router_task.cancel()
            self._frag_router_task = None
            self._frag_router_key = ""
        await self._apply_reply(
            merged,
            prefer_prefetch=not changed,
            prefer_router_prefetch=not changed
            and merged.strip() == self._frag_router_key.strip(),
        )

    async def _apply_reply(
        self,
        text: str,
        *,
        prefer_prefetch: bool = False,
        prefer_router_prefetch: bool = False,
    ) -> None:
        if self._closed or self._flow.finished:
            return
        if not text.strip():
            self._listen()
            return
        state = self._flow.state
        last_clip_pre = self._flow.last_clip
        rule_label = classify(text)
        gate_action = "pass"
        if self._call_log is not None:
            from stt_noise import STT_GATE_MODE, evaluate_accept_heuristic, stt_gate_log_message

            action, reason = evaluate_accept_heuristic(text)
            msg = stt_gate_log_message(action, reason, context="accept")
            if action == "drop":
                if STT_GATE_MODE == "shadow":
                    self._call_log.event("gate_would_drop", msg)
                self._call_log.event("stt_gate", msg)
            elif action == "confirm":
                self._call_log.event("stt_gate", msg)
        override = None
        source = "rules"
        if rule_label == "UNCLEAR" and self._intent_llm != "off":
            if self._intent_llm == "shadow":
                self._spawn(self._shadow_intent(text, state, self._flow.last_clip))
            elif prefer_prefetch and self._frag_llm_task is not None:
                try:
                    guess = await self._frag_llm_task
                except (CancelledError, Exception):
                    guess = None
                self._frag_llm_task = None
                if guess is not None:
                    override, source = self._override_from_guess(
                        guess, text, state, self._flow.last_clip
                    )
                else:
                    override, source = await self._live_intent(
                        text, state, self._flow.last_clip
                    )
            else:
                self._frag_llm_task = None
                override, source = await self._live_intent(
                    text, state, self._flow.last_clip
                )
        else:
            self._frag_llm_task = None

        effective_label = override if override is not None else rule_label
        if override == "CONFIRM_CONNECT":
            gate_action = "confirm_connect"
        elif override is not None and rule_label == "UNCLEAR":
            gate_action = "llm_override"
        elif rule_label == "UNCLEAR" and override is None:
            gate_action = "rules_unclear"
        allowed_snapshot = self._allowed_clips_snapshot()
        router_clip: str | None = None
        router_source = "rules"
        route_result: dict | None = None

        if (
            effective_label == "UNCLEAR"
            and self._line_router == "on"
            and self._flow.router_plays < self._line_router_max
        ):
            route = None
            if prefer_router_prefetch and self._frag_router_task is not None:
                try:
                    route = await self._frag_router_task
                except (CancelledError, Exception):
                    route = None
            self._frag_router_task = None
            self._frag_router_key = ""
            if route is None:
                route = await self._live_router(
                    text, state, self._flow.last_clip, allowed_snapshot
                )
            route_result = route
            router_clip = self._router_clip_from_route(route, allowed_snapshot, text)
            if router_clip:
                router_source = "line_router"
                source = router_source

        step = self._flow.on_reply(text, label=override, router_clip=router_clip)
        logger.info(
            f"Transition: {state} + {self._flow.label} ({source}) -> clips {list(step.clips)} "
            f"then {step.then} outcome {step.outcome} next {self._flow.state} "
            f"({self._flow.language})"
        )
        if router_clip:
            self._note_router_guess(
                text,
                state,
                last_clip_pre,
                route_result,
                allowed=allowed_snapshot,
                actual_clips=list(step.clips),
                would_have_played=router_clip,
                mode="on",
                used=True,
            )

        accepted_by = "rule"
        if override is not None and rule_label == "UNCLEAR":
            accepted_by = "llm"
        elif override is not None:
            accepted_by = "both"
        self._record(
            state,
            text,
            self._flow.label,
            step,
            source=source,
            router_clip=router_clip,
            rule_label=rule_label,
            accepted_by=accepted_by,
            gate_action=gate_action,
        )

        if effective_label == "UNCLEAR" and self._line_router == "shadow":
            self._spawn_router_shadow(
                text,
                state,
                last_clip_pre,
                allowed_snapshot,
                list(step.clips),
            )

        if self._flow.cancel_pending_agent and self._on_cancel_agent is not None:
            await self._on_cancel_agent()
            self._flow.cancel_pending_agent = False
            if self._handoff_task and not self._handoff_task.done():
                self._handoff_task.cancel()
            self._cancel_handoff_hold_cadence()

        await self._act(step)

    def _override_from_guess(
        self, guess: dict, text: str, state: str, last_clip: str | None
    ) -> tuple[str | None, str]:
        from intent_llm import resolve_llm_override

        if guess.get("intent") == "REJECT":
            self._note_intent_guess(text, state, last_clip, guess, mode="on", used=False)
            return None, "rules"
        override = resolve_llm_override(
            guess["intent"],
            guess["confidence"],
            state,
            last_clip,
            script_flow=self._flow.script_flow,
            transcript=text,
            confirm_connect_played=self._flow.confirm_connect_played,
        )
        if override is None:
            self._note_intent_guess(text, state, last_clip, guess, mode="on", used=False)
            return None, "rules"
        self._note_intent_guess(text, state, last_clip, guess, mode="on", used=True)
        return override, "llm"

    async def _shadow_intent(self, text: str, state: str, last_clip: str | None) -> None:
        from intent_llm import classify_unclear

        guess = await classify_unclear(text, state, last_clip)
        self._note_intent_guess(text, state, last_clip, guess, mode="shadow", used=False)

    async def _live_intent(
        self, text: str, state: str, last_clip: str | None
    ) -> tuple[str | None, str]:
        from intent_llm import classify_unclear, resolve_llm_override

        guess = await classify_unclear(text, state, last_clip)
        if guess is None:
            self._note_intent_guess(
                text, state, last_clip, None, mode="on", used=False, timed_out=True
            )
            return None, "rules"
        # REJECT / exit intents never hard-exit from the LLM; keep clarify.
        if guess["intent"] == "REJECT":
            self._note_intent_guess(text, state, last_clip, guess, mode="on", used=False)
            logger.info(
                f"Intent LLM REJECT conf={guess['confidence']:.2f}; soft-ignored (clarify)"
            )
            return None, "rules"
        override = resolve_llm_override(
            guess["intent"],
            guess["confidence"],
            state,
            last_clip,
            script_flow=self._flow.script_flow,
            transcript=text,
            confirm_connect_played=self._flow.confirm_connect_played,
        )
        if override is None:
            self._note_intent_guess(text, state, last_clip, guess, mode="on", used=False)
            logger.info(
                f"Intent LLM {guess['intent']} conf={guess['confidence']:.2f} "
                f"state={state}; rules keep UNCLEAR"
            )
            return None, "rules"
        self._note_intent_guess(text, state, last_clip, guess, mode="on", used=True)
        logger.info(
            f"Intent LLM result: {guess['intent']} "
            f"({guess['confidence']:.2f}) used as {override}"
        )
        return override, "llm"

    def _note_intent_guess(
        self,
        text: str,
        state: str,
        last_clip: str | None,
        guess: dict | None,
        *,
        mode: str,
        used: bool,
        timed_out: bool = False,
    ) -> None:
        row = {
            "transcript": text,
            "state": state,
            "last_clip": last_clip,
            "mode": mode,
            "used": used,
            "timed_out": timed_out,
            "error": None if guess is not None or timed_out else "unavailable",
        }
        if guess is not None:
            row.update(
                {
                    "intent": guess["intent"],
                    "confidence": guess["confidence"],
                    "flow_label": guess["flow_label"],
                    "latency_ms": guess.get("latency_ms"),
                    "model": guess.get("model"),
                    "error": None,
                    "timed_out": False,
                }
            )
        self.intent_llm_stats.append(row)
        if self._call_log is not None:
            detail = (
                f"{guess['intent']} conf={guess['confidence']:.2f} mode={mode}"
                if guess is not None
                else f"none mode={mode} timed_out={timed_out}"
            )
            self._call_log.event("intent_llm", detail)

    def _record(
        self,
        state: str,
        text: str | None,
        label: str,
        step: Step,
        *,
        source: str = "rules",
        router_clip: str | None = None,
        rule_label: str = "",
        accepted_by: str = "rule",
        gate_action: str = "pass",
    ) -> None:
        reply_latency_ms = None
        if text and self._speech_ended_at:
            # Filled when first outgoing audio starts in _play; placeholder until then.
            reply_latency_ms = None
        now = time.monotonic()
        model_route_ms = self._route_ms_for_source(source)
        if text and self._transcript_received_at and 0.0 <= (now - self._transcript_received_at) <= 15.0:
            decision_ms = max(1.0, round((now - self._transcript_received_at) * 1000.0, 1))
            computed_route_ms = round(max(model_route_ms, decision_ms), 1)
        else:
            computed_route_ms = round(model_route_ms, 1)
        turn = {
            "state": state,
            "caller": text,
            "intent": label,
            "clips": list(step.clips),
            "language": self._flow.language,
            "intent_source": source,
            "bank": self._flow.last_bank,
            "bank_index": self._flow.last_bank_index,
            "ack_count": self._flow.ack_count_for_log(),
            "barge_in_interrupted": self._barge_in_interrupted,
            "reply_latency_ms": reply_latency_ms,
            "route_ms": computed_route_ms,
            "router_clip": router_clip,
            "rule_label": rule_label or None,
            "playing_clip": self.playing_clip,
            "accepted_by": accepted_by,
            "gate_action": gate_action,
        }
        self._barge_in_interrupted = False
        if self._call_log is not None:
            self._call_log.stamp(turn)
            if text:
                self._call_log.say(
                    "user", text, "script", intent=label, language=self._flow.language
                )
        self.turns.append(turn)
        if text:
            origin = 0.0
            if self._speech_ended_at and 0.0 <= (now - self._speech_ended_at) <= 15.0:
                origin = self._speech_ended_at
            elif self._transcript_received_at and 0.0 <= (now - self._transcript_received_at) <= 15.0:
                origin = self._transcript_received_at
            else:
                origin = now
            self._speech_ended_at = 0.0
            self._transcript_received_at = 0.0
            self._pending_turn_origin_mono = origin
            self._pending_turn_for_latency = turn
        else:
            self._pending_turn_origin_mono = 0.0
            self._pending_turn_for_latency = None

    async def _act(self, step: Step) -> None:
        if self._flow.cancel_pending_agent and self._on_cancel_agent is not None:
            await self._on_cancel_agent()
            self._flow.cancel_pending_agent = False
            if self._handoff_task and not self._handoff_task.done():
                self._handoff_task.cancel()
            self._cancel_handoff_hold_cadence()
        if step.then == "ai" and self._on_yes:
            # Before the connecting clip, so the timestamp is the yes itself.
            self._on_yes()
        handoff_v4_parallel = (
            step.then == "ai"
            and self._flow.script_flow == "v4"
            and self._on_handoff_release is not None
            and self._on_handoff_connect is not None
        )
        if handoff_v4_parallel:
            self._handoff_clips_done.clear()
            self._handoff_connect_elapsed_ms = None
            self._phase = "handoff_wait"
            self._handoff_started_at = time.monotonic()
            self._handoff_task = asyncio.create_task(self._complete_handoff())
            self._tasks.add(self._handoff_task)
            self._handoff_task.add_done_callback(self._tasks.discard)
            self._cancel_timer()
            self._start_handoff_hold_cadence()
        if step.clips:
            played = await self._play(step.clips)
            # A terminal step (handoff or hangup) must still finish when the
            # caller talks over its clip. Otherwise the call waits forever.
            if self._closed or (not played and step.then == "listen"):
                return
        if self._closed:
            return
        pending, self._pending_text = self._pending_text, None
        self._pending_hard = False
        if pending and step.then == "listen":
            await self._on_reply(pending)
            return
        if pending:
            # Handoff or hangup: the agent hears the caller live from here.
            logger.info(f"Caller said {pending!r} during {step.clips[-1]}; not replayed after it")
        if handoff_v4_parallel:
            self._handoff_clips_done.set()
            return
        if step.then == "listen":
            if self._handoff_task is not None and not self._handoff_task.done():
                self._phase = "handoff_wait"
                self._cancel_timer()
                self._start_handoff_hold_cadence()
            else:
                self._listen()
        elif step.then == "ai":
            self.outcome = step.outcome
            if self._flow.script_flow == "v4":
                self._phase = "handoff_wait"
                self._handoff_started_at = time.monotonic()
                self._handoff_task = asyncio.create_task(self._complete_handoff())
                self._tasks.add(self._handoff_task)
                self._handoff_task.add_done_callback(self._tasks.discard)
                self._cancel_timer()
                self._start_handoff_hold_cadence()
            else:
                self._phase = "ai"
                self._flow.finished = True
                await self._on_handoff()
        else:
            self.outcome = step.outcome
            self._phase = "done"
            self._note_close(step)
            await self._on_hangup()

    async def _invoke_handoff(self) -> bool:
        """Dial the agent (and optionally wait for clips) before bridge audio goes live."""
        if self._on_handoff_release is None or self._on_handoff_connect is None:
            await self._on_handoff()
            return True
        t0 = time.monotonic()
        ok = await self._on_handoff_connect()
        self._handoff_connect_elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        if not ok:
            return False
        await self._handoff_clips_done.wait()
        await self._on_handoff_release()
        return True

    async def _complete_handoff(self) -> None:
        """Run on_handoff with HANDOFF_MAX_WAIT_S; CONNECTING accepts WAIT/DND meanwhile."""
        try:
            ok = await asyncio.wait_for(self._invoke_handoff(), timeout=self._handoff_max_wait_s)
        except asyncio.CancelledError:
            return
        except asyncio.TimeoutError:
            logger.error(
                f"Handoff exceeded HANDOFF_MAX_WAIT_S={self._handoff_max_wait_s:.0f}s; agent_down"
            )
            self._cancel_handoff_hold_cadence()
            if self._on_cancel_agent is not None:
                await self._on_cancel_agent()
            if self._closed:
                return
            self._play_gen += 1
            await self._cut_recording()
            if self._on_handoff_unavailable is not None and await self._on_handoff_unavailable():
                self.outcome = "human_transfer"
                self._flow.outcome = "human_transfer"
                self._flow.finished = True
                self._phase = "done"
                self._note_close(Step(("transferring",), "hangup", "human_transfer"))
                await self._on_hangup()
                return
            self.outcome = "agent_unavailable"
            self._flow.outcome = "agent_unavailable"
            self._flow.finished = True
            await self.say("agent_down")
            self._phase = "done"
            self._note_close(Step(("agent_down",), "hangup", "agent_unavailable"))
            await self._on_hangup()
            return
        except Exception:
            logger.exception("Handoff failed")
            if self._on_cancel_agent is not None:
                await self._on_cancel_agent()
            return
        if not ok or self._closed:
            return
        self._cancel_handoff_hold_cadence()
        if self._phase == "playing" and self.playing_clip in (
            "one_moment",
            "wait_2",
            "hold_2",
        ):
            self._play_gen += 1
            await self._cut_recording()
        handoff_ms = int(round((time.monotonic() - self._handoff_started_at) * 1000))
        if self._call_log is not None:
            detail = f"duration_ms={handoff_ms}"
            if self._handoff_connect_elapsed_ms is not None:
                detail += f" connect_ms={self._handoff_connect_elapsed_ms}"
            self._call_log.event("handoff_complete", detail)
        self._flow.mark_handoff_complete()
        if self._call_direction == "inbound" and not self.outcome:
            self.outcome = "inbound_handled"
            self._flow.outcome = "inbound_handled"
        self._phase = "ai"
        self._cancel_timer()

    def _note_close(self, step: Step) -> None:
        if self._close is None:
            return
        if step.outcome == "no_response" and self._flow.silence_steps >= 3:
            reason, detail = "silence_ladder", "silence ladder exhausted"
        elif step.outcome == "do_not_call":
            reason, detail = "dnd", self._flow.label
        elif step.outcome == "not_interested" and self._flow.label in ("NO", "NOT_INTERESTED"):
            reason, detail = "explicit_goodbye", self._flow.label
        else:
            reason, detail = step.outcome or "script_hangup", self._flow.label
        self._close.note(reason, detail)
        logger.info(f"Call close: {reason} ({detail})")

    def _stamp_reply_latency(self) -> None:
        """reply_latency_ms = VAD speech-end (or STT final) → first outgoing audio frame."""
        turn = self._pending_turn_for_latency
        if turn is None or turn.get("reply_latency_ms") is not None:
            return
        origin = self._pending_turn_origin_mono or self._speech_ended_at
        if not origin:
            return
        elapsed_ms = max(1, int(round((time.monotonic() - origin) * 1000)))
        turn["reply_latency_ms"] = elapsed_ms
        self._pending_turn_for_latency = None
        self._pending_turn_origin_mono = 0.0
        self._persist_turn_latency(turn)

    def _route_ms_for_source(self, source: str) -> float:
        source = (source or "rules").strip()
        if source in ("intent_llm", "llm") and self.intent_llm_stats:
            return float(self.intent_llm_stats[-1].get("latency_ms") or 0)
        if source in ("line_router", "router") and self.line_router_stats:
            return float(self.line_router_stats[-1].get("latency_ms") or 0)
        return 0.0

    def _route_ms_for_turn(self, turn: dict) -> float:
        if turn.get("route_ms") is not None:
            return float(turn["route_ms"])
        return self._route_ms_for_source(turn.get("intent_source") or "rules")

    def _persist_turn_latency(self, turn: dict) -> None:
        reply_ms = turn.get("reply_latency_ms")
        if reply_ms is None:
            return
        call_sid = ""
        if self._call_log is not None:
            call_sid = getattr(self._call_log, "_dashboard_call_sid", "") or ""
        if not call_sid:
            return
        clips = turn.get("clips") or []
        agent_text = ", ".join(str(c) for c in clips) if clips else str(turn.get("router_clip") or "")
        record = {
            "ts_utc": turn.get("at"),
            "call_sid": call_sid,
            "user_text": (turn.get("caller") or "")[:500],
            "agent_text": agent_text[:500],
            "intent": turn.get("intent") or "",
            "node_before": turn.get("state") or "",
            "node_after": self._flow.state if self._flow is not None else "",
            "response_seconds": round(float(reply_ms) / 1000.0, 3),
            "route_ms": round(self._route_ms_for_turn(turn), 1),
            "interrupted": bool(turn.get("barge_in_interrupted")),
        }
        try:
            from turn_latency import append_turn_latency

            append_turn_latency(record)
        except Exception:
            pass
        try:
            from call_store import persist_turn_from_latency_async

            index = persist_turn_from_latency_async(record)
            if index is not None:
                turn["turn_index"] = index
        except Exception as exc:
            logger.debug(f"dashboard turn latency skipped: {exc}")

    async def _resolve_clip_pcm(self, name: str, lang: str) -> tuple[bytes | None, str]:
        pcm = self._clip_set.get(name, lang)
        if pcm is not None:
            return pcm, "file"
        lines = getattr(self._clip_set, "script_lines", None)
        if lines is None:
            try:
                from paths import SCRIPT_LINES
                from script_voice import load_script_lines

                lines = load_script_lines(
                    SCRIPT_LINES, script_flow=self._flow.script_flow
                )
            except Exception:
                lines = None
        if lines is not None and self._tts_cache_dir is not None:
            from tts_clip_set import synthesize_clip_runtime

            pcm = await synthesize_clip_runtime(name, lines, self._tts_cache_dir)
            if pcm is not None:
                self._clip_set.clips.setdefault("en", {})[name] = pcm
                if self._call_log is not None:
                    self._call_log.event("clip_missing_tts_runtime", f"{lang}/{name}")
                return pcm, "tts_runtime"
        detail = f"{lang}/{name}"
        logger.error(f"Clip missing; skip playback (silence ladder): {detail}")
        if name not in self._clip_skip_logged:
            self._clip_skip_logged.add(name)
            if self._call_log is not None:
                self._call_log.event("clip_missing_skip", detail)
        return None, "skip"

    def _cancel_handoff_hold_cadence(self) -> None:
        if self._handoff_hold_task and not self._handoff_hold_task.done():
            self._handoff_hold_task.cancel()
        self._handoff_hold_task = None
        self._handoff_hold_plays = 0

    def _start_handoff_hold_cadence(self) -> None:
        if self._phase != "handoff_wait":
            return
        self._cancel_handoff_hold_cadence()
        self._handoff_hold_task = asyncio.create_task(self._handoff_hold_cadence())
        self._tasks.add(self._handoff_hold_task)
        self._handoff_hold_task.add_done_callback(self._tasks.discard)

    async def _handoff_hold_cadence(self) -> None:
        try:
            await self._sleep(HANDOFF_HOLD_CADENCE_S)
            hold_names = ("one_moment", "wait_2")
            while self._handoff_hold_plays < HANDOFF_HOLD_MAX_PLAYS:
                if self._closed or self._phase != "handoff_wait":
                    return
                name = hold_names[self._handoff_hold_plays % len(hold_names)]
                self._handoff_hold_plays += 1
                if self._call_log is not None:
                    self._call_log.event("handoff_hold_cadence", name)
                await self.say(name)
                if self._handoff_hold_plays >= HANDOFF_HOLD_MAX_PLAYS:
                    return
                await self._sleep(HANDOFF_HOLD_CADENCE_S)
        except CancelledError:
            return

    async def _play(self, names: tuple[str, ...]) -> bool:
        try:
            return await self._play_clips(names)
        finally:
            self.playing_clip = None

    async def _play_clips(self, names: tuple[str, ...]) -> bool:
        self._phase = "playing"
        gen = self._play_gen
        bytes_per_chunk = int(self._rate * SAMPLE_WIDTH * CHUNK_SECONDS)
        resolved = list(names)
        if self._wire is not None:
            return await self._play_clips_wired(resolved, gen)
        for name in resolved:
            # The language is read per clip, so a reply that switches the
            # call to Hindi applies from the next clip onward.
            lang = self._flow.language
            pcm, _src = await self._resolve_clip_pcm(name, lang)
            if pcm is None:
                continue
            logger.info(f"Playing clip: {lang}/{name}")
            self._stamp_reply_latency()
            self._clip_started_mono = time.monotonic()
            if self._call_log is not None:
                self._call_log.event("clip_started", f"{lang}/{name}")
                self._call_log.say("assistant", name, "clip", language=lang)
                self._log_tts_line(name, lang)
            self.playing_clip = name
            if name in _CONNECT_ASK and self._on_transfer:
                self._spawn(self._on_transfer())
            # Pace the push. The recording is taken when the output transport
            # actually writes each chunk (see agent.py). Stamping here, before
            # that playback queue, put the clip ahead of the microphone.
            # A lead sends the first TWILIO_SEND_LEAD_MS with no wait, once.
            # A lead is one head start, then one fixed 1x clock. CLIP_PACING
            # still chooses the clock when the lead is off.
            sched = SendSchedule(
                self._send_lead_s,
                pacing_is_monotonic(
                    self._send_lead_s, "monotonic" if self._monotonic_pacing else "legacy"
                ),
            )
            self.sent_ms = 0.0
            nominal = bytes_per_chunk / (self._rate * SAMPLE_WIDTH)
            for offset in range(0, len(pcm), bytes_per_chunk):
                if self._play_gen != gen:
                    return False
                if await self._release_pending():
                    return False
                wait = sched.seconds_until_send(time.monotonic(), nominal)
                if wait > 0:
                    await asyncio.sleep(wait)
                if self._play_gen != gen:
                    return False
                chunk = pcm[offset : offset + bytes_per_chunk]
                sent_at = time.monotonic()
                if offset == 0:
                    self.clip_first_push = sent_at
                    if name in _OPENING_CLIPS:
                        self._mark_opening_audible(sent_at)
                await self.push_frame(
                    OutputAudioRawFrame(
                        audio=chunk, sample_rate=self._rate, num_channels=1
                    )
                )
                step = len(chunk) / (self._rate * SAMPLE_WIDTH)
                self._last_ahead = sched.committed(sent_at, step)
                self.sent_ms = sched.sent_ms
            if self._play_gen != gen:
                return False
            await asyncio.sleep(CLIP_TAIL_SECONDS)
            if self._play_gen != gen:
                return False
            if self._call_log is not None:
                self._call_log.event("clip_ended", f"{lang}/{name}")
        return True

    async def _play_clips_wired(self, resolved: list[str], gen: int) -> bool:
        """Hand every clip of this step to Twilio at once, then wait for the marks.

        Twilio buffers and plays them back to back at real time, so nothing
        here is on the audio's clock and nothing can leave a gap inside a word.
        A caller who cuts in gets a clear (see agent.py) and the wait ends.
        """
        wire = self._wire

        def aborted() -> bool:
            return self._play_gen != gen

        async def cut_by_caller() -> bool:
            # The intro guard can end while a hard-stop reply waits for it.
            return await self._release_pending()

        queued: list[tuple[str, object]] = []
        self.sent_ms = 0.0
        self._last_ahead = 0.0
        for name in resolved:
            # The language is read per clip, so a reply that switches the
            # call to Hindi applies from the next clip onward.
            lang = self._flow.language
            pcm, _src = await self._resolve_clip_pcm(name, lang)
            if pcm is None:
                continue
            from clip_set import pcm_to_ulaw

            ulaw = self._clip_set.get_ulaw(name, lang) or pcm_to_ulaw(pcm)
            logger.info(f"Playing clip: {lang}/{name}")
            self._stamp_reply_latency()
            self._clip_started_mono = time.monotonic()
            if self._call_log is not None:
                self._call_log.event("clip_started", f"{lang}/{name}")
                self._call_log.say("assistant", name, "clip", language=lang)
                self._log_tts_line(name, lang)
            if not queued:
                self.playing_clip = name
                self.clip_first_push = time.monotonic()
            if self._closed:
                return False
            ticket = await wire.queue(name, ulaw, aborted)
            if ticket is None:
                return False
            queued.append((name, ticket))
            self.sent_ms += len(ulaw) / 8.0
            if self._recorder is not None:
                # Where the caller hears it, which is behind whatever Twilio holds.
                await self._recorder.add_bot_at(pcm, self._rate, ticket.start)
            if name in _OPENING_CLIPS:
                self._mark_opening_audible(ticket.start)
            if self._on_clip_queued is not None:
                self._on_clip_queued(name)

        for index, (name, ticket) in enumerate(queued):
            if index:
                self.playing_clip = name
            if name in _CONNECT_ASK and self._on_transfer:
                self._spawn(self._on_transfer())
            if not await wire.wait_played(ticket, aborted, cut_by_caller):
                return False
            if self._play_gen != gen:
                return False
            if self._call_log is not None:
                self._call_log.event("clip_ended", name)
        await asyncio.sleep(CLIP_TAIL_SECONDS)
        return self._play_gen == gen
