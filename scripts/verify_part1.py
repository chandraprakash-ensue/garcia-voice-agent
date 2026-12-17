#!/usr/bin/env python3
"""Part 1 verification extracts for fix-pass scenarios."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

from scenario_delivery import caller_lines_from_scenario, delivered_caller_lines, decisive_caller_line, scenario_truncated  # noqa: E402
from run_scenarios import _load_jsonl  # noqa: E402

IDS = [
    "hold-06",
    "dev-22",
    "dev-31",
    "lm-01",
    "lm-02",
    "lm-03",
    "lm-04",
    "lm-08",
    "lm-10",
    "dev-02",
    "dev-03",
    "hold-08",
    "hold-10",
    "dev-05",
    "dev-06",
    "hold-03",
]

RUNS = {
    "hold-06": "20261124T064811Z",
    "dev-22": "20261124T064811Z",
    "dev-31": "20261124T064811Z",
    "dev-02": "20261124T064811Z",
    "dev-03": "20261124T064811Z",
    "hold-08": "20261124T064811Z",
    "hold-10": "20261124T064811Z",
    "dev-05": "20261124T064811Z",
    "dev-06": "20261124T064811Z",
    "hold-03": "20261124T064811Z",
    "lm-01": "20261124T085023Z",
    "lm-02": "20261124T085023Z",
    "lm-03": "20261124T085023Z",
    "lm-04": "20261124T085023Z",
    "lm-08": "20261124T085023Z",
    "lm-10": "20261124T085023Z",
}

meta = {s["id"]: s for s in _load_jsonl(ROOT / "tests/chat_scripts/scenarios.jsonl")}


def immediate_response(doc: dict, caller: str | None) -> tuple[str, str]:
    """Clip key + text played immediately after this caller line."""
    turns = doc.get("scripted_turns") or []
    for t in turns:
        if t.get("caller") == caller:
            clips = t.get("clips") or []
            if clips:
                return clips[0], clips[0]
    return "", ""


def still_open(doc: dict) -> bool:
    sa = (doc.get("chat_harness") or {}).get("stop_agent") or {}
    out = (doc.get("outcome") or "unknown").lower()
    return not sa.get("called") or out == "unknown"


for sid in IDS:
    ts = RUNS[sid]
    p = ROOT / f"recordings/chat_scenario_runs/{ts}/{sid}_run1.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    sc = meta[sid]
    scripted = caller_lines_from_scenario(sc.get("lines") or [])
    delivered = delivered_caller_lines(doc)
    trunc, detail = scenario_truncated(doc, scripted)
    decisive = decisive_caller_line(scripted) or ""
    dec_del = decisive in delivered
    dec_turn = next((t for t in (doc.get("scripted_turns") or []) if t.get("caller") == decisive), None)
    if not dec_turn and delivered:
        dec_turn = next((t for t in (doc.get("scripted_turns") or []) if t.get("caller") == delivered[-1]), None)
    caller_for_imm = (dec_turn or {}).get("caller") or (delivered[-1] if delivered else None)
    clip_key, clip_text = immediate_response(doc, caller_for_imm)
    llm_calls = (doc.get("call") or {}).get("intent_llm", {}).get("calls") or []
    print(f"\n=== {sid} ===")
    print(f"(a) scripted={scripted!r}")
    print(f"(a) delivered={delivered!r} missing={detail['missing']!r} trunc={trunc}")
    print(f"(b) decisive={decisive!r} delivered={dec_del}")
    print(f"(c) after {caller_for_imm!r} immediate_clip={clip_key!r}")
    if dec_turn:
        print(
            f"(d) rule_label={dec_turn.get('rule_label')!r} intent_source={dec_turn.get('intent_source')!r} "
            f"gate_action={dec_turn.get('gate_action')!r} accepted_by={dec_turn.get('accepted_by')!r}"
        )
    for c in llm_calls:
        print(f"(d) llm {c.get('transcript')!r} intent={c.get('intent')} conf={c.get('confidence')} used={c.get('used')}")
    print(f"(e) outcome={doc.get('outcome')!r} stop_agent={doc.get('chat_harness',{}).get('stop_agent')} still_open_ish={still_open(doc)}")
    print(f"(f) outcome_expected={sc.get('expected_outcome')!r}")