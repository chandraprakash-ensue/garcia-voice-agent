"""Smoke test for scripts/sync_live_test_plan.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "priority" / "sync_live_test_plan.py"
PLAN = ROOT / "docs" / "live_test_plan.md"


def test_sync_live_test_plan_dry_run() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--dry-run"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        encoding="utf-8",
        errors="replace",
    )
    print(proc.stdout)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "row 9:" in proc.stdout


def test_sync_live_test_plan_apply() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = PLAN.read_text(encoding="utf-8")
    assert "handoff_to_ai" in text
    assert "live_plan_sync:" in text