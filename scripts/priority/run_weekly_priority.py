#!/usr/bin/env python3
"""Chunk 12: weekly priority check — automation gate (6) + latest live workflow (11)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
OUT_JSON = REPORT / "weekly_priority_summary.json"
OUT_HTML = REPORT / "weekly_priority_summary.html"


def _run(label: str, argv: list[str]) -> dict:
    proc = subprocess.run(argv, cwd=ROOT, encoding="utf-8", errors="replace")
    ok = proc.returncode == 0
    print(f"[{'PASS' if ok else 'FAIL'}] {label} (exit {proc.returncode})")
    return {"step": label, "pass": ok, "exit_code": proc.returncode}


def _load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_html(summary: dict) -> None:
    rows = []
    for s in summary.get("steps", []):
        rows.append(
            f"<tr><td>{s['step']}</td><td>{'pass' if s['pass'] else 'fail'}</td></tr>"
        )
    kpi = summary.get("kpi") or {}
    body = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Weekly priority</title>
<style>body{{font:12px system-ui;margin:14px}} table{{border-collapse:collapse}}
th,td{{border:1px solid #ccc;padding:4px 8px}} .kpi span{{margin-right:12px;border:1px solid #ddd;padding:4px 8px}}
</style></head><body>
<h1>Weekly priority summary</h1>
<p>Chunk 12 · <code>python scripts/priority/run_weekly_priority.py</code></p>
<div class="kpi">
<span><b>P1</b> {kpi.get('p1_voice','—')}</span>
<span><b>P2</b> {kpi.get('p2_forwarding','—')}</span>
<span><b>P3</b> {kpi.get('p3_intent','—')}</span>
<span><b>Live</b> {kpi.get('live_workflow','—')}</span>
</div>
<table><tr><th>Step</th><th>Status</th></tr>{''.join(rows)}</table>
<p>Open <code>docs/report/priority_test_one_page.html</code> ·
<code>live_test_plan_coverage.html</code></p>
</body></html>"""
    OUT_HTML.write_text(body, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-live", action="store_true", help="regression only (chunk 6)")
    ap.add_argument("--fast", action="store_true", help="pass to run_priority_gates --fast")
    ap.add_argument("--recordings", type=Path, default=ROOT / "recordings")
    args = ap.parse_args()

    py = sys.executable
    steps: list[dict] = []
    failed = 0

    gate_argv = [py, "scripts/priority/run_priority_gates.py"]
    if args.fast:
        gate_argv.append("--fast")
    st = _run("chunk6 regression gates", gate_argv)
    steps.append(st)
    failed += int(not st["pass"])

    live_status = "skipped"
    if not args.skip_live and list(args.recordings.glob("call-*.json")):
        st = _run(
            "chunk11 post_live_workflow",
            [py, "scripts/priority/run_post_live_workflow.py", "--latest"],
        )
        steps.append(st)
        failed += int(not st["pass"])
        live_status = "pass" if st["pass"] else "fail"
    elif not args.skip_live:
        live_status = "no_recordings"
        print("[SKIP] chunk11 (no call-*.json)")

    status = _load_json(REPORT / "priority_test_status.json") or {}
    post = _load_json(REPORT / "post_live_workflow.json") or {}
    gate_run = _load_json(REPORT / "priority_gate_run.json") or {}

    summary = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "all_pass": failed == 0,
        "steps": steps,
        "kpi": {
            "p1_voice": status.get("p1_voice", "na"),
            "p2_forwarding": status.get("p2_forwarding", "na"),
            "p3_intent": status.get("p3_intent", "na"),
            "live_workflow": live_status,
            "automation": gate_run.get("automation"),
        },
        "post_live_all_required_pass": post.get("all_required_pass"),
        "pointers": {
            "one_page": str(REPORT / "priority_test_one_page.html"),
            "live_coverage": str(REPORT / "live_test_plan_coverage.html"),
            "f08_ab": str(REPORT / "f08_preconnect_ab.html"),
        },
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _write_html(summary)
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_HTML}")
    print("SUMMARY:", "PASS" if not failed else "FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())