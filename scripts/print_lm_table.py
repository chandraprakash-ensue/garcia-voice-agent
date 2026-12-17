#!/usr/bin/env python3
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
s = json.loads((ROOT / "recordings/chat_scenario_runs/20261124T085023Z/summary.json").read_text())
meta = {
    json.loads(line)["id"]: json.loads(line)
    for line in (ROOT / "tests/chat_scripts/scenarios_lm_suite.jsonl").read_text().splitlines()
    if line.strip()
}
by: dict[str, list] = defaultdict(list)
for r in s["per_run"]:
    by[r["scenario_id"]].append(r)
for sid in sorted(by.keys()):
    sc = meta.get(sid, {})
    exp = sc.get("expected_outcome", "")
    runs = sorted(by[sid], key=lambda x: x["run"])
    acts = [r.get("outcome") for r in runs]
    m = all(r.get("pass") for r in runs)
    hf = runs[0].get("hard_fails") or []
    print(f"{sid}\t{exp}\t{acts}\t{m}\t{hf}")