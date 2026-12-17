#!/usr/bin/env python3
"""Chunk 10: fill Actual / Notes in docs/live_test_plan.md from coverage JSON."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
PLAN_MD = ROOT / "docs" / "live_test_plan.md"
COVERAGE_JSON = ROOT / "docs" / "report" / "live_test_plan_coverage.json"
STAMP = "<!-- live_plan_sync:"


def _confidence_rank(conf: str) -> int:
    return {"high": 3, "medium": 2, "low": 1}.get(conf, 0)


def _best_call(calls: list[dict]) -> dict | None:
    if not calls:
        return None
    return max(calls, key=lambda c: _confidence_rank(str(c.get("confidence", ""))))


def _format_actual(row: dict) -> str:
    if not row.get("covered"):
        return ""
    call = _best_call(row.get("calls") or [])
    if not call:
        return ""
    outcome = call.get("outcome") or "?"
    verdict = call.get("auto_verdict") or row.get("auto_verdict") or ""
    cid = call.get("call_id") or ""
    return f"{outcome} · {verdict} ({cid})"


def _format_notes(row: dict) -> str:
    bits: list[str] = []
    if row.get("notes"):
        bits.append(str(row["notes"]))
    call = _best_call(row.get("calls") or [])
    if call and call.get("reason"):
        bits.append(str(call["reason"]))
    if row.get("auto_verdict") == "fail":
        bits.append("auto fail vs expected")
    return "; ".join(bits)


def _patch_table(text: str, rows: dict[int, dict]) -> str:
    out_lines: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^\| (\d{1,2}) \|", line)
        if m and line.count("|") >= 5:
            n = int(m.group(1))
            if n in rows:
                parts = line.split("|")
                if len(parts) >= 7:
                    parts[4] = f" {_format_actual(rows[n])} "
                    parts[5] = f" {_format_notes(rows[n])} "
                    line = "|".join(parts)
        out_lines.append(line)
    stamp_line = f"{STAMP} {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%MZ')} -->"
    body = "\n".join(out_lines)
    if STAMP in body:
        body = re.sub(r"<!-- live_plan_sync:.*?-->", stamp_line, body, count=1)
    else:
        body = body.replace(
            "Branch: `calling-reliability-t2`.",
            "Branch: `calling-reliability-t2`.\n\n" + stamp_line,
            1,
        )
    return body + ("\n" if not body.endswith("\n") else "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--coverage", type=Path, default=COVERAGE_JSON)
    ap.add_argument("--plan", type=Path, default=PLAN_MD)
    ap.add_argument("--refresh", action="store_true", help="run rollup_live_test_coverage.py first")
    ap.add_argument("--dry-run", action="store_true", help="print row updates only")
    args = ap.parse_args()

    if args.refresh:
        subprocess.run(
            [sys.executable, "scripts/priority/rollup_live_test_coverage.py"],
            cwd=ROOT,
            check=True,
            encoding="utf-8",
            errors="replace",
        )

    if not args.coverage.is_file():
        print(f"Missing {args.coverage}; run scripts/priority/rollup_live_test_coverage.py", file=sys.stderr)
        return 1
    if not args.plan.is_file():
        print(f"Missing {args.plan}", file=sys.stderr)
        return 2

    coverage = json.loads(args.coverage.read_text(encoding="utf-8"))
    row_map = {int(r["row"]): r for r in coverage.get("rows") or []}

    filled = 0
    for n, row in row_map.items():
        actual = _format_actual(row)
        if actual:
            filled += 1
            print(f"  row {n}: {actual}")
            notes = _format_notes(row)
            if notes:
                print(f"           notes: {notes}")

    if args.dry_run:
        print(f"Would update {filled}/14 rows with evidence")
        return 0

    original = args.plan.read_text(encoding="utf-8")
    updated = _patch_table(original, row_map)
    if updated == original:
        print("No table rows changed (already in sync?)")
    args.plan.write_text(updated, encoding="utf-8")
    print(f"Updated {args.plan} ({filled}/14 rows with Actual)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())