#!/usr/bin/env python3
"""Diff scenario outcomes between two run summaries."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_outcomes(summary_path: Path) -> dict[str, str]:
    data = json.loads(summary_path.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for row in data.get("results") or []:
        sid = row.get("id") or row.get("scenario_id")
        if not sid:
            continue
        outcome = row.get("outcome") or row.get("observed_outcome") or ""
        if not outcome and row.get("runs"):
            outcome = (row["runs"][0] or {}).get("outcome", "")
        out[sid] = outcome
    return out


def main() -> None:
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "recordings/chat_scenario_runs/20261124T070127Z/summary.json"
    new = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "recordings/chat_scenario_runs/latest_dry/summary.json"
    a = load_outcomes(base)
    b = load_outcomes(new)
    ids = sorted(set(a) | set(b))
    changed = []
    for sid in ids:
        if a.get(sid) != b.get(sid):
            changed.append((sid, a.get(sid, "?"), b.get(sid, "?")))
    print(f"baseline={base}")
    print(f"new={new}")
    print(f"changed_n={len(changed)}")
    for sid, o0, o1 in changed:
        print(f"{sid}\t{o0}\t->\t{o1}")


if __name__ == "__main__":
    main()