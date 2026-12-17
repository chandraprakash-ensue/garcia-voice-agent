"""Smoke tests for chunk 14/15 live validators."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANDOFF = ROOT / "recordings" / "call-20261123-134848.json"
NEGATIVE = ROOT / "recordings" / "call-20261123-134648.json"


def test_chunk14_handoff_validator() -> None:
    if not HANDOFF.is_file():
        return
    proc = subprocess.run(
        [sys.executable, "scripts/priority/validate_live_handoff_call.py", str(HANDOFF)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_chunk15_negative_validator() -> None:
    if not NEGATIVE.is_file():
        return
    proc = subprocess.run(
        [sys.executable, "scripts/priority/validate_live_negative_call.py", str(NEGATIVE)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr