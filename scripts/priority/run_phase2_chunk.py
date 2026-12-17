#!/usr/bin/env python3
"""Run brief + optional validators for one phase-2 live chunk (14–18)."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
py = sys.executable


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--chunk", type=int, required=True, choices=[14, 15, 16, 17, 18])
    ap.add_argument("--call-json", type=Path, nargs="*", help="optional post-live JSON path(s)")
    ap.add_argument("--row", type=int, help="required for chunk 16/17 with --call-json")
    ap.add_argument("--note", default="", help="chunk 17 sign-off note")
    args = ap.parse_args()

    subprocess.run([py, "scripts/priority/live_row_brief.py", "--chunk", str(args.chunk)], cwd=ROOT, check=True)

    if args.chunk == 18 and not args.call_json:
        subprocess.run([py, "scripts/priority/prepare_f08_cold_call.py"], cwd=ROOT, check=True)
        return 0

    for path in args.call_json or []:
        if args.chunk == 14:
            argv = [py, "scripts/priority/validate_live_handoff_call.py", str(path)]
        elif args.chunk == 15:
            argv = [py, "scripts/priority/validate_live_negative_call.py", str(path)]
        elif args.chunk == 16:
            if args.row is None:
                print("--row required with --call-json for chunk 16", file=sys.stderr)
                return 2
            argv = [py, "scripts/priority/validate_live_row_call.py", "--row", str(args.row), str(path)]
        elif args.chunk == 17:
            if args.row is None or not args.note:
                print("--row and --note required for chunk 17", file=sys.stderr)
                return 2
            argv = [
                py,
                "scripts/priority/signoff_live_manual_row.py",
                "--row",
                str(args.row),
                "--note",
                args.note,
                str(path),
                "--sync",
            ]
        elif args.chunk == 18:
            argv = [py, "scripts/priority/validate_live_handoff_call.py", str(path)]
        else:
            return 2
        subprocess.run(argv, cwd=ROOT, check=True, encoding="utf-8", errors="replace")
        if args.chunk == 18:
            subprocess.run([py, "scripts/priority/compare_f08_preconnect.py"], cwd=ROOT)

    subprocess.run(
        [py, "scripts/priority/run_live_chunk_gate.py", "--rollup", "--chunk", str(args.chunk)],
        cwd=ROOT,
        check=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())