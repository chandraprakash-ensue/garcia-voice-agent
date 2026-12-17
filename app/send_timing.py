"""How late each 20 ms Twilio write left our process. No Pipecat.

Pipecat's websocket output sends a chunk, then sleeps until _next_send_time.
When a chunk reaches it after that time it sends at once and restarts the
schedule from now, so the delay is never made up. With no send lead, Twilio
has nothing buffered and plays that delay as silence.
"""

from loguru import logger

# A longer gap is a pause between turns, not a stall inside one.
IDLE_GAP_SECONDS = 0.5
# Below this the delay is scheduler noise that Twilio's jitter buffer absorbs.
NOISE_SECONDS = 0.002
LOG_FIRST = 20


class SendTiming:
    def __init__(self, lead_ms: float = 0.0) -> None:
        self.chunks = 0
        self.late = 0
        self.late_total = 0.0
        self.late_max = 0.0
        self.by_clip: dict[str, float] = {}
        self.clears = 0
        self.lead_ms = lead_ms
        # Audio written since the current clip or agent turn began.
        self._run_bytes = 0
        self._run_rate = 8000
        self._run_clip: str | None = None
        self._last_write = 0.0
        # How far the last write sat ahead of real time. 0 when the lead is off.
        self._buffered_ms = 0.0

    def wrote(
        self,
        started: float,
        nbytes: int,
        rate: int,
        clip: str | None,
        first_chunk_of_clip: bool,
        buffered_ms: float | None = None,
    ) -> None:
        if first_chunk_of_clip or started - self._last_write > IDLE_GAP_SECONDS:
            self._run_bytes = 0
            self._buffered_ms = 0.0
        self._run_bytes += nbytes
        self._run_rate = rate or 8000
        self._run_clip = clip
        self._last_write = started
        if buffered_ms is not None:
            self._buffered_ms = buffered_ms

    def log_clear(self, call_s: float, script_sent_ms: float | None = None) -> None:
        """Twilio is told to drop what it buffered: the caller interrupted.
        Names the clip of the last write; the play loop has moved on by now.
        The millisecond count is audio already handed to Twilio, lead included.
        With a send lead, also say how much of that is still ahead of real time."""
        self.clears += 1
        sent_ms = self._run_bytes / (self._run_rate * 2) * 1000
        extra = ""
        if self.lead_ms > 0:
            extra = f", {self._buffered_ms:.0f} ms of that still buffered from the send lead"
            if script_sent_ms is not None:
                extra += f", script pushed {script_sent_ms:.0f} ms"
        logger.info(
            f"Twilio clear #{self.clears} at {call_s:.2f}s into the call: "
            f"{self._run_clip or 'agent'}, {sent_ms:.0f} ms of it already sent{extra}"
        )

    def record(
        self,
        started: float,
        due: float,
        call_s: float,
        clip: str | None,
        first_chunk_of_clip: bool,
    ) -> float:
        """Count one write. Returns the lateness counted (0 when not a stall)."""
        self.chunks += 1
        if not due or first_chunk_of_clip:
            return 0.0
        late = started - due
        if late <= NOISE_SECONDS or late >= IDLE_GAP_SECONDS:
            return 0.0
        self.late += 1
        self.late_total += late
        self.late_max = max(self.late_max, late)
        who = clip or "agent"
        self.by_clip[who] = self.by_clip.get(who, 0.0) + late
        if self.late <= LOG_FIRST:
            if self.lead_ms > 0:
                note = "the send lead may cover it"
            else:
                note = "with no send lead the phone likely plays that as silence"
            logger.info(
                f"Twilio write {late * 1000:.0f} ms late at {call_s:.2f}s into the call ({who}); {note}"
            )
        return late

    def summary(self) -> dict:
        """The hangup line, as numbers, for the call JSON."""
        return {
            "chunks": self.chunks,
            "late_writes": self.late,
            "late_total_ms": round(self.late_total * 1000),
            "worst_ms": round(self.late_max * 1000),
            "clears": self.clears,
            "by_clip_ms": {k: round(v * 1000) for k, v in sorted(self.by_clip.items())},
        }

    def log_summary(self) -> None:
        if not self.chunks:
            return
        parts = ", ".join(f"{k} {v * 1000:.0f} ms" for k, v in sorted(self.by_clip.items()))
        logger.info(
            f"Twilio send timing: {self.chunks} chunks, {self.late} late writes, "
            f"{self.late_total * 1000:.0f} ms late in total, worst {self.late_max * 1000:.0f} ms"
            + (f" ({parts})" if parts else "")
            + f"; {self.clears} clear events"
        )
