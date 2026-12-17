"""Table-driven tests for the speak-first dialog (scenario v3).

Each row feeds caller replies into CallFlow and checks the clip sequence,
the handoff, the outcome, the webhook mapping and the call language.
None in an utterance list means silence. No Pipecat, no network.

Run:  python tests/test_dialog.py
"""

import tempfile
import wave
from pathlib import Path

from classify import classify
from clip_set import CLIP_NAMES, load_clip_set
from flow import CallFlow, outcome_if_hung_up, webhook_outcome


def run(utterances):
    """Feed replies into a fresh flow starting at GREET (after greet plays on a call).

    Returns the clips played in response to utterances, the last step, and the flow.
    """
    flow = CallFlow()
    clips = []
    step = None
    for text in utterances:
        step = flow.on_silence() if text is None else flow.on_reply(text)
        clips.extend(step.clips)
        if step.then in ("ai", "hangup"):
            break
    return clips, step, flow


# (id, utterances, expected clips, expected then, expected outcome, language, state)
ROWS = [
    (1, ["yes go ahead"], ["hook"], "listen", None, "en", "hook"),
    (2, ["who is this?"], ["about", "hook"], "listen", None, "en", "hook"),
    (3, ["haan bolo"], ["hook"], "listen", None, "hi", "hook"),
    # Bare hello is HEAR_CHECK (not GREETING→hook). hi still advances.
    (4, ["hi", "yes"], ["hook", "offer"], "listen", None, "en", "offer"),
    (5, ["hello?", "yes"], ["hear_you", "hook"], "listen", None, "en", "hook"),
    (5_1, ["hello?", "hello?"], ["hear_you", "intro_short"], "listen", None, "en", "greet"),
    (6, ["where did you get my number", "ok"], ["about", "hook", "offer"], "listen", None, "en", "offer"),
    (7, ["where did you get my number", "don't like it"], ["about", "hook", "goodbye"], "hangup", "not_interested", "en", "hook"),
    (8, ["yes", "tell me more"], ["hook", "offer"], "listen", None, "en", "offer"),
    (9, ["yes", "we already have one"], ["hook", "goodbye"], "hangup", "not_interested", "en", "hook"),
    (10, ["yes", "email me", "yes"], ["hook", "send_info", "connecting"], "ai", "send_info", "en", "send_info"),
    (11, ["yes", "yes", "yes"], ["hook", "offer", "connecting"], "ai", "handoff_to_ai", "en", "offer"),
    (12, ["yes", "yes", "okay"], ["hook", "offer", "connecting"], "ai", "handoff_to_ai", "en", "offer"),
    (13, ["yes", "yes", "hmm", "hmm"], ["hook", "offer", "offer_short", "send_info"], "listen", None, "en", "send_info"),
    (14, ["yes", "yes", "ji", "haan kar do"], ["hook", "offer", "offer_short", "connecting"], "ai", "handoff_to_ai", "hi", "offer"),
    (15, ["yes", "yes", "what will it do?", "yes"], ["hook", "offer", "bridge_ai", "connecting"], "ai", "handoff_to_ai", "en", "offer"),
    (16, ["yes", "how much?"], ["hook", "bridge_ai"], "listen", None, "en", "offer"),
    (17, ["yes", "yes", "which technology?"], ["hook", "offer", "bridge_ai"], "listen", None, "en", "offer"),
    (18, ["don't call me again"], ["dnd"], "hangup", "do_not_call", "en", "greet"),
    (19, ["I'm busy, call later"], ["busy_offer"], "listen", None, "en", "busy"),
    (20, ["yes", None, None], ["hook", "intro_short", "hear_you"], "listen", None, "en", "hook"),
    (21, ["yes", "can you hear me?", "yes"], ["hook", "hear_you", "offer"], "listen", None, "en", "offer"),
    (22, ["please leave a message after the tone"], [], "hangup", "voicemail", "en", "greet"),
    (24, ["yes", "haan kaam aa sakta hai"], ["hook", "offer"], "listen", None, "hi", "offer"),
    (25, ["yes", "yes", "no problem"], ["hook", "offer", "offer_short"], "listen", None, "en", "offer"),
    (28, ["wrong number"], ["goodbye"], "hangup", "wrong_person", "en", "greet"),
    (29, ["remove my number"], ["dnd"], "hangup", "do_not_call", "en", "greet"),
]


def check_rows():
    failures = []
    for row_id, utterances, clips, then, outcome, lang, state in ROWS:
        got_clips, step, flow = run(utterances)
        got = (got_clips, step.then, step.outcome, flow.language, flow.last_state if flow.finished else flow.state)
        want = (clips, then, outcome, lang, state)
        if got != want:
            failures.append(f"row {row_id}: got {got}, want {want}")
    return failures


def check_handoff_intent():
    _, step, _ = run(["yes", "email me", "yes"])
    assert step.intent == "send_details", step
    _, step, _ = run(["yes", "yes", "yes"])
    assert step.intent == "", step


def check_row_23():
    # Agent unreachable after the yes: agent.py plays agent_down and records
    # agent_unavailable. The flow itself only hands off.
    _, step, flow = run(["yes", "yes", "yes"])
    assert step.then == "ai" and flow.outcome == "handoff_to_ai"
    assert webhook_outcome("agent_unavailable") == (
        "callback_requested",
        {"call_summary": "Assistant unavailable after transfer"},
    )


def check_lead_source_then_yes():
    clips, step, flow = run(["yes", "where did you get my number", "yes"])
    assert clips == ["hook", "about", "offer"], clips
    assert step.then == "listen" and flow.state == "offer", (step, flow.state)


def check_row_27():
    flow = CallFlow()
    assert outcome_if_hung_up(flow) == "hung_up_early"
    flow.on_reply("yes")  # now at hook
    assert outcome_if_hung_up(flow) == "hung_up_early"


def check_row_28_29_webhook():
    assert webhook_outcome("wrong_person") == ("not_interested", {"reason": "wrong_person"})
    assert webhook_outcome("do_not_call")[0] == "do_not_call"
    assert webhook_outcome("voicemail") == ("no_response", {"reason": "voicemail"})
    assert webhook_outcome("send_info") == ("handoff_to_ai", {"intent": "send_details"})
    assert webhook_outcome("hung_up_early") == ("hung_up_early", {})


def check_webhook_values_only_seven():
    seven = {
        "handoff_to_ai", "callback_requested", "not_interested", "do_not_call",
        "no_clear_answer", "no_response", "hung_up_early",
    }
    for outcome in ("handoff_to_ai", "send_info", "not_interested", "wrong_person",
                    "callback_requested", "do_not_call", "no_clear_answer",
                    "no_response", "voicemail", "agent_unavailable", "hung_up_early"):
        assert webhook_outcome(outcome)[0] in seven, outcome


def check_pricing_once():
    clips, _, _ = run(["yes", "how much?", "how much?"])
    # A second price question replays bridge_ai; the call stays up.
    assert clips == ["hook", "bridge_ai", "bridge_ai"], clips


def check_all_clip_names_in_manifest():
    names = {"clarify", "agent_down", "connecting"}
    for row in ROWS:
        clips, _, _ = run(row[1])
        names.update(clips)
    unknown = names - set(CLIP_NAMES)
    assert not unknown, f"clips not in manifest: {unknown}"


def check_classifier_rules():
    assert classify("no problem") == "YES_WEAK"
    assert classify("koi baat nahi") == "YES_WEAK"
    assert classify("not interested") == "NOT_INTERESTED"
    assert classify("we already have one") == "ALREADY_HAVE"
    assert classify("we already have one, no thanks") == "NO"
    assert classify("nahi") == "NO"
    assert classify("ok") == "YES_WEAK"
    assert classify("okay") == "YES_WEAK"
    assert classify("हाँ।") == "YES_EXPLICIT"


def check_who_question():
    assert classify("Yeah, who are you?") == "WHO"
    assert classify("Who the hell are you, man?") == "WHO"
    assert classify("yes") == "YES_EXPLICIT"
    assert classify("where are you calling from?") == "IDENTITY"
    assert classify("where did you get my number") == "NUMBER_SOURCE"
    assert classify("kahan se bol rahe ho") == "IDENTITY"
    assert classify("आप कौन बोल रहे हैं") == "WHO"
    assert classify("कहाँ से बोल रहे हो") == "IDENTITY"
    clips, step, flow = run(["yes", "yeah, who are you?"])
    assert clips == ["hook", "about"], clips
    assert step.then == "listen" and flow.state == "hook", (step, flow.state)
    clips, _, _ = run(["yes", "yeah, who are you?", "yes"])
    assert clips == ["hook", "about", "offer"], clips
    clips, step, flow = run(["yes", "yes", "who the hell are you", "who are you"])
    assert clips == ["hook", "offer", "about", "about"], clips
    assert step.then == "listen" and flow.state == "offer"


def check_silence_and_unclear():
    clips, step, flow = run(["yes", None, None, None])
    assert clips == ["hook", "intro_short", "hear_you"], clips
    assert step.then == "listen" and step.outcome is None, step
    assert flow.silence_steps == 3 and not flow.finished
    clips, step, _ = run(["umm", "zzz", "qqq", "asdf qwerty"])
    assert clips == ["clarify", "intro_short", "send_info", "offer_short", "offer_short"], clips
    assert step.then == "listen" and "goodbye" not in clips


def check_identity_about():
    flow = CallFlow(about_available=True)
    step = flow.on_reply("where are you calling from?")
    assert step.clips == ("about", "hook") and flow.state == "hook", (step, flow.state)
    step = flow.on_reply("कहाँ से बोल रहे हो")
    assert step.clips == ("about",) and flow.state == "hook", step
    flow = CallFlow(about_available=True)
    flow.on_reply("yes")
    step = flow.on_reply("aap kaun bol rahe hain")
    assert step.clips == ("about",) and flow.state == "hook", (step, flow.state)


def check_ai_question():
    step = CallFlow().on_reply("is this ai")
    assert step.clips == ("is_this_ai", "hook")
    flow = CallFlow()
    flow.on_reply("yes")
    step = flow.on_reply("is this ai")
    assert step.clips == ("is_this_ai",)
    # Phrases that used to fall through as UNCLEAR on live calls.
    for phrase in (
        "Is it AI?",
        "Are you on AI?",
        "Are you all AI?",
        "is it an ai agent",
        "kya ye ai hai",
    ):
        assert classify(phrase) == "IS_AI", phrase
    # Precedence: refusals still win over an AI mention.
    assert classify("do not call this ai number") == "DND"
    assert classify("not interested in ai") == "NOT_INTERESTED"


def check_busy_branches():
    clips, step, flow = run(["I'm busy, call later", "yes"])
    assert clips == ["busy_offer", "callback_ok"] and step.then == "hangup"
    assert flow.outcome == "callback_requested"
    clips, step, _ = run(["I'm busy, call later", "email me", "yes"])
    assert clips == ["busy_offer", "send_info", "connecting"] and step.then == "ai"
    # Second BUSY while already in busy -> callback (no busy_offer loop).
    clips, step, flow = run(["I'm busy, call later", "call me later"])
    assert clips == ["busy_offer", "callback_ok"] and step.then == "hangup"
    assert flow.outcome == "callback_requested"
    # Ambiguous reply after busy_offer: one replay, then callback.
    clips, step, flow = run(["I'm busy, call later", "hello", "hello"])
    assert clips == ["busy_offer", "busy_offer", "callback_ok"] and step.then == "hangup"


def check_hold_no_busy_loop():
    assert classify("Wait wait wait wait.") == "HOLD"
    assert classify("Wait a second.") == "HOLD"
    assert classify("Just wait a second.") == "HOLD"
    assert classify("I'm busy, call later") == "BUSY"
    assert classify("hello") == "HEAR_CHECK"
    assert classify("hi") == "GREETING"
    clips, step, flow = run(["yes", "wait a second"])
    assert clips == ["hook"] and step.then == "listen" and flow.state == "hook"
    assert step.clips == ()
    # Hold after busy offer stays listening (no second busy_offer).
    clips, step, flow = run(["I'm busy, call later", "hold on"])
    assert clips == ["busy_offer"] and step.then == "listen" and flow.state == "busy"
    assert step.clips == ()


def check_language_lock():
    flow = CallFlow(language_lock="en")
    flow.on_reply("हाँ बोलो")
    assert flow.language == "en", flow.language


def make_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" + b"\x10\x00" * 200 + b"\x00\x00")


def check_manifest_startup():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for name in CLIP_NAMES:
            (root / "en").mkdir(exist_ok=True)
            make_wav(root / "en" / f"{name}.wav")
        try:
            load_clip_set(root, allow_missing_hi=False)
        except FileNotFoundError as exc:
            assert "hi/greet.wav" in str(exc) and "hi/agent_down.wav" in str(exc), exc
        else:
            raise AssertionError("missing Hindi clips must fail without the flag")

        clip_set = load_clip_set(root, allow_missing_hi=True)
        assert len(clip_set.missing_hi) == len(CLIP_NAMES)
        assert clip_set.get("greet", "hi") == clip_set.get("greet", "en")

        (root / "en" / "busy_offer.wav").unlink()
        try:
            load_clip_set(root, allow_missing_hi=True)
        except FileNotFoundError as exc:
            assert "en/busy_offer.wav" in str(exc), exc
        else:
            raise AssertionError("missing English clips must always fail")


def main():
    failures = check_rows()
    checks = [
        check_handoff_intent, check_row_23, check_row_27, check_row_28_29_webhook,
        check_lead_source_then_yes,
        check_webhook_values_only_seven, check_pricing_once,
        check_all_clip_names_in_manifest, check_classifier_rules, check_who_question,
        check_identity_about, check_silence_and_unclear, check_ai_question, check_busy_branches,
        check_hold_no_busy_loop,
        check_language_lock,
        check_manifest_startup,
    ]
    for check in checks:
        try:
            check()
        except AssertionError as exc:
            failures.append(f"{check.__name__}: {exc}")
    if failures:
        print("FAILED")
        for line in failures:
            print(" -", line)
        raise SystemExit(1)
    print(f"dialog tests passed: {len(ROWS)} table rows, {len(checks)} checks")


if __name__ == "__main__":
    main()