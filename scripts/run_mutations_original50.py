#!/usr/bin/env python3
"""Run six mutation canaries (dry) for original 50 scenarios only."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import (  # noqa: E402
    MUTATION_CANARIES,
    _load_jsonl,
    detect_hard_fails,
    mutation_report,
    scenario_script_lines,
    run_one_subprocess,
)

DATA = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"
BASELINE = ROOT / "recordings" / "chat_scenario_runs" / "20261124T070127Z" / "summary.json"


def main() -> int:
    scenarios = [s for s in _load_jsonl(DATA) if not str(s["id"]).startswith("fh-")]
    assert len(scenarios) == 50, len(scenarios)
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    baseline_by: dict[str, list[dict]] = {}
    for row in baseline["per_run"]:
        baseline_by.setdefault(row["scenario_id"], []).append(row)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "recordings" / "chat_scenario_runs" / f"{ts}_mut50"
    out_dir.mkdir(parents=True, exist_ok=True)

    mut_all: dict[str, list[dict]] = {}
    for mut_name, mut_body in MUTATION_CANARIES:
        mut_runs: list[dict] = []
        for sc in scenarios:
            sid = sc["id"]
            artifact = out_dir / f"{sid}_mut_{mut_name}.json"
            run_one_subprocess(scenario_script_lines(sc), artifact, dry_run=True, mutation=mut_body)
            if not artifact.is_file():
                continue
            doc = json.loads(artifact.read_text(encoding="utf-8"))
            ex = sc.get("expect") or {}
            hf = detect_hard_fails(
                doc,
                "",
                genuine_accept=bool(sc.get("genuine_accept")),
                expect_handoff=ex.get("handoff"),
                expected_outcome=sc.get("expected_outcome"),
            )
            mut_runs.append({"scenario_id": sid, "mutation": mut_name, "hard_fails": hf, "outcome": doc.get("outcome")})
            print(f"MUT {mut_name} {sid} hf={hf}")
        mut_all[mut_name] = mut_runs

    report = mutation_report(scenarios, baseline_by, mut_all)
    summary = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "baseline": str(BASELINE.relative_to(ROOT)),
        "scenarios_n": 50,
        "mutation_canaries": report,
    }
    path = out_dir / "summary.json"
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())