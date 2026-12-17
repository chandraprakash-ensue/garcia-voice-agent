#!/usr/bin/env python3
"""Run one headless fixture in a fresh interpreter (stdin: JSON)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from headless import run_fixture  # noqa: E402


def _serialise(result) -> dict:
    windows = [
        {"name": w.name, "start": w.start, "end": w.end}
        for w in (result.sink_windows or [])
    ]
    return {
        "handoff": result.handoff,
        "crashed": result.crashed,
        "intent_hits": list(result.intent_hits),
        "turns": result.turns,
        "events": result.events,
        "release_audio_calls": result.release_audio_calls,
        "connect_at": result.connect_at,
        "preconnect_at": result.preconnect_at,
        "sink_windows": windows,
        "clock_end": result.clock_end,
        "language": result.language,
    }


async def _main(payload: dict) -> None:
    persona = payload["persona"]
    mut = payload.get("mutations")
    r = await run_fixture(persona, mutations=mut)
    out = _serialise(r)
    if persona.get("assert_language"):
        from script import ScriptedIntro  # type: ignore  # noqa: F401

        out["flow_language"] = persona.get("_flow_language")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raw = sys.stdin.read()
    payload = json.loads(raw)
    asyncio.run(_main(payload))