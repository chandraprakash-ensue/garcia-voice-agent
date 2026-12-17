#!/usr/bin/env python3
"""Chunk 6: one command for priority automation (P2 unit + P3 intent + report fill)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
GATE_JSON = REPORT / "priority_gate_run.json"

P2_TESTS = [
    "tests/test_flow_v4.py",
    "tests/test_handoff_cancel.py",
    "tests/test_stop_agent_exits.py",
    "tests/test_hook_handoff_bridge.py",
]

LIVE_GAPS = [
    "After each live export: python scripts/priority/run_live_call_gate.py recordings/call-<id>.json",
    "F-08: compare_f08_preconnect.py (handoff on + off)",
    "V-04 subjective agent intelligibility (listen twilio.wav)",
    "V-06 barge-in (live_test_plan #6)",
    "live_test_plan.md rows 1–14 (fill Actual result column)",
]


def _run(cmd: list[str], *, cwd: Path, label: str) -> int:
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    tag = "PASS" if proc.returncode == 0 else "FAIL"
    print(f"[{tag}] {label} (exit {proc.returncode})")
    if proc.returncode != 0 and proc.stderr:
        tail = proc.stderr.strip().splitlines()[-8:]
        if tail:
            print("  stderr:", "\n  ".join(tail))
    return proc.returncode


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--call-json",
        type=Path,
        nargs="*",
        default=[ROOT / "recordings" / "call-20261123-134848.json"],
        help="handoff recordings for P1/P2 validators in fill step",
    )
    ap.add_argument(
        "--skip-parallel",
        action="store_true",
        help="omit test_handoff_parallel_concurrency.py (F-04)",
    )
    ap.add_argument("--skip-fill", action="store_true", help="do not run fill_priority_report.py")
    ap.add_argument("--fast", action="store_true", help="intent suite with --skip-pass3")
    args = ap.parse_args()

    py = sys.executable
    failed = 0
    steps: list[dict] = []

    for rel in P2_TESTS:
        rc = _run([py, rel], cwd=ROOT, label=f"P2 {rel}")
        steps.append({"phase": "P2", "id": rel, "pass": rc == 0})
        failed += int(rc != 0)

    if not args.skip_parallel:
        rel = "tests/test_handoff_parallel_concurrency.py"
        rc = _run([py, rel], cwd=ROOT, label=f"P2 {rel}")
        steps.append({"phase": "P2", "id": rel, "pass": rc == 0})
        failed += int(rc != 0)

    intent_cmd = [py, "scripts/priority/run_intent_accuracy_suite.py"]
    if args.fast:
        intent_cmd.append("--skip-pass3")
    rc = _run(intent_cmd, cwd=ROOT, label="P3 run_intent_accuracy_suite")
    steps.append({"phase": "P3", "id": "run_intent_accuracy_suite", "pass": rc == 0})
    failed += int(rc != 0)

    fill_rc = 0
    if not args.skip_fill:
        fill_argv = [py, "scripts/priority/fill_priority_report.py"]
        for c in args.call_json:
            fill_argv.extend(["--call-json", str(c)])
        fill_rc = _run(fill_argv, cwd=ROOT, label="report fill_priority_report")
        steps.append({"phase": "report", "id": "fill_priority_report", "pass": fill_rc == 0})
        failed += int(fill_rc != 0)

    automation_pass = failed == 0
    payload = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "automation": "pass" if automation_pass else "fail",
        "testing_note": (
            "Automation stack (chunks 2–6) is the regression gate; live gaps remain manual."
        ),
        "live_gaps": LIVE_GAPS,
        "steps": steps,
        "failed_step_count": failed,
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    GATE_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nWrote {GATE_JSON}")
    print(f"SUMMARY: automation={'PASS' if automation_pass else 'FAIL'} ({len(steps) - failed}/{len(steps)} steps)")
    if automation_pass:
        print("Live-only items still open:")
        for gap in LIVE_GAPS:
            print(f"  - {gap}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())