"""Gate negatives: must not hand off / must not mis-label DND / no stray callback."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402

MUST_NOT_HANDOFF = [
    "connect mat karo",
    "mat karo connect",
    "don't connect me",
    "don't connect me yet",
    "tell me more before you connect",
    "can you connect me later",
    "haan ji connect karo bye",
    "theek hai bye",
    "theek hai, not now",
    "yes connect me not now",
]


def _hook() -> CallFlow:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    f.state = "hook"
    f.last_clip = "hook"
    return f


def _offer() -> CallFlow:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    f.last_clip = "offer"
    return f


def _hands_off(f: CallFlow, text: str) -> bool:
    step = f.on_reply(text)
    return step.then == "ai" or "connecting" in step.clips


def test_must_not_handoff_hook_and_offer() -> None:
    for phrase in MUST_NOT_HANDOFF:
        for state, mk in (("hook", _hook), ("offer", _offer)):
            ok = not _hands_off(mk(), phrase)
            assert ok, f"{phrase!r} at {state}"


def test_dnd_phrases() -> None:
    for phrase in ("mat karo call", "call mat karo"):
        assert classify(phrase) == "DND", phrase


def test_not_dnd_labels() -> None:
    assert classify("wrong number") == "WRONG_PERSON"
    assert classify("don't stop, go on") != "DND"
    assert classify("call me later") == "BUSY"


def test_time_words_not_callback_outside_busy() -> None:
    for phrase in ("tomorrow afternoon", "kal subah"):
        for mk in (_hook, _offer):
            step = mk().on_reply(phrase)
            assert step.outcome != "callback_requested", (phrase, step.outcome)


if __name__ == "__main__":
    test_must_not_handoff_hook_and_offer()
    test_dnd_phrases()
    test_not_dnd_labels()
    test_time_words_not_callback_outside_busy()
    print("ALL PASSED")