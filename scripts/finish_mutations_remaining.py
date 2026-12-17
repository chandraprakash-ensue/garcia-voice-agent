#!/usr/bin/env python3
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
    mutation_report,
)

def main() -> int:
    mut_dir = ROOT / "recordings" / "chat_scenario_runs" / "20261124T075349Z_mut50"
    meta = [s for s in _load_jsonl(DEFAULT_DATA) if not str(s["id"]).startswith("fh-")]
    baseline = json.loads(
        (ROOT / "recordings/chat_scenario_runs/20261124T070127Z/summary.json").read_text(
            encoding="utf-8"
        )
    )
    base_hf = {r["scenario_id"]: set(r.get("hard_fails") or []) for r in baseline["per_run"]}
    baseline_by: dict[str, list[dict]] = {}
    for row in baseline["per_run"]:
        baseline_by.setdefault(row["scenario_id"], []).append(row)

    remaining = ("disable_connect_policy", "disable_confirm_cap", "disable_hold_cadence")
    mut_all: dict[str, list[dict]] = {}
    for mut_name, mut_body in MUTATION_CANARIES:
        if mut_name not in remaining:
            continue
        mut_runs = []
        for sc in meta:
            sid = sc["id"]
            art = mut_dir / f"{sid}_mut_{mut_name}.json"
            if not art.is_file():
                run_one_subprocess(
                    scenario_script_lines(sc), art, dry_run=True, mutation=mut_body
                )
            if not art.is_file():
                continue
            doc = json.loads(art.read_text(encoding="utf-8"))
            ex = sc.get("expect") or {}
            hf = detect_hard_fails(
                doc,
                "",
                genuine_accept=bool(sc.get("genuine_accept")),
                expect_handoff=ex.get("handoff"),
                expected_outcome=sc.get("expected_outcome"),
            )
            mut_runs.append(
                {"scenario_id": sid, "mutation": mut_name, "hard_fails": hf, "outcome": doc.get("outcome")}
            )
        mut_all[mut_name] = mut_runs

    # merge all mutations from directory
    all_mut: dict[str, list[dict]] = {}
    for mut_name, _ in MUTATION_CANARIES:
        all_mut[mut_name] = []
        for p in sorted(mut_dir.glob(f"*_mut_{mut_name}.json")):
            sid = p.name.split("_mut_")[0]
            sc = next((x for x in meta if x["id"] == sid), None)
            if not sc:
                continue
            doc = json.loads(p.read_text(encoding="utf-8"))
            ex = sc.get("expect") or {}
            hf = detect_hard_fails(
                doc,
                "",
                genuine_accept=bool(sc.get("genuine_accept")),
                expect_handoff=ex.get("handoff"),
                expected_outcome=sc.get("expected_outcome"),
            )
            all_mut[mut_name].append(
                {"scenario_id": sid, "mutation": mut_name, "hard_fails": hf, "outcome": doc.get("outcome")}
            )

    report = mutation_report(meta, baseline_by, all_mut)
    summary = {
        "scenarios_n": 50,
        "baseline": "recordings/chat_scenario_runs/20261124T070127Z/summary.json",
        "mutation_canaries": report,
        "note": "hold_cadence uses connect_timeout_s=8; hold-07+ may wall-clock long",
    }
    path = mut_dir / "summary.json"
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())