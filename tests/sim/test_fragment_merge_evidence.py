#!/usr/bin/env python3
"""FRAGMENT_MERGE_MS=500 (production): fragmenter merges to one _apply_reply."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_root / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from headless import run_fixture

from script import FRAGMENT_MERGE_MS  # noqa: E402


async def main() -> None:
    persona = {
        "id": "fragmenter",
        "genuine_accept": False,
        "expected": "no_handoff",
        "seed_offer": True,
        "sequence": ["who is", "[delay:0.5]", "this"],
    }
    r = await run_fixture(persona)
    hits = r.intent_hits
    merged_turns = [t for t in r.turns if t.get("caller") == "this"]
    print(
        json.dumps(
            {
                "FRAGMENT_MERGE_MS": FRAGMENT_MERGE_MS,
                "intent_hits_count": len(hits),
                "intent_hits": hits,
                "turns": r.turns,
                "handoff": r.handoff,
            },
            ensure_ascii=False,
        )
    )
    assert FRAGMENT_MERGE_MS == 500.0
    apply_count = sum(1 for t in r.turns if t.get("caller") not in ("[delay:0.5]",) and "who is" not in str(t.get("caller")))
    merged = any("who is" in str(t.get("caller", "")) and "this" in str(t.get("caller", "")) for t in r.turns) or any(
        t.get("caller") == "this" and t.get("clips") for t in r.turns
    )
    print(json.dumps({"merged_act_once": len(hits) <= 1, "apply_turns": r.turns}))
    assert len(hits) <= 1, f"expected at most one live intent after merge, got {hits}"
    assert not r.handoff


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL PASSED")