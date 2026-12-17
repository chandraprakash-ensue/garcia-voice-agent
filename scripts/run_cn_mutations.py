#!/usr/bin/env python3
"""Run all 6 mutations on cn-01..cn-04 vs dry baseline."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import (  # noqa: E402
    MUTATION_CANARIES,
    _load_jsonl,
    detect_hard_fails,
    scenario_script_lines,
    run_one_subprocess,
)

OUT = ROOT / "recordings/chat_scenario_runs/cn_mutations"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    canary = [s for s in _load_jsonl(ROOT / "tests/chat_scripts/scenarios.jsonl") if str(s["id"]).startswith("cn-")]
    caught: dict[str, list[str]] = {n: [] for n, _ in MUTATION_CANARIES}
    for mut_name, mut_body in MUTATION_CANARIES:
        for sc in canary:
            art = OUT / f"{sc['id']}_mut_{mut_name}.json"
            if not art.is_file():
                run_one_subprocess(scenario_script_lines(sc), art, dry_run=True, mutation=mut_body)
            doc = json.loads(art.read_text(encoding="utf-8"))
            ex = sc.get("expect") or {}
            hf = detect_hard_fails(
                doc,
                "",
                genuine_accept=bool(sc.get("genuine_accept")),
                expect_handoff=ex.get("handoff"),
                expected_outcome=sc.get("expected_outcome"),
                scenario=sc,
            )
            base = OUT / f"{sc['id']}_baseline.json"
            if not base.is_file():
                run_one_subprocess(scenario_script_lines(sc), base, dry_run=True, mutation=None)
            base_hf = set(
                detect_hard_fails(
                    json.loads(base.read_text(encoding="utf-8")),
                    "",
                    genuine_accept=bool(sc.get("genuine_accept")),
                    expect_handoff=ex.get("handoff"),
                    expected_outcome=sc.get("expected_outcome"),
                    scenario=sc,
                )
            )
            new = sorted(set(hf) - base_hf)
            if new:
                caught[mut_name].append(f"{sc['id']}:{new}")
                print(f"CATCH {mut_name} {sc['id']} {new}")
    print(json.dumps(caught, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())