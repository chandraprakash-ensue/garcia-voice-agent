#!/usr/bin/env python3
"""Summarize lm suite LLM usage from a run dir."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import _intent_llm_block  # noqa: E402


def main() -> int:
    run_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "recordings/chat_scenario_runs/20261124T085023Z"
    by_sid: dict[str, list[dict]] = defaultdict(list)
    gate = defaultdict(int)
    for p in sorted(run_dir.glob("lm-*_run*.json")):
        sid = p.name.rsplit("_run", 1)[0]
        doc = json.loads(p.read_text(encoding="utf-8"))
        block = _intent_llm_block(doc)
        for c in block.get("calls") or []:
            by_sid[sid].append(c)
        for e in doc.get("call", {}).get("events") or []:
            if e.get("event") == "gate_would_drop":
                gate[e.get("message", "")[:40]] += 1
        for t in doc.get("scripted_turns") or []:
            if t.get("intent_source") == "llm":
                by_sid[sid].append({"script_turn_llm": t.get("intent"), "caller": t.get("caller")})

    print(f"run_dir={run_dir}")
    for sid in sorted(by_sid.keys()):
        print(f"{sid}: {by_sid[sid]}")
    print(f"gate_would_drop samples: {dict(gate)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())