"""When the next 20 ms chunk is allowed out, and how far ahead that may get.

TWILIO_SEND_LEAD_MS is a one-time head start at the beginning of a clip or
utterance. Whole chunks are sent immediately until the audio already sent
covers the lead. After that the clock is 1x: monotonic keeps one schedule,
legacy restarts it from each send. A stall spends the lead. It never adds more.

sent audio minus elapsed time stays within the lead plus one chunk. Chunks are
20 ms, so a 120 ms lead leaves the wire as 120 ms, and the next chunk waits.
"""

from __future__ import annotations

MAX_LEAD_MS = 200.0


def pacing_is_monotonic(lead_s: float, clip_pacing: str) -> bool:
    """A lead keeps one fixed clock. CLIP_PACING applies only while the lead is off."""
    return True if lead_s > 0 else clip_pacing == "monotonic"


def parse_lead_ms(raw: str | None) -> float:
    text = (raw if raw is not None else "0").strip() or "0"
    try:
        ms = float(text)
    except ValueError as exc:
        raise RuntimeError(
            f"TWILIO_SEND_LEAD_MS must be a number of milliseconds, not {raw!r}"
        ) from exc
    if ms < 0 or ms > MAX_LEAD_MS:
        raise RuntimeError(f"TWILIO_SEND_LEAD_MS must be from 0 to {MAX_LEAD_MS:g}, not {ms:g}")
    return ms


class SendSchedule:
    def __init__(self, lead_s: float, monotonic: bool, already_buffered_s: float = 0.0) -> None:
        self.lead_s = lead_s
        # Callers pass monotonic=True whenever lead_s > 0. Restarting the
        # deadline from each send would spend the lead and never give it back.
        self.monotonic = monotonic
        self.sent_s = 0.0
        # Audio already sitting in Twilio's buffer from the previous utterance.
        # The new head start tops up to the lead. It does not add another one.
        self.credit = min(self.lead_s, max(0.0, already_buffered_s))
        self.t0: float | None = None
        self._deadline: float | None = None
        self._pacing = False

    @property
    def sent_ms(self) -> float:
        return self.sent_s * 1000.0

    def seconds_until_send(self, now: float, chunk_s: float) -> float:
        if self.t0 is None:
            self.t0 = now
            # Already a full lead in the buffer: wait one chunk. Otherwise the
            # first chunk goes now, and a lead keeps going now until it is full.
            buffered = self.lead_s > 0 and self.credit + 1e-9 >= self.lead_s
            self._deadline = now + chunk_s if buffered else now
        if self.lead_s > 0 and self.sent_s + self.credit + 1e-9 < self.lead_s:
            return 0.0
        lag = (self._deadline if self._deadline is not None else now) - now
        if not self.monotonic and lag < -0.5:
            self._deadline = now
            return 0.0
        return max(0.0, lag)

    def playout_at(self) -> float:
        """When the caller hears the next chunk. The lead is buffer, not an earlier start."""
        if self.t0 is None:
            raise RuntimeError("send schedule has not started")
        return self.t0 + self.credit + self.sent_s

    def committed(self, now: float, chunk_s: float) -> float:
        """Record one chunk leaving. Returns how far ahead of real time we are, in seconds."""
        if self.t0 is None:
            self.t0 = now
        self.sent_s += chunk_s
        ahead = self.sent_s + self.credit - (now - self.t0)
        limit = self.lead_s + chunk_s
        if ahead > limit + 1e-3:
            raise AssertionError(
                f"send lead grew to {ahead * 1000:.1f} ms; "
                f"cap is the lead {self.lead_s * 1000:.0f} ms plus one chunk {chunk_s * 1000:.0f} ms"
            )
        if self.lead_s > 0 and self.sent_s + self.credit + 1e-9 < self.lead_s:
            self._deadline = now
        elif not self._pacing:
            self._pacing = True
            self._deadline = now + chunk_s
        elif self.monotonic:
            self._deadline = (self._deadline if self._deadline is not None else now) + chunk_s
        else:
            self._deadline = now + chunk_s
        return ahead
