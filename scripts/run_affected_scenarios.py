#!/usr/bin/env python3
"""Run confirmed REAL_DEFECT scenarios 3x with real LLM."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDS = ["hold-06", "dev-22", "dev-31", "lm-02"]
rows = [
    json.loads(line)
    for line in (ROOT / "tests/chat_scripts/scenarios.jsonl").read_text(encoding="utf-8").splitlines()
    if line.strip() and json.loads(line)["id"] in IDS
]
tmp = ROOT / "tests/chat_scripts/scenarios_affected.jsonl"
tmp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
cmd = [
    sys.executable,
    str(ROOT / "scripts/run_scenarios.py"),
    "--data",
    str(tmp),
    "--runs",
    "3",
    "--jobs",
    "1",
    "--cost-cap-usd",
    "3",
]
raise SystemExit(subprocess.call(cmd, cwd=str(ROOT)))