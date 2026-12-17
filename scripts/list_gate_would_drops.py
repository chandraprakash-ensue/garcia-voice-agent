"""List gate_would_drop events from call-*.json for shadow-mode review."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = ROOT / "recordings"


def main() -> int:
    total = 0
    for path in sorted(RECORDINGS.glob("call-*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        events = (doc.get("call") or {}).get("events") or []
        drops = [e for e in events if e.get("event") == "gate_would_drop"]
        if not drops:
            continue
        print(path.name)
        for e in drops:
            print(f"  t_ms={e.get('t_ms')} {e.get('message', '')}")
            total += 1
    print(f"Total gate_would_drop events: {total}")
    print("Flip STT_GATE_MODE=enforce after >=50 live calls with no false would-drops on real accepts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())