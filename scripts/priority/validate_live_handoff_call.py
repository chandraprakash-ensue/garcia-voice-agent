#!/usr/bin/env python3
"""Chunk 14: strict handoff gate for live rows 1 / 12 (P0)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS



def _load(name: str):
    path = PRIORITY / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _confirm_connect_count(doc: dict) -> int:
    n = 0
    for turn in doc.get("scripted_turns") or []:
        for c in turn.get("clips") or []:
            if c == "confirm_connect":
                n += 1
    return n


def validate(doc: dict, path: Path, *, max_dead_air_ms: float) -> list[tuple[str, str, str]]:
    fwd = _load("validate_forwarding_call")
    voice = _load("validate_agent_voice_call")
    out: list[tuple[str, str, str]] = []
    outcome = (doc.get("outcome") or "").lower()
    handoff = "handoff" in outcome

    out.append(
        (
            "H-01 handoff outcome",
            "PASS" if handoff else "FAIL",
            outcome or "?",
        )
    )

    for check, ok, detail in fwd.validate(doc):
        out.append((f"FWD {check}", "PASS" if ok else "FAIL", detail))

    for check, status, detail in voice.validate(doc, path, max_dead_air_ms=max_dead_air_ms):
        out.append((f"VOICE {check}", status, detail))

    cc = _confirm_connect_count(doc)
    # Row 1 explicit yes should not need confirm_connect (weak path is row 10).
    cc_ok = cc == 0 or cc <= 1
    out.append(
        (
            "H-02 confirm_connect plays",
            "PASS" if cc_ok else "WARN",
            f"count={cc}",
        )
    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json", type=Path, nargs="+")
    ap.add_argument("--max-dead-air-ms", type=float, default=20000.0)
    args = ap.parse_args()
    failed = 0
    for path in args.json:
        doc = json.loads(path.read_text(encoding="utf-8"))
        print(f"=== {path.name} (chunk 14 handoff) ===")
        for check, status, detail in validate(doc, path, max_dead_air_ms=args.max_dead_air_ms):
            print(f"  [{status}] {check}: {detail}")
            if status == "FAIL":
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())