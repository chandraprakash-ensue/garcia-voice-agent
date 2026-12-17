"""Connect-ask weak vs direct handoff policy (v4)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from flow import CallFlow  # noqa: E402
from stt_noise import connect_ask_direct_handoff, connect_ask_weak_only  # noqa: E402


def _at_offer() -> CallFlow:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    f.last_clip = "offer"
    return f


def test_weak_routes_confirm_not_handoff() -> None:
    f = _at_offer()
    for text in ("ji", "ok", "okay", "okay okay", "chalo", "haan haan", "yep", "yeah"):
        assert connect_ask_weak_only(text), text
        assert not connect_ask_direct_handoff(text)
        flow = _at_offer()
        step = flow.on_reply(text)
        assert "confirm_connect" in step.clips, (text, step.clips)
        assert step.then != "ai", (text, step)
    print("weak -> confirm ok")


def test_direct_handoff_phrases() -> None:
    for text in (
        "yes connect me",
        "please connect",
        "go ahead",
        "yes please",
        "haan karo",
        "haan ji connect karo",
        "sure, connect",
        "yes",
        "Okay, please proceed.",
    ):
        f = _at_offer()
        step = f.on_reply(text)
        assert step.then == "ai", (text, step)
        assert "connecting" in step.clips, (text, step.clips)
    print("direct handoff phrases ok")


def test_negative_brush_offs() -> None:
    for text in ("okay okay bye", "chalo bye", "ok ok not now"):
        f = _at_offer()
        step = f.on_reply(text)
        assert step.then != "ai", (text, step)
    f = _at_offer()
    step = f.on_reply("ji?")
    assert "confirm_connect" in step.clips or step.then != "ai"
    print("negative brush-offs ok")


def test_confirm_then_weak_accept() -> None:
    f = _at_offer()
    f.on_reply("okay")
    assert f.confirm_connect_played
    step = f.on_reply("okay")
    assert step.then == "ai"
    print("post-confirm weak accept ok")


def test_backchannels_never_handoff() -> None:
    for text in ("hmm", "mm", "uh-huh", "हूँ"):
        step = _at_offer().on_reply(text)
        assert step.then != "ai", (text, step)
    print("backchannels ok")


if __name__ == "__main__":
    test_weak_routes_confirm_not_handoff()
    test_direct_handoff_phrases()
    test_negative_brush_offs()
    test_confirm_then_weak_accept()
    test_backchannels_never_handoff()
    print("ALL PASSED")