#!/usr/bin/env python3
"""Report mutation catches from a mut50 artifact directory."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import DEFAULT_DATA, _load_jsonl, detect_hard_fails  # noqa: E402


def main() -> int:
    mut_dir = Path(sys.argv[1])
    baseline = json.loads(
        Path(sys.argv[2]).read_text(encoding="utf-8")
        if len(sys.argv) > 2
        else (ROOT / "recordings/chat_scenario_runs/20261124T070127Z/summary.json").read_text(
            encoding="utf-8"
        )
    )
    meta = {s["id"]: s for s in _load_jsonl(DEFAULT_DATA) if not str(s["id"]).startswith("fh-")}
    base_hf = {r["scenario_id"]: set(r.get("hard_fails") or []) for r in baseline["per_run"]}

    muts = sorted(
        {
            p.name.split("_mut_")[1].replace(".json", "")
            for p in mut_dir.glob("*_mut_*.json")
        }
    )
    for mut in muts:
        caught: list[str] = []
        by_sid: dict[str, list[str]] = {}
        paths = sorted(mut_dir.glob(f"*_mut_{mut}.json"))
        for p in paths:
            sid = p.name.split("_mut_")[0]
            sc = meta.get(sid)
            if not sc:
                continue
            doc = json.loads(p.read_text(encoding="utf-8"))
            ex = sc.get("expect") or {}
            hf = set(
                detect_hard_fails(
                    doc,
                    "",
                    genuine_accept=bool(sc.get("genuine_accept")),
                    expect_handoff=ex.get("handoff"),
                    expected_outcome=sc.get("expected_outcome"),
                )
            )
            new = sorted(hf - base_hf.get(sid, set()))
            if new:
                caught.append(sid)
                by_sid[sid] = new
        print(f"MUTATION {mut}: files_n={len(paths)} scenarios_catching_n={len(set(caught))}")
        print(f"  ids: {', '.join(sorted(set(caught)))}")
        for sid in sorted(by_sid.keys())[:8]:
            print(f"    {sid}: {by_sid[sid]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())