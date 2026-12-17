#!/usr/bin/env python3
"""Chunk 9: F-08 live A/B — preconnect on vs cold path on handoff call JSONs."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from _paths import ROOT, REPORT, PRIORITY, SCRIPTS, RECORDINGS

OUT_JSON = REPORT / "f08_preconnect_ab.json"
OUT_HTML = REPORT / "f08_preconnect_ab.html"

COMPARE_KEYS = (
    "offer_to_preconnect_ms",
    "preconnect_to_agent_ms",
    "preconnect_to_first_audio_ms",
    "yes_to_handoff_ms",
    "yes_to_connecting_start_ms",
    "connecting_clip_ms",
)


def _load(name: str, filename: str):
    path = PRIORITY / filename
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _handoff(doc: dict) -> bool:
    out = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    return "handoff" in out


def _summarize_call(path: Path, gate_mod, lat_mod) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    f08 = gate_mod.f08_preconnect(doc)
    arm = "preconnect_on" if f08["preconnect_started"] else "preconnect_off"
    timing = {k: lat_mod.handoff_deltas(doc).get(k) for k in COMPARE_KEYS}
    return {
        "file": str(path),
        "call_id": path.stem.replace("call-", "", 1),
        "outcome": doc.get("outcome") or doc.get("webhook_outcome"),
        "arm": arm,
        "handoff": _handoff(doc),
        "f08": f08,
        "latency_ms": {k: v for k, v in timing.items() if v is not None},
    }


def _pick_pair(calls: list[dict]) -> tuple[dict | None, dict | None]:
    warm = [c for c in calls if c["arm"] == "preconnect_on" and c["handoff"]]
    cold = [c for c in calls if c["arm"] == "preconnect_off" and c["handoff"]]
    # Prefer latest call_id lexicographically (timestamp in name)
    warm_s = max(warm, key=lambda c: c["call_id"], default=None)
    cold_s = max(cold, key=lambda c: c["call_id"], default=None)
    return warm_s, cold_s


def _delta(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return a - b


def _build_comparison(warm: dict, cold: dict) -> dict:
    rows: list[dict] = []
    for key in COMPARE_KEYS:
        w = warm["latency_ms"].get(key)
        c = cold["latency_ms"].get(key)
        rows.append(
            {
                "metric": key,
                "preconnect_on_ms": w,
                "preconnect_off_ms": c,
                "on_minus_off_ms": _delta(w, c),
            }
        )
    yh = _delta(
        warm["latency_ms"].get("yes_to_handoff_ms"),
        cold["latency_ms"].get("yes_to_handoff_ms"),
    )
    verdict = "inconclusive"
    notes: list[str] = []
    if yh is not None:
        if yh < -200:
            verdict = "warm_faster_yes_to_handoff"
            notes.append(f"preconnect_on yes→handoff {yh:.0f}ms vs off (overlap likely helping)")
        elif yh > 200:
            verdict = "warm_slower_yes_to_handoff"
            notes.append(f"preconnect_on yes→handoff +{yh:.0f}ms vs off")
        else:
            verdict = "yes_to_handoff_similar"
            notes.append(f"yes→handoff within ±200ms ({yh:.0f})")
    return {"metrics": rows, "verdict": verdict, "notes": notes}


def _status(warm: dict | None, cold: dict | None, all_calls: list[dict]) -> tuple[str, list[str]]:
    gaps: list[str] = []
    if warm is None:
        gaps.append("Need handoff call with preconnect_started (SARVAM_PRECONNECT=true)")
    if cold is None:
        gaps.append(
            "Need successful handoff with no preconnect_started (SARVAM_PRECONNECT=false, same script)"
        )
    if warm and cold:
        return "ab_complete", gaps
    off_any = [c for c in all_calls if c["arm"] == "preconnect_off"]
    if off_any and not cold:
        ids = ", ".join(c["call_id"] for c in off_any)
        gaps.append(f"Cold-path samples exist but none handoff: {ids}")
    return "ab_incomplete", gaps


def _write_html(payload: dict) -> None:
    comp = payload.get("comparison") or {}
    rows = comp.get("metrics") or []
    trs = []
    for r in rows:
        on = r["preconnect_on_ms"]
        off = r["preconnect_off_ms"]
        d = r["on_minus_off_ms"]
        trs.append(
            f"<tr><td>{r['metric']}</td>"
            f"<td>{'—' if on is None else f'{on:.0f}'}</td>"
            f"<td>{'—' if off is None else f'{off:.0f}'}</td>"
            f"<td>{'—' if d is None else f'{d:+.0f}'}</td></tr>"
        )
    gaps = "".join(f"<li>{g}</li>" for g in payload.get("gaps", []))
    body = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>F-08 preconnect A/B</title>
<style>
body {{ font: 11px system-ui; margin: 12px; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #ccc; padding: 4px 8px; }}
th {{ background: #eef2f6; }}
.warn {{ color: #a33; }}
</style></head><body>
<h1>F-08 — SARVAM preconnect A/B (live JSON)</h1>
<p>Chunk 9 · <code>python scripts/priority/compare_f08_preconnect.py</code></p>
<p>Status: <strong class="{'' if payload['status'] == 'ab_complete' else 'warn'}">{payload['status']}</strong></p>
<p>Verdict: <strong>{comp.get('verdict', 'n/a')}</strong></p>
<ul>{gaps}</ul>
<table>
<tr><th>Metric</th><th>preconnect on</th><th>preconnect off</th><th>on − off (ms)</th></tr>
{''.join(trs) if trs else '<tr><td colspan="4">No paired handoff calls to compare</td></tr>'}
</table>
</body></html>"""
    OUT_HTML.write_text(body, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", type=Path, default=ROOT / "recordings")
    ap.add_argument("--preconnect-on", type=Path, help="warm arm JSON (override auto-pick)")
    ap.add_argument("--preconnect-off", type=Path, help="cold arm JSON (override auto-pick)")
    ap.add_argument("--fail-if-incomplete", action="store_true", help="exit 1 unless ab_complete")
    args = ap.parse_args()

    gate = _load("run_live_call_gate", "run_live_call_gate.py")
    lat = _load("latency_audit", "latency_audit.py")

    paths = sorted(args.dir.glob("call-*.json"))
    if args.preconnect_on:
        paths = [args.preconnect_on] + [p for p in paths if p != args.preconnect_on]
    calls = [_summarize_call(p, gate, lat) for p in paths if p.is_file()]

    warm: dict | None = None
    cold: dict | None = None
    if args.preconnect_on and args.preconnect_on.is_file():
        warm = _summarize_call(args.preconnect_on, gate, lat)
    if args.preconnect_off and args.preconnect_off.is_file():
        cold = _summarize_call(args.preconnect_off, gate, lat)
    if warm is None or cold is None:
        auto_w, auto_c = _pick_pair(calls)
        warm = warm or auto_w
        cold = cold or auto_c

    status, gaps = _status(warm, cold, calls)
    comparison: dict | None = None
    if warm and cold:
        comparison = _build_comparison(warm, cold)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "gaps": gaps,
        "preconnect_on": warm,
        "preconnect_off": cold,
        "comparison": comparison,
        "all_calls_classified": [
            {k: c[k] for k in ("call_id", "arm", "handoff", "outcome")} for c in calls
        ],
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _write_html(payload)

    print(f"F-08 A/B status: {status}")
    for g in gaps:
        print(f"  gap: {g}")
    if comparison:
        print(f"  verdict: {comparison['verdict']}")
        for n in comparison.get("notes", []):
            print(f"  note: {n}")
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_HTML}")

    if args.fail_if_incomplete and status != "ab_complete":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())