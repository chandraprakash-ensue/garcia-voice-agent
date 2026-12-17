"""F-04 smoke: parallel handoff concurrency cases finish without hang."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "test_handoff_parallel_concurrency.py"


def test_parallel_concurrency_suite() -> None:
    proc = subprocess.run(
        [sys.executable, str(TEST)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "SUMMARY: 10/10 passed" in proc.stdout