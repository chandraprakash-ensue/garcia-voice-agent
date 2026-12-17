"""Smoke test for scripts/run_live_call_gate.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "recordings" / "call-20261123-134848.json"
SCRIPT = ROOT / "scripts" / "priority" / "run_live_call_gate.py"
REPORT = ROOT / "docs" / "report" / "live_call_gate.json"


def test_live_call_gate_on_handoff_recording() -> None:
    if not RECORDING.is_file():
        print(f"skip: {RECORDING} missing")
        return
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), str(RECORDING)],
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
    assert REPORT.is_file()
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    assert data.get("all_pass") is True
    assert data["calls"][0]["p2_forwarding"]["pass"] is True
    assert data["calls"][0]["p1_voice"]["pass"] is True