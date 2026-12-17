"""Hand a recorded clip to Twilio in one go and let Twilio play it. No Pipecat.

Pacing a clip from Python (one 20 ms packet per 20 ms) leaves the phone with
nothing buffered. Any late packet, from a busy event loop, the tunnel or a
slow sleep, is played as silence in the middle of a word.

Twilio's media stream buffers what it is sent and plays it at real time, in
order. So a clip is sent as fast as the socket takes it, followed by a mark.
Twilio echoes the mark when the audio before it has been played, and that
echo is how the call knows the clip is over. A clear drops whatever is still
buffered and echoes its marks too, so a cut clip never waits on its mark.

wire.end is the monotonic time at which Twilio will have played everything
sent so far. Audio that is paced from Python (the voice agent) is placed
after it with reserve(), so the call recording matches what the phone heard.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

SAMPLE_RATE = 8000  # u-law is one byte per sample
FRAME_BYTES = 160  # 20 ms, what Twilio sends and expects
# Give the event loop back this often during a burst.
YIELD_EVERY_FRAMES = 25
# How long past the expected end of a clip to wait for its mark before
# assuming it played. Only used if Twilio never echoes the mark.
MARK_GRACE_SECONDS = 1.5
POLL_SECONDS = 0.02


@dataclass
class ClipTicket:
    """One clip handed to Twilio."""

    name: str
    start: float  # when the caller starts to hear it
    end: float  # when the caller has heard all of it
    clears: int  # wire.clears when it was sent
    played: bool = False  # Twilio echoed the mark
    sent_bytes: int = 0
    marked: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def seconds(self) -> float:
        return self.end - self.start


class ClipWire:
    def __init__(
        self,
        send_text: Callable[[str], Awaitable[None]],
        stream_sid: Callable[[], str | None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._send_text = send_text
        self._stream_sid = stream_sid
        self._clock = clock
        self.end = 0.0
        self.clears = 0
        self.marks_seen = 0
        self.marks_missed = 0
        self._tickets: dict[str, ClipTicket] = {}
        self._serial = 0

    # -------------------------------------------------------------- sending

    def _message(self, event: str, **body) -> str:
        return json.dumps({"event": event, "streamSid": self._stream_sid(), **body})

    async def queue(
        self,
        name: str,
        ulaw: bytes,
        aborted: Callable[[], bool] = lambda: False,
    ) -> ClipTicket | None:
        """Send one clip, then its mark. None if aborted before the mark went out.

        A clip is sent right behind the one before it, so two clips queued
        together play with no gap between them.
        """
        if not ulaw:
            return None
        now = self._clock()
        start = max(now, self.end)
        seconds = len(ulaw) / SAMPLE_RATE
        # Reserve the time before the first await, so audio paced from Python
        # cannot be placed on top of this clip while it is being sent.
        self.end = start + seconds
        self._serial += 1
        mark = f"{name}#{self._serial}"
        ticket = ClipTicket(name=name, start=start, end=start + seconds, clears=self.clears)
        self._tickets[mark] = ticket
        frames = 0
        for offset in range(0, len(ulaw), FRAME_BYTES):
            if aborted() or self.clears != ticket.clears:
                self._tickets.pop(mark, None)
                return None
            payload = base64.b64encode(ulaw[offset : offset + FRAME_BYTES]).decode("ascii")
            await self._send_text(self._message("media", media={"payload": payload}))
            ticket.sent_bytes = offset + min(FRAME_BYTES, len(ulaw) - offset)
            frames += 1
            if frames % YIELD_EVERY_FRAMES == 0:
                await asyncio.sleep(0)
        if aborted() or self.clears != ticket.clears:
            self._tickets.pop(mark, None)
            return None
        await self._send_text(self._message("mark", mark={"name": mark}))
        return ticket

    # -------------------------------------------------------------- events

    def on_mark(self, name: str) -> None:
        """Twilio says the audio up to this mark has been played (or cleared)."""
        ticket = self._tickets.pop(name, None)
        if ticket is None:
            return
        self.marks_seen += 1
        ticket.played = True
        ticket.marked.set()

    def on_clear(self) -> None:
        """A clear went to Twilio: everything it still held is gone."""
        self.clears += 1
        self.end = self._clock()
        for ticket in self._tickets.values():
            ticket.marked.set()
        self._tickets.clear()

    def reserve(self, start: float, seconds: float) -> float:
        """Place audio that Python paces itself, after whatever Twilio still holds.

        Returns the time the caller hears it.
        """
        heard = max(start, self.end)
        self.end = heard + seconds
        return heard

    def buffered(self, now: float | None = None) -> float:
        """Seconds of audio Twilio still has to play."""
        return max(0.0, self.end - (self._clock() if now is None else now))

    # -------------------------------------------------------------- waiting

    async def wait_played(
        self,
        ticket: ClipTicket,
        aborted: Callable[[], bool] = lambda: False,
        tick: Callable[[], Awaitable[bool]] | None = None,
    ) -> bool:
        """True once the caller has heard the whole clip, False if it was cut.

        The mark ends the wait. If it never comes, the clip's expected end
        plus a short grace does, so one lost message cannot stall the call.
        ``tick`` runs every few milliseconds; if it returns True the wait is
        given up (the caller cut the clip).
        """
        deadline = ticket.end + MARK_GRACE_SECONDS
        while True:
            if ticket.played:
                return True
            if aborted() or self.clears != ticket.clears:
                return False
            if tick is not None and await tick():
                return False
            now = self._clock()
            if now >= deadline:
                self.marks_missed += 1
                self._tickets = {k: v for k, v in self._tickets.items() if v is not ticket}
                return True
            try:
                await asyncio.wait_for(ticket.marked.wait(), min(POLL_SECONDS, deadline - now))
            except asyncio.TimeoutError:
                pass
