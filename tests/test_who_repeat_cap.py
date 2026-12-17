"""Repeated WHO at connect-ask must not loop about clip."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from flow import CallFlow  # noqa: E402


def test_who_no_about_loop() -> None:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer", "about"})
    f.state = "offer"
    clips = []
    for _ in range(3):
        step = f.on_reply("who is this")
        clips.extend(step.clips)
    assert clips.count("about") == 0
    assert "offer_short" in clips
    print("who repeat cap ok")


if __name__ == "__main__":
    test_who_no_about_loop()
    print("ALL PASSED")