#!/usr/bin/env python3
"""Full connect-ask cue audit: every caller turn at connect-ask."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from classify import classify  # noqa: E402
from stt_noise import connect_ask_direct_handoff, connect_ask_weak_only, has_rule_accept_cue  # noqa: E402

CONNECT_ASK = frozenset({"offer", "offer_short", "bridge_ai", "send_info"})


def expect_correct(phrase: str, direct: bool, weak: bool) -> tuple[bool, str]:
    if weak and direct:
        return False, "both weak and direct"
    if weak:
        return not direct, "weak_ack->confirm"
    if direct:
        return True, "action_or_yes->handoff"
    return True, "not_accept"


def rows_from_recordings() -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    for path in sorted((ROOT / "recordings").glob("call-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for turn in data.get("scripted_turns") or data.get("turns") or []:
            clip = (turn.get("playing_clip") or "").strip()
            state = (turn.get("state") or "").lower()
            text = (turn.get("caller") or "").strip()
            if not text:
                continue
            if clip in CONNECT_ASK or (state == "offer" and clip in CONNECT_ASK | {""}):
                if state == "offer" or clip in CONNECT_ASK:
                    out.append((path.name, text, clip or state))
    return out


def rows_from_scenarios() -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    path = ROOT / "tests" / "data" / "dialog_scenarios.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        played = set(row.get("setup", {}).get("played") or [])
        if not (played & CONNECT_ASK):
            continue
        for turn in row.get("turns") or []:
            out.append((row["id"], turn["caller"], "scenario"))
    return out


def main() -> None:
    rows = rows_from_recordings() + rows_from_scenarios()
    print(
        f"{'phrase':<50} {'source':<30} rule cue direct_hd weak ok reason"
    )
    print("-" * 120)
    for source, phrase, where in rows:
        rl = classify(phrase)
        rule = has_rule_accept_cue(phrase)
        weak = connect_ask_weak_only(phrase)
        direct = connect_ask_direct_handoff(phrase, rule_label=rl)
        ok, reason = expect_correct(phrase, direct, weak)
        print(
            f"{phrase[:49]:<50} {source[:29]:<30} {str(rule):<5} {str(direct):<5} "
            f"{str(weak):<5} {str(ok):<5} {reason}"
        )
    print(f"\nTOTAL_ROWS={len(rows)}")


if __name__ == "__main__":
    main()