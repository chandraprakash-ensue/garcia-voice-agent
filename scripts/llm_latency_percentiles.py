#!/usr/bin/env python3
"""LLM wall/api latency percentiles; timeouts count as max at DEFAULT_TIMEOUT_S."""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT_S = 0.8
TIMEOUT_MS = int(TIMEOUT_S * 1000)


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    vals = sorted(vals)
    k = (len(vals) - 1) * p / 100
    f = int(k)
    c = min(f + 1, len(vals) - 1)
    return vals[f] + (vals[c] - vals[f]) * (k - f)


def collect(run_dir: Path) -> tuple[list[int], list[int]]:
    wall: list[int] = []
    api: list[int] = []
    for path in sorted(run_dir.glob("*_run*.json")):
        if "_mut_" in path.name:
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        calls = (doc.get("call") or {}).get("intent_llm", {}).get("calls") or doc.get("intent_llm", {}).get("calls") or []
        for c in calls:
            if c.get("timed_out"):
                wall.append(TIMEOUT_MS)
            elif c.get("latency_ms") is not None:
                wall.append(int(c["latency_ms"]))
            if c.get("timed_out"):
                api.append(TIMEOUT_MS)
            elif "api_latency_ms" in c and c["api_latency_ms"] is not None:
                api.append(int(c["api_latency_ms"]))
        harness = doc.get("chat_harness") or {}
        for row in harness.get("llm_wall_calls") or []:
            if row.get("timed_out"):
                wall.append(TIMEOUT_MS)
            elif row.get("wall_ms") is not None:
                wall.append(int(row["wall_ms"]))
    return wall, api


def main() -> None:
    run_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "recordings/chat_scenario_runs/20261124T064811Z"
    wall, api = collect(run_dir)
    print(f"run_dir={run_dir}")
    print(f"wall_n={len(wall)} p50={pct(wall,50):.1f} p95={pct(wall,95):.1f} max={max(wall) if wall else 0} timeouts_at_{TIMEOUT_MS}ms={sum(1 for x in wall if x>=TIMEOUT_MS)}")
    print(f"api_n={len(api)} p50={pct(api,50):.1f} p95={pct(api,95):.1f} max={max(api) if api else 0}")
    sort_wall = [x for path in run_dir.glob("hold-14*_run*.json") for x in []]
    for path in sorted(run_dir.glob("hold-14*_run*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for c in (doc.get("call") or {}).get("intent_llm", {}).get("calls") or []:
            if (c.get("transcript") or "").strip().lower() == "sort":
                print(f"hold-14 sort transcript timed_out={c.get('timed_out')} latency_ms={c.get('latency_ms')}")


if __name__ == "__main__":
    main()