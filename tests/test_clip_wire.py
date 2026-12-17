"""Clips handed to Twilio whole: u-law bytes, the wire, and the call flow on it.

No Pipecat and no network. A fake Twilio plays what it is sent at real time and
echoes marks, so this checks our side of the contract: the bytes are exactly
the clip, nothing is paced from Python, the mark ends the wait, and a clear
ends it at once.

Run:  python tests/test_clip_wire.py
"""

import array
import asyncio
import base64
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_script_flow as base  # noqa: E402  (installs the Pipecat stand-ins)
import clip_set  # noqa: E402
import clip_wire  # noqa: E402
import script  # noqa: E402
from clip_set import ULAW_FRAME_BYTES, ULAW_SILENCE, pcm_to_ulaw  # noqa: E402
from clip_wire import ClipWire  # noqa: E402

FrameDirection = base.FrameDirection
TranscriptionFrame = base.TranscriptionFrame


def ulaw_to_lin(byte: int) -> int:
    """ITU-T G.711 u-law decode, the reference direction."""
    byte = ~byte & 0xFF
    sign = byte & 0x80
    exponent = (byte >> 4) & 0x07
    mantissa = byte & 0x0F
    sample = (((mantissa << 3) + 0x84) << exponent) - 0x84
    return -sample if sign else sample


class FakeTwilio:
    """Plays media at real time, echoes marks when their audio has played,
    and drops everything on clear."""

    def __init__(self):
        self.messages: list[dict] = []
        self.audio = bytearray()
        self.sent_at: list[float] = []
        self.end = 0.0
        self.wire: ClipWire | None = None
        self._echoes: list[asyncio.TimerHandle] = []
        self.echo_marks = True

    async def send_text(self, text: str) -> None:
        msg = json.loads(text)
        self.messages.append(msg)
        now = time.monotonic()
        if msg["event"] == "media":
            raw = base64.b64decode(msg["media"]["payload"])
            self.audio.extend(raw)
            self.sent_at.append(now)
            self.end = max(now, self.end) + len(raw) / 8000
        elif msg["event"] == "mark" and self.echo_marks:
            delay = max(0.0, self.end - now)
            loop = asyncio.get_running_loop()
            self._echoes.append(loop.call_later(delay, self.wire.on_mark, msg["mark"]["name"]))

    def clear(self) -> None:
        for handle in self._echoes:
            handle.cancel()
        self._echoes.clear()
        self.end = time.monotonic()
        self.messages.append({"event": "clear"})


def make_wire(fake: FakeTwilio) -> ClipWire:
    wire = ClipWire(fake.send_text, lambda: "MZ123")
    fake.wire = wire
    return wire


def test_ulaw() -> None:
    # Silence is 0xFF, and the clip is padded with it to whole 20 ms frames.
    assert pcm_to_ulaw(b"\x00\x00" * 10) == bytes([ULAW_SILENCE]) * ULAW_FRAME_BYTES
    out = pcm_to_ulaw(b"\x01\x00" * 161)
    assert len(out) == 2 * ULAW_FRAME_BYTES and out[161:] == bytes([ULAW_SILENCE]) * 159
    assert pcm_to_ulaw(b"") == b""
    # Every 16-bit value decodes back within u-law's own step size, and the
    # sign is kept. This is the G.711 curve, not a custom one.
    worst = 0
    for value in range(-32768, 32768, 7):
        byte = pcm_to_ulaw(array.array("h", [value]).tobytes())[0]
        back = ulaw_to_lin(byte)
        assert (back < 0) == (value < 0) or abs(value) < 8, (value, back)
        step = max(8, abs(value) // 16)
        worst = max(worst, abs(back - min(max(value, -32124), 32124)))
        assert abs(back - min(max(value, -32124), 32124)) <= step + 8, (value, back)
    try:
        import audioop
    except ImportError:
        audioop = None
    if audioop is not None:
        samples = array.array("h", range(-32768, 32768, 3))
        ours = pcm_to_ulaw(samples.tobytes())[: len(samples)]
        theirs = audioop.lin2ulaw(samples.tobytes(), 2)
        # audioop drops two bits before it encodes, so a value on a step
        # boundary can land one step away. Both are valid G.711.
        for a, b in zip(ours, theirs):
            step = 1 << ((~b >> 4 & 0x07) + 3)
            assert abs(ulaw_to_lin(a) - ulaw_to_lin(b)) <= step, (a, b)
    print(f"u-law: G.711 curve, padded to 20 ms frames (worst decode error {worst})")


def test_clip_set_ulaw_cache() -> None:
    clips = clip_set.ClipSet(clips={"en": {"greet": b"\x05\x00" * 200}, "hi": {}})
    first = clips.get_ulaw("greet", "en")
    assert first is clips.get_ulaw("greet", "en")  # converted once
    assert clips.get_ulaw("greet", "hi") is first  # Hindi falls back to English
    assert clips.get_ulaw("missing", "en") is None
    assert len(first) % ULAW_FRAME_BYTES == 0


async def test_burst_and_exact_bytes() -> None:
    fake = FakeTwilio()
    wire = make_wire(fake)
    ulaw = pcm_to_ulaw(array.array("h", [(i * 37) % 9000 - 4500 for i in range(8000)]).tobytes())
    started = time.monotonic()
    ticket = await wire.queue("greet", ulaw)
    sent_in = time.monotonic() - started
    # One second of audio is handed over in a few milliseconds, not paced.
    assert sent_in < 0.2, sent_in
    assert bytes(fake.audio) == ulaw, "Twilio must get exactly the clip's bytes"
    kinds = [m["event"] for m in fake.messages]
    assert kinds == ["media"] * (len(ulaw) // ULAW_FRAME_BYTES) + ["mark"], kinds[-3:]
    assert all(m["streamSid"] == "MZ123" for m in fake.messages)
    assert all(len(base64.b64decode(m["media"]["payload"])) == 160 for m in fake.messages[:-1])
    assert abs(ticket.seconds - len(ulaw) / 8000) < 1e-9
    played = await wire.wait_played(ticket)
    assert played and ticket.played
    assert time.monotonic() - started >= len(ulaw) / 8000 - 0.05, "mark came before the audio finished"
    print(f"wire: 1 s clip sent in {sent_in * 1000:.0f} ms, bytes identical, mark after playout")


async def test_back_to_back() -> None:
    fake = FakeTwilio()
    wire = make_wire(fake)
    a = await wire.queue("a", bytes([0x80]) * 1600)
    b = await wire.queue("b", bytes([0x81]) * 1600)
    assert abs(b.start - a.end) < 1e-6, (a.end, b.start)  # no gap between clips
    assert bytes(fake.audio) == bytes([0x80]) * 1600 + bytes([0x81]) * 1600
    assert await wire.wait_played(a) and await wire.wait_played(b)
    # Paced audio from Python goes behind whatever Twilio holds.
    c = await wire.queue("c", bytes([0x82]) * 1600)
    heard = wire.reserve(time.monotonic(), 0.02)
    assert abs(heard - c.end) < 1e-6, (heard, c.end)
    print("wire: queued clips play back to back; paced audio waits behind them")


async def test_clear_cuts_the_wait() -> None:
    fake = FakeTwilio()
    wire = make_wire(fake)
    ticket = await wire.queue("long", bytes([0x90]) * 16000)  # 2 s
    waiter = asyncio.create_task(wire.wait_played(ticket))
    await asyncio.sleep(0.1)
    started = time.monotonic()
    fake.clear()
    wire.on_clear()
    assert await waiter is False
    assert time.monotonic() - started < 0.1
    assert wire.buffered() < 0.01
    # A mark echoed for cleared audio is ignored.
    wire.on_mark(f"long#{wire._serial}")
    assert not ticket.played
    # After a clear a new clip starts right away, not after the old one's end.
    nxt = await wire.queue("next", bytes([0x90]) * 1600)
    assert nxt.start - time.monotonic() < 0.05
    print("wire: a clear ends the wait at once and drops the schedule")


async def test_abort_while_sending() -> None:
    fake = FakeTwilio()
    wire = make_wire(fake)
    gone = {"v": False}

    async def slow_send(text):
        await fake.send_text(text)
        if len(fake.audio) >= 3200:
            gone["v"] = True

    wire._send_text = slow_send
    ticket = await wire.queue("x", bytes([0x90]) * 16000, aborted=lambda: gone["v"])
    assert ticket is None
    assert len(fake.audio) < 16000
    assert all(m["event"] != "mark" for m in fake.messages), "no mark for a clip that was cut"
    print("wire: a clip cut while being sent stops sending and sends no mark")


async def test_lost_mark_does_not_stall() -> None:
    fake = FakeTwilio()
    fake.echo_marks = False
    wire = make_wire(fake)
    old = clip_wire.MARK_GRACE_SECONDS
    clip_wire.MARK_GRACE_SECONDS = 0.2
    try:
        ticket = await wire.queue("quiet", bytes([0x90]) * 800)  # 0.1 s
        started = time.monotonic()
        assert await wire.wait_played(ticket) is True
        took = time.monotonic() - started
        assert 0.15 < took < 0.6, took
        assert wire.marks_missed == 1
    finally:
        clip_wire.MARK_GRACE_SECONDS = old
    print(f"wire: a lost mark releases the wait after {took:.2f} s")


def expected_ulaw(intro) -> bytes:
    out = b""
    for turn in intro.turns:
        for name in turn["clips"]:
            out += base.make_clip_set().get_ulaw(name, turn["language"])
    return out


async def run_wired_call(replies, clips=None, fake=None):
    fake = fake or FakeTwilio()
    wire = make_wire(fake)
    events = []

    async def on_handoff():
        events.append("handoff")

    async def on_hangup():
        events.append("hangup")

    intro = script.ScriptedIntro(
        clips or base.make_clip_set(), on_handoff, on_hangup, silence_timeout=5.0, wire=wire
    )

    async def interrupt():
        fake.clear()
        wire.on_clear()

    intro.broadcast_interruption = interrupt
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    for text in replies:
        await intro.process_frame(TranscriptionFrame(text), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.4)
    intro.shutdown()
    return intro, events, fake, wire


async def test_call_flow_on_the_wire() -> None:
    intro, events, fake, wire = await run_wired_call(["yes", "yes", "yes"])
    assert base.played_clips(intro) == ["greet", "hook", "offer", "connecting"], base.played_clips(intro)
    assert events == ["handoff"] and intro.outcome == "handoff_to_ai"
    assert bytes(fake.audio) == expected_ulaw(intro), "the call must send exactly the clips, in order"
    assert not any(m["event"] == "clear" for m in fake.messages)
    assert not [f for f in intro.pushed if isinstance(f, base.OutputAudioRawFrame)]
    print("call on the wire: greet, hook, offer, connecting; bytes identical, no clear")


async def test_two_clips_in_one_step() -> None:
    intro, events, fake, wire = await run_wired_call(["who is this?"])
    assert base.played_clips(intro) == ["greet", "about", "hook"], base.played_clips(intro)
    assert bytes(fake.audio) == expected_ulaw(intro)
    about = [m for m in fake.messages if m["event"] == "mark" and m["mark"]["name"].startswith("about")]
    hook = [m for m in fake.messages if m["event"] == "mark" and m["mark"]["name"].startswith("hook")]
    assert about and hook
    order = [m["mark"]["name"].split("#")[0] for m in fake.messages if m["event"] == "mark"]
    assert order == ["greet", "about", "hook"], order
    print("two clips of one step are queued together and marked in order")


async def test_barge_in_clears_the_wire() -> None:
    long_greet = b"\x01\x00" * 8000  # 1 s
    clips = base.make_clip_set()
    clips.clips["en"]["greet"] = long_greet
    clips._ulaw.clear()
    fake = FakeTwilio()
    wire = make_wire(fake)
    events = []

    async def on_handoff():
        events.append("handoff")

    async def on_hangup():
        events.append("hangup")

    intro = script.ScriptedIntro(clips, on_handoff, on_hangup, silence_timeout=5.0, wire=wire)

    async def interrupt():
        fake.clear()
        wire.on_clear()

    intro.broadcast_interruption = interrupt
    intro._pickup_heard = True
    intro._pickup_event.set()
    started = time.monotonic()
    play = asyncio.create_task(intro.start())
    await asyncio.sleep(0.2)
    await intro.process_frame(TranscriptionFrame("not interested"), FrameDirection.DOWNSTREAM)
    await asyncio.wait_for(play, 2.0)
    await asyncio.sleep(0.3)
    took = time.monotonic() - started
    intro.shutdown()
    assert took < 0.9, f"greet should have been cut at 0.2 s, call took {took:.2f}s"
    assert any(m["event"] == "clear" for m in fake.messages)
    assert base.played_clips(intro) == ["greet", "goodbye"], base.played_clips(intro)
    assert events == ["hangup"], events
    greet_marks = [m for m in fake.messages if m["event"] == "mark" and m["mark"]["name"].startswith("greet")]
    assert len(greet_marks) == 1
    print(f"barge-in: greet cut after 0.2 s of a 1 s clip, clear sent, goodbye followed ({took:.2f} s)")


async def main() -> None:
    test_ulaw()
    test_clip_set_ulaw_cache()
    await test_burst_and_exact_bytes()
    await test_back_to_back()
    await test_clear_cuts_the_wait()
    await test_abort_while_sending()
    await test_lost_mark_does_not_stall()
    await test_call_flow_on_the_wire()
    await test_two_clips_in_one_step()
    await test_barge_in_clears_the_wire()
    print("all clip-wire tests passed")


if __name__ == "__main__":
    asyncio.run(main())
