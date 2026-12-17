#!/usr/bin/env python3
"""Chunk 20 prep: summarize gate_would_drop (shadow) events in call-*.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from _paths import ROOT, REPORT
OUT = REPORT / "stt_gate_shadow_audit.json"


def audit_doc(path: Path) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    drops: list[dict] = []
    for row in (doc.get("call") or {}).get("events") or []:
        ev = row.get("event") or ""
        if ev not in ("gate_would_drop", "stt_gate"):
            continue
        if ev == "stt_gate" and "action=drop" not in str(row.get("message") or ""):
            continue
        drops.append(
            {
                "t_ms": row.get("t_ms"),
                "message": row.get("message"),
            }
        )
    return {
        "file": str(path),
        "call_id": path.stem.replace("call-", "", 1),
        "outcome": doc.get("outcome"),
        "drop_count": len(drops),
        "drops": drops[:50],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", type=Path, default=ROOT / "recordings")
    args = ap.parse_args()
    paths = sorted(args.dir.glob("call-*.json"))
    rows = [audit_doc(p) for p in paths]
    payload = {"calls": rows, "total_drops": sum(r["drop_count"] for r in rows)}
    REPORT.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    for r in rows:
        print(f"{Path(r['file']).name}: drops={r['drop_count']} outcome={r['outcome']}")
    print(f"Wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())