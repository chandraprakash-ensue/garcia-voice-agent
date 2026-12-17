"""Mixed utterances: questions must beat weak acknowledgements."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402


def test_ca574_selling_question() -> None:
    text = (
        "Okay okay, I got that. Can you please tell me in detail what are you selling?"
    )
    assert classify(text) == "WHAT_DOES_IT_DO"
    print("ca574 selling utterance ok")


def test_whos_this_rules() -> None:
    assert classify("Hello, who's this?") == "WHO"
    print("whos this WHO ok")


def test_weak_okay_alone_still_weak() -> None:
    assert classify("okay okay") == "YES_WEAK"
    print("bare okay weak ok")


def test_after_about_no_premature_handoff() -> None:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "about"})
    f.state = "offer"
    step = f.on_reply("okay okay", label="YES_WEAK")
    assert step.clips == ("hook",)
    assert step.then != "ai"
    print("weak yes after about -> hook ok")


def test_question_plays_handler_after_about() -> None:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "about"})
    f.state = "offer"
    text = "okay tell me what are you selling"
    label = classify(text)
    step = f.on_reply(text, label=label)
    assert step.clips == ("what_does_it_do",), step.clips
    print("selling question handler ok")


if __name__ == "__main__":
    test_ca574_selling_question()
    test_whos_this_rules()
    test_weak_okay_alone_still_weak()
    test_after_about_no_premature_handoff()
    test_question_plays_handler_after_about()
    print("ALL PASSED")