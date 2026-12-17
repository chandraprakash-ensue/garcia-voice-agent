"""Classifier + intent gate scenarios without label_override."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402
from intent_llm import resolve_llm_override  # noqa: E402


def at_offer() -> CallFlow:
    f = CallFlow(script_flow="v4", language_lock="en")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    f.last_clip = "offer"
    return f


def test_confirm_after_weak_ok_rules_only() -> None:
    f = at_offer()
    s1 = f.on_reply("okay")
    assert "confirm_connect" in s1.clips, s1.clips
    s2 = f.on_reply("go ahead")
    assert s2.then == "ai", s2
    print("confirm-after-llm rules ok")


def test_phantom_odia_llm_gate() -> None:
    f = at_offer()
    text = "ଆଜ୍ଞା।"
    assert classify(text) == "UNCLEAR"
    ov = resolve_llm_override(
        "ACCEPT",
        0.95,
        "offer",
        "offer",
        script_flow="v4",
        transcript=text,
        confirm_connect_played=False,
    )
    assert ov is None
    step = f.on_reply(text)
    assert "connecting" not in step.clips and step.then != "ai", step
    print("phantom odia llm gate ok")


if __name__ == "__main__":
    test_confirm_after_weak_ok_rules_only()
    test_phantom_odia_llm_gate()
    print("ALL PASSED")