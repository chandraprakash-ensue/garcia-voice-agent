"""Smoke test for scripts/run_weekly_priority.py (regression-only, fast)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "priority" / "run_weekly_priority.py"
OUT = ROOT / "docs" / "report" / "weekly_priority_summary.json"


def test_weekly_priority_skip_live() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--skip-live", "--fast"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(OUT.read_text(encoding="utf-8"))
    assert data["all_pass"] is True
    assert data["kpi"]["live_workflow"] == "skipped"