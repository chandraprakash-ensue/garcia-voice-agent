"""Chat harness ladder: production flow vs CLI display (greet replay investigation).

No network. Documents v4 silence at offer and Odia phantom discard (stt_noise).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))


def test_offer_first_silence_is_still_there_not_greet() -> None:
    from flow import CallFlow

    f = CallFlow(script_flow="v4")
    f.state = "offer"
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    step = f.on_silence()
    assert step.clips == ("still_there",), step.clips
    assert "greet" not in step.clips


def test_odia_phantom_discarded_when_rules_unclear() -> None:
    from classify import classify
    from stt_noise import discard_stt_noise

    text = "ଆଜ୍ଞା।"
    assert classify(text) == "UNCLEAR"
    assert discard_stt_noise(text) is True


def test_odia_at_offer_flow_advances_ladder_not_greet() -> None:
    from classify import classify
    from flow import CallFlow

    f = CallFlow(script_flow="v4")
    f.state = "offer"
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    label = classify("ଆଜ୍ଞা।")
    step = f.on_reply("ଆଜ୍ଞା।", label=label)
    assert "greet" not in step.clips
    assert step.clips[0] == "offer_short"


if __name__ == "__main__":
    test_offer_first_silence_is_still_there_not_greet()
    test_odia_phantom_discarded_when_rules_unclear()
    test_odia_at_offer_flow_advances_ladder_not_greet()
    print("OK: 6 assertions across 3 harness ladder checks")