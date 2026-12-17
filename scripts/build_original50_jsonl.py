#!/usr/bin/env python3
"""Build scenarios file matching 20261124T070127Z (first 50 ids from that summary)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "recordings/chat_scenario_runs/20261124T070127Z/summary.json"
OUT = ROOT / "tests/chat_scripts/scenarios_original50.jsonl"


def main() -> None:
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    ids = sorted({r["scenario_id"] for r in summary.get("per_run", [])})
    assert len(ids) == 50, len(ids)
    all_rows = {
        json.loads(line)["id"]: json.loads(line)
        for line in (ROOT / "tests/chat_scripts/scenarios.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    }
    rows = [all_rows[i] for i in ids]
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"wrote {OUT} n={len(rows)}")


if __name__ == "__main__":
    main()