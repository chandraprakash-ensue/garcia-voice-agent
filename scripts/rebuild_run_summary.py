#!/usr/bin/env python3
"""Re-score scenario run artifacts in a directory (e.g. fix cost / pass after scorer change)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import (  # noqa: E402
    COST_PER_LLM_CALL_USD,
    _load_jsonl,
    aggregate,
    clip_seq_from_turns,
    detect_hard_fails,
    gate_would_drop_stats,
    intent_llm_meta,
    latency_samples,
    llm_call_count,
    reached_offer,
    run_matches,
)

DEFAULT_DATA = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"
RUN_RE = re.compile(r"^(?P<sid>[\w-]+)_run(?P<n>\d+)\.json$")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    scenarios = {s["id"]: s for s in _load_jsonl(args.data)}
    all_runs: list[dict] = []
    for path in sorted(args.run_dir.glob("*.json")):
        m = RUN_RE.match(path.name)
        if not m:
            continue
        sid = m.group("sid")
        sc = scenarios.get(sid)
        if not sc:
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        n_calls = llm_call_count(doc)
        expect = sc.get("expect") or {}
        hf = detect_hard_fails(
            doc,
            "",
            genuine_accept=bool(sc.get("genuine_accept")),
            expect_handoff=expect.get("handoff"),
            expected_outcome=sc.get("expected_outcome"),
            scenario=sc,
        )
        ok, reasons = run_matches(sc, doc, "", dry_run=args.dry_run)
        wall, api = latency_samples(doc)
        all_runs.append(
            {
                "scenario_id": sid,
                "run": int(m.group("n")),
                "pass": ok,
                "reasons": reasons,
                "hard_fails": hf,
                "outcome": doc.get("outcome"),
                "handoff": doc.get("handoff"),
                "llm_calls": n_calls,
                "cost_usd": round(n_calls * COST_PER_LLM_CALL_USD, 4),
                "reached_offer": reached_offer(doc),
                "clip_sequence": clip_seq_from_turns(doc)[:40],
                "gate_would_drop": gate_would_drop_stats(doc),
                "llm_wall_ms": wall,
                "llm_api_ms": api,
                "intent_llm_meta": intent_llm_meta(doc),
            }
        )

    summary_path = args.run_dir / "summary.json"
    if summary_path.is_file():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    else:
        summary = {"started_at": "", "data": str(args.data.relative_to(ROOT))}

    summary["dry_run"] = args.dry_run
    summary["llm_calls_total"] = sum(r["llm_calls"] for r in all_runs)
    summary["cost_usd_estimated"] = round(
        summary["llm_calls_total"] * COST_PER_LLM_CALL_USD, 4
    )
    aggregate(summary, list(scenarios.values()), all_runs)
    summary["per_run"] = all_runs
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {summary_path} runs={len(all_runs)} llm_calls={summary['llm_calls_total']}")
    acc = summary["accuracy"]
    print(
        f"HEADLINE passed {acc['scenarios_passed_n']}/{acc['scenarios_n']} "
        f"flaky={acc['flaky_scenario_ids'][:10]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())