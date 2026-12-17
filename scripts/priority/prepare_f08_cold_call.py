#!/usr/bin/env python3
"""Chunk 18: checklist before a SARVAM_PRECONNECT=false handoff call."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = ap.parse_args()
    print("=== Chunk 18 — F-08 cold handoff call prep ===\n")
    print("Staging only. Do not use in production traffic.\n")
    print("1. Set in process env (restart ensue-voice after change):")
    print("     SARVAM_PRECONNECT=false")
    print("     (keep SCRIPT_FLOW=v4, VOICE_PROVIDER=sarvam, STT_GATE_MODE=shadow)\n")
    print('2. Place call; at connect-ask say: "Yes, connect me."')
    print("3. Stay on line through handoff; export recordings/call-<id>.json\n")
    print("4. Post-call:")
    print("     python scripts/priority/validate_live_handoff_call.py recordings/call-<id>.json")
    print("     python scripts/priority/compare_f08_preconnect.py --fail-if-incomplete\n")
    if args.env_file.is_file():
        text = args.env_file.read_text(encoding="utf-8", errors="replace")
        line = next((ln for ln in text.splitlines() if ln.startswith("SARVAM_PRECONNECT")), None)
        print(f"Current {args.env_file.name}:")
        print(f"  {line or 'SARVAM_PRECONNECT not found in .env'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())