#!/usr/bin/env python3
"""Print Phase-2 style table from run_scenarios summary.json."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: print_scenario_table.py path/to/summary.json", file=sys.stderr)
        return 2
    summary = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    meta = {
        json.loads(line)["id"]: json.loads(line)
        for line in DATA.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    print("id\tcategory\tsplit\texpected\tactual\tmatch\thard_fails")
    for row in summary.get("per_run") or []:
        sid = row["scenario_id"]
        sc = meta.get(sid, {})
        exp = sc.get("expected_outcome", "")
        act = row.get("outcome", "")
        match = "yes" if row.get("pass") else "no"
        hf = ",".join(row.get("hard_fails") or [])
        print(
            f"{sid}\t{sc.get('category','')}\t{sc.get('split','')}\t{exp}\t{act}\t{match}\t{hf}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())