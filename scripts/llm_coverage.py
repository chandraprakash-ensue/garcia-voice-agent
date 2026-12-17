#!/usr/bin/env python3
"""Intent LLM coverage stats from scenario run artifacts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import _intent_llm_block  # noqa: E402


def main() -> int:
    run_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "recordings/chat_scenario_runs/20261124T064811Z")
    turns_llm = 0
    label_changed = 0
    gate_blocked_llm_accept = 0
    calls_total = 0
    for path in sorted(run_dir.glob("*_run*.json")):
        if "_mut_" in path.name:
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        calls = _intent_llm_block(doc).get("calls") or []
        calls_total += len(calls)
        for turn in doc.get("scripted_turns") or []:
            if turn.get("intent_source") == "llm" or turn.get("accepted_by") == "llm":
                turns_llm += 1
            rl = (turn.get("rule_label") or "").upper()
            il = (turn.get("intent") or "").upper()
            if turn.get("accepted_by") == "llm" and rl and rl != il and rl == "UNCLEAR":
                label_changed += 1
            if turn.get("gate_action") == "1b_blocked" and turn.get("accepted_by") == "llm":
                gate_blocked_llm_accept += 1
        for call in calls:
            if call.get("used") and call.get("flow_label") and str(call.get("intent", "")).upper() == "ACCEPT":
                before = "UNCLEAR"
                if call.get("flow_label") != before:
                    pass  # counted in turns
        for turn in doc.get("scripted_turns") or []:
            if turn.get("gate_action") == "llm_override":
                label_changed += 1
            ga = (turn.get("gate_action") or "")
            if "block" in ga and turn.get("intent") in ("YES_EXPLICIT", "ACCEPT"):
                gate_blocked_llm_accept += 1

    # dedupe label_changed overcount: recount cleanly
    label_changed = 0
    gate_blocked_llm_accept = 0
    turns_with_llm_api = 0
    for path in sorted(run_dir.glob("*_run*.json")):
        if "_mut_" in path.name:
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for turn in doc.get("scripted_turns") or []:
            if (turn.get("route_ms") or 0) > 0 and turn.get("intent_source") == "llm":
                turns_with_llm_api += 1
            if turn.get("intent_source") == "llm" and (turn.get("rule_label") or "").upper() == "UNCLEAR":
                label_changed += 1
            ga = turn.get("gate_action") or ""
            if ga in ("1b_blocked", "gate_block", "blocked_1b") and (turn.get("intent") or "").upper() in (
                "YES_EXPLICIT",
                "ACCEPT",
                "YES_WEAK",
            ):
                gate_blocked_llm_accept += 1

    print(f"artifacts_n={len(list(run_dir.glob('*_run*.json')))}")
    print(f"intent_llm_api_calls_in_json={calls_total}")
    print(f"scripted_turns_intent_source_llm_n={turns_with_llm_api}")
    print(f"llm_changed_rules_unclear_label_n={label_changed}")
    print(f"1b_blocked_llm_accept_like_n={gate_blocked_llm_accept}")
    for path in sorted(run_dir.glob("*_run*.json"))[:1]:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())