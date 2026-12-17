#!/usr/bin/env python3
"""Complete disable_hold_cadence mutations for all original 50 scenarios."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import (  # noqa: E402
    MUTATION_CANARIES,
    DEFAULT_DATA,
    _load_jsonl,
    detect_hard_fails,
    scenario_script_lines,
    run_one_subprocess,
)

mut_dir = ROOT / "recordings/chat_scenario_runs/20261124T075349Z_mut50"
MUT = "disable_hold_cadence"
body = dict(next(p for n, p in MUTATION_CANARIES if n == MUT))


def main() -> int:
    meta = [s for s in _load_jsonl(DEFAULT_DATA) if s["split"] in ("DEV", "HOLDOUT")]
    baseline = json.loads(
        (ROOT / "recordings/chat_scenario_runs/20261124T070127Z/summary.json").read_text(
            encoding="utf-8"
        )
    )
    base_hf = {r["scenario_id"]: set(r.get("hard_fails") or []) for r in baseline["per_run"]}
    caught = []
    for sc in meta:
        art = mut_dir / f"{sc['id']}_mut_{MUT}.json"
        if art.is_file():
            doc = json.loads(art.read_text(encoding="utf-8"))
        else:
            run_one_subprocess(scenario_script_lines(sc), art, dry_run=True, mutation=body)
            if not art.is_file():
                print(f"FAIL no artifact {sc['id']}")
                continue
            doc = json.loads(art.read_text(encoding="utf-8"))
        ex = sc.get("expect") or {}
        hf = set(
            detect_hard_fails(
                doc,
                "",
                genuine_accept=bool(sc.get("genuine_accept")),
                expect_handoff=ex.get("handoff"),
                expected_outcome=sc.get("expected_outcome"),
                scenario=sc,
            )
        )
        new = sorted(hf - base_hf.get(sc["id"], set()))
        if new:
            caught.append((sc["id"], new))
            print(f"CATCH {sc['id']} {new}")
    print(f"hold_cadence complete n={len(meta)} caught_n={len(caught)} ids={[x[0] for x in caught]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())