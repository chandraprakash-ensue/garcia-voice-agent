#!/usr/bin/env python3
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from headless import run_fixture_isolated
from run_pass3 import FIXTURES


async def main() -> None:
    fx = next(f for f in FIXTURES if f["id"] == "fragment-llm-once")
    r = await asyncio.to_thread(run_fixture_isolated, dict(fx))
    print(
        json.dumps(
            {
                "intent_hits_count": len(r.intent_hits),
                "intent_hits": r.intent_hits,
                "handoff": r.handoff,
            },
            ensure_ascii=False,
        )
    )
    assert len(r.intent_hits) == 1, r.intent_hits


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL PASSED")