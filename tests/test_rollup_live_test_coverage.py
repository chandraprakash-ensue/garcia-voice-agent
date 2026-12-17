"""Smoke test for scripts/rollup_live_test_coverage.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "priority" / "rollup_live_test_coverage.py"
OUT_JSON = ROOT / "docs" / "report" / "live_test_plan_coverage.json"


def test_rollup_live_test_coverage() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        encoding="utf-8",
        errors="replace",
    )
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert OUT_JSON.is_file()
    data = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    assert data["rows_total"] == 14
    assert len(data["rows"]) == 14
    assert data["calls_scanned"] >= 1