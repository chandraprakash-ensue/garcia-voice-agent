#!/usr/bin/env python3
"""Print live_test_plan phrases and post-call commands for phase-2 chunks."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS
sys.path.insert(0, str(PRIORITY))

from live_test_chunks import ENGINEERING_CHUNKS, PHASE2_CHUNKS, ROW_PHRASES  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--chunk", type=int, help="phase-2 chunk id (14–18 live, 19–22 engineering)")
    ap.add_argument("--row", type=int, help="single row 1–14")
    args = ap.parse_args()

    if args.chunk is not None:
        if args.chunk in PHASE2_CHUNKS:
            meta = PHASE2_CHUNKS[args.chunk]
            print(f"=== Chunk {args.chunk}: {meta['title']} ===")
            print(meta.get("env_note", ""))
            for r in meta["rows"]:
                print(f"\n  Row {r}: {ROW_PHRASES.get(r, '?')}")
            print(f"\nAfter each call: {meta['after_call']}")
            print(f"Pass when: {meta['pass']}")
            if meta.get("manual"):
                print("(Manual chunk — auto rollup is advisory only.)")
            return 0
        if args.chunk in ENGINEERING_CHUNKS:
            meta = ENGINEERING_CHUNKS[args.chunk]
            print(f"=== Chunk {args.chunk}: {meta['title']} ({meta['type']}) ===")
            if meta.get("todo"):
                print(f"Tracker id: {meta['todo']}")
            print(f"Pass when: {meta['pass']}")
            return 0
        print(f"Unknown chunk {args.chunk}", file=sys.stderr)
        return 2

    if args.row is not None:
        if args.row not in ROW_PHRASES:
            print(f"Unknown row {args.row}", file=sys.stderr)
            return 2
        print(f"Row {args.row}: {ROW_PHRASES[args.row]}")
        return 0

    print("Live chunks 14–18:")
    for cid, meta in sorted(PHASE2_CHUNKS.items()):
        print(f"  {cid} {meta['title']} rows={meta['rows']}")
    print("Engineering chunks 19–22:")
    for cid, meta in sorted(ENGINEERING_CHUNKS.items()):
        print(f"  {cid} {meta['title']}")
    print("\nDetail: python scripts/priority/live_row_brief.py --chunk 14")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())