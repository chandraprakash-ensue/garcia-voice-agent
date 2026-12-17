#!/usr/bin/env python3
"""Run lm-01..lm-10 with real LLM, 3 runs each."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/chat_scripts/scenarios.jsonl"
TMP = ROOT / "tests/chat_scripts/scenarios_lm_suite.jsonl"


def main() -> int:
    rows = [
        json.loads(line)
        for line in DATA.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line)["id"].startswith("lm-")
    ]
    TMP.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    cmd = [
        sys.executable,
        str(ROOT / "scripts/run_scenarios.py"),
        "--data",
        str(TMP),
        "--runs",
        "3",
        "--jobs",
        "1",
        "--cost-cap-usd",
        "5",
    ]
    return subprocess.call(cmd, cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())