"""One call's timed record: every stage, and every transcript line.

Times are milliseconds from the moment this call's handler starts, which is
after Twilio's start event has been parsed. `at` is the wall clock for that
same instant. Process startup (the VAD model, the speech-to-text import) is
stored separately so it is not counted as delay inside the call.
"""

import time
from datetime import datetime, timedelta, timezone

# Clock marks that are startup, not speech. The docker line stays as written;
# the JSON stores a short event name and the message.
_INIT = {
    "bot entered; Twilio start already parsed": ("bot_entered", "Twilio start already parsed"),
    "VAD ready (model already loaded)": ("vad_ready", "Silero model already loaded"),
    "STT service constructed": ("stt_ready", "STT service constructed"),
    "STT connected (background)": ("stt_connected", "background websocket open"),
    "pipeline built": ("pipeline_built", "pipeline built"),
    "runner starting": ("runner_starting", "runner starting"),
    "caller connected; intro starting": ("caller_connected", "intro starting"),
    "caller connected; inbound starting": ("caller_connected", "inbound starting"),
    "caller connected; waiting for pickup hello": (
        "caller_connected",
        "waiting for pickup hello",
    ),
    "first intro chunk written": ("first_intro_audio", "first intro chunk written"),
    "first greet chunk written": ("first_greet_audio", "first greet chunk written"),
    "greet handed to Twilio": ("greet_queued", "greet handed to Twilio"),
    "preconnect started": ("preconnect_started", "Sarvam connect started during the question"),
    "start_agent": ("start_agent", "Sarvam agent starting"),
    "agent.start returned; signed URL fetched, websocket opening": (
        "agent_websocket_opening",
        "signed URL fetched, websocket opening",
    ),
}

# Spoken-phase marks. These are not initialization.
_CALL = {
    "transfer question starting": ("transfer_question", "transfer question starting"),
    "yes detected": ("yes_detected", "caller accepted the transfer"),
}


def describe(stage: str) -> tuple[str, str, str]:
    """Short event name, message, and which list it belongs in."""
    if stage in _INIT:
        event, message = _INIT[stage]
        return event, message, "initialization"
    if stage in _CALL:
        event, message = _CALL[stage]
        return event, message, "call"
    if stage.startswith("first agent audio"):
        return "first_agent_audio", stage, "initialization"
    if stage.startswith("wait_for_connect"):
        return "agent_connected", stage, "initialization"
    if stage.startswith("event "):
        return "agent_event", stage[len("event "):], "initialization"
    return stage, "", "initialization"


process_timings: dict[str, int] = {}


def note_process(name: str, ms: float) -> None:
    """Remember a once-per-process measurement, in milliseconds."""
    process_timings[name] = int(round(ms))


class CallLog:
    def __init__(self) -> None:
        self.origin = time.monotonic()
        self.started_at = datetime.now(timezone.utc)
        self.events: list[dict] = []
        self.transcript: list[dict] = []
        self._dashboard_call_sid = ""

    def set_dashboard_call_sid(self, call_sid: str) -> None:
        self._dashboard_call_sid = (call_sid or "").strip()

    def t_ms(self) -> int:
        return int(round((time.monotonic() - self.origin) * 1000))

    def at(self, t_ms: int) -> str:
        return (self.started_at + timedelta(milliseconds=t_ms)).isoformat()

    def _add(self, kind: str, event: str, message: str, ms: float) -> dict:
        t_ms = int(round(ms))
        row = {"t_ms": t_ms, "at": self.at(t_ms), "event": event, "kind": kind}
        if message:
            row["message"] = message
        self.events.append(row)
        return row

    def event_at(self, stage: str, ms: float, detail: str = "") -> dict:
        """Record a clock mark. Startup goes to initialization; the rest to call."""
        event, message, kind = describe(stage)
        if detail and not message:
            message = detail
        return self._add(kind, event, message, ms)

    def event(self, name: str, detail: str = "") -> dict:
        """A call-phase mark: silence, barge-in, a Twilio clear, the close."""
        return self._add("call", name, detail, self.t_ms())

    def say(
        self,
        role: str,
        text: str,
        source: str,
        *,
        intent: str = "",
        language: str = "",
        ignored: bool = False,
    ) -> dict:
        """One transcript line, stamped so it can be lined up with the recording later."""
        t_ms = self.t_ms()
        row = {
            "t_ms": t_ms,
            "at": self.at(t_ms),
            "role": role,
            "text": text,
            "source": source,
        }
        if intent:
            row["intent"] = intent
        if language:
            row["language"] = language
        if ignored:
            row["ignored"] = True
        self.transcript.append(row)
        if self._dashboard_call_sid and not ignored and (text or "").strip():
            # Clip ids (greet, hook, …) stay in call JSON only; dashboard shows spoken text (tts).
            if source == "clip":
                return row
            db_role = "user" if role == "user" else "agent" if role == "assistant" else None
            if db_role:
                try:
                    from call_store import persist_transcript_line_async

                    persist_transcript_line_async(self._dashboard_call_sid, db_role, text, max(0, int(t_ms)))
                except Exception:
                    from loguru import logger
                    logger.error("Could not journal transcript line")
        return row

    def stamp(self, row: dict) -> dict:
        """Add t_ms and at to a scripted turn."""
        t_ms = self.t_ms()
        row["t_ms"] = t_ms
        row["at"] = self.at(t_ms)
        return row

    def document(self, **fields) -> dict:
        """Startup events, the spoken transcript, and the line events, kept apart."""
        twilio_send = fields.pop("twilio_send", None)
        intent_llm = fields.pop("intent_llm", None)
        initialization = []
        call_events = []
        for row in self.events:
            published = {key: value for key, value in row.items() if key != "kind"}
            if row.get("kind") == "call":
                call_events.append(published)
            else:
                initialization.append(published)
        call = {"events": call_events}
        if twilio_send is not None:
            call["twilio_send"] = twilio_send
        if intent_llm is not None:
            call["intent_llm"] = intent_llm
        return {
            "started_at": self.started_at.isoformat(),
            "clock": (
                "milliseconds from bot entry, after Twilio's start event was parsed; "
                "reply_latency_ms on scripted_turns is VAD speech-end to first "
                "outgoing audio frame"
            ),
            "process": dict(process_timings),
            "initialization": initialization,
            "transcript": list(self.transcript),
            "call": call,
            **fields,
        }
