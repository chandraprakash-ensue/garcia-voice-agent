#!/usr/bin/env python3
"""Chunk 5: stamp P1/P2/P3 + run id on priority_test_one_page.html from last gate results."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
DEFAULT_HTML = REPORT / "priority_test_one_page.html"
DEFAULT_INTENT = REPORT / "intent_suite_summary.json"
STATUS_JSON = REPORT / "priority_test_status.json"


def _run_intent_suite() -> Path:
    subprocess.run(
        [sys.executable, "scripts/priority/run_intent_accuracy_suite.py"],
        cwd=ROOT,
        check=True,
        encoding="utf-8",
        errors="replace",
    )
    return DEFAULT_INTENT


def _load_intent(path: Path) -> tuple[str, bool]:
    data = json.loads(path.read_text(encoding="utf-8"))
    failed = int(data.get("failed", 1))
    raw = data.get("generated_at") or ""
    run_id = ""
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            run_id = dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        except ValueError:
            run_id = raw[:24]
    return run_id, failed == 0


def _validator_ok(script: str, call_json: Path) -> bool:
    proc = subprocess.run(
        [sys.executable, script, str(call_json)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode == 0


def _label(ok: bool | None) -> str:
    if ok is None:
        return "na"
    return "pass" if ok else "fail"


def _patch_html(html_path: Path, p1: str, p2: str, p3: str, run_id: str) -> None:
    text = html_path.read_text(encoding="utf-8")
    block = (
        '<div class="kpi" id="kpi-row">\n'
        f'  <span><strong>P1 Voice:</strong> {p1}</span>\n'
        f'  <span><strong>P2 Forward:</strong> {p2}</span>\n'
        f'  <span><strong>P3 Intent:</strong> {p3}</span>\n'
        f'  <span><strong>Run ID:</strong> {run_id or "—"}</span>\n'
        '  <span class="tag no-print">auto-filled by fill_priority_report.py</span>\n'
        "</div>"
    )
    new_text, n = re.subn(
        r'<div class="kpi" id="kpi-row">.*?</div>',
        block,
        text,
        count=1,
        flags=re.DOTALL,
    )
    if n != 1:
        raise SystemExit(f"Could not find kpi-row in {html_path}")
    html_path.write_text(new_text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--html", type=Path, default=DEFAULT_HTML)
    ap.add_argument("--intent-json", type=Path, default=DEFAULT_INTENT)
    ap.add_argument(
        "--call-json",
        type=Path,
        nargs="*",
        default=[ROOT / "recordings" / "call-20261123-134848.json"],
        help="handoff call JSON for P1/P2 validators (omit for na)",
    )
    ap.add_argument(
        "--refresh-intent",
        action="store_true",
        help="run run_intent_accuracy_suite.py before filling",
    )
    ap.add_argument("--no-html", action="store_true", help="only write priority_test_status.json")
    args = ap.parse_args()

    intent_path = args.intent_json
    if args.refresh_intent:
        intent_path = _run_intent_suite()

    if not intent_path.is_file():
        print(f"Missing {intent_path}; run scripts/priority/run_intent_accuracy_suite.py first", file=sys.stderr)
        return 1

    run_id, p3_ok = _load_intent(intent_path)
    calls = [p for p in args.call_json if p.is_file()]
    p1_ok: bool | None = None
    p2_ok: bool | None = None
    if calls:
        p2_ok = all(
            _validator_ok("scripts/priority/validate_forwarding_call.py", c) for c in calls
        )
        p1_ok = all(
            _validator_ok("scripts/priority/validate_agent_voice_call.py", c) for c in calls
        )

    status = {
        "filled_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "p1_voice": _label(p1_ok),
        "p2_forwarding": _label(p2_ok),
        "p3_intent": _label(p3_ok),
        "call_json": [str(c) for c in calls],
        "intent_summary": str(intent_path),
    }
    STATUS_JSON.write_text(json.dumps(status, indent=2), encoding="utf-8")
    print(json.dumps(status, indent=2))

    if not args.no_html:
        _patch_html(
            args.html,
            _label(p1_ok),
            _label(p2_ok),
            _label(p3_ok),
            run_id or "intent_suite",
        )
        print(f"Updated {args.html}")

    failed = (p3_ok is False) or (p1_ok is False) or (p2_ok is False)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())