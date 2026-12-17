#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import _load_jsonl, detect_hard_fails  # noqa: E402

OUT = ROOT / "recordings/chat_scenario_runs/cn_mutations"
meta = {s["id"]: s for s in _load_jsonl(ROOT / "tests/chat_scripts/scenarios.jsonl") if str(s["id"]).startswith("cn-")}


def hf(doc: dict, sc: dict) -> list[str]:
    ex = sc.get("expect") or {}
    return detect_hard_fails(
        doc,
        "",
        genuine_accept=bool(sc.get("genuine_accept")),
        expect_handoff=ex.get("handoff"),
        expected_outcome=sc.get("expected_outcome"),
        scenario=sc,
    )


for sid in sorted(meta):
    sc = meta[sid]
    base = json.loads((OUT / f"{sid}_baseline.json").read_text(encoding="utf-8"))
    bh = set(hf(base, sc))
    for p in sorted(OUT.glob(f"{sid}_mut_*.json")):
        mut = p.name.split("_mut_", 1)[1].replace(".json", "")
        doc = json.loads(p.read_text(encoding="utf-8"))
        nh = set(hf(doc, sc))
        new = sorted(nh - bh)
        if new:
            print(f"CATCH {mut} {sid} {new}")