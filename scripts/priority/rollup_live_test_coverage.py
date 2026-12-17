#!/usr/bin/env python3
"""Chunk 8: rollup live_test_plan rows 1–14 from all recordings/call-*.json."""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS

OUT_JSON = REPORT / "live_test_plan_coverage.json"
OUT_HTML = REPORT / "live_test_plan_coverage.html"

LIVE_ROWS: list[dict] = [
    {"row": 1, "title": "Yes, connect me", "expect_handoff": True, "auto": True},
    {"row": 2, "title": "Okay okay, bye", "expect_handoff": False, "auto": True},
    {"row": 3, "title": "Silence ~8s", "expect_handoff": False, "auto": False},
    {"row": 4, "title": "Hmm.", "expect_handoff": False, "auto": True},
    {"row": 5, "title": "Hello? / Who is this?", "expect_handoff": False, "auto": True},
    {"row": 6, "title": "Barge-in", "expect_handoff": None, "auto": False},
    {"row": 7, "title": "Not interested + DND", "expect_handoff": False, "auto": True},
    {"row": 8, "title": "Are you an AI?", "expect_handoff": False, "auto": True},
    {"row": 9, "title": "Haan karo / Haan ji", "expect_handoff": True, "auto": True},
    {"row": 10, "title": "Weak okay + confirm", "expect_handoff": True, "auto": True},
    {"row": 11, "title": "Haan karo, bye", "expect_handoff": False, "auto": True},
    {"row": 12, "title": "Yes connect me, thanks", "expect_handoff": True, "auto": True},
    {"row": 13, "title": "Haan karo, thank you", "expect_handoff": True, "auto": True},
    {"row": 14, "title": "Yes connect me bye", "expect_handoff": None, "auto": False},
]


def _load_gate_module():
    path = PRIORITY / "run_live_call_gate.py"
    spec = importlib.util.spec_from_file_location("run_live_call_gate", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _outcome_handoff(doc: dict) -> bool:
    out = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    return "handoff" in out


def _expect_ok(meta: dict, handoff: bool) -> bool | None:
    exp = meta.get("expect_handoff")
    if exp is None:
        return None
    return handoff == exp


def _html_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _write_html(rows: list[dict], *, f08: dict) -> None:
    trs: list[str] = []
    for r in rows:
        covered = r["calls"]
        badge = "yes" if covered else "—"
        auto = r.get("auto_verdict") or "n/a"
        ids = ", ".join(_html_escape(c["call_id"]) for c in covered) or "—"
        trs.append(
            f"<tr><td>{r['row']}</td><td>{_html_escape(r['title'])}</td>"
            f"<td>{badge}</td><td>{auto}</td><td>{ids}</td>"
            f"<td class='tag'>{_html_escape(r.get('notes') or '')}</td></tr>"
        )
    body = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Live test plan coverage</title>
<style>
body {{ font-family: system-ui; font-size: 11px; margin: 12px; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #ccc; padding: 4px 6px; }}
th {{ background: #eef2f6; }}
.tag {{ color: #666; font-size: 10px; }}
.kpi {{ margin-bottom: 10px; }}
</style></head><body>
<h1>Live test plan coverage (rows 1–14)</h1>
<p class="tag">Chunk 8 · refresh: <code>python scripts/priority/rollup_live_test_coverage.py</code></p>
<div class="kpi">F-08 cold-path JSON: <strong>{f08['cold_path_calls']}</strong> ·
preconnect-on samples: <strong>{f08['preconnect_calls']}</strong></div>
<table>
<tr><th>#</th><th>Scenario</th><th>Covered</th><th>Auto</th><th>Call IDs</th><th>Notes</th></tr>
{"".join(trs)}
</table>
</body></html>"""
    OUT_HTML.write_text(body, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", type=Path, default=ROOT / "recordings")
    ap.add_argument("--max-dead-air-ms", type=float, default=20000.0)
    ap.add_argument(
        "--sync-plan",
        action="store_true",
        help="after rollup, run sync_live_test_plan.py (chunk 10)",
    )
    args = ap.parse_args()
    gate = _load_gate_module()

    paths = sorted(args.dir.glob("call-*.json"))
    if not paths:
        print(f"No call-*.json under {args.dir}", file=sys.stderr)
        return 2

    by_row: dict[int, list[dict]] = {m["row"]: [] for m in LIVE_ROWS}
    unmapped: list[dict] = []
    f08_cold: list[str] = []
    f08_pre: list[str] = []

    for path in paths:
        try:
            payload = gate.gate_one(path, max_dead_air_ms=args.max_dead_air_ms)
        except (OSError, json.JSONDecodeError) as e:
            print(f"SKIP {path.name}: {e}", file=sys.stderr)
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        ho = _outcome_handoff(doc)
        cid = payload["call_id"]
        if payload["f08"].get("f08_cold_path_candidate"):
            f08_cold.append(cid)
        if payload["f08"].get("preconnect_started"):
            f08_pre.append(cid)

        mapped = False
        for sug in payload["live_test_plan_suggestions"]:
            row = sug.get("row")
            if row is None:
                continue
            if row not in by_row:
                continue
            meta = next(m for m in LIVE_ROWS if m["row"] == row)
            expect_ok = _expect_ok(meta, ho)
            auto = "pass" if (
                meta["auto"]
                and payload["p1_voice"]["pass"]
                and payload["p2_forwarding"]["pass"]
                and expect_ok is not False
            ) else "review"
            if expect_ok is False:
                auto = "fail"
            by_row[row].append(
                {
                    "call_id": cid,
                    "confidence": sug["confidence"],
                    "outcome": payload["outcome"],
                    "handoff": ho,
                    "expect_ok": expect_ok,
                    "validators_pass": payload["p1_voice"]["pass"] and payload["p2_forwarding"]["pass"],
                    "auto_verdict": auto,
                    "reason": sug["reason"],
                }
            )
            mapped = True
        if not mapped:
            unmapped.append({"call_id": cid, "outcome": payload["outcome"]})

    coverage_rows: list[dict] = []
    for meta in LIVE_ROWS:
        calls = by_row[meta["row"]]
        auto_verdict = "n/a"
        notes = ""
        if not meta["auto"]:
            notes = "manual row"
            if meta["row"] == 6:
                notes = "barge-in — manual only"
            if meta["row"] == 3:
                notes = "silence — no reliable auto tag yet"
            if meta["row"] == 14:
                notes = "ambiguous — record Actual by hand"
        elif calls:
            verdicts = {c["auto_verdict"] for c in calls}
            if "fail" in verdicts:
                auto_verdict = "fail"
            elif "pass" in verdicts:
                auto_verdict = "pass"
            else:
                auto_verdict = "review"
        coverage_rows.append(
            {
                **meta,
                "covered": bool(calls),
                "calls": calls,
                "auto_verdict": auto_verdict,
                "notes": notes,
            }
        )

    covered_n = sum(1 for r in coverage_rows if r["covered"])
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "recording_dir": str(args.dir),
        "calls_scanned": len(paths),
        "rows_covered": covered_n,
        "rows_total": 14,
        "unmapped_calls": unmapped,
        "f08": {
            "cold_path_calls": f08_cold,
            "preconnect_calls": f08_pre,
            "f08_still_needed": not f08_cold,
        },
        "rows": coverage_rows,
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _write_html(coverage_rows, f08=summary["f08"])
    print(f"Scanned {len(paths)} calls · rows covered {covered_n}/14")
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_HTML}")
    if summary["f08"]["f08_still_needed"]:
        print("F-08: still need SARVAM_PRECONNECT=false handoff JSON (chunk 9)")
    print("F-08 A/B: python scripts/priority/compare_f08_preconnect.py")
    if args.sync_plan:
        subprocess.run(
            [sys.executable, "scripts/priority/sync_live_test_plan.py"],
            cwd=ROOT,
            check=True,
            encoding="utf-8",
            errors="replace",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())