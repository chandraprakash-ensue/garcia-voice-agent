"""Smoke test for scripts/run_post_live_workflow.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "recordings" / "call-20261123-134848.json"
SCRIPT = ROOT / "scripts" / "priority" / "run_post_live_workflow.py"
OUT = ROOT / "docs" / "report" / "post_live_workflow.json"


def test_post_live_workflow_on_recording() -> None:
    if not RECORDING.is_file():
        print("skip: recording missing")
        return
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), str(RECORDING)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(OUT.read_text(encoding="utf-8"))
    assert data["all_required_pass"] is True
    labels = [s["step"] for s in data["steps"]]
    assert "chunk7 live_call_gate" in labels
    assert "chunk8 rollup + chunk10 sync" in labels