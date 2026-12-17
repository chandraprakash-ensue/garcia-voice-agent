#!/usr/bin/env python3
"""Classify failing scenarios from summary + artifacts."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"


def clip_tail(doc: dict) -> list[str]:
    seq: list[str] = []
    for t in doc.get("scripted_turns") or []:
        seq.extend(t.get("clips") or [])
    return seq[-8:]


def polite_close(doc: dict) -> str:
    clips = clip_tail(doc)
    out = (doc.get("outcome") or "").lower()
    if out in ("not_interested", "do_not_call", "callback_requested", "hung_up_early"):
        if "goodbye" in clips or "dnd" in clips or "callback_ok" in clips:
            return "polite_close_yes"
    if out == "no_clear_answer":
        if clips and clips[-1] == "no_clear_answer":
            return "silence_ladder_close_not_goodbye"
    if out == "unknown":
        return "incomplete_or_harness"
    if "pitch" in "".join(clips[-3:]) or "offer" in clips[-2:]:
        return "still_pitching"
    if "goodbye" in clips:
        return "polite_close_yes"
    return f"other_clips={clips[-4:]}"


def main() -> int:
    run_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "recordings/chat_scenario_runs/20261124T064811Z"
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    meta = {
        json.loads(l)["id"]: json.loads(l)
        for l in DATA.read_text(encoding="utf-8").splitlines()
        if l.strip()
    }
    by: dict[str, list] = defaultdict(list)
    for r in summary["per_run"]:
        by[r["scenario_id"]].append(r)

    for sid in sorted(by.keys()):
        runs = by[sid]
        if all(r.get("pass") for r in runs):
            continue
        doc = json.loads((run_dir / f"{sid}_run1.json").read_text(encoding="utf-8"))
        sc = meta[sid]
        print(
            f"{sid}\t{sc['expected_outcome']}\t{runs[0].get('outcome')}\t"
            f"hf={runs[0].get('hard_fails')}\tclose={polite_close(doc)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())