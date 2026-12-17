"""Merge router metadata from script_meta expectations into script/lines.json."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from script_meta import V4_CLIP_EXPECTATIONS  # noqa: E402

LINES = ROOT / "script" / "lines.json"


def main() -> None:
    data = json.loads(LINES.read_text(encoding="utf-8"))
    clips = data.get("clips", {})
    for name, exp in V4_CLIP_EXPECTATIONS.items():
        if name not in clips:
            continue
        entry = clips[name]
        if not isinstance(entry, dict):
            continue
        entry["kind"] = exp.kind
        entry["states"] = list(exp.states)
        entry["yes_means"] = exp.yes_means
        entry["router_allowed"] = exp.router_allowed
        if exp.when_to_use:
            entry["when_to_use"] = exp.when_to_use
    data["clips"] = clips
    LINES.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Updated metadata on {len(V4_CLIP_EXPECTATIONS)} clip definitions in {LINES}")


if __name__ == "__main__":
    main()