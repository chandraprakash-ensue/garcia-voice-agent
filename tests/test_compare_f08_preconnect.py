"""Smoke test for scripts/compare_f08_preconnect.py (partial A/B ok)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "priority" / "compare_f08_preconnect.py"
OUT_JSON = ROOT / "docs" / "report" / "f08_preconnect_ab.json"


def test_compare_f08_preconnect_partial() -> None:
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
    data = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    assert data["status"] in ("ab_complete", "ab_incomplete")
    assert data["preconnect_on"] is not None
    assert data["all_calls_classified"]