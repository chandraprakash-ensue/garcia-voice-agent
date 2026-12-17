#!/usr/bin/env python3
"""Phase-2 chunk status from live_test_plan_coverage.json (+ optional post-live run)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
COVERAGE = REPORT / "live_test_plan_coverage.json"
OUT_JSON = REPORT / "live_chunk_status.json"
OUT_HTML = REPORT / "live_chunk_status.html"
F08_JSON = REPORT / "f08_preconnect_ab.json"
SIGNOFF_JSON = REPORT / "live_manual_signoffs.json"

sys.path.insert(0, str(PRIORITY))
from live_test_chunks import ENGINEERING_CHUNKS, PHASE2_CHUNKS  # noqa: E402


def _write_html(payload: dict) -> None:
    rows = []
    for r in payload.get("chunks") or []:
        st = r.get("pass")
        label = "PASS" if st is True else ("n/a" if st is None else "OPEN")
        rows.append(
            f"<tr><td>{r['chunk']}</td><td>{r['title']}</td><td>{label}</td>"
            f"<td>{r.get('pass_criteria', '')[:80]}</td></tr>"
        )
    body = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Live chunk status</title>
<style>body{{font:12px system-ui;margin:12px}} table{{border-collapse:collapse;width:100%}}
th,td{{border:1px solid #ccc;padding:4px 8px}} th{{background:#eef2f6}}</style></head><body>
<h1>Phase 2 chunk status</h1>
<p>Rows covered: {payload.get('coverage_rows_covered', '?')}/14 ·
live chunks pass: {payload.get('live_chunks_pass', 0)}/{payload.get('live_chunks_total', 0)}</p>
<table><tr><th>Chunk</th><th>Title</th><th>Status</th><th>Pass when</th></tr>
{''.join(rows)}</table>
</body></html>"""
    OUT_HTML.write_text(body, encoding="utf-8")


def _load_coverage() -> dict:
    if not COVERAGE.is_file():
        return {}
    return json.loads(COVERAGE.read_text(encoding="utf-8"))


def _row_map(coverage: dict) -> dict[int, dict]:
    return {int(r["row"]): r for r in coverage.get("rows") or []}


def _manual_signoffs() -> dict[str, list]:
    if not SIGNOFF_JSON.is_file():
        return {}
    return (json.loads(SIGNOFF_JSON.read_text(encoding="utf-8"))).get("rows") or {}


def _manual_row_ok(row_id: int) -> bool:
    entries = _manual_signoffs().get(str(row_id)) or []
    return any(e.get("verdict") == "pass" for e in entries)


def _eval_live_chunk(chunk_id: int, coverage: dict) -> dict:
    meta = PHASE2_CHUNKS[chunk_id]
    rows = _row_map(coverage)
    details: list[dict] = []
    ok = True
    for rid in meta["rows"]:
        row = rows.get(rid, {})
        covered = bool(row.get("covered"))
        verdict = row.get("auto_verdict", "n/a")
        manual = bool(meta.get("manual"))
        row_ok = covered and (verdict == "pass" or verdict == "review")
        if manual:
            row_ok = _manual_row_ok(rid)
        elif not covered:
            row_ok = False
        if not row_ok:
            ok = False
        details.append(
            {
                "row": rid,
                "covered": covered,
                "auto_verdict": verdict,
                "ok": row_ok,
                "manual": manual,
            }
        )
    return {
        "chunk": chunk_id,
        "title": meta["title"],
        "type": "live",
        "pass": ok,
        "rows": details,
        "pass_criteria": meta["pass"],
    }


def _eval_chunk_18() -> dict:
    data = {}
    if F08_JSON.is_file():
        data = json.loads(F08_JSON.read_text(encoding="utf-8"))
    complete = data.get("status") == "ab_complete"
    return {
        "chunk": 18,
        "title": PHASE2_CHUNKS[18]["title"],
        "type": "live",
        "pass": complete,
        "f08_status": data.get("status"),
        "gaps": data.get("gaps", []),
        "pass_criteria": PHASE2_CHUNKS[18]["pass"],
    }


def _eval_engineering(chunk_id: int) -> dict:
    meta = ENGINEERING_CHUNKS[chunk_id]
    return {
        "chunk": chunk_id,
        "title": meta["title"],
        "type": meta["type"],
        "pass": None,
        "pass_criteria": meta["pass"],
        "todo": meta.get("todo"),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--chunk", type=int, action="append", help="14–22 (repeatable)")
    ap.add_argument(
        "--rollup",
        action="store_true",
        help="refresh coverage via rollup_live_test_coverage.py --sync-plan",
    )
    ap.add_argument(
        "--run-post-live",
        type=Path,
        nargs="*",
        help="then run_post_live_workflow on call JSON path(s)",
    )
    ap.add_argument("--fail-if-incomplete", action="store_true")
    args = ap.parse_args()

    if args.rollup:
        subprocess.run(
            [sys.executable, "scripts/priority/rollup_live_test_coverage.py", "--sync-plan"],
            cwd=ROOT,
            check=True,
            encoding="utf-8",
            errors="replace",
        )

    if args.run_post_live:
        argv = [sys.executable, "scripts/priority/run_post_live_workflow.py"] + [
            str(p) for p in args.run_post_live
        ]
        subprocess.run(argv, cwd=ROOT, check=True, encoding="utf-8", errors="replace")

    coverage = _load_coverage()
    chunks = args.chunk or list(range(14, 23))
    results: list[dict] = []
    for cid in chunks:
        if cid == 18:
            results.append(_eval_chunk_18())
        elif cid in PHASE2_CHUNKS:
            results.append(_eval_live_chunk(cid, coverage))
        elif cid in ENGINEERING_CHUNKS:
            results.append(_eval_engineering(cid))
        else:
            print(f"Unknown chunk {cid}", file=sys.stderr)
            return 2

    live_done = sum(1 for r in results if r.get("type") == "live" and r.get("pass") is True)
    live_total = sum(1 for r in results if r.get("type") == "live" and r.get("pass") is not None)

    payload = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "coverage_rows_covered": coverage.get("rows_covered"),
        "chunks": results,
        "live_chunks_pass": live_done,
        "live_chunks_total": live_total,
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _write_html(payload)

    for r in results:
        tag = "PASS" if r.get("pass") is True else ("n/a" if r.get("pass") is None else "OPEN")
        print(f"Chunk {r['chunk']} {r['title']}: {tag}")
        if r.get("rows"):
            for row in r["rows"]:
                print(f"  row {row['row']}: covered={row['covered']} verdict={row['auto_verdict']}")
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_HTML}")

    if args.fail_if_incomplete and any(r.get("pass") is False for r in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())