#!/usr/bin/env python3
"""Extract latency metrics from call-*.json and chat artifacts."""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path


def load_docs(paths: list[Path]) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    for p in paths:
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"skip {p}: {e}", file=sys.stderr)
            continue
        if "chat_scenario_runs" in str(p).replace("\\", "/"):
            tag = "synthetic-chat"
        elif p.name.startswith("chat_"):
            tag = "synthetic-chat"
        elif p.name.startswith("call-"):
            tag = "live-call"
        else:
            tag = "other"
        out.append((f"{tag}:{p.name}", doc))
    return out


def event_ms(doc: dict, name: str, *, init: bool = False) -> float | None:
    key = "initialization" if init else "events"
    bucket = (doc.get("call") or {}).get(key) if not init else doc.get("initialization")
    if not bucket:
        return None
    for row in bucket:
        if row.get("event") == name and row.get("t_ms") is not None:
            return float(row["t_ms"])
    return None


def stt_lag_ms(doc: dict) -> list[float]:
    out: list[float] = []
    for row in (doc.get("call") or {}).get("events") or []:
        if row.get("event") != "stt_final":
            continue
        msg = row.get("message") or ""
        m = re.search(r"lag_ms=(\d+)", msg)
        if m:
            out.append(float(m.group(1)))
    return out


def reply_latencies(doc: dict) -> list[float]:
    return [
        float(t["reply_latency_ms"])
        for t in doc.get("scripted_turns") or []
        if t.get("reply_latency_ms") is not None
    ]


def handoff_deltas(doc: dict) -> dict[str, float | None]:
    yes = event_ms(doc, "yes_detected")
    xfer = event_ms(doc, "transfer_question")
    pre = event_ms(doc, "preconnect_started", init=True)
    agent_conn = event_ms(doc, "agent_connected", init=True)
    first_agent = event_ms(doc, "first_agent_audio", init=True)
    handoff = event_ms(doc, "handoff_complete")
    conn_start = event_ms(doc, "clip_started", init=False)
    # connecting clip start: last clip_started with connecting in message
    connecting_start = None
    connecting_end = None
    for row in (doc.get("call") or {}).get("events") or []:
        ev = row.get("event")
        msg = row.get("message") or ""
        if ev == "clip_started" and "connecting" in msg:
            connecting_start = float(row["t_ms"])
        if ev == "clip_ended" and "connecting" in msg:
            connecting_end = float(row["t_ms"])
    def delta(a: float | None, b: float | None) -> float | None:
        if a is None or b is None:
            return None
        return b - a

    return {
        "preconnect_to_agent_ms": delta(pre, agent_conn),
        "preconnect_to_first_audio_ms": delta(pre, first_agent),
        "yes_to_handoff_ms": delta(yes, handoff),
        "yes_to_connecting_start_ms": delta(yes, connecting_start),
        "connecting_clip_ms": delta(connecting_start, connecting_end),
        "offer_to_preconnect_ms": delta(xfer, pre),
    }


def summarize(values: list[float]) -> str:
    if not values:
        return "n=0"
    if len(values) < 5:
        return f"n={len(values)} values={','.join(f'{v:.0f}' for v in values)}"
    p50 = statistics.median(values)
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    p95 = ordered[idx]
    return f"n={len(values)} p50={p50:.0f} p95={p95:.0f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*", type=Path, help="JSON files or directories")
    args = ap.parse_args()
    paths: list[Path] = []
    for raw in args.paths or [Path("recordings")]:
        if raw.is_dir():
            paths.extend(sorted(raw.rglob("*.json")))
        elif raw.is_file():
            paths.append(raw)
    paths = [p for p in paths if p.name.endswith(".json") and "_mut_" not in p.name]
    docs = load_docs(paths)
    live = [(n, d) for n, d in docs if n.startswith("live-call")]
    chat = [(n, d) for n, d in docs if n.startswith("synthetic")]

    print("=== Latency audit ===")
    print(f"files={len(docs)} live_call_json={len(live)} synthetic={len(chat)}")

    stt_all: list[float] = []
    reply_all: list[float] = []
    for _, doc in docs:
        stt_all.extend(stt_lag_ms(doc))
        reply_all.extend(reply_latencies(doc))
    print(f"STT lag (speech_end→final): {summarize(stt_all)}")
    print(f"First response (reply_latency_ms): {summarize(reply_all)}")

    if live:
        print("\n--- Live call handoff (per file) ---")
        for name, doc in live:
            hd = handoff_deltas(doc)
            parts = [f"{k}={v:.0f}" if v is not None else f"{k}=—" for k, v in hd.items()]
            out = doc.get("outcome") or ""
            print(f"{name} outcome={out} " + " ".join(parts))
    else:
        print("\nNo live call-*.json found for forwarding latency.")

    print("\n--- Synthetic chat handoff_complete duration_ms (sample) ---")
    dur: list[float] = []
    for _, doc in chat[:200]:
        for row in (doc.get("call") or {}).get("events") or []:
            if row.get("event") != "handoff_complete":
                continue
            m = re.search(r"duration_ms=(\d+)", row.get("message") or "")
            if m:
                dur.append(float(m.group(1)))
    print(summarize(dur))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())