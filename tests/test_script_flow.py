"""Simulated calls through ScriptedIntro, without Pipecat or any network.

Pipecat is replaced by tiny stand-ins, so this checks OUR behaviour: which
clip plays after which reply, the language of each clip, handoff and hangup,
and barge-in. It does not test real Pipecat behaviour: do that with a real
test call.

Run:  python tests/test_script_flow.py
"""

import array
import asyncio
import math
import sys
import tempfile
import types
import wave
from pathlib import Path

# ---- stand-ins for the pipecat modules script.py imports --------------------
frames = types.ModuleType("pipecat.frames.frames")


class OutputAudioRawFrame:
    def __init__(self, audio, sample_rate, num_channels):
        self.audio, self.sample_rate, self.num_channels = audio, sample_rate, num_channels


class TranscriptionFrame:
    def __init__(self, text):
        self.text = text


class VADUserStartedSpeakingFrame:
    pass


class VADUserStoppedSpeakingFrame:
    pass


frames.OutputAudioRawFrame = OutputAudioRawFrame
frames.TranscriptionFrame = TranscriptionFrame
frames.VADUserStartedSpeakingFrame = VADUserStartedSpeakingFrame
frames.VADUserStoppedSpeakingFrame = VADUserStoppedSpeakingFrame

fp = types.ModuleType("pipecat.processors.frame_processor")


class FrameDirection:
    DOWNSTREAM = "down"


class FrameProcessor:
    def __init__(self, **kwargs):
        self.pushed = []

    async def process_frame(self, frame, direction):
        pass

    async def push_frame(self, frame, direction=FrameDirection.DOWNSTREAM):
        self.pushed.append(frame)

    async def broadcast_interruption(self):
        pass


fp.FrameDirection = FrameDirection
fp.FrameProcessor = FrameProcessor

loguru = types.ModuleType("loguru")


class _Logger:
    def info(self, *a, **k): pass
    def error(self, *a, **k): pass
    def warning(self, *a, **k): pass
    def exception(self, *a, **k): pass


loguru.logger = _Logger()

for name, mod in {
    "loguru": loguru,
    "pipecat": types.ModuleType("pipecat"),
    "pipecat.frames": types.ModuleType("pipecat.frames"),
    "pipecat.frames.frames": frames,
    "pipecat.processors": types.ModuleType("pipecat.processors"),
    "pipecat.processors.frame_processor": fp,
}.items():
    sys.modules[name] = mod

import clip_set  # noqa: E402  (must come after the stubs)
import script  # noqa: E402

script.CLIP_TAIL_SECONDS = 0.0
script.PICKUP_WAIT_SECONDS = 0.05

# Each clip is a run of silence whose length identifies it. Hindi clips are
# 3 frames longer than English, so a test can tell which language played.
EN_FRAMES = {name: 80 + 10 * i for i, name in enumerate(clip_set.CLIP_NAMES)}
HI_FRAMES = {name: n + 3 for name, n in EN_FRAMES.items()}


def make_clip_set() -> clip_set.ClipSet:
    return clip_set.ClipSet(clips={
        "en": {n: b"\x00\x00" * k for n, k in EN_FRAMES.items()},
        "hi": {n: b"\x00\x00" * k for n, k in HI_FRAMES.items()},
    })


def played_clips(intro) -> list[str]:
    return [name for turn in intro.turns for name in turn["clips"]]


def expected_audio(intro) -> bytes:
    """Audio the call should have pushed: each clip in the language of its turn."""
    out = b""
    for turn in intro.turns:
        table = HI_FRAMES if turn["language"] == "hi" else EN_FRAMES
        for name in turn["clips"]:
            out += b"\x00\x00" * table[name]
    return out


async def skip_pickup_wait(intro: script.ScriptedIntro) -> None:
    """Avoid the live-call pickup wait in ScriptedIntro.start()."""
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()


async def run_call(replies, silence_timeout=5.0, **kw):
    """replies: list of caller utterances, or None for 'stay silent'."""
    events = []

    async def on_handoff():
        events.append("handoff")

    async def on_hangup():
        events.append("hangup")

    intro = script.ScriptedIntro(
        make_clip_set(), on_handoff, on_hangup, silence_timeout=silence_timeout, **kw
    )
    await skip_pickup_wait(intro)
    for text in replies:
        if text is None:
            await asyncio.sleep(silence_timeout + 0.3)
        else:
            await intro.process_frame(TranscriptionFrame(text), FrameDirection.DOWNSTREAM)
            await asyncio.sleep(0.3)  # let the decision and the clips play
    intro.shutdown()
    audio = b"".join(f.audio for f in intro.pushed if isinstance(f, OutputAudioRawFrame))
    assert audio == expected_audio(intro), (played_clips(intro), len(audio))
    return played_clips(intro), events, intro


async def main():
    # 1. a yes after greet only moves to HOOK. It does not transfer.
    played, events, intro = await run_call(["yes"])
    assert played == ["greet", "hook"] and events == [], (played, events)

    # 2. full path: yes, yes, yes -> connecting, handoff
    played, events, intro = await run_call(["yes", "yes", "yes"])
    assert played == ["greet", "hook", "offer", "connecting"], played
    assert events == ["handoff"] and intro.outcome == "handoff_to_ai"

    # 3. "can you hear me" gets the short line and does not transfer
    played, events, intro = await run_call(["can you hear me"])
    assert played == ["greet", "hear_you"] and events == [], played

    # 4. refusals hang up; busy offers a choice and stays up until callback or send-info
    played, events, intro = await run_call(["not interested"])
    assert played == ["greet", "goodbye"] and events == ["hangup"]
    assert intro.outcome == "not_interested"

    played, events, intro = await run_call(["I'm busy, call me later"])
    assert played == ["greet", "busy_offer"] and events == []
    assert intro.outcome is None

    played, events, intro = await run_call(["I'm busy, call later", "yes"])
    assert played == ["greet", "busy_offer", "callback_ok"] and events == ["hangup"]
    assert intro.outcome == "callback_requested"

    # 5. DND ends the call with no clip after dnd
    played, events, intro = await run_call(["stop calling me", "yes"])
    assert played == ["greet", "dnd"] and events == ["hangup"], played
    assert intro.outcome == "do_not_call"

    # 6. price after greet: bridge_ai, then the connect ask on the next reply
    played, events, intro = await run_call(["how much do you charge"])
    assert played == ["greet", "bridge_ai"], played

    # 7. unclear speech asks again, then offers details. It does not hang up.
    played, events, intro = await run_call(["umm", "xyz", "qqq"])
    assert played == ["greet", "clarify", "intro_short", "send_info", "offer_short"], played
    assert events == [] and intro.outcome is None, (played, events, intro.outcome)

    # 8. silence ladder: re-ask, hear-you, and only then goodbye.
    ev8 = []

    async def h8():
        ev8.append("handoff")

    async def x8():
        ev8.append("hangup")

    i8 = script.ScriptedIntro(make_clip_set(), h8, x8, silence_timeout=0.5)
    await skip_pickup_wait(i8)
    await asyncio.sleep(0.75)
    assert played_clips(i8) == ["greet", "hook"], played_clips(i8)
    assert ev8 == []
    await asyncio.sleep(0.55)
    assert played_clips(i8) == ["greet", "hook", "intro_short"], played_clips(i8)
    assert ev8 == []
    await asyncio.sleep(0.55)
    assert played_clips(i8) == ["greet", "hook", "intro_short", "hear_you"], played_clips(i8)
    assert ev8 == []
    await asyncio.sleep(0.55)
    i8.shutdown()
    assert "goodbye" not in played_clips(i8), played_clips(i8)
    assert ev8 == [] and i8.outcome is None

    # 9. maybe at OFFER plays bridge_ai then send_info; no transfer or hang up
    played, events, intro = await run_call(["yes", "yes", "maybe", "maybe"])
    assert played == ["greet", "hook", "offer", "bridge_ai", "send_info"], played
    assert events == [] and intro.outcome is None, (events, intro.outcome)

    # 10. VAD during greet does not stop it. A bare "yes" while greet plays is pickup only.
    script.CLIP_TAIL_SECONDS = 0.3
    ev = []

    async def h():
        ev.append("handoff")

    async def x():
        ev.append("hangup")

    i = script.ScriptedIntro(make_clip_set(), h, x)
    i._pickup_heard = True
    starting = asyncio.create_task(i.start())
    for _ in range(200):
        await asyncio.sleep(0.01)
        if i._phase == "playing":
            break
    assert i._phase == "playing", i._phase
    await i.process_frame(VADUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    await i.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await starting
    await asyncio.sleep(0.3)
    i.shutdown()
    assert ev == [], ev
    assert i.flow.state == "greet", i.flow.state
    assert played_clips(i) == ["greet"], played_clips(i)
    script.CLIP_TAIL_SECONDS = 0.0

    # 11. the handoff still happens when the caller talks over "connecting"
    ev11 = []

    async def h11():
        ev11.append("handoff")

    async def x11():
        ev11.append("hangup")

    i11 = script.ScriptedIntro(make_clip_set(), h11, x11, silence_timeout=5.0)
    await skip_pickup_wait(i11)
    await asyncio.sleep(0.05)
    await i11.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.3)  # now at HOOK
    await i11.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.3)  # now at OFFER
    real_play = i11._play

    async def cut_on_connecting(names):
        if "connecting" in names:
            i11._play_gen += 1  # barge-in during the clip
            return False
        return await real_play(names)

    i11._play = cut_on_connecting
    await i11.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.3)
    i11.shutdown()
    assert i11.outcome == "handoff_to_ai", i11.outcome
    assert ev11 == ["handoff"], ev11

    # 12. after handoff, frames pass straight through
    played, events, intro = await run_call(["yes", "yes", "yes"])
    probe = TranscriptionFrame("tell me about pricing")
    before = len(intro.pushed)
    await intro.process_frame(probe, FrameDirection.DOWNSTREAM)
    assert intro.pushed[before:] == [probe]

    # 13. language: a Hindi reply switches the next clip and the turn record
    played, events, intro = await run_call(["yes", "haan bolo", "kya"])
    assert [t["language"] for t in intro.turns] == ["en", "en", "hi", "hi"], intro.turns
    assert played[2] == "offer", played  # haan bolo at HOOK -> offer (hi)

    # 14. turn records carry state, caller text, intent and language
    played, events, intro = await run_call(["yes"])
    first_reply = intro.turns[1]
    assert first_reply["state"] == "greet" and first_reply["caller"] == "yes", first_reply
    assert first_reply["intent"] == "YES_EXPLICIT" and first_reply["clips"] == ["hook"], first_reply

    # 15. audio helpers: edge silence is trimmed, a silent clip is kept
    with tempfile.TemporaryDirectory() as d:
        tone = b"\x01\x00" * 100
        path = Path(d) / "tone.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 4000 + tone + b"\x00\x00" * 4000)
        loaded = array.array("h", clip_set.load_clip(path))
        assert len(loaded) == 100, len(loaded)  # zeros trimmed, tone kept
        silent = Path(d) / "silent.wav"
        with wave.open(str(silent), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 80)
        assert clip_set.load_clip(silent) == b"\x00\x00" * 80

    # 16. loudness: quiet clips are raised to TARGET_RMS, loud ones never clip,
    # and a tone is only scaled. A waveshaper would flatten its crest.
    quiet = array.array("h", [300, -300] * 500).tobytes()
    out = array.array("h", clip_set._normalize(quiet))
    rms = (sum(x * x for x in out) / len(out)) ** 0.5
    assert abs(rms - clip_set.TARGET_RMS) < 5, rms
    spiky = array.array("h", [100] * 999 + [20000]).tobytes()
    out = array.array("h", clip_set._normalize(spiky))
    assert max(abs(x) for x in out) <= clip_set.PEAK_LIMIT, max(abs(x) for x in out)
    tone = array.array(
        "h",
        (round(8000 * math.sin(2 * math.pi * 1000 * i / 8000)) for i in range(800)),
    )
    before = max(abs(x) for x in tone) / (sum(x * x for x in tone) / len(tone)) ** 0.5
    shaped = array.array("h", clip_set._normalize(tone.tobytes()))
    # The high-pass settles in the first few dozen samples. The rest of a
    # sine must keep its crest, which a peak-bender would squash.
    body = shaped[160:]
    after = max(abs(x) for x in body) / (sum(x * x for x in body) / len(body)) ** 0.5
    assert abs(after - before) < 0.05, (before, after)
    assert max(abs(x) for x in shaped) <= clip_set.PEAK_LIMIT
    assert clip_set._normalize(b"\x00\x00" * 10) == b"\x00\x00" * 10

    # 17. pacing: every sleep overshoots by 3 ms. Legacy pacing adds that up
    # over a clip; monotonic pacing keeps each chunk on its 20 ms slot.
    behind = {}
    for monotonic in (False, True):
        behind[monotonic] = await _paced_push_lateness(monotonic, chunks=100, overshoot=0.003)
    print(f"pacing, 100 chunks with 3 ms sleep overshoot: last chunk behind schedule "
          f"legacy {behind[False] * 1000:.1f} ms, monotonic {behind[True] * 1000:.1f} ms")
    assert behind[False] > 0.25, behind
    assert behind[True] <= 0.0031, behind

    # 18. BARGE_IN_MIN_SPEECH_SECS: a short sound does not stop the clip,
    # sustained speech does, after the minimum.
    full, cut_short = await _barge_in_run(min_speech=0.3, stop_after=0.1)
    assert full and cut_short is None, (full, cut_short)
    full, cut_at = await _barge_in_run(min_speech=0.3, stop_after=None)
    assert not full and 0.3 <= cut_at < 0.45, (full, cut_at)
    full0, cut0 = await _barge_in_run(min_speech=0.0, stop_after=None)
    assert not full0 and cut0 < 0.05, (full0, cut0)
    print(f"barge-in, min 0.3 s: 0.1 s sound -> clip played in full; sustained speech -> cut "
          f"{cut_at:.3f} s after VAD start. Min 0 -> cut after {cut0:.3f} s")

    # 19. connecting is not interruptible: speech and a reply during it do not
    # stop it; the reply is applied once it has played.
    events = []

    async def hangup():
        events.append("hangup")

    pcm = b"\x01\x00" * (160 * 15)  # 0.3 s
    clips = clip_set.ClipSet(clips={"en": {**make_clip_set().clips["en"], "connecting": pcm}, "hi": {}})
    intro = script.ScriptedIntro(clips, _noop, hangup, uninterruptible_clips=frozenset({"connecting"}))
    interruptions = []

    async def count_interruption():
        interruptions.append(1)

    intro.broadcast_interruption = count_interruption
    act = asyncio.create_task(intro._act(script.Step(("connecting",), "listen")))
    await asyncio.sleep(0.1)
    await intro.process_frame(VADUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    await intro.process_frame(TranscriptionFrame("stop"), FrameDirection.DOWNSTREAM)
    await act
    sent = sum(len(f.audio) for f in intro.pushed if isinstance(f, OutputAudioRawFrame))
    assert sent >= len(pcm), (sent, len(pcm))
    assert not interruptions, interruptions
    assert intro.turns and intro.turns[-1]["caller"] == "stop", intro.turns
    intro.shutdown()
    print("connecting played in full under speech; the reply was applied after it")

    # Recordings off: no clip, and the voice agent is started immediately.
    skipped = []

    async def on_direct():
        skipped.append("handoff")

    direct = script.ScriptedIntro(make_clip_set(), on_direct, _noop, silence_timeout=5.0)
    await direct.begin_without_recordings()
    direct.shutdown()
    assert skipped == ["handoff"], skipped
    assert direct.outcome == "handoff_to_ai"
    assert direct.turns == [], direct.turns
    assert not any(isinstance(f, OutputAudioRawFrame) for f in direct.pushed)
    print("recordings off starts the voice agent with no clip")

    print("all scripted-flow scenarios passed")


async def _barge_in_run(min_speech: float, stop_after: float | None):
    """A 1 s clip; VAD start at 0.1 s, VAD stop `stop_after` later (or never).
    Returns (whole clip pushed, seconds from VAD start to the cut or None)."""
    pcm = b"\x01\x00" * (160 * 50)
    clips = clip_set.ClipSet(clips={"en": {"offer": pcm}, "hi": {}})
    intro = script.ScriptedIntro(clips, _noop, _noop, barge_in_min_speech_secs=min_speech)
    cut = {}

    async def interrupted():
        cut.setdefault("at", asyncio.get_running_loop().time())

    intro.broadcast_interruption = interrupted
    play = asyncio.create_task(intro._play(("offer",)))
    await asyncio.sleep(0.1)
    started = asyncio.get_running_loop().time()
    await intro.process_frame(VADUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    if stop_after is not None:
        await asyncio.sleep(stop_after)
        await intro.process_frame(VADUserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    full = await play
    intro.shutdown()
    return full, (cut["at"] - started if "at" in cut else None)


async def _paced_push_lateness(monotonic: bool, chunks: int, overshoot: float) -> float:
    """Play one clip on a fake clock; return how late the last chunk was pushed."""
    clock = {"now": 1000.0}
    real_sleep = asyncio.sleep

    async def sleep(seconds):
        clock["now"] += max(0.0, seconds) + (overshoot if seconds > 0 else 0.0)
        await real_sleep(0)

    fake_time = types.SimpleNamespace(monotonic=lambda: clock["now"])
    fake_asyncio = types.SimpleNamespace(sleep=sleep, create_task=asyncio.create_task, Task=asyncio.Task)
    pcm = b"\x01\x00" * (160 * chunks)
    clips = clip_set.ClipSet(clips={"en": {"greet": pcm}, "hi": {}})
    intro = script.ScriptedIntro(clips, _noop, _noop, monotonic_pacing=monotonic)
    pushes = []

    async def push_frame(frame, direction=None):
        pushes.append(clock["now"])

    intro.push_frame = push_frame
    old_time, old_asyncio = script.time, script.asyncio
    script.time, script.asyncio = fake_time, fake_asyncio
    try:
        await intro._play(("greet",))
    finally:
        script.time, script.asyncio = old_time, old_asyncio
    return pushes[-1] - (pushes[0] + (chunks - 1) * 0.02)


async def _noop():
    pass


if __name__ == "__main__":
    asyncio.run(main())
