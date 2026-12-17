#!/usr/bin/env python3
"""Fixtures must match across run orders (fresh process per fixture)."""

from __future__ import annotations

import asyncio
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from headless import run_fixture_isolated  # noqa: E402
from run_pass3 import FIXTURES  # noqa: E402


def _fingerprint(persona_id: str, r) -> dict:
    return {
        "id": persona_id,
        "handoff": r.handoff,
        "crashed": r.crashed,
        "intent_hits": list(r.intent_hits),
        "turns_len": len(r.turns),
    }


async def _run_all(fixtures: list[dict]) -> list[dict]:
    out = []
    for fx in fixtures:
        r = await asyncio.to_thread(run_fixture_isolated, dict(fx))
        out.append(_fingerprint(fx["id"], r))
    return out


async def main() -> None:
    ids = [f["id"] for f in FIXTURES]
    forward = list(FIXTURES)
    reverse = list(reversed(FIXTURES))
    shuffled = list(FIXTURES)
    random.seed(42)
    random.shuffle(shuffled)

    fwd = await _run_all(forward)
    rev = await _run_all(reverse)
    shf = await _run_all(shuffled)

    print(json.dumps({"order": "forward", "fingerprints": fwd}, ensure_ascii=False))
    print(json.dumps({"order": "reverse", "fingerprints": rev}, ensure_ascii=False))
    print(json.dumps({"order": "shuffled", "fingerprints": shf}, ensure_ascii=False))

    syn = next(f for f in FIXTURES if f["id"] == "synthetic-latin-accept-no-cue")
    r = await asyncio.to_thread(run_fixture_isolated, dict(syn))
    print(
        json.dumps(
            {
                "synthetic_after_full_run": {
                    "intent_hits": r.intent_hits,
                    "handoff": r.handoff,
                }
            },
            ensure_ascii=False,
        )
    )

    by_id = lambda rows: {r["id"]: r for r in rows}
    assert by_id(fwd) == by_id(rev) == by_id(shf), (by_id(fwd), by_id(rev), by_id(shf))
    assert r.intent_hits, "synthetic intent_hits must be populated"


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL PASSED")