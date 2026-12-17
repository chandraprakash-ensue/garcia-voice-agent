#!/usr/bin/env python3
"""Print full results table from run_scenarios summary.json."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: triage_table.py path/to/summary.json", file=sys.stderr)
        return 2
    meta = {
        json.loads(line)["id"]: json.loads(line)
        for line in DATA.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    summary = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    by: dict[str, list] = defaultdict(list)
    for row in summary.get("per_run") or []:
        by[row["scenario_id"]].append(row)

    ids = sorted(by.keys(), key=lambda x: (0 if meta[x]["split"] == "DEV" else 1, x))
    print(f"scenarios_sha256={summary.get('scenarios_sha256')}")
    print(f"runs_per_scenario={summary.get('runs_per_scenario')} dry_run={summary.get('dry_run')}")
    print()
    print("id\tcategory\tsplit\texpected\tactual_runs\tmatch\thard_fails")
    for sid in ids:
        sc = meta[sid]
        runs = sorted(by[sid], key=lambda x: x["run"])
        outs = [r.get("outcome", "") for r in runs]
        if len(set(outs)) == 1:
            actual = outs[0]
        else:
            actual = " | ".join(f"r{i + 1}:{o}" for i, o in enumerate(outs))
        hf_set: set[str] = set()
        for r in runs:
            hf_set.update(r.get("hard_fails") or [])
        match = "yes" if runs and all(r.get("pass") for r in runs) else "no"
        hf = ",".join(sorted(hf_set))
        print(
            f"{sid}\t{sc.get('category')}\t{sc.get('split')}\t{sc.get('expected_outcome')}"
            f"\t{actual}\t{match}\t{hf}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())