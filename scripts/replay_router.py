"""Replay labeled router cases against validation + optional live LLM."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from flow import CallFlow, allowed_clips  # noqa: E402
from line_router import route_unclear, validate_route_result  # noqa: E402
from script_voice import load_script_lines  # noqa: E402

LINES = load_script_lines(ROOT / "script" / "lines.json", script_flow="v4")


def _flow_from_row(row: dict) -> CallFlow:
    f = CallFlow(script_flow="v4", clip_lines=LINES.clips)
    f.state = row.get("state", "greet")
    for c in row.get("played") or []:
        f.played.add(c)
    f.handler_count = int(row.get("handler_count", 0))
    return f


def baseline_clip(row: dict) -> str | None:
    f = _flow_from_row(row)
    step = f.on_reply(row["transcript"])
    return step.clips[0] if step.clips else None


async def run_case(row: dict, live: bool) -> dict:
    f = _flow_from_row(row)
    allowed = allowed_clips(
        script_flow=f.script_flow,
        state=f.state,
        played=set(f.played),
        hear_count=f.hear_count,
        hold_count=f.hold_count,
        bank_cursors=dict(f.bank_cursors),
        handler_count=f.handler_count,
        clip_lines=LINES.clips,
    )
    out = {
        "id": row.get("id"),
        "synthetic": bool(row.get("synthetic")),
        "baseline": baseline_clip(row),
        "expected": row.get("correct_clip"),
        "allowed": allowed,
        "router_clip": None,
        "invalid": False,
        "latency_ms": None,
    }
    if not live:
        guess = {
            "intent": row.get("mock_intent", "QUESTION"),
            "confidence": float(row.get("mock_confidence", 0.9)),
            "clip_id": row.get("mock_clip", row.get("correct_clip", "")),
            "reason": "mock",
        }
        validated = validate_route_result(guess, allowed, LINES.clips)
        out["router_clip"] = validated["clip_id"] if validated else None
        out["invalid"] = validated is None
        return out
    route = await route_unclear(
        row["transcript"],
        f.state,
        f.last_clip,
        allowed,
        LINES.clips,
    )
    validated = validate_route_result(route, allowed, LINES.clips)
    out["router_clip"] = validated["clip_id"] if validated else None
    out["invalid"] = validated is None
    if route:
        out["latency_ms"] = route.get("latency_ms")
    return out


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases",
        type=Path,
        default=ROOT / "tests" / "data" / "router_cases.jsonl",
    )
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    rows = [
        json.loads(line)
        for line in args.cases.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    results = [await run_case(r, args.live) for r in rows]
    total = len(results)
    synth = [r for r in results if r.get("synthetic")]
    realish = [r for r in results if not r.get("synthetic")]
    agree = sum(1 for r in results if r["router_clip"] == r["expected"])
    invalid = sum(1 for r in results if r["invalid"])
    latencies = [r["latency_ms"] for r in results if r["latency_ms"] is not None]
    p95 = sorted(latencies)[int(len(latencies) * 0.95) - 1] if latencies else 0
    regressed = sum(
        1
        for r in results
        if r["baseline"] == r["expected"] and r["router_clip"] not in (None, r["expected"])
    )
    forbidden = sum(
        1
        for r in results
        if r["router_clip"] in ("connecting", "goodbye", "dnd", "wrong_person")
    )
    print(f"cases={total} synthetic={len(synth)} live_derived={len(realish)}")
    print(f"agreement={agree}/{total} ({100*agree/total:.1f}%)")
    print(f"invalid_rate={invalid}/{total} ({100*invalid/total:.1f}%)")
    print(f"p95_latency_ms={p95}")
    print(f"forbidden_picks={forbidden} regressions={regressed}")
    print(
        "gate: need >=50 cases, >=85% agree, <2% invalid, p95<800ms, 0 forbidden, 0 regressions"
    )


if __name__ == "__main__":
    asyncio.run(main())