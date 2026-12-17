"""STT noise filter and LLM ACCEPT guard."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from intent_llm import resolve_llm_override  # noqa: E402
from stt_noise import (  # noqa: E402
    discard_stt_noise,
    has_rule_accept_cue,
    is_backchannel,
    is_noise_transcript,
    llm_accept_allowed,
)


def test_discard_fillers() -> None:
    assert is_noise_transcript("hmm")
    assert is_noise_transcript("uh uh")
    assert not is_noise_transcript("yes please")
    print("fillers ok")


def test_bleed_short_tokens_discarded() -> None:
    assert discard_stt_noise("O.")
    assert discard_stt_noise("हँ।")
    assert discard_stt_noise("हूँ")
    assert discard_stt_noise("ଆଜ୍ଞା।")
    # Last two calls: Gurmukhi "theek hai ji" and an Arabic noise burst.
    assert discard_stt_noise("ਠੀਕ ਹੈ ਜੀ।")
    assert discard_stt_noise("اۭں")
    assert not discard_stt_noise("Yes, tell me.")
    assert not discard_stt_noise("theek hai ji")
    assert not discard_stt_noise("हलो")
    print("bleed tokens ok")


def test_ca574_llm_accept_blocked() -> None:
    text = "सर, मैं कर दिया फिर।"
    assert not llm_accept_allowed(text, 0.85)
    ov = resolve_llm_override(
        "ACCEPT", 0.85, "offer", "offer", script_flow="v4", transcript=text
    )
    assert ov is None
    print("llm accept on garbage blocked ok")


def test_clear_yes_allowed() -> None:
    assert llm_accept_allowed("Yes, please.", 0.85)
    print("clear yes ok")


def test_accept_phrases_and_backchannels() -> None:
    from stt_noise import connect_ask_direct_handoff, connect_ask_weak_only

    for p in ("sure", "go ahead", "please do", "yes connect me", "haan karo", "theek hai", "ji"):
        assert has_rule_accept_cue(p), p
    assert has_rule_accept_cue("chalo")
    assert connect_ask_weak_only("ji")
    assert not connect_ask_direct_handoff("ji")
    assert connect_ask_direct_handoff("yes connect me")
    for p in ("okay okay bye", "ok ok not now", "chalo bye", "haan karo but not now"):
        assert not connect_ask_direct_handoff(p)
    assert not has_rule_accept_cue("haan karo but not now")
    for p in ("hmm", "mm", "uh-huh", "हूँ"):
        assert is_backchannel(p)
        assert not has_rule_accept_cue(p)
        assert not connect_ask_direct_handoff(p)
    print("accept phrases and backchannels ok")


if __name__ == "__main__":
    test_discard_fillers()
    test_bleed_short_tokens_discarded()
    test_ca574_llm_accept_blocked()
    test_clear_yes_allowed()
    test_accept_phrases_and_backchannels()
    print("ALL PASSED")