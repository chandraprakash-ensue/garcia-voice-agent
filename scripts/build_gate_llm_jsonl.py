#!/usr/bin/env python3
"""lm-01..13 + REAL_DEFECT ids for capped LLM gate."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/chat_scripts/scenarios.jsonl"
OUT = ROOT / "tests/chat_scripts/scenarios_gate_llm.jsonl"
IDS = {"hold-06", "dev-22", "dev-31", "lm-02"}
IDS.update(f"lm-{i:02d}" for i in range(1, 14))


def main() -> None:
    rows = []
    for line in DATA.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["id"] in IDS:
            rows.append(row)
    rows.sort(key=lambda r: r["id"])
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"wrote {OUT} n={len(rows)}")


if __name__ == "__main__":
    main()