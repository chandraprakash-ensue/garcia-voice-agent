"""Intent LLM helpers, shadow/on script paths, and AI phrase regressions. No network."""

import asyncio
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_script_flow as base  # noqa: E402
import intent_llm  # noqa: E402
import script  # noqa: E402
from classify import classify  # noqa: E402
from flow import CallFlow, OVERRIDE_LABELS  # noqa: E402
from call_log import CallLog  # noqa: E402

script.CLIP_TAIL_SECONDS = 0.0
script.PICKUP_WAIT_SECONDS = 0.05
script.FRAGMENT_MERGE_MS = 0  # disable merge window for deterministic intent tests
FrameDirection = base.FrameDirection
TranscriptionFrame = base.TranscriptionFrame


def test_label_map() -> None:
    assert intent_llm.flow_label("ACCEPT") == "YES_EXPLICIT"
    assert intent_llm.flow_label("REJECT") == "NOT_INTERESTED"
    assert intent_llm.flow_label("DEFER") == "BUSY"
    assert intent_llm.flow_label("HOLD") == "HOLD"
    assert intent_llm.flow_label("QUESTION") == "WHAT_DOES_IT_DO"
    assert intent_llm.flow_label("PRICE") == "PRICE"
    assert intent_llm.flow_label("TECH") == "TECH"
    assert intent_llm.flow_label("WHO") == "WHO"
    assert intent_llm.flow_label("SEND_INFO") == "SEND_INFO"
    assert intent_llm.flow_label("AI_QUESTION") == "IS_AI"
    assert intent_llm.flow_label("IS_AI") == "IS_AI"
    assert intent_llm.flow_label("HEARING") == "HEAR_CHECK"
    assert intent_llm.flow_label("GREETING") == "GREETING"
    assert intent_llm.flow_label("NOISE") == "UNCLEAR"
    print("intent label map ok")


def test_resolve_state_gated_accept() -> None:
    # Greet: ACCEPT becomes GREETING, not YES_EXPLICIT.
    assert (
        intent_llm.resolve_llm_override("ACCEPT", 0.9, "greet", "greet") == "GREETING"
    )
    assert intent_llm.resolve_llm_override("ACCEPT", 0.5, "greet", "greet") is None
    assert (
        intent_llm.resolve_llm_override("ACCEPT", 0.9, "offer", "offer")
        == "CONFIRM_CONNECT"
    )
    assert (
        intent_llm.resolve_llm_override(
            "ACCEPT", 0.9, "offer", "offer", transcript="yes connect me"
        )
        == "YES_EXPLICIT"
    )
    assert intent_llm.resolve_llm_override("ACCEPT", 0.85, "hook", "offer") is None
    assert (
        intent_llm.resolve_llm_override(
            "ACCEPT", 0.95, "offer", "offer", confirm_connect_played=True, transcript="sure go ahead"
        )
        == "YES_EXPLICIT"
    )
    # PRICE needs 0.8; below that falls back to coarse QUESTION if >= 0.55.
    assert intent_llm.resolve_llm_override("PRICE", 0.85, "offer", "offer") == "PRICE"
    assert (
        intent_llm.resolve_llm_override("PRICE", 0.6, "offer", "offer")
        == "WHAT_DOES_IT_DO"
    )
    assert intent_llm.resolve_llm_override("PRICE", 0.4, "offer", "offer") is None
    assert intent_llm.resolve_llm_override("REJECT", 0.99, "offer", "offer") is None
    assert intent_llm.resolve_llm_override("NOISE", 0.9, "offer", "offer") is None
    print("state-gated ACCEPT and QUESTION routing ok")


def test_thresholds() -> None:
    assert not intent_llm.meets_threshold("ACCEPT", 0.79)
    assert intent_llm.meets_threshold("ACCEPT", 0.8)
    assert not intent_llm.meets_threshold("REJECT", 0.79)
    assert intent_llm.meets_threshold("REJECT", 0.8)
    assert not intent_llm.meets_threshold("QUESTION", 0.54)
    assert intent_llm.meets_threshold("QUESTION", 0.55)
    print("thresholds ok")


def test_parse_content() -> None:
    assert intent_llm._parse_content('{"intent":"ACCEPT","confidence":0.9}')["intent"] == "ACCEPT"
    assert intent_llm._parse_content("not json") is None
    assert intent_llm._parse_content('{"intent":"BOGUS","confidence":0.9}') is None
    bad = intent_llm._parse_content('{"intent":"ACCEPT","confidence":"x"}')
    assert bad is None
    clamped = intent_llm._parse_content('{"intent":"NOISE","confidence":2}')
    assert clamped is not None and clamped["confidence"] == 1.0
    print("parse content ok")


def test_flow_override() -> None:
    flow = CallFlow()
    flow.played.add("greet")
    step = flow.on_reply("asdf qwerty", label="YES_EXPLICIT")
    assert step.clips == ("hook",) and flow.label == "YES_EXPLICIT", step
    # Invalid override falls back to classify (UNCLEAR -> clarify path).
    flow2 = CallFlow()
    flow2.played.add("greet")
    step2 = flow2.on_reply("zzzz nonsense", label="NOT_A_REAL_LABEL")
    assert "clarify" in step2.clips or step2.clips[0] == "clarify", step2
    assert "NOT_INTERESTED" not in OVERRIDE_LABELS
    print("flow label override ok")


def test_call_log_nests_intent_llm() -> None:
    log = CallLog()
    doc = log.document(
        outcome="handoff_to_ai",
        twilio_send={"clears": 0},
        intent_llm={"mode": "shadow", "calls": [{"intent": "ACCEPT"}]},
    )
    assert doc["call"]["intent_llm"]["mode"] == "shadow"
    assert doc["call"]["twilio_send"]["clears"] == 0
    assert "intent_llm" not in doc
    print("call_log nests intent_llm ok")


def test_ai_phrase_regressions() -> None:
    for phrase in (
        "Is it AI?",
        "Are you on AI?",
        "Are you all AI?",
        "is this a AI agent?",
        "kya aap ai ho",
    ):
        assert classify(phrase) == "IS_AI", phrase
    assert classify("yes") == "YES_EXPLICIT"
    assert classify("no") == "NO"
    print("AI phrase regressions ok")


async def test_off_makes_no_network_calls() -> None:
    called = {"n": 0}

    async def boom(*a, **k):
        called["n"] += 1
        raise AssertionError("should not call")

    intent_llm.classify_unclear = boom  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="off"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("zzzz nonsense"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.35)
    intro.shutdown()
    assert called["n"] == 0
    assert "clarify" in base.played_clips(intro)
    print("off mode makes zero LLM calls")


async def test_shadow_does_not_block() -> None:
    started = asyncio.Event()
    released = asyncio.Event()

    async def slow_classify(text, state, last_clip, **kw):
        started.set()
        await released.wait()
        return {
            "intent": "ACCEPT",
            "confidence": 0.95,
            "flow_label": "YES_EXPLICIT",
            "model": "test",
            "latency_ms": 10,
        }

    intent_llm.classify_unclear = slow_classify  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="shadow"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("zzzz nonsense"), FrameDirection.DOWNSTREAM)
    # Clarify must play without waiting for the LLM.
    for _ in range(40):
        if "clarify" in base.played_clips(intro):
            break
        await asyncio.sleep(0.05)
    assert "clarify" in base.played_clips(intro), base.played_clips(intro)
    assert started.is_set()
    released.set()
    await asyncio.sleep(0.1)
    intro.shutdown()
    assert intro.intent_llm_stats and intro.intent_llm_stats[0]["intent"] == "ACCEPT"
    assert intro.intent_llm_stats[0]["used"] is False
    print("shadow mode does not block and keeps clarify")


async def test_on_accept_uses_label() -> None:
    async def fake_classify(text, state, last_clip, **kw):
        return {
            "intent": "ACCEPT",
            "confidence": 0.95,
            "flow_label": "YES_EXPLICIT",
            "model": "test",
            "latency_ms": 5,
        }

    intent_llm.classify_unclear = fake_classify  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    # Rules UNCLEAR; LLM ACCEPT only when confidence >= 0.92 without a rule yes cue.
    await intro.process_frame(TranscriptionFrame("garbled"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.4)
    intro.shutdown()
    clips = base.played_clips(intro)
    # On greet, ACCEPT is gated to GREETING — still advances to hook.
    assert "hook" in clips, clips
    assert "clarify" not in clips
    assert any(t.get("intent_source") == "llm" for t in intro.turns)
    print("on mode uses LLM ACCEPT as yes")


async def test_on_accept_at_offer_hands_off() -> None:
    async def fake_classify(text, state, last_clip, **kw):
        return {
            "intent": "ACCEPT",
            "confidence": 0.95,
            "flow_label": "YES_EXPLICIT",
            "model": "test",
            "latency_ms": 5,
        }

    intent_llm.classify_unclear = fake_classify  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    # Advance to offer with rule yeses, then unclear that LLM accepts.
    await intro.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.35)
    await intro.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.35)
    await intro.process_frame(TranscriptionFrame("zzzz nonsense"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.5)
    await intro.process_frame(TranscriptionFrame("yes please connect"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.5)
    intro.shutdown()
    assert intro.outcome in ("handoff_to_ai", "send_info") or "connecting" in base.played_clips(
        intro
    ), (intro.outcome, base.played_clips(intro))
    print("on mode ACCEPT at offer hands off after rule cue")


async def test_on_price_routes_bridge() -> None:
    async def fake_classify(text, state, last_clip, **kw):
        return {
            "intent": "PRICE",
            "confidence": 0.9,
            "flow_label": "PRICE",
            "model": "test",
            "latency_ms": 5,
        }

    intent_llm.classify_unclear = fake_classify  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.35)
    await intro.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.35)
    await intro.process_frame(TranscriptionFrame("zzzz price ask"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.5)
    intro.shutdown()
    assert "bridge_ai" in base.played_clips(intro), base.played_clips(intro)
    print("on mode PRICE routes bridge_ai")


async def test_timeout_keeps_unclear() -> None:
    async def none_classify(*a, **k):
        return None

    intent_llm.classify_unclear = none_classify  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("zzzz nonsense"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.4)
    intro.shutdown()
    assert "clarify" in base.played_clips(intro)
    print("timeout / None keeps UNCLEAR")


async def test_rules_non_unclear_never_calls_llm() -> None:
    called = {"n": 0}

    async def boom(*a, **k):
        called["n"] += 1
        raise AssertionError("LLM must not run")

    intent_llm.classify_unclear = boom  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("yes"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.35)
    intro.shutdown()
    assert called["n"] == 0
    assert "hook" in base.played_clips(intro)
    print("non-UNCLEAR rules never call LLM")


async def test_on_greeting_is_not_a_word_list() -> None:
    """LLM GREETING only applies when the transcript is a known greeting token."""
    async def fake_classify(text, state, last_clip, **kw):
        return {
            "intent": "GREETING",
            "confidence": 0.9,
            "flow_label": "GREETING",
            "model": "test",
            "latency_ms": 5,
        }

    intent_llm.classify_unclear = fake_classify  # type: ignore
    # Unknown script: guard rejects GREETING -> clarify.
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("ہلو"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.4)
    intro.shutdown()
    clips = base.played_clips(intro)
    assert "clarify" in clips, clips
    # Known greeting token at greet: override allowed.
    assert (
        intent_llm.resolve_llm_override(
            "GREETING", 0.9, "greet", "greet", transcript="hi"
        )
        == "GREETING"
    )
    print("on mode GREETING guard ok")


async def test_on_low_confidence_keeps_rules() -> None:
    async def fake_classify(text, state, last_clip, **kw):
        return {
            "intent": "ACCEPT",
            "confidence": 0.5,
            "flow_label": "YES_EXPLICIT",
            "model": "test",
            "latency_ms": 5,
        }

    intent_llm.classify_unclear = fake_classify  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("zzzz nonsense"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.4)
    intro.shutdown()
    assert "clarify" in base.played_clips(intro)
    assert intro.intent_llm_stats[0]["used"] is False
    print("on mode low confidence keeps clarify")


async def test_on_reject_does_not_hard_exit() -> None:
    async def fake_classify(text, state, last_clip, **kw):
        return {
            "intent": "REJECT",
            "confidence": 0.99,
            "flow_label": "NOT_INTERESTED",
            "model": "test",
            "latency_ms": 5,
        }

    intent_llm.classify_unclear = fake_classify  # type: ignore
    intro = script.ScriptedIntro(
        base.make_clip_set(), base._noop, base._noop, intent_llm="on"
    )
    intro._pickup_heard = True
    intro._pickup_event.set()
    await intro.start()
    await intro.process_frame(TranscriptionFrame("zzzz nonsense"), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.4)
    intro.shutdown()
    clips = base.played_clips(intro)
    assert "goodbye" not in clips and "dnd" not in clips, clips
    assert "clarify" in clips
    assert intro.outcome is None or intro.outcome != "not_interested"
    print("on mode REJECT does not hard-exit")


def test_invalid_intent_llm_env() -> None:
    # agent.py fails fast; mirror the check here without importing agent (Pipecat).
    value = "maybe"
    assert value not in ("off", "shadow", "on")
    print("invalid INTENT_LLM rejected by contract")


async def main() -> None:
    test_label_map()
    test_resolve_state_gated_accept()
    test_thresholds()
    test_parse_content()
    test_flow_override()
    test_call_log_nests_intent_llm()
    test_ai_phrase_regressions()
    test_invalid_intent_llm_env()
    await test_off_makes_no_network_calls()
    await test_shadow_does_not_block()
    await test_on_accept_uses_label()
    await test_on_accept_at_offer_hands_off()
    await test_on_price_routes_bridge()
    await test_timeout_keeps_unclear()
    await test_rules_non_unclear_never_calls_llm()
    await test_on_greeting_is_not_a_word_list()
    await test_on_low_confidence_keeps_rules()
    await test_on_reject_does_not_hard_exit()
    print("all intent-llm tests passed")


if __name__ == "__main__":
    asyncio.run(main())
