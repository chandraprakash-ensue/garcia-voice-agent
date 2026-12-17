"""Greet guard, identity, and the silence ladder. No live call.

Time is a fake clock: a sleep moves the clock forward and yields, so the
21 second silence ladder does not really wait.

Run:  python tests/test_priority_dialog.py
"""

import asyncio

import test_script_flow as h
import script
from flow import CallFlow

script.CLIP_TAIL_SECONDS = 0.0
script.PICKUP_WAIT_SECONDS = 0.05

REAL_SLEEP = asyncio.sleep
DOWN = h.FrameDirection.DOWNSTREAM


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def monotonic(self) -> float:
        return self.t


def install(clock: Clock) -> None:
    async def fake_sleep(seconds: float) -> None:
        left = max(0.0, seconds)
        while left > 0:
            step = min(0.05, left)
            clock.t += step
            left -= step
            await REAL_SLEEP(0)

    script.time.monotonic = clock.monotonic
    script.asyncio.sleep = fake_sleep


def with_about(greet_seconds: float = 0.0) -> h.clip_set.ClipSet:
    clips = h.make_clip_set()
    clips.clips["en"]["about"] = b"\x00\x04" * 400
    if greet_seconds:
        clips.clips["en"]["greet"] = b"\x00\x02" * int(8000 * greet_seconds)
    return clips


def make(clips, **kw) -> script.ScriptedIntro:
    events = kw.pop("events")

    async def on_handoff():
        events.append("handoff")

    async def on_hangup():
        events.append("hangup")

    return script.ScriptedIntro(
        clips, on_handoff, on_hangup, silence_timeout=kw.pop("silence_timeout", 30.0), **kw
    )


async def start_intro(intro: script.ScriptedIntro) -> None:
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()


async def until(cond, limit: int = 20000) -> None:
    for _ in range(limit):
        if cond():
            return
        await REAL_SLEEP(0)
    raise AssertionError("timed out waiting for the script")


async def hello_before_audible() -> None:
    """A pickup hello while greet is playing, before its first chunk."""
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(with_about(8.0), events=events, opening_guard_seconds=2.5)
    intro._phase = "playing"
    intro.playing_clip = "greet"
    await intro.process_frame(h.TranscriptionFrame("hello"), DOWN)
    assert intro._pending_text is None, intro._pending_text
    assert intro._phase == "playing"
    intro._phase = "idle"
    intro.playing_clip = None
    await start_intro(intro)
    intro.shutdown()
    assert h.played_clips(intro) == ["greet"], h.played_clips(intro)
    assert events == []
    print("hello at 0.5 s, before the first greet chunk: greet played in full, pending empty")


async def hello_during_greet() -> None:
    """Two hellos at 3 s into an 8 s greet. The greet is not cut."""
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(with_about(8.0), events=events, opening_guard_seconds=2.5)
    intro._pickup_heard = True
    intro._pickup_event.set()
    playing = asyncio.create_task(intro.start())

    async def speak() -> None:
        await until(lambda: intro._opening_started)
        origin = clock.t
        await until(lambda: clock.t >= origin + 3 or playing.done())
        await intro.process_frame(h.TranscriptionFrame("hello"), DOWN)
        await intro.process_frame(h.TranscriptionFrame("hello?"), DOWN)
        assert intro._pending_text is None

    await speak()
    await playing
    intro.shutdown()
    assert h.played_clips(intro) == ["greet"], h.played_clips(intro)
    assert intro.flow.state == "greet"
    assert events == []
    print("hello twice at 3 s into the greet: greet played in full, state still greet")


async def identity_during_greet(text: str) -> None:
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(with_about(8.0), events=events, opening_guard_seconds=2.5)
    intro._pickup_heard = True
    intro._pickup_event.set()
    playing = asyncio.create_task(intro.start())
    await until(lambda: intro._opening_started)
    origin = clock.t
    await until(lambda: clock.t >= origin + 3 or playing.done())
    await intro.process_frame(h.TranscriptionFrame(text), DOWN)
    # After the greeting guard, a real reply cuts greet and plays the next clips.
    await until(lambda: "about" in h.played_clips(intro) and intro._phase == "listening")
    if not playing.done():
        playing.cancel()
        try:
            await playing
        except (asyncio.CancelledError, Exception):
            pass
    intro.shutdown()
    assert h.played_clips(intro) == ["greet", "about", "hook"], (text, h.played_clips(intro))
    assert intro.flow.state == "hook", (text, intro.flow.state)
    assert events == []
    print(f"during greet, {text!r} cut greet after the guard; about and hook played; state hook")


async def identity_after_hook(text: str) -> None:
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(with_about(), events=events, opening_guard_seconds=2.5)
    await start_intro(intro)
    await intro.process_frame(h.TranscriptionFrame("yes"), DOWN)
    await until(lambda: intro.flow.state == "hook" and intro._phase == "listening")
    await intro.process_frame(h.TranscriptionFrame(text), DOWN)
    await until(lambda: "about" in h.played_clips(intro) and intro._phase == "listening")
    intro.shutdown()
    assert h.played_clips(intro) == ["greet", "hook", "about"], (text, h.played_clips(intro))
    assert intro.flow.state == "hook", (text, intro.flow.state)
    assert events == []
    print(f"after hook, {text!r} played about only; state hook")


async def hard_stop_after_guard() -> None:
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(with_about(8.0), events=events, opening_guard_seconds=2.5)
    intro._pickup_heard = True
    intro._pickup_event.set()
    playing = asyncio.create_task(intro.start())
    await until(lambda: intro._opening_started)
    origin = clock.t
    await until(lambda: clock.t >= origin + 0.4 or playing.done())
    await intro.process_frame(h.TranscriptionFrame("stop calling"), DOWN)
    await until(lambda: "hangup" in events)
    cut = clock.t - origin
    intro.shutdown()
    if not playing.done():
        playing.cancel()
    print(f"hard-stop at 0.4 s: greet cut {cut:.3f} s after the first chunk; outcome {intro.outcome}")
    assert 2.5 <= cut < 3.5, cut
    assert h.played_clips(intro) == ["greet", "dnd"], h.played_clips(intro)
    assert intro.outcome == "do_not_call"


async def silence_ladder() -> None:
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(h.make_clip_set(), events=events, silence_timeout=7.0, opening_guard_seconds=2.5)
    await start_intro(intro)
    origin = clock.t
    await until(lambda: clock.t >= origin + 25)
    intro.shutdown()
    print(
        f"silence for {clock.t - origin:.3f} s after greet: no hangup; "
        f"clips {h.played_clips(intro)}"
    )
    assert "hangup" not in events
    assert "goodbye" not in h.played_clips(intro)
    assert h.played_clips(intro) == ["greet", "hook", "intro_short", "hear_you"], h.played_clips(intro)
    assert intro.outcome is None


async def silence_pauses_while_speaking() -> None:
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(h.make_clip_set(), events=events, silence_timeout=7.0)
    await start_intro(intro)
    origin = clock.t
    await until(lambda: clock.t >= origin + 3)
    await intro.process_frame(h.VADUserStartedSpeakingFrame(), DOWN)
    await REAL_SLEEP(0)
    clock.t = origin + 20
    await REAL_SLEEP(0)
    assert events == [], (events, h.played_clips(intro))
    await intro.process_frame(h.VADUserStoppedSpeakingFrame(), DOWN)
    await REAL_SLEEP(0)
    assert events == [], events
    intro.shutdown()
    print(f"speech from 3 s to 20 s: no hangup; clips {h.played_clips(intro)}")


async def unrecognized_does_not_end() -> None:
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(h.make_clip_set(), events=events, silence_timeout=7.0)
    await start_intro(intro)
    for text in ("asdf qwerty", "blah blah", "zzzz", "not a real sentence"):
        await intro.process_frame(h.TranscriptionFrame(text), DOWN)
        await until(lambda: intro._phase == "listening")
    intro.shutdown()
    assert events == [], events
    assert intro.outcome is None
    assert "goodbye" not in h.played_clips(intro)
    assert h.played_clips(intro) == [
        "greet", "clarify", "intro_short", "send_info", "offer_short", "offer_short"
    ], h.played_clips(intro)
    print(f"unrecognized utterances: clips {h.played_clips(intro)}; call still open")


async def hello_after_greet() -> None:
    clock = Clock()
    install(clock)
    events: list[str] = []
    intro = make(h.make_clip_set(), events=events, silence_timeout=7.0)
    await start_intro(intro)
    clock.t += 1.0
    await intro.process_frame(h.TranscriptionFrame("hello"), DOWN)
    await until(lambda: "hook" in h.played_clips(intro) and intro._phase == "listening")
    intro.shutdown()
    assert h.played_clips(intro) == ["greet", "hook"], h.played_clips(intro)
    assert events == []
    assert intro.flow.state == "hook"
    print("hello 1 s after greet: hook, call still open")


def identity_phrases_on_the_flow() -> None:
    phrases = (
        "who are you",
        "where are you calling from",
        "aap kaun bol rahe hain",
        "kahan se bol rahe ho",
        "आप कौन बोल रहे हैं",
        "कहाँ से बोल रहे हो",
    )
    for text in phrases:
        flow = CallFlow(about_available=True)
        step = flow.on_reply(text)
        assert step.clips == ("about", "hook") and flow.state == "hook", (text, step, flow.state)
        flow = CallFlow(about_available=True)
        flow.on_reply("yes")
        step = flow.on_reply(text)
        assert step.clips == ("about",) and flow.state == "hook", (text, step)
    flow = CallFlow(about_available=True)
    step = flow.on_reply("where did you get my number")
    assert step.clips == ("about", "hook"), step
    print(f"flow: {len(phrases)} identity phrases play about; lead source uses about too")


async def main() -> None:
    await hello_before_audible()
    await hello_during_greet()
    for text in (
        "who are you",
        "where are you calling from",
        "aap kaun bol rahe hain",
        "kahan se bol rahe ho",
        "आप कौन बोल रहे हैं",
        "कहाँ से बोल रहे हो",
    ):
        await identity_during_greet(text)
        await identity_after_hook(text)
    await hard_stop_after_guard()
    await silence_ladder()
    await silence_pauses_while_speaking()
    await unrecognized_does_not_end()
    await hello_after_greet()
    identity_phrases_on_the_flow()
    print("priority dialog scenarios passed")


if __name__ == "__main__":
    asyncio.run(main())