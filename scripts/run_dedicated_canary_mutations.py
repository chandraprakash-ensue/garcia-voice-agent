#!/usr/bin/env python3
"""Run six mutations on cn-01..04 and lm-01..10 only (not original 50)."""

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
DATA = ROOT / "tests/chat_scripts/scenarios.jsonl"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    all_rows = _load_jsonl(DATA)
    targets = [s for s in all_rows if str(s["id"]).startswith(("cn-", "lm-"))]
    targets.sort(key=lambda x: x["id"])

    report: dict[str, dict[str, list[str]]] = {n: {} for n, _ in MUTATION_CANARIES}

    for sc in targets:
        sid = sc["id"]
        base_art = OUT / f"{sid}_baseline.json"
        if not base_art.is_file():
            run_one_subprocess(scenario_script_lines(sc), base_art, dry_run=True, mutation=None)
        base_doc = json.loads(base_art.read_text(encoding="utf-8"))
        ex = sc.get("expect") or {}
        base_hf = set(
            detect_hard_fails(
                base_doc,
                "",
                genuine_accept=bool(sc.get("genuine_accept")),
                expect_handoff=ex.get("handoff"),
                expected_outcome=sc.get("expected_outcome"),
                scenario=sc,
            )
        )

        for mut_name, mut_body in MUTATION_CANARIES:
            art = OUT / f"{sid}_mut_{mut_name}.json"
            if not art.is_file():
                run_one_subprocess(scenario_script_lines(sc), art, dry_run=True, mutation=mut_body)
            if not art.is_file():
                print(f"MISSING {art}", file=sys.stderr)
                continue
            doc = json.loads(art.read_text(encoding="utf-8"))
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
            new = sorted(hf - base_hf)
            if new:
                report[mut_name][sid] = new
                print(f"CATCH {mut_name} {sid} {new}")

    summary_path = OUT / "dedicated_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "scenarios": [s["id"] for s in targets],
                "mutations": {
                    k: {"catch_n": len(v), "by_scenario": v} for k, v in report.items()
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Wrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())