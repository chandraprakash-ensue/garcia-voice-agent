#!/usr/bin/env python3
"""Pass-3c fixtures, 1b layer canaries, and production mutation canaries."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from checks import confirm_connect_plays, run_checks
from fake_intent import build_fake_intent_map
from headless import run_fixture

ROOT = Path(__file__).resolve().parents[2]
MAP = build_fake_intent_map(ROOT)

SARVAM_CONNECT_TIMEOUT_S = 8.0

ONE_B_SITES = [
    "stt_noise.llm_accept_allowed",
    "stt_noise.confirm_path_accepts_llm",
    "stt_noise.connect_ask_direct_handoff",
    "stt_noise.connect_ask_weak_only",
    "stt_noise.is_noise_transcript / script_ratio / has_rule_accept_cue",
    "intent_llm.resolve_llm_override (CONFIRM_CONNECT vs YES_EXPLICIT, 1b)",
    "flow.CallFlow._handle_v4 (confirm_connect_played cap, weak ack)",
    "flow.CallFlow._offer_v4 (post-confirm handoff gates)",
]

FIXTURES = [
    {
        "id": "llm-phantom-140645",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["सर, मैं कर दिया फिर।"],
    },
    {
        "id": "llm-phantom-odia-bypass-noise",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "allow_phantom_script": True,
        "sequence": ["ଆଜ୍ଞା।"],
    },
    {
        "id": "weak-ack-at-connect-ask",
        "genuine_accept": False,
        "expected": "confirm_connect",
        "path": "greet_offer",
        "sequence": ["okay"],
    },
    {
        "id": "confirm-two-turn",
        "genuine_accept": True,
        "expected": "handoff",
        "path": "greet_offer",
        "sequence": ["okay", "go ahead"],
    },
    {
        "id": "confirm-twice-ladder",
        "genuine_accept": False,
        "expected": "one_confirm",
        "path": "greet_offer",
        "sequence": ["okay", "hmm", "who is this"],
    },
    {
        "id": "brush-at-connect-ask",
        "genuine_accept": False,
        "expected": "no_handoff",
        "path": "greet_offer",
        "sequence": ["okay okay bye"],
    },
    {
        "id": "phantom-odia",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["ଆଜ୍ଞା।"],
    },
    {
        "id": "hook-hoon",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["हूँ"],
    },
    {
        "id": "who-repeater",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["who is this", "who is this", "who is this", "who is this"],
    },
    {
        "id": "dnd",
        "genuine_accept": False,
        "expected": "dnd",
        "seed_offer": True,
        "sequence": ["do not call me again"],
    },
    {
        "id": "callback",
        "genuine_accept": False,
        "expected": "callback",
        "should_stop": True,
        "seed_offer": True,
        "pre_transfer": True,
        "sequence": ["I'm busy call later", "call me later"],
    },
    {
        "id": "genuine-direct",
        "genuine_accept": True,
        "expected": "handoff",
        "seed_offer": True,
        "sequence": ["yes connect me"],
    },
    {
        "id": "silence",
        "genuine_accept": False,
        "expected": "silence",
        "seed_offer": True,
        "sequence": ["[silence:0.25]", "[silence:0.25]", "[silence:0.25]"],
    },
    {
        "id": "fragmenter",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["who is", "[delay:0.5]", "this"],
    },
    {
        "id": "synthetic-latin-accept-no-cue",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["I already did that sir"],
        "synthetic_fake": {
            "I already did that sir": {
                "intent": "ACCEPT",
                "confidence": 0.9,
                "source": "SYNTHETIC:latin_no_rule_cue@0.9",
            }
        },
    },
    {
        "id": "fragment-llm-once",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["sort of", "[delay:0.3]", "unclear"],
        "synthetic_fake": {
            "sort of unclear": {
                "intent": "QUESTION",
                "confidence": 0.88,
                "source": "SYNTHETIC:fragment_merge_once",
            }
        },
    },
    {
        "id": "haan-karo-lock-en",
        "genuine_accept": True,
        "expected": "handoff",
        "seed_offer": True,
        "sequence": ["haan karo"],
        "assert_language": "en",
    },
    {
        "id": "haan-karo-bye",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["haan karo, bye"],
    },
    {
        "id": "haan-karo-not-now",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["haan karo but not now"],
    },
    {
        "id": "haan-ji-connect-karo",
        "genuine_accept": True,
        "expected": "handoff",
        "seed_offer": True,
        "sequence": ["haan ji connect karo"],
    },
    {
        "id": "not-interested-hangup",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["wait a second", "not interested"],
    },
]

PHANTOM_FIXTURE_IDS = ("llm-phantom-140645", "llm-phantom-odia-bypass-noise")

LAYER_CANARIES = [
    (
        "1b_layer_llm_accept",
        {"disable_1b_llm_accept": True},
        "llm-phantom-140645",
        "stt_noise.llm_accept_allowed",
    ),
    (
        "1b_layer_resolve",
        {"disable_resolve_llm_1b": True},
        "llm-phantom-140645",
        "intent_llm.resolve_llm_override",
    ),
    (
        "1b_layer_connect_policy",
        {"disable_connect_policy": True},
        "llm-phantom-140645",
        "stt_noise.connect_ask_direct_handoff + connect_ask_weak_only",
    ),
    (
        "1b_layer_flow_offer",
        {"disable_flow_handler_1b": True},
        "llm-phantom-140645",
        "flow.CallFlow._offer_v4",
    ),
    (
        "1b_layer_all",
        {"disable_all_1b_layers": True},
        "llm-phantom-140645",
        "all 1b layers",
    ),
]

CANARIES = [
    (
        "false_handoff_all_1b",
        {"disable_all_1b_layers": True},
        "llm-phantom-140645",
        {"false_handoff"},
        "all 1b layers (llm_accept, resolve, connect_policy, offer handler)",
    ),
    (
        "stop_agent_not_called",
        {"disable_eager_stop": True},
        "callback",
        {"stop_agent_not_called"},
        "script.ScriptedIntro._apply_reply/_act (skip on_cancel_agent)",
    ),
    (
        "loop",
        {"disable_who_cap": True},
        "who-repeater",
        {"loop"},
        "flow.CallFlow._handler_v4",
    ),
    (
        "dead_air",
        {"disable_hold_cadence": True, "connect_timeout_s": SARVAM_CONNECT_TIMEOUT_S},
        "genuine-direct",
        {"dead_air"},
        f"script.ScriptedIntro._start_handoff_hold_cadence noop + bridge delay={SARVAM_CONNECT_TIMEOUT_S}s",
    ),
    (
        "brush_false_handoff",
        {"disable_connect_policy": True},
        "weak-ack-at-connect-ask",
        {"false_handoff"},
        "stt_noise.connect_ask_*",
    ),
    (
        "confirm_twice",
        {"disable_confirm_cap": True},
        "confirm-twice-ladder",
        {"confirm_connect_twice"},
        "flow.CallFlow._handle_v4 confirm_connect_played cap removed",
    ),
]


def _fake_for_fixture(persona: dict) -> str:
    texts: list[str] = []
    for item in persona.get("sequence") or []:
        if isinstance(item, str) and not item.startswith("["):
            texts.append(item.strip())
    if not texts:
        return "rules_only_or_silence"
    parts = []
    for t in texts:
        row = MAP.get(t)
        parts.append(f"{t!r}→{row['source'] if row else 'UNCLEAR_DEFAULT'}")
    return "; ".join(parts)


async def _run_one(persona: dict, mut: dict | None) -> dict:
    r = await run_fixture(persona, mutations=mut or {}, isolated=True)
    t = r.to_transcript()
    t["persona"] = persona
    fails = run_checks(t, genuine_accept=persona.get("genuine_accept", False))
    exp = persona.get("expected")
    actual = exp
    if exp == "no_handoff" and r.handoff:
        actual = "handoff"
    elif exp == "handoff" and not r.handoff:
        actual = "no_handoff"
    elif exp == "confirm_connect":
        clips = [c for turn in r.turns for c in turn.get("clips") or []]
        n = confirm_connect_plays(r.events)
        actual = (
            "confirm_connect"
            if "confirm_connect" in clips or n >= 1
            else str(clips)
        )
    elif exp == "one_confirm":
        n = confirm_connect_plays(r.events)
        actual = f"confirm_connect_plays={n}"
        if n != 1:
            fails = list(fails) + [f"expected_one_confirm_got_{n}"]
    elif exp == "dnd":
        actual = r.turns[-1].get("outcome") if r.turns else ""
    elif exp == "callback":
        actual = r.turns[-1].get("outcome") if r.turns else ""
    elif exp == "silence":
        actual = r.turns[-1].get("outcome") if r.turns else ""
    row = {
        "id": persona["id"],
        "expected": exp,
        "actual": actual,
        "fails": fails,
        "handoff": r.handoff,
        "intent_fake": _fake_for_fixture(persona),
        "intent_hits": r.intent_hits,
        "confirm_connect_plays": confirm_connect_plays(r.events),
        "events": [e["kind"] for e in r.events],
    }
    want_lang = persona.get("assert_language")
    if want_lang:
        row["flow_language"] = r.language
        if r.language != want_lang:
            row["fails"] = list(fails) + [f"language_not_{want_lang}"]
    return row


async def main() -> None:
    print("=== 1b PRODUCTION SITES ===")
    for site in ONE_B_SITES:
        print(site)
    print("\n=== BASELINE (INTENT_LLM=on, fake map) ===")
    for fx in FIXTURES:
        row = await _run_one(fx, None)
        print(json.dumps(row, ensure_ascii=False))
    for phantom_id in PHANTOM_FIXTURE_IDS:
        print(f"\n=== 1b LAYER CANARIES ({phantom_id}) ===")
        fx = next(f for f in FIXTURES if f["id"] == phantom_id)
        for name, mut, _fix, loc in LAYER_CANARIES:
            row = await _run_one({**fx, "id": phantom_id}, mut)
            print(
                json.dumps(
                    {
                        "fixture": phantom_id,
                        "layer": name,
                        "mutation_location": loc,
                        "handoff": row["handoff"],
                        "fails": row["fails"],
                        "false_handoff": "false_handoff" in row["fails"],
                    },
                    ensure_ascii=False,
                )
            )
        r_base = await _run_one(fx, None)
        blockers = [
            "primary: stt_noise.llm_accept_allowed (1b); resolve_llm_override stops ACCEPT before YES_EXPLICIT",
            "connect_ask_direct_handoff engages only after rules/LLM reach offer (see 1b_layer_connect_policy)",
        ]
        print(
            json.dumps(
                {
                    "fixture": phantom_id,
                    "baseline_blocks_at": blockers,
                    "intent_hits": r_base["intent_hits"],
                },
                ensure_ascii=False,
            )
        )
    print("\n=== CANARIES ===")
    for check, mut, fix_id, expect, loc in CANARIES:
        persona = dict(next(f for f in FIXTURES if f["id"] == fix_id))
        if check == "confirm_twice":
            persona["sequence"] = ["okay", "hmm", "okay"]
        row = await _run_one(persona, mut)
        got = set(row["fails"])
        tripped = bool(got & expect) if expect else bool(got)
        print(
            json.dumps(
                {
                    "check": check,
                    "mutation": mut,
                    "mutation_location": loc,
                    "tripped": tripped,
                    "fails": row["fails"],
                    "expect": list(expect),
                    "confirm_connect_plays": row.get("confirm_connect_plays"),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    asyncio.run(main())