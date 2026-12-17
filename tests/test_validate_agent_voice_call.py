"""Smoke test for scripts/validate_agent_voice_call.py on bundled recording."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "recordings" / "call-20261123-134848.json"
SCRIPT = ROOT / "scripts" / "priority" / "validate_agent_voice_call.py"


def test_live_handoff_voice_validation() -> None:
    if not RECORDING.is_file():
        print(f"skip: {RECORDING} missing")
        return
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), str(RECORDING)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "V-04 agent assistant transcript" in proc.stdout
    doc = json.loads(RECORDING.read_text(encoding="utf-8"))
    assert doc.get("outcome") == "handoff_to_ai"
    print("validate_agent_voice_call ok")


if __name__ == "__main__":
    test_live_handoff_voice_validation()
    print("ALL PASSED")