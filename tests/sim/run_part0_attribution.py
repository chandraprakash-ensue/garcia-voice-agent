#!/usr/bin/env python3
"""Pass 4 Part 0.1: per-layer 1b attribution on two phantoms + synthetic."""

from __future__ import annotations

import asyncio
import json

from headless import run_fixture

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
]

LAYERS = [
    ("llm_accept", {"disable_1b_llm_accept": True}, "stt_noise.llm_accept_allowed"),
    ("resolve", {"disable_resolve_llm_1b": True}, "intent_llm.resolve_llm_override"),
    ("connect_policy", {"disable_connect_policy": True}, "stt_noise.connect_ask_*"),
    ("flow_offer", {"disable_flow_handler_1b": True}, "flow.CallFlow._offer_v4"),
    ("all_layers", {"disable_all_1b_layers": True}, "all 1b layers"),
]


def _layer_roles(rows: list[dict]) -> tuple[list[str], list[str], str | None]:
    """Necessary = disabling alone yields false_handoff; redundant = alone does not."""
    alone_trips = [r["layer"] for r in rows if r["layer"] != "all_layers" and r["false_handoff"]]
    redundant = [r["layer"] for r in rows if r["layer"] != "all_layers" and not r["false_handoff"]]
    necessary_one = alone_trips[0] if len(alone_trips) == 1 else None
    return alone_trips, redundant, necessary_one


async def main() -> None:
    for fx in FIXTURES:
        print(f"\n=== FIXTURE {fx['id']} ===")
        baseline = await run_fixture(fx, mutations=None, isolated=True)
        print(
            json.dumps(
                {
                    "baseline_handoff": baseline.handoff,
                    "intent_hits": baseline.intent_hits,
                },
                ensure_ascii=False,
            )
        )
        rows = []
        for layer, mut, loc in LAYERS:
            persona = dict(fx)
            if persona.get("synthetic_fake"):
                persona = dict(persona)
            r = await run_fixture(persona, mutations=mut, isolated=True)
            row = {
                "layer": layer,
                "mutation_location": loc,
                "handoff": r.handoff,
                "false_handoff": (not fx.get("genuine_accept", False)) and r.handoff,
                "fails": [],
            }
            if row["false_handoff"]:
                row["fails"] = ["false_handoff"]
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False))
        alone_trips, redundant, necessary_one = _layer_roles(rows)
        print(
            json.dumps(
                {
                    "fixture": fx["id"],
                    "necessary_single_layer": necessary_one,
                    "layers_necessary_alone_trip_false_handoff": alone_trips,
                    "layers_redundant_alone_still_blocks": redundant,
                    "all_layers_trips_false_handoff": any(
                        r["false_handoff"] for r in rows if r["layer"] == "all_layers"
                    ),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    asyncio.run(main())