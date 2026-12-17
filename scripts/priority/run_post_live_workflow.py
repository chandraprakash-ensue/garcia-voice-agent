#!/usr/bin/env python3
"""Chunk 11: one command after exporting call-*.json (steps 7→8→10→9)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
OUT_JSON = REPORT / "post_live_workflow.json"


def _run(label: str, argv: list[str], *, cwd: Path, optional: bool = False) -> dict:
    proc = subprocess.run(
        argv,
        cwd=cwd,
        encoding="utf-8",
        errors="replace",
    )
    ok = proc.returncode == 0
    tag = "PASS" if ok else ("SKIP" if optional else "FAIL")
    print(f"[{tag}] {label} (exit {proc.returncode})")
    return {"step": label, "argv": argv, "exit_code": proc.returncode, "pass": ok, "optional": optional}


def _latest_call(recordings: Path) -> Path | None:
    paths = sorted(recordings.glob("call-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return paths[0] if paths else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "json",
        type=Path,
        nargs="*",
        help="call JSON path(s); default newest under recordings/",
    )
    ap.add_argument("--recordings", type=Path, default=ROOT / "recordings")
    ap.add_argument("--latest", action="store_true", help="use newest call-*.json only")
    ap.add_argument(
        "--all-recordings",
        action="store_true",
        help="chunk 13: run chunk 7 gate on every recordings/call-*.json",
    )
    ap.add_argument("--skip-gate", action="store_true", help="rollup/sync only (no chunk 7)")
    ap.add_argument("--skip-f08", action="store_true", help="omit chunk 9 compare")
    ap.add_argument("--max-dead-air-ms", type=float, default=20000.0)
    args = ap.parse_args()

    py = sys.executable
    paths: list[Path] = list(args.json)
    if args.all_recordings:
        paths = sorted(args.recordings.glob("call-*.json"))
        if not paths:
            print(f"No call-*.json in {args.recordings}", file=sys.stderr)
            return 2
        print(f"Using all recordings ({len(paths)} files)")
    elif args.latest or not paths:
        latest = _latest_call(args.recordings)
        if latest is None:
            print(f"No call-*.json in {args.recordings}", file=sys.stderr)
            return 2
        paths = [latest]
        print(f"Using latest: {latest.name}")

    steps: list[dict] = []
    hard_fail = False

    if not args.skip_gate:
        argv = [py, "scripts/priority/run_live_call_gate.py", "--refresh-priority", "--max-dead-air-ms", str(args.max_dead_air_ms)]
        for p in paths:
            argv.append(str(p))
        st = _run("chunk7 live_call_gate", argv, cwd=ROOT)
        steps.append(st)
        hard_fail = hard_fail or (not st["pass"])

    st = _run(
        "chunk8 rollup + chunk10 sync",
        [py, "scripts/priority/rollup_live_test_coverage.py", "--sync-plan"],
        cwd=ROOT,
    )
    steps.append(st)
    hard_fail = hard_fail or (not st["pass"])

    if not args.skip_f08:
        st = _run(
            "chunk9 f08_preconnect_ab",
            [py, "scripts/priority/compare_f08_preconnect.py"],
            cwd=ROOT,
            optional=True,
        )
        steps.append(st)

    payload = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "call_json": [str(p) for p in paths if p.is_file()],
        "steps": steps,
        "all_required_pass": not hard_fail,
        "artifacts": [
            str(REPORT / "live_call_gate.json"),
            str(REPORT / "live_test_plan_coverage.json"),
            str(REPORT / "live_test_plan_coverage.html"),
            str(ROOT / "docs" / "live_test_plan.md"),
            str(REPORT / "priority_test_status.json"),
            str(REPORT / "f08_preconnect_ab.json"),
        ],
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT_JSON}")
    print("SUMMARY:", "PASS" if not hard_fail else "FAIL")
    return 1 if hard_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())