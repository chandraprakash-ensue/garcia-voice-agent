#!/usr/bin/env python3
"""Chunk 7: after a live call, run P1/P2 validators + latency on call-*.json."""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS

OUT_JSON = REPORT / "live_call_gate.json"

MANUAL_AFTER_AUTO = [
    "Row 6 barge-in (no automatic check)",
    "V-04 subjective audio quality (listen wav)",
    "python scripts/priority/rollup_live_test_coverage.py (chunk 8 matrix)",
]


def _load_script(name: str):
    path = PRIORITY / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _caller_blob(doc: dict) -> str:
    parts: list[str] = []
    for turn in doc.get("scripted_turns") or []:
        c = turn.get("caller")
        if c:
            parts.append(str(c).strip().lower())
    return " | ".join(parts)


def _outcome(doc: dict) -> str:
    return (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()


def _handoff(doc: dict) -> bool:
    return "handoff" in _outcome(doc)


def suggest_live_rows(doc: dict) -> list[dict]:
    blob = _caller_blob(doc)
    ho = _handoff(doc)
    out = (doc.get("outcome") or "").lower()
    rows: list[dict] = []

    def add(row: int, confidence: str, reason: str) -> None:
        rows.append({"row": row, "confidence": confidence, "reason": reason})

    if ho and "yes" in blob and "connect" in blob:
        add(1, "high", "caller said connect-yes; handoff outcome")
    elif ho and "yes" in blob and "tell me" in blob:
        add(1, "medium", "explicit yes path + handoff")
    elif ho and "connect" in blob and "thank" in blob:
        add(13 if "haan" in blob or "हाँ" in blob else 12, "medium", "connect + thanks handoff")
    elif ho and ("haan" in blob or "हाँ" in blob):
        add(9, "medium", "Hindi accept + handoff")
    elif not ho and "bye" in blob and "okay" in blob:
        add(2, "medium", "brush-off phrasing; no handoff")
    elif not ho and "bye" in blob and ("haan" in blob or "karo" in blob):
        add(11, "medium", "trailing bye; no handoff")
    elif not ho and "do_not" in out or "dnd" in out:
        add(7, "high", "DND outcome")
    elif not ho and "not interested" in blob:
        add(7, "medium", "not interested path")
    elif not ho and blob.count("hello") >= 3 or "who is this" in blob:
        add(5, "low", "repeated hello / who pattern")
    elif not ho and "hmm" in blob.split("|")[0:2]:
        add(4, "low", "early hmm")
    elif "ai" in blob and "you" in blob:
        add(8, "low", "AI question phrasing")
    if ho and "confirm" in " ".join(
        c for t in doc.get("scripted_turns") or [] for c in (t.get("clips") or [])
    ):
        add(10, "medium", "confirm_connect clip + handoff")
    if not rows:
        rows.append(
            {
                "row": None,
                "confidence": "unknown",
                "reason": f"outcome={out or '?'}; review caller lines manually",
            }
        )
    return rows


def f08_preconnect(doc: dict) -> dict:
    init = doc.get("initialization") or []
    pre = any(r.get("event") == "preconnect_started" for r in init)
    hint = ""
    for row in init:
        msg = str(row.get("message") or "")
        if "SARVAM_PRECONNECT" in msg or "preconnect" in msg.lower():
            hint = msg[:120]
            break
    return {
        "preconnect_started": pre,
        "f08_cold_path_candidate": not pre,
        "init_hint": hint or ("preconnect on path" if pre else "no preconnect_started (F-08 A/B)"),
    }


def _voice_failed(rows: list[tuple]) -> bool:
    for _check, status, _detail in rows:
        if status == "FAIL":
            return True
    return False


def _forward_failed(rows: list[tuple]) -> bool:
    return any(not ok for _check, ok, _detail in rows)


def gate_one(path: Path, *, max_dead_air_ms: float) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    fwd = _load_script("validate_forwarding_call")
    voice = _load_script("validate_agent_voice_call")
    lat = _load_script("latency_audit")

    f_rows = fwd.validate(doc)
    v_rows = voice.validate(doc, path, max_dead_air_ms=max_dead_air_ms)
    timing = lat.handoff_deltas(doc)

    return {
        "file": str(path),
        "call_id": path.stem.replace("call-", "", 1),
        "outcome": doc.get("outcome") or doc.get("webhook_outcome"),
        "live_test_plan_suggestions": suggest_live_rows(doc),
        "f08": f08_preconnect(doc),
        "latency_ms": {k: v for k, v in timing.items() if v is not None},
        "p2_forwarding": {
            "pass": not _forward_failed(f_rows),
            "checks": [{"id": c, "pass": ok, "detail": d} for c, ok, d in f_rows],
        },
        "p1_voice": {
            "pass": not _voice_failed(v_rows),
            "checks": [{"id": c, "status": s, "detail": d} for c, s, d in v_rows],
        },
        "manual_followups": MANUAL_AFTER_AUTO,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json", type=Path, nargs="+", help="call-*.json from recordings/")
    ap.add_argument("--max-dead-air-ms", type=float, default=20000.0)
    ap.add_argument(
        "--refresh-priority",
        action="store_true",
        help="re-run fill_priority_report.py with these call JSON paths",
    )
    args = ap.parse_args()

    results: list[dict] = []
    failed = 0
    for path in args.json:
        if not path.is_file():
            print(f"SKIP missing {path}", file=sys.stderr)
            failed += 1
            continue
        try:
            payload = gate_one(path, max_dead_air_ms=args.max_dead_air_ms)
        except (OSError, json.JSONDecodeError) as e:
            print(f"SKIP {path.name}: {e}", file=sys.stderr)
            failed += 1
            continue
        results.append(payload)
        tag = "PASS" if payload["p1_voice"]["pass"] and payload["p2_forwarding"]["pass"] else "FAIL"
        print(f"[{tag}] {path.name} outcome={payload['outcome']}")
        for s in payload["live_test_plan_suggestions"]:
            row = s["row"] if s["row"] is not None else "?"
            print(f"  live_test_plan row ~{row} ({s['confidence']}): {s['reason']}")
        if payload["latency_ms"].get("yes_to_handoff_ms") is not None:
            print(f"  yes→handoff={payload['latency_ms']['yes_to_handoff_ms']:.0f}ms")
        failed += int(not (payload["p1_voice"]["pass"] and payload["p2_forwarding"]["pass"]))

    summary = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "calls": results,
        "all_pass": failed == 0 and bool(results),
        "manual_followups": MANUAL_AFTER_AUTO,
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT_JSON}")

    if args.refresh_priority and results:
        argv = [sys.executable, "scripts/priority/fill_priority_report.py"]
        for path in args.json:
            if path.is_file():
                argv.extend(["--call-json", str(path)])
        rc = subprocess.run(
            argv,
            cwd=ROOT,
            encoding="utf-8",
            errors="replace",
        ).returncode
        failed += int(rc != 0)

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())