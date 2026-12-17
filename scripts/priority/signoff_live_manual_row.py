#!/usr/bin/env python3
"""Chunk 17: record human sign-off for rows 3, 6, 14 (manual-hard)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
SIGNOFF_JSON = REPORT / "live_manual_signoffs.json"
MANUAL_ROWS = {3, 6, 14}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--row", type=int, required=True, choices=sorted(MANUAL_ROWS))
    ap.add_argument("call_json", type=Path, help="recordings/call-*.json for this session")
    ap.add_argument("--note", required=True, help="human verdict (1–2 sentences)")
    ap.add_argument("--verdict", choices=("pass", "fail", "review"), default="pass")
    ap.add_argument("--sync", action="store_true", help="run rollup + sync_live_test_plan after sign-off")
    args = ap.parse_args()

    if not args.call_json.is_file():
        print(f"Missing {args.call_json}", file=sys.stderr)
        return 2

    data: dict = {"rows": {}}
    if SIGNOFF_JSON.is_file():
        data = json.loads(SIGNOFF_JSON.read_text(encoding="utf-8"))

    call_id = args.call_json.stem.replace("call-", "", 1)
    entry = {
        "call_id": call_id,
        "file": str(args.call_json),
        "verdict": args.verdict,
        "note": args.note,
        "signed_at": datetime.now(timezone.utc).isoformat(),
    }
    rows = data.setdefault("rows", {})
    bucket = rows.setdefault(str(args.row), [])
    bucket.append(entry)
    REPORT.mkdir(parents=True, exist_ok=True)
    SIGNOFF_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Signed off row {args.row} ({args.verdict}): {call_id}")
    print(f"Wrote {SIGNOFF_JSON}")

    if args.sync:
        subprocess.run(
            [sys.executable, "scripts/priority/run_post_live_workflow.py", str(args.call_json)],
            cwd=ROOT,
            check=True,
            encoding="utf-8",
            errors="replace",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())