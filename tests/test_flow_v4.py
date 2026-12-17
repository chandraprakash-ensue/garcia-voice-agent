"""SCRIPT_FLOW=v4 conversation paths (STT text in, clips out)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402


def play(flow: CallFlow, text: str):
    step = flow.on_reply(text)
    return step


def test_happy_path() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    s = play(f, "yes")
    assert s.clips == ("hook",) and f.state == "hook"
    s = play(f, "sure")
    assert s.clips == ("pitch_value", "pitch_demo", "offer")
    assert f.state == "offer"
    s = play(f, "yes connect me")
    assert s.then == "ai" and s.clips == ("connecting",)
    print("happy path ok")


def test_question_then_yes() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "yes")
    play(f, "ok")
    s = play(f, "how much does it cost")
    assert s.clips == ("price",) and f.handler_count == 1
    s = play(f, "please connect")
    assert s.then == "ai"
    print("question then yes ok")


def test_handler_cap() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "yes")
    play(f, "yes")
    play(f, "how much")
    play(f, "how does it work")
    play(f, "what does it do")
    s = play(f, "who is this")  # 4th handler -> offer_alt
    assert s.clips == ("offer_alt",), s.clips
    print("handler cap ok")


def test_full_ladder_goodbye() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "yes")
    play(f, "yes")  # pitch+offer
    play(f, "maybe")  # offer_short
    play(f, "not sure")  # offer_alt
    play(f, "let me think")  # offer_final (MAYBE, not yes)
    s = play(f, "asdf nonsense")  # goodbye
    assert s.then == "hangup" and "goodbye" in s.clips, s
    print("ladder goodbye ok")


def test_hard_exits() -> None:
    for state_setup, text, clip, outcome in (
        (None, "do not call me again", "dnd", "do_not_call"),
        (None, "wrong number", "wrong_person", "wrong_person"),
        (None, "no thanks", "goodbye", "not_interested"),
    ):
        f = CallFlow(script_flow="v4")
        f.played.add("greet")
        s = play(f, text)
        assert s.then == "hangup" and clip in s.clips and s.outcome == outcome, (text, s)
    print("hard exits ok")


def test_silence_to_no_clear() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    s1 = f.on_silence()
    assert s1.clips == ("still_there",)
    s2 = f.on_silence()
    assert s2.clips == ("speak_up",)
    s3 = f.on_silence()
    assert s3.then == "hangup" and s3.outcome == "no_clear_answer"
    print("silence no_clear_answer ok")


def test_either_or_routing() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "yes")
    play(f, "yes")
    play(f, "maybe")  # offer_short
    play(f, "maybe")  # offer_alt
    s = play(f, "email me the details")
    assert s.then == "ai" and s.intent == "send_details"
    f2 = CallFlow(script_flow="v4")
    f2.played.add("greet")
    play(f2, "yes")
    play(f2, "yes")
    play(f2, "maybe")
    play(f2, "maybe")
    s2 = play(f2, "call me later")
    assert s2.outcome == "callback_requested"
    f3 = CallFlow(script_flow="v4")
    f3.played.add("greet")
    play(f3, "yes")
    play(f3, "yes")
    play(f3, "maybe")
    play(f3, "maybe")
    s3 = play(f3, "yes")
    assert s3.then == "ai" and s3.intent == ""
    print("either/or routing ok")


def test_human_request_callback() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "yes")
    play(f, "yes")
    s = play(f, "talk to a human")
    assert s.clips == ("human_request",)
    s = play(f, "yes")
    assert s.outcome == "callback_requested"
    print("human_request callback ok")


def test_v3_unchanged_happy() -> None:
    f = CallFlow(script_flow="v3")
    f.played.add("greet")
    s = play(f, "yes")
    assert s.clips == ("hook",)
    s = play(f, "yes")
    assert s.clips == ("offer",)
    s = play(f, "yes")
    assert s.then == "ai"
    print("v3 happy unchanged ok")


def test_collisions() -> None:
    assert classify("I am not the right person") == "NOT_DECISION_MAKER"
    assert classify("wrong number") == "WRONG_PERSON"
    assert classify("we already have one, no thanks") == "NO"
    assert classify("already have one") == "ALREADY_HAVE"
    assert classify("is this a robot") == "IS_AI"
    assert classify("you sound like a robot") == "TRUST_QUALITY"
    assert classify("send me an email") == "SEND_INFO"
    print("collisions ok")


def assert_no_consecutive_dupes(clips: list[str]) -> None:
    for a, b in zip(clips, clips[1:]):
        assert a != b, f"consecutive duplicate clip {a!r}"


def test_hold_and_busy_no_loop() -> None:
    assert classify("wait a second") == "HOLD"
    assert classify("Wait wait wait wait") == "HOLD"
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "yes")  # hook
    s = play(f, "wait a second")
    assert s.clips == ("one_moment",) and f.state == "hook"
    s = play(f, "just wait a second")
    assert s.clips == ("hold_2",) and f.state == "hook"
    s = play(f, "hold on")
    assert s.then == "hangup" and s.outcome == "no_response"
    # Explicit call-later in one utterance -> callback immediately.
    f2 = CallFlow(script_flow="v4")
    f2.played.add("greet")
    s = play(f2, "I'm busy, call later")
    assert s.outcome == "callback_requested" and "callback_ok" in s.clips
    # Busy without call-later cue -> busy_offer then callback on repeat.
    f2b = CallFlow(script_flow="v4")
    f2b.played.add("greet")
    s = play(f2b, "I'm in a meeting")
    assert s.clips == ("busy_offer",) and f2b.state == "busy"
    s = play(f2b, "call me later")
    assert s.outcome == "callback_requested" and "callback_ok" in s.clips
    # Ambiguous after busy_offer: one replay then callback.
    f3 = CallFlow(script_flow="v4")
    f3.played.add("greet")
    play(f3, "I'm busy right now")
    s = play(f3, "asdf")
    assert s.clips == ("busy_offer",)
    s = play(f3, "asdf")
    assert s.outcome == "callback_requested"
    print("hold and busy no loop ok")


def test_mat_karo_call_dnd_not_wrong_person() -> None:
    assert classify("mat karo call") == "DND"
    assert classify("galat number hai") == "WRONG_PERSON"
    print("mat karo call dnd ok")


def test_theek_connect_karo_explicit_at_offer() -> None:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    s = play(f, "theek connect karo")
    assert "connecting" in s.clips
    print("theek connect karo explicit ok")


def test_hook_connect_karo_skips_pitch() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "haan")
    assert f.state == "hook"
    s = play(f, "haan ji connect karo")
    assert "connecting" in s.clips
    assert "pitch_value" not in s.clips
    print("hook connect karo handoff ok")


def test_hook_haan_alone_still_pitch() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "haan")
    assert f.state == "hook"
    s = play(f, "haan ji")
    assert s.clips[0] == "pitch_value"
    print("hook weak haan ji pitch ok")


def test_busy_call_later_at_offer_callbacks() -> None:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    s = play(f, "busy call later")
    assert s.outcome == "callback_requested" and "callback_ok" in s.clips
    print("busy call later callback ok")


def test_tomorrow_afternoon_in_busy_state() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "busy right now")
    assert f.state == "busy"
    s = play(f, "tomorrow afternoon")
    assert s.outcome == "callback_requested"
    print("tomorrow afternoon callback ok")


def test_hear_hold_banks_and_caps() -> None:
    assert classify("hi") == "GREETING"
    assert classify("hello") == "HEAR_CHECK"
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    # hi advances; hello after greet is HEAR
    s = play(f, "hi")
    assert s.clips == ("hook",)
    clips = list(s.clips)
    s = play(f, "hello")
    assert s.clips == ("hear_you",)
    clips.extend(s.clips)
    s = play(f, "can you hear me")
    assert s.clips == ("hear_2",)
    clips.extend(s.clips)
    s = play(f, "are you there")
    assert s.clips == ("hear_3",)
    clips.extend(s.clips)
    s = play(f, "hello")
    assert s.then == "hangup" and s.outcome == "no_response"
    assert_no_consecutive_dupes(clips)

    # Independent HOLD cap 2
    f2 = CallFlow(script_flow="v4")
    f2.played.add("greet")
    play(f2, "yes")
    play(f2, "wait a second")
    play(f2, "hold on")
    s = play(f2, "just a sec")
    assert s.outcome == "no_response"
    # Shared one_moment: HOLD then later WAIT both can use it (separate cursors)
    f3 = CallFlow(script_flow="v4")
    f3.played.add("greet")
    play(f3, "yes")
    play(f3, "yes")  # pitch+offer
    play(f3, "yes connect me")  # connecting
    assert f3.state == "connecting"
    s = play(f3, "wait a second")  # HOLD label in connecting -> WAIT bank
    assert s.clips == ("one_moment",)
    assert f3.hold_count == 0 and f3.hear_count == 0
    s = play(f3, "hello")
    assert s.clips == ("wait_2",)
    assert "hear_you" not in s.clips
    s = play(f3, "hello")
    assert s.clips == ()  # WAIT exhausted -> silent
    print("hear hold banks and caps ok")


def test_connecting_dnd_cancels_agent_flag() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "yes")
    play(f, "yes")
    play(f, "go ahead")
    assert f.state == "connecting" and not f.finished
    s = play(f, "do not call me again")
    assert s.outcome == "do_not_call" and f.cancel_pending_agent
    print("connecting dnd cancels agent flag ok")


def test_post_hear_silence_short_ask() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    play(f, "hello")
    assert f.after_hear
    s = f.on_silence()
    assert s.clips == ("intro_short",) and not f.after_hear
    f.after_hear = True  # simulate another hear ack
    s = f.on_silence()
    assert s.then == "hangup" and s.outcome == "no_response"
    print("post hear silence short_ask ok")


def test_confirm_connect_at_most_once() -> None:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    all_clips: list[str] = []
    s1 = play(f, "okay")
    all_clips.extend(s1.clips)
    s2 = play(f, "hmm")
    all_clips.extend(s2.clips)
    assert all_clips.count("confirm_connect") == 1
    print("confirm_connect once ok")


def test_llm_only_second_accept_after_confirm() -> None:
    from intent_llm import resolve_llm_override

    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    f.on_reply("okay")
    assert f.confirm_connect_played
    ov = resolve_llm_override(
        "ACCEPT", 0.93, "offer", "confirm_connect", script_flow="v4", transcript="uh sure", confirm_connect_played=True
    )
    assert ov == "YES_EXPLICIT"
    s = play(f, "uh sure")
    assert s.then == "ai"
    ov2 = resolve_llm_override(
        "ACCEPT", 0.93, "offer", "confirm_connect", script_flow="v4", transcript="hmm", confirm_connect_played=True
    )
    assert ov2 is None
    print("post-confirm llm accept ok")


def test_soft_rebuttal() -> None:
    f = CallFlow(script_flow="v4", soft_rebuttal=True)
    f.played.add("greet")
    s = play(f, "not interested")
    assert s.clips == ("soft_rebuttal",)
    s = play(f, "yes")
    assert "send_info" in s.clips or s.then == "ai"
    f2 = CallFlow(script_flow="v4", soft_rebuttal=False)
    f2.played.add("greet")
    s2 = play(f2, "not interested")
    assert s2.outcome == "not_interested"
    print("soft_rebuttal on/off ok")


if __name__ == "__main__":
    test_confirm_connect_at_most_once()
    test_llm_only_second_accept_after_confirm()
    test_happy_path()
    test_question_then_yes()
    test_handler_cap()
    test_full_ladder_goodbye()
    test_hard_exits()
    test_silence_to_no_clear()
    test_either_or_routing()
    test_human_request_callback()
    test_v3_unchanged_happy()
    test_collisions()
    test_mat_karo_call_dnd_not_wrong_person()
    test_theek_connect_karo_explicit_at_offer()
    test_hook_connect_karo_skips_pitch()
    test_hook_haan_alone_still_pitch()
    test_busy_call_later_at_offer_callbacks()
    test_tomorrow_afternoon_in_busy_state()
    test_hold_and_busy_no_loop()
    test_hear_hold_banks_and_caps()
    test_connecting_dnd_cancels_agent_flag()
    test_post_hear_silence_short_ask()
    test_soft_rebuttal()
    print("ALL PASSED")
