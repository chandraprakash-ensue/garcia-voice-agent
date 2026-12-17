#!/usr/bin/env python3
"""Chunk 16: per-row live validator for routing rows 4, 5, 8, 10, 13."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS

ROW_EXPECT_HANDOFF: dict[int, bool | None] = {
    4: False,
    5: False,
    8: False,
    10: True,
    13: True,
}


def _handoff(doc: dict) -> bool:
    out = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    return "handoff" in out


def _clip_count(doc: dict, name: str) -> int:
    n = 0
    for turn in doc.get("scripted_turns") or []:
        for c in turn.get("clips") or []:
            if c == name:
                n += 1
    return n


def validate(doc: dict, row: int) -> list[tuple[str, bool, str]]:
    if row not in ROW_EXPECT_HANDOFF:
        return [("R-row", False, f"unsupported row {row} for chunk 16")]
    expect = ROW_EXPECT_HANDOFF[row]
    ho = _handoff(doc)
    out: list[tuple[str, bool, str]] = []
    outcome = doc.get("outcome") or ""

    if expect is False:
        out.append(("R-01 no handoff", not ho, outcome))
    else:
        out.append(("R-01 handoff expected", ho, outcome))

    if row == 10:
        cc = _clip_count(doc, "confirm_connect")
        ok = cc >= 1 and ho
        out.append(("R-10 confirm then handoff", ok, f"confirm_connect={cc} handoff={ho}"))

    if row == 13:
        out.append(("R-13 handoff language lock", ho, "check agent speaks en in transcript manually"))

    if row in (4, 5, 8):
        out.append(("R-no-false-handoff", not ho, "must not reach connecting/handoff"))

    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--row", type=int, required=True, choices=sorted(ROW_EXPECT_HANDOFF))
    ap.add_argument("json", type=Path, nargs="+")
    args = ap.parse_args()
    failed = 0
    for path in args.json:
        doc = json.loads(path.read_text(encoding="utf-8"))
        print(f"=== row {args.row} {path.name} ===")
        for check, ok, detail in validate(doc, args.row):
            tag = "PASS" if ok else "FAIL"
            print(f"  [{tag}] {check}: {detail}")
            if not ok:
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())