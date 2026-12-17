#!/usr/bin/env python3
"""Second-pass delivery check + re-score 150 LLM runs."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_scenarios import (  # noqa: E402
    DEFAULT_DATA,
    _load_jsonl,
    _intent_llm_block,
    detect_hard_fails,
    run_matches,
)
from scenario_delivery import (  # noqa: E402
    caller_lines_from_scenario,
    delivered_caller_lines,
    scenario_truncated,
)

RUN_DIR = ROOT / "recordings/chat_scenario_runs/20261124T064811Z"
ORIGINAL50_HASH = "c3ab11084fa22f05d83063abc708040bc52e78c5ad3ed0c83328aa53294e9fa0"


def final_clip(doc: dict) -> str:
    seq: list[str] = []
    for t in doc.get("scripted_turns") or []:
        seq.extend(t.get("clips") or [])
    if seq:
        return seq[-1]
    for row in reversed(doc.get("transcript") or []):
        if row.get("role") == "assistant" and row.get("source") == "clip":
            return str(row.get("text") or "")
    return ""


def last_delivered(doc: dict) -> str:
    d = delivered_caller_lines(doc)
    return d[-1] if d else ""


def main() -> int:
    meta50 = {
        s["id"]: s
        for s in _load_jsonl(DEFAULT_DATA)
        if not str(s["id"]).startswith(("fh-", "lm-"))
    }
    meta50 = {k: v for k, v in meta50.items() if not k.startswith("fh-") and not k.startswith("lm-")}
    # original 50 only
    meta50 = {s["id"]: s for s in _load_jsonl(ROOT / "tests/chat_scripts/scenarios.jsonl") if s["split"] in ("DEV", "HOLDOUT")}

    summary = json.loads((RUN_DIR / "summary.json").read_text(encoding="utf-8"))
    by_run: dict[str, list] = defaultdict(list)
    for r in summary["per_run"]:
        by_run[r["scenario_id"]].append(r)

    fail_ids = [sid for sid, runs in by_run.items() if not all(x.get("pass") for x in runs)]
    hard_ids = {"hold-04", "hold-06", "hold-14"}
    check_ids = sorted(set(fail_ids) | hard_ids)

    print(f"run_hash={ORIGINAL50_HASH}")
    print("\n=== DELIVERY CHECK ===")
    print("id\tscripted\tdelivered\tmissing\ttruncated\toutcome")
    delivery: dict[str, dict] = {}
    for sid in check_ids:
        sc = meta50[sid]
        doc = json.loads((RUN_DIR / f"{sid}_run1.json").read_text(encoding="utf-8"))
        scripted = caller_lines_from_scenario(sc.get("lines") or [])
        trunc, detail = scenario_truncated(doc, scripted)
        delivery[sid] = detail
        print(
            f"{sid}\t{scripted!r}\t{detail['delivered']!r}\t{detail['missing']!r}\t"
            f"{'yes' if trunc else 'no'}\t{detail['outcome']}"
        )

    print("\n=== RE-SCORED HARD-FAILS (150 runs) ===")
    hf_agg: dict[str, set[str]] = defaultdict(set)
    for p in sorted(RUN_DIR.glob("*_run*.json")):
        if "_mut_" in p.name:
            continue
        sid = p.name.rsplit("_run", 1)[0]
        if sid not in meta50:
            continue
        sc = meta50[sid]
        doc = json.loads(p.read_text(encoding="utf-8"))
        ex = sc.get("expect") or {}
        hf = detect_hard_fails(
            doc,
            "",
            genuine_accept=bool(sc.get("genuine_accept")),
            expect_handoff=ex.get("handoff"),
            expected_outcome=sc.get("expected_outcome"),
            scenario=sc,
        )
        for h in hf:
            hf_agg[h].add(sid)

    for h in sorted(hf_agg.keys()):
        ids = sorted(hf_agg[h])
        print(f"{h}: n_scenarios={len(ids)} ids={ids}")

    agent = {h: ids for h, ids in hf_agg.items() if h not in ("invalid_scenario",)}
    print("\n=== AGENT HARD-FAILS (excl invalid_scenario) ===")
    print(agent if agent else "{}")

    print("\n=== CLASSIFICATION (run1) ===")
    print("id\tclass\tfinal_clip\tlast_caller\tnotes")
    for sid in check_ids:
        sc = meta50[sid]
        doc = json.loads((RUN_DIR / f"{sid}_run1.json").read_text(encoding="utf-8"))
        trunc, _ = scenario_truncated(doc, caller_lines_from_scenario(sc.get("lines") or []))
        hf = detect_hard_fails(
            doc,
            "",
            genuine_accept=bool(sc.get("genuine_accept")),
            expect_handoff=(sc.get("expect") or {}).get("handoff"),
            expected_outcome=sc.get("expected_outcome"),
            scenario=sc,
        )
        fc = final_clip(doc)
        ld = last_delivered(doc)
        if hf == ["invalid_scenario"] or trunc:
            cls = "INVALID_SCENARIO"
        elif hf:
            cls = "REAL_DEFECT"
        elif sid in fail_ids:
            cls = "LABEL_ONLY"
        else:
            cls = "PASS"
        print(f"{sid}\t{cls}\t{fc!r}\t{ld!r}\thf={hf}")

    # LLM timeouts
    print("\n=== LLM TIMEOUTS ===")
    lat: list[int] = []
    timeouts = 0
    total_calls = 0
    for p in RUN_DIR.glob("*_run*.json"):
        if "_mut_" in p.name:
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        for c in _intent_llm_block(doc).get("calls") or []:
            total_calls += 1
            if c.get("timed_out"):
                timeouts += 1
            if c.get("latency_ms") is not None:
                lat.append(int(c["latency_ms"]))
            elif c.get("api_latency_ms") is not None:
                lat.append(int(c["api_latency_ms"]))
    lat.sort()

    def pct(xs, p):
        if not xs:
            return None
        k = (len(xs) - 1) * p / 100
        f = int(k)
        c = min(f + 1, len(xs) - 1)
        return xs[f] if f == c else xs[f] + (xs[c] - xs[f]) * (k - f)

    print(f"total_calls={total_calls} timed_out_n={timeouts}")
    print(f"latency_ms p50={pct(lat,50)} p95={pct(lat,95)} max={max(lat) if lat else None}")
    print(f"DEFAULT_TIMEOUT_S=0.8 (app/intent_llm.py)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())