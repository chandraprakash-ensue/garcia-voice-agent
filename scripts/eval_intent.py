#!/usr/bin/env python3
"""Compare rules-only vs rules+LLM resolve on tests/data/utterances.jsonl.

Usage (from ensue-voice, with PYTHONPATH=app):
  python scripts/eval_intent.py
  python scripts/eval_intent.py --llm   # also mock/live LLM path via resolve only

No live call. LLM column uses resolve_llm_override with a fake ACCEPT/PRICE
only when --simulate-llm maps UNCLEAR rows; otherwise LLM column = rules.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from classify import classify  # noqa: E402
from intent_llm import resolve_llm_override  # noqa: E402


def load_rows(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def confusion(pairs: list[tuple[str, str]]) -> dict[str, Counter]:
    table: dict[str, Counter] = defaultdict(Counter)
    for expected, got in pairs:
        table[expected][got] += 1
    return table


def print_table(title: str, table: dict[str, Counter]) -> None:
    print(f"\n== {title}")
    labels = sorted({e for e in table} | {g for c in table.values() for g in c})
    header = ["expected\\got"] + labels
    print("\t".join(header))
    for exp in labels:
        row = [exp] + [str(table[exp].get(lab, 0)) for lab in labels]
        print("\t".join(row))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--data",
        type=Path,
        default=ROOT / "tests" / "data" / "utterances.jsonl",
    )
    parser.add_argument(
        "--simulate-llm",
        action="store_true",
        help="For UNCLEAR rules hits, pretend LLM returns GREETING@0.9 on greet else QUESTION@0.7",
    )
    args = parser.parse_args()
    rows = load_rows(args.data)

    rules_pairs: list[tuple[str, str]] = []
    hybrid_pairs: list[tuple[str, str]] = []
    overrides = 0

    for row in rows:
        text = row["text"]
        expected = row["expected"]
        state = row.get("state", "greet")
        rule = classify(text)
        rules_pairs.append((expected, rule))
        hybrid = rule
        if rule == "UNCLEAR" and args.simulate_llm:
            if state == "greet":
                ov = resolve_llm_override("GREETING", 0.9, state, None)
            else:
                ov = resolve_llm_override("QUESTION", 0.7, state, "offer")
            if ov:
                hybrid = ov
                overrides += 1
        hybrid_pairs.append((expected, hybrid))

    print(f"utterances: {len(rows)}")
    rules_ok = sum(1 for e, g in rules_pairs if e == g)
    hybrid_ok = sum(1 for e, g in hybrid_pairs if e == g)
    print(f"rules accuracy:  {rules_ok}/{len(rows)}")
    print(f"hybrid accuracy: {hybrid_ok}/{len(rows)} (simulated overrides={overrides})")
    print_table("rules", confusion(rules_pairs))
    print_table("hybrid", confusion(hybrid_pairs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
