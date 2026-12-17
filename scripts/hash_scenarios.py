#!/usr/bin/env python3
"""SHA-256 of scenarios.jsonl fields frozen for reliability runs."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"


def canonical(rows: list[dict]) -> str:
    payload = []
    for row in sorted(rows, key=lambda r: r["id"]):
        payload.append(
            {
                "id": row["id"],
                "split": row.get("split"),
                "lines": row.get("lines") or row.get("caller_script"),
                "expected_outcome": row.get("expected_outcome"),
                "genuine_accept": row.get("genuine_accept"),
            }
        )
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    digest = hashlib.sha256(canonical(rows).encode("utf-8")).hexdigest()
    print(f"scenarios_n={len(rows)}")
    print(f"scenarios_sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())