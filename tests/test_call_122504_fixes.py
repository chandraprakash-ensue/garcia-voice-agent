"""Regressions from call-20261119-122504 (Ha. / No. / early barge)."""

import asyncio
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow, webhook_outcome  # noqa: E402
from intent_llm import resolve_llm_override  # noqa: E402

FIX = Path(__file__).resolve().parent / "data" / "call_20261119_122504_redacted.json"


def test_fixture_redacted() -> None:
    raw = FIX.read_text(encoding="utf-8")
    assert "9870560334" not in raw
    assert "CA2ca2db2ee1105a035af74d91c18898ff" not in raw
    data = json.loads(raw)
    assert data["user_phone_number"].startswith("+1555")
    print("fixture redacted ok")


def test_ha_yes_weak_rules() -> None:
    assert classify("Ha.") == "YES_WEAK"
    assert classify("ha") == "YES_WEAK"
    assert classify("haanji") == "YES_WEAK"
    assert classify("ji") == "YES_WEAK"
    print("ha yes_weak rules ok")


def test_llm_greeting_for_ha_rejected() -> None:
    assert (
        resolve_llm_override("GREETING", 0.85, "hook", "hook", transcript="Ha.") is None
    )
    assert resolve_llm_override("HEARING", 0.9, "hook", "hook", transcript="Ha.") is None
    assert (
        resolve_llm_override("GREETING", 0.9, "greet", "greet", transcript="hi")
        == "GREETING"
    )
    assert (
        resolve_llm_override("HEARING", 0.9, "hook", "hook", transcript="hello")
        == "HEAR_CHECK"
    )
    print("llm greeting guard ok")


def test_bare_no_at_greet_hook_busy() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    s = f.on_reply("no")
    assert s.clips == ("busy_offer",) and f.state == "busy"
    s = f.on_reply("yes")
    assert s.outcome == "callback_requested"
    assert webhook_outcome("callback_requested")[0] == "callback_requested"

    f2 = CallFlow(script_flow="v4")
    f2.played.add("greet")
    f2.on_reply("yes")
    s = f2.on_reply("nahi")
    assert s.clips == ("busy_offer",) and f2.state == "busy"

    f3 = CallFlow(script_flow="v4")
    f3.played.add("greet")
    assert f3.on_reply("not interested").outcome == "not_interested"
    f4 = CallFlow(script_flow="v4")
    f4.played.add("greet")
    assert f4.on_reply("do not call me again").outcome == "do_not_call"
    print("bare no busy; hard exits ok")


def test_interrupted_clip_does_not_consume_bank() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    f.on_reply("yes")
    s = f.on_reply("hello")
    assert s.clips == ("hear_you",) and f.hear_count == 1
    f.revert_clip("hear_you")
    assert f.hear_count == 0 and "hear_you" not in f.played
    s = f.on_reply("hello")
    assert s.clips == ("hear_you",) and f.hear_count == 1
    print("interrupted clip bank rewind ok")


def _install_pipecat_stubs() -> None:
    frames = types.ModuleType("pipecat.frames.frames")

    class OutputAudioRawFrame:
        def __init__(self, audio, sample_rate, num_channels):
            pass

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
            pass

        async def process_frame(self, frame, direction):
            pass

        async def push_frame(self, frame, direction=None):
            pass

        async def broadcast_interruption(self):
            pass

    fp.FrameDirection = FrameDirection
    fp.FrameProcessor = FrameProcessor
    loguru = types.ModuleType("loguru")

    class _L:
        def info(self, *a, **k):
            pass

        def error(self, *a, **k):
            pass

        def warning(self, *a, **k):
            pass

        def exception(self, *a, **k):
            pass

    loguru.logger = _L()
    sys.modules.setdefault("pipecat", types.ModuleType("pipecat"))
    sys.modules["pipecat.frames"] = types.ModuleType("pipecat.frames")
    sys.modules["pipecat.frames.frames"] = frames
    sys.modules["pipecat.processors"] = types.ModuleType("pipecat.processors")
    sys.modules["pipecat.processors.frame_processor"] = fp
    sys.modules["loguru"] = loguru


def test_fragment_merge_ha_no() -> None:
    _install_pipecat_stubs()
    import script as script_mod

    script_mod.CLIP_TAIL_SECONDS = 0.0

    class Clips:
        def get(self, name, lang):
            return b"\x00\x00" * 40

        def get_ulaw(self, name, lang):
            return b"\xff" * 40

    async def noop(*a, **k):
        return None

    intro = script_mod.ScriptedIntro(
        clip_set=Clips(),
        on_handoff=noop,
        on_hangup=noop,
        script_flow="v4",
        intent_llm="off",
        silence_timeout=7.0,
    )
    intro._pickup_heard = True
    intro._frag_merge_ms = 500
    intro._flow.played.add("greet")
    intro._flow.on_reply("yes")  # -> hook
    assert intro._flow.state == "hook"

    async def run():
        await intro._on_reply("Ha.")
        await asyncio.sleep(0.05)
        await intro._on_reply("No.")
        await asyncio.sleep(0.6)

    asyncio.run(run())
    # Merged once into busy_offer (bare NO at hook), not goodbye.
    assert intro._flow.state == "busy", intro._flow.state
    assert "busy_offer" in intro._flow.played
    assert intro._flow.outcome is None or intro._flow.outcome != "not_interested"
    print("fragment merge ha+no ok")


if __name__ == "__main__":
    test_fixture_redacted()
    test_ha_yes_weak_rules()
    test_llm_greeting_for_ha_rejected()
    test_bare_no_at_greet_hook_busy()
    test_interrupted_clip_does_not_consume_bank()
    test_fragment_merge_ha_no()
    print("ALL PASSED")
