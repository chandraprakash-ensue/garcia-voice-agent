"""Connect timestamps and who ended the call. No Pipecat.

One clock per call, started when the caller connects. Each mark logs how many
milliseconds have passed since then: transfer question, yes, Sarvam start,
websocket open, first agent audio.

The close reason records the first explanation only. A hangup we start is
followed by Twilio's stop and then the socket closing; the first of those is
the one that ended the call.
"""

import time

from loguru import logger


class ConnectClock:
    def __init__(self, log=None) -> None:
        # Share the call log's origin so a mark and its JSON row are the same millisecond.
        self.log = log
        self.origin = log.origin if log is not None else time.monotonic()

    def mark(self, stage: str) -> float:
        ms = (time.monotonic() - self.origin) * 1000
        logger.info(f"Connect timing: {stage} at {ms:.0f} ms")
        if self.log is not None:
            self.log.event_at(stage, ms)
        return ms


class CloseReason:
    def __init__(self, log=None) -> None:
        self.reason: str | None = None
        self.detail = ""
        self.log = log

    def note(self, reason: str, detail: str = "") -> bool:
        """Record the reason. Later notes are ignored. Returns True the first time."""
        if self.reason:
            return False
        self.reason = reason
        self.detail = detail
        extra = f" ({detail})" if detail else ""
        logger.info(f"Call close: {reason}{extra}")
        if self.log is not None:
            self.log.event("call_close", f"{reason}{extra}")
        return True
