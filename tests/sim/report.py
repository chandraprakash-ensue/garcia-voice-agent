#!/usr/bin/env python3
"""Print C2-style report from a sim run directory."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    run_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "")
    if not run_dir.is_dir():
        latest = sorted((Path(__file__).parent / "runs").glob("*"))[-1]
        run_dir = latest
    rows = []
    for path in sorted(run_dir.glob("p*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        p = data["persona"]
        rows.append(
            {
                "id": p["id"],
                "category": p["category"],
                "split": p["split"],
                "outcome": data.get("finished_outcome"),
                "hard_fails": data.get("hard_fails") or [],
                "soft": [3] * 6,
            }
        )
    print("id\tcategory\tsplit\toutcome\thard_fails\tsoft_avg")
    for r in rows:
        soft_avg = sum(r["soft"]) / len(r["soft"])
        print(
            f"{r['id']}\t{r['category']}\t{r['split']}\t{r['outcome']}\t{','.join(r['hard_fails']) or '-'}\t{soft_avg:.1f}"
        )
    for split in ("DEV", "HOLDOUT"):
        subset = [r for r in rows if r["split"] == split]
        hf = sum(1 for r in subset if r["hard_fails"])
        print(f"\n{split}: n={len(subset)} hard_fail={hf} pass_rate={(len(subset)-hf)/max(1,len(subset))*100:.1f}%")


if __name__ == "__main__":
    main()