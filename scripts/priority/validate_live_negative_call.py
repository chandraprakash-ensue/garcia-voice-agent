#!/usr/bin/env python3
"""Chunk 15: live calls must not handoff (rows 2, 7, 11)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _events(doc: dict) -> list[dict]:
    return list((doc.get("call") or {}).get("events") or [])


def validate(doc: dict) -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []
    outcome = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    handoff = "handoff" in outcome or outcome == "connected_to_ai"
    out.append(("N-01 no handoff outcome", not handoff, outcome or "?"))

    ho_done = any(r.get("event") == "handoff_complete" for r in _events(doc))
    out.append(("N-02 no handoff_complete", not ho_done, f"handoff_complete={ho_done}"))

    blob = " ".join(str(t.get("caller") or "") for t in doc.get("scripted_turns") or []).lower()
    dnd = "do_not" in outcome or "dnd" in outcome
    if "don't call" in blob or "do not call" in blob:
        out.append(("N-03 dnd when requested", dnd, outcome))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json", type=Path, nargs="+")
    args = ap.parse_args()
    failed = 0
    for path in args.json:
        doc = json.loads(path.read_text(encoding="utf-8"))
        print(f"=== {path.name} (chunk 15 negative) ===")
        for check, ok, detail in validate(doc):
            tag = "PASS" if ok else "FAIL"
            print(f"  [{tag}] {check}: {detail}")
            if not ok:
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())