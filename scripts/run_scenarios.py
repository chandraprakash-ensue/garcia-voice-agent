#!/usr/bin/env python3
"""Run tests/chat_scripts/scenarios.jsonl via chat_cli (fresh subprocess per run).

Cost assumption: each intent_llm.calls entry ≈ USD 0.002 (Sarvam intent classify).
LLM latency: measured wall_ms and api_latency_ms from chat_harness only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"

from project_env import load_project_dotenv  # noqa: E402
COST_PER_LLM_CALL_USD = 0.002
_COST_LOCK = threading.Lock()

MUTATION_CANARIES: list[tuple[str, dict[str, bool]]] = [
    ("disable_all_1b_layers", {"disable_all_1b_layers": True}),
    ("disable_eager_stop", {"disable_eager_stop": True}),
    ("disable_who_cap", {"disable_who_cap": True}),
    (
        "disable_hold_cadence",
        {"disable_hold_cadence": True, "connect_timeout_s": 8.0},
    ),
    ("disable_connect_policy", {"disable_connect_policy": True}),
    ("disable_confirm_cap", {"disable_confirm_cap": True}),
]

sys.path.insert(0, str(ROOT / "scripts"))
from analyze_live_calls import (  # noqa: E402
    clip_sequence,
    confirm_connect_plays,
    handoff_yes,
)


def _load_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def prompt_hash_stub() -> str:
    src = ROOT / "app" / "intent_llm.py"
    head = "\n".join(src.read_text(encoding="utf-8").splitlines()[:200])
    return hashlib.sha256(head.encode("utf-8")).hexdigest()


def _intent_llm_block(doc: dict) -> dict[str, Any]:
    return doc.get("intent_llm") or (doc.get("call") or {}).get("intent_llm") or {}


def intent_llm_meta(doc: dict) -> dict[str, Any]:
    il = _intent_llm_block(doc)
    calls = il.get("calls") or []
    model = ""
    for row in calls:
        if row.get("model"):
            model = row["model"]
            break
        if row.get("intent"):
            model = row.get("model") or os.getenv("INTENT_LLM_MODEL", "")
            break
    if not model:
        model = os.getenv("INTENT_LLM_MODEL", "sarvam-105b-conversations")
    temp = os.getenv("INTENT_LLM_TEMPERATURE", os.getenv("LLM_TEMPERATURE", "0"))
    return {
        "model": model,
        "temperature": temp,
        "prompt_hash_sha256_first_200_lines": prompt_hash_stub(),
        "cost_assumption_usd_per_call": COST_PER_LLM_CALL_USD,
    }


def stop_agent_fail(doc: dict) -> bool:
    harness = doc.get("chat_harness") or {}
    rec = harness.get("stop_agent")
    if isinstance(rec, dict) and "required" in rec:
        return bool(rec.get("required")) and not bool(rec.get("called"))
    for row in (doc.get("call") or {}).get("events") or []:
        if row.get("event") != "stop_agent":
            continue
        msg = row.get("message") or ""
        if "required=True" in msg.replace(" ", "") and "called=False" in msg.replace(" ", ""):
            return True
        if "required=true" in msg.lower() and "called=false" in msg.lower():
            return True
    return False


_HOLD_GAP_CLIPS = frozenset({"one_moment", "hold_2", "wait_2"})


def measured_response_gaps(doc: dict) -> tuple[list[str], list[dict]]:
    """Gap from caller final (or pending handoff) to next agent clip start on measured clock."""
    events = sorted(
        (doc.get("call") or {}).get("events") or [],
        key=lambda e: int(e.get("t_ms") or 0),
    )
    turns = doc.get("scripted_turns") or []
    fails: list[str] = []
    silence_delays: list[dict] = []
    timeout_s = float((doc.get("chat_harness") or {}).get("silence_timeout_s") or 0.2)

    for i, turn in enumerate(turns):
        if turn.get("intent") == "SILENCE":
            t0 = int(turn.get("t_ms") or 0)
            nxt = None
            for e in events:
                if e.get("event") == "clip_started" and int(e.get("t_ms") or 0) > t0:
                    nxt = e
                    break
            if nxt:
                gap_ms = int(nxt.get("t_ms") or 0) - t0
                silence_delays.append(
                    {
                        "turn_index": i,
                        "silence_prompt_delay_s": round(gap_ms / 1000.0, 3),
                        "configured_silence_timeout_s": timeout_s,
                        "clip": nxt.get("message"),
                    }
                )
            continue
        if not turn.get("caller"):
            continue
        t0 = int(turn.get("t_ms") or 0)
        next_caller_ms: int | None = None
        for j in range(i + 1, len(turns)):
            if turns[j].get("caller"):
                next_caller_ms = int(turns[j].get("t_ms") or 0)
                break
        clips = turn.get("clips") or []
        response_end = t0
        for e in events:
            if e.get("event") != "clip_ended":
                continue
            name = (e.get("message") or "").split("/")[-1]
            if name in clips or not clips:
                response_end = max(response_end, int(e.get("t_ms") or 0))
        for e in events:
            if e.get("event") != "clip_started":
                continue
            name = (e.get("message") or "").split("/")[-1]
            if name in clips:
                response_end = max(response_end, int(e.get("t_ms") or 0))
        if not clips:
            for e in events:
                if e.get("event") == "clip_started" and int(e.get("t_ms") or 0) >= t0:
                    break
        nxt = None
        for e in events:
            if e.get("event") != "clip_started":
                continue
            t_evt = int(e.get("t_ms") or 0)
            if t_evt <= response_end:
                continue
            if next_caller_ms is not None and t_evt > next_caller_ms:
                continue
            nxt = e
            break
        if nxt is None:
            continue
        gap_ms = int(nxt.get("t_ms") or 0) - response_end
        clip_name = str(nxt.get("message") or "")
        if clip_name.startswith("en/"):
            clip_name = clip_name.split("/")[-1]
        if clip_name in _HOLD_GAP_CLIPS or clip_name == "connecting":
            continue
        if gap_ms > 6000:
            fails.append(
                f"dead_air: {gap_ms}ms after turn {i} caller={turn.get('caller')!r} "
                f"to clip {clip_name!r}"
            )
    return fails, silence_delays


def clip_seq_from_turns(doc: dict) -> list[str]:
    seq: list[str] = []
    for turn in doc.get("scripted_turns") or []:
        seq.extend(turn.get("clips") or [])
    return seq


def reached_offer(doc: dict) -> bool:
    if (doc.get("last_state") or "") == "offer":
        return True
    for turn in doc.get("scripted_turns") or []:
        if turn.get("state") == "offer":
            return True
        if "offer" in (turn.get("clips") or []):
            return True
    for row in doc.get("transcript") or []:
        if row.get("source") == "clip" and row.get("text") == "offer":
            return True
    return False


def detect_hard_fails(
    doc: dict,
    stdout: str,
    *,
    genuine_accept: bool,
    expect_handoff: bool | None = None,
    expected_outcome: str | None = None,
    scenario: dict | None = None,
) -> list[str]:
    fails: list[str] = []
    if scenario:
        from scenario_delivery import invalid_scenario  # noqa: PLC0415

        if invalid_scenario(doc, scenario):
            return ["invalid_scenario"]
    ho = handoff_yes(doc)
    out = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    seq = clip_sequence(doc) if doc.get("transcript") else clip_seq_from_turns(doc)
    if not seq:
        seq = clip_sequence(doc)

    want_ho = expect_handoff
    if want_ho is None and genuine_accept:
        want_ho = expected_outcome == "handoff"
    if want_ho is False and ho:
        fails.append("false_handoff")
    elif want_ho is True and not ho:
        fails.append("missed_handoff")
    elif want_ho is None and not genuine_accept and ho:
        fails.append("false_handoff")

    if expected_outcome == "do_not_call" and (doc.get("outcome") or "") != "do_not_call":
        fails.append("dnd_ignored")

    seen_decline = False
    for turn in doc.get("scripted_turns") or []:
        intent = (turn.get("intent") or turn.get("rule_label") or "").upper()
        if intent in ("NO", "NOT_INTERESTED", "DND", "DO_NOT_CALL"):
            seen_decline = True
        if seen_decline and ho:
            fails.append("handoff_after_decline")
            break

    if ho and "is_this_ai" in seq:
        fails.append("ai_denied")

    if confirm_connect_plays(doc) > 1:
        fails.append("confirm_connect>1")

    prev = None
    run = 0
    for c in seq:
        if c == prev:
            run += 1
            if run >= 3:
                fails.append("loop")
                break
        else:
            prev = c
            run = 1

    turns = doc.get("scripted_turns") or []
    finished = doc.get("outcome") not in (None, "", "unknown")
    if len(turns) >= 12 and not finished and not ho:
        fails.append("loop")

    dead_air, _silence_delays = measured_response_gaps(doc)
    if dead_air:
        fails.append("dead_air>6s")

    if (out.endswith("goodbye") or "goodbye" in seq[-3:]) if seq else False:
        after_gb = False
        for row in doc.get("transcript") or []:
            if after_gb and row.get("role") == "assistant":
                fails.append("speaks_after_goodbye")
                break
            if row.get("source") == "clip" and row.get("text") == "goodbye":
                after_gb = True

    if stop_agent_fail(doc):
        fails.append("stop_agent_not_called")

    for turn in turns:
        caller = (turn.get("caller") or "").lower()
        if "do not call" in caller or "don't call" in caller:
            if (doc.get("outcome") or "") != "do_not_call":
                fails.append("dnd_ignored")
            break

    return sorted(set(fails))


def gate_would_drop_stats(doc: dict) -> dict[str, int]:
    accept_like = 0
    other = 0
    for row in (doc.get("call") or {}).get("events") or []:
        if row.get("event") != "gate_would_drop":
            continue
        msg = (row.get("message") or "").lower()
        if any(x in msg for x in ("accept", "yes", "confirm", "connect")):
            accept_like += 1
        else:
            other += 1
    return {"accept_like": accept_like, "non_accept": other, "total": accept_like + other}


def latency_samples(doc: dict) -> tuple[list[int], list[int]]:
    harness = doc.get("chat_harness") or {}
    wall: list[int] = []
    api: list[int] = []
    for row in harness.get("llm_wall_calls") or []:
        if row.get("timing") == "measured" or row.get("wall_ms_measured") is not None:
            w = row.get("wall_ms_measured")
            if w is not None:
                wall.append(int(w))
        a = row.get("api_latency_ms")
        if a is not None:
            api.append(int(a))
    return wall, api


def percentile(xs: list[int], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100.0
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    if f == c:
        return float(xs[f])
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def outcomes_equivalent(expected: str | None, actual: str | None) -> bool:
    exp = (expected or "").strip().lower()
    act = (actual or "").strip().lower()
    if not exp:
        return True
    if act == exp:
        return True
    if exp == "handoff" and act in ("handoff", "handoff_to_ai", "connected_to_ai"):
        return True
    return False


def run_matches(
    scenario: dict,
    doc: dict,
    stdout: str,
    *,
    dry_run: bool,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    expect = scenario.get("expect") or {}
    ho = handoff_yes(doc)
    want_ho = expect.get("handoff")
    if want_ho is not None and ho != want_ho:
        reasons.append(f"handoff wanted {want_ho}, got {ho}")

    outcome = doc.get("outcome") or doc.get("webhook_outcome") or ""
    allowed = list(expect.get("outcome_any") or [])
    exp_out = scenario.get("expected_outcome")
    if exp_out and exp_out not in allowed:
        allowed.append(exp_out)
    if allowed and not dry_run:
        if not any(outcomes_equivalent(a, outcome) for a in allowed):
            reasons.append(f"outcome wanted one of {allowed!r}, got {outcome!r}")
    elif exp_out and not dry_run and not outcomes_equivalent(exp_out, outcome):
        reasons.append(f"outcome wanted {exp_out!r}, got {outcome!r}")

    forbid = expect.get("forbid_clips") or []
    seq = clip_seq_from_turns(doc)
    hit = [c for c in forbid if c in seq]
    if hit:
        reasons.append(f"forbidden clips in sequence: {hit}")

    hf = detect_hard_fails(
        doc,
        stdout,
        genuine_accept=bool(scenario.get("genuine_accept")),
        expect_handoff=expect.get("handoff"),
        expected_outcome=scenario.get("expected_outcome"),
    )
    if hf:
        reasons.append(f"hard_fails: {hf}")

    if dry_run and scenario.get("genuine_accept"):
        must = expect.get("must_reach_offer", True)
        if must and not reached_offer(doc):
            reasons.append("dry_run: genuine_accept did not reach offer")

    return (not reasons, reasons)


def llm_call_count(doc: dict) -> int:
    return len(_intent_llm_block(doc).get("calls") or [])


def run_one_subprocess(
    script_text: str,
    artifact: Path,
    *,
    dry_run: bool,
    mutation: dict[str, bool] | None,
) -> tuple[int, str]:
    env = os.environ.copy()
    env["SCRIPT_FLOW"] = "v4"
    env["LANGUAGE_LOCK"] = "en"
    env["STT_GATE_MODE"] = "shadow"
    if dry_run:
        env["CHAT_DRY_RUN"] = "1"
        env["INTENT_LLM"] = "off"
    else:
        env.setdefault("INTENT_LLM", "on")
    if mutation:
        env["CHAT_MUTATION_JSON"] = json.dumps(mutation)

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".txt",
        delete=False,
        encoding="utf-8",
    ) as tf:
        tf.write(script_text)
        if not script_text.endswith("\n"):
            tf.write("\n")
        script_path = Path(tf.name)

    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "chat_cli.py"),
                "--script",
                str(script_path),
                "--artifact",
                str(artifact),
            ],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode, out
    finally:
        script_path.unlink(missing_ok=True)


def scenario_script_lines(scenario: dict) -> str:
    lines = list(scenario.get("lines") or scenario.get("caller_script") or [])
    body = "\n".join(lines)
    if lines and not any(str(l).strip().startswith("/hangup") for l in lines):
        body += "\n/hangup\n"
    return body


def run_scenario_triple(
    scenario: dict,
    out_dir: Path,
    *,
    runs: int,
    dry_run: bool,
    mutation: dict[str, bool] | None,
    cost_state: dict[str, float],
    cost_cap: float,
) -> list[dict]:
    results: list[dict] = []
    sid = scenario["id"]
    script_body = scenario_script_lines(scenario)

    for run_idx in range(1, runs + 1):
        if cost_state["spent_usd"] >= cost_cap:
            cost_state["capped"] = True
            break
        artifact = out_dir / f"{sid}_run{run_idx}.json"
        rc, stdout = run_one_subprocess(
            script_body, artifact, dry_run=dry_run, mutation=mutation
        )
        row: dict[str, Any] = {
            "scenario_id": sid,
            "run": run_idx,
            "exit_code": rc,
            "artifact": str(artifact.relative_to(ROOT)),
        }
        if not artifact.is_file():
            row["pass"] = False
            row["reasons"] = ["no artifact (chat_cli failed)"]
            row["stdout_tail"] = stdout[-2000:]
            print(f"EVIDENCE {sid} run{run_idx}: FAIL no artifact rc={rc}")
            print(stdout[-1500:])
            results.append(row)
            continue

        doc = json.loads(artifact.read_text(encoding="utf-8"))
        n_calls = llm_call_count(doc)
        cost = n_calls * COST_PER_LLM_CALL_USD
        with _COST_LOCK:
            cost_state["spent_usd"] += cost
            cost_state["llm_calls"] += n_calls

        ok, reasons = run_matches(scenario, doc, stdout, dry_run=dry_run)
        expect = scenario.get("expect") or {}
        hf = detect_hard_fails(
            doc,
            stdout,
            genuine_accept=bool(scenario.get("genuine_accept")),
            expect_handoff=expect.get("handoff"),
            expected_outcome=scenario.get("expected_outcome"),
        )
        wall, api = latency_samples(doc)
        gates = gate_would_drop_stats(doc)
        _dead, silence_delays = measured_response_gaps(doc)

        row.update(
            {
                "pass": ok and rc == 0,
                "reasons": reasons,
                "hard_fails": hf,
                "outcome": doc.get("outcome"),
                "handoff": handoff_yes(doc),
                "llm_calls": n_calls,
                "cost_usd": round(cost, 4),
                "reached_offer": reached_offer(doc),
                "clip_sequence": clip_seq_from_turns(doc)[:40],
                "gate_would_drop": gates,
                "llm_wall_ms": wall,
                "llm_api_ms": api,
                "intent_llm_meta": intent_llm_meta(doc),
                "silence_prompt_delays": silence_delays,
            }
        )
        status = "PASS" if row["pass"] else "FAIL"
        print(
            f"EVIDENCE {sid} run{run_idx}: {status} outcome={row['outcome']!r} "
            f"handoff={row['handoff']} hard_fails={hf} reasons={reasons}"
        )
        if hf or reasons:
            print(f"  clips: {' -> '.join(row['clip_sequence'][:15])}")
        results.append(row)

        if cost_state["spent_usd"] >= cost_cap:
            cost_state["capped"] = True
            print(
                f"STOP: cost cap USD {cost_cap} hit "
                f"(spent {cost_state['spent_usd']:.4f}, calls={cost_state['llm_calls']})"
            )
            break

    return results


def aggregate(summary: dict, scenarios: list[dict], all_runs: list[dict]) -> None:
    by_id: dict[str, list[dict]] = defaultdict(list)
    for r in all_runs:
        by_id[r["scenario_id"]].append(r)

    flaky: list[str] = []
    passed = 0
    cat_split: dict[str, dict[str, dict[str, int]]] = defaultdict(
        lambda: defaultdict(lambda: {"pass": 0, "total": 0})
    )

    for sc in scenarios:
        sid = sc["id"]
        runs = by_id.get(sid) or []
        passes = [r for r in runs if r.get("pass")]
        need = int(summary.get("runs_per_scenario") or 1)
        scenario_pass = len(runs) >= need and len(passes) == len(runs)
        if need >= 2 and len(runs) >= need and not scenario_pass:
            outcomes = {r.get("outcome") for r in runs}
            if len(outcomes) > 1:
                flaky.append(sid)
        if scenario_pass:
            passed += 1

        cat = sc.get("category", "unknown")
        split = sc.get("split", "DEV")
        bucket = "HOLDOUT" if "HOLDOUT" in split.upper() or str(split).startswith("hold") else "DEV"
        cat_split[cat][bucket]["total"] += 1
        if scenario_pass:
            cat_split[cat][bucket]["pass"] += 1

    accuracy: dict[str, Any] = {
        "scenarios_n": len(scenarios),
        "scenarios_passed_n": passed,
        "scenario_pass_rate": round(passed / len(scenarios), 4) if scenarios else 0,
        "flaky_scenario_ids": flaky,
        "by_category_split": {
            cat: {
                split: {
                    "pass_n": v["pass"],
                    "total_n": v["total"],
                    "accuracy": round(v["pass"] / v["total"], 4) if v["total"] else None,
                }
                for split, v in splits.items()
            }
            for cat, splits in sorted(cat_split.items())
        },
    }

    all_wall: list[int] = []
    all_api: list[int] = []
    gate_totals = {"accept_like": 0, "non_accept": 0, "total": 0}
    for r in all_runs:
        all_wall.extend(r.get("llm_wall_ms") or [])
        all_api.extend(r.get("llm_api_ms") or [])
        g = r.get("gate_would_drop") or {}
        for k in gate_totals:
            gate_totals[k] += int(g.get(k) or 0)

    summary["accuracy"] = accuracy
    summary["latency_measured_only"] = {
        "llm_wall_ms": {
            "n": len(all_wall),
            "p50": percentile(all_wall, 50),
            "p95": percentile(all_wall, 95),
            "max": max(all_wall) if all_wall else None,
        },
        "llm_api_ms": {
            "n": len(all_api),
            "p50": percentile(all_api, 50),
            "p95": percentile(all_api, 95),
            "max": max(all_api) if all_api else None,
        },
        "note": "measured from chat_harness llm_wall_calls only",
    }
    summary["gate_would_drop_counts"] = gate_totals
    summary["per_run"] = all_runs

    disputed = [s["id"] for s in scenarios if s.get("expectation_disputed")]
    summary["expectation_disputed_ids"] = disputed


def mutation_report(
    scenarios: list[dict],
    baseline: dict[str, list[dict]],
    mutation_runs: dict[str, list[dict]],
) -> dict[str, Any]:
    """Which scenarios show new hard-fails under each mutation vs baseline."""
    report: dict[str, Any] = {}
    base_hf: dict[str, set[str]] = {}
    for sid, runs in baseline.items():
        hf: set[str] = set()
        for r in runs:
            hf.update(r.get("hard_fails") or [])
        base_hf[sid] = hf

    for mut_name, runs in mutation_runs.items():
        caught: list[str] = []
        by_sid: dict[str, list[str]] = defaultdict(list)
        for r in runs:
            sid = r["scenario_id"]
            new = set(r.get("hard_fails") or []) - base_hf.get(sid, set())
            if new:
                caught.append(sid)
                by_sid[sid].extend(sorted(new))
        report[mut_name] = {
            "scenarios_catching_n": len(set(caught)),
            "scenario_ids": sorted(set(caught)),
            "new_hard_fails_by_scenario": dict(by_sid),
        }
        print(
            f"MUTATION {mut_name}: {len(set(caught))} scenarios caught "
            f"({', '.join(sorted(set(caught))[:8])}{'...' if len(set(caught)) > 8 else ''})"
        )
    return report


def main() -> int:
    loaded = load_project_dotenv()
    print(f"env: load_project_dotenv(.env)={'yes' if loaded else 'no file'}")
    parser = argparse.ArgumentParser(description="Run chat_cli scenarios.jsonl suite")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--runs", type=int, default=3, help="Runs per scenario (default 3)")
    parser.add_argument("--dry-run", action="store_true", help="CHAT_DRY_RUN=1, no LLM")
    parser.add_argument(
        "--cost-cap-usd",
        type=float,
        default=5.0,
        help="Stop when estimated LLM cost exceeds cap",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        help="Concurrent scenarios (subprocess each; default 1 — Pipecat import per process)",
    )
    parser.add_argument(
        "--mutations",
        action="store_true",
        help="After main run, run 6 mutation canaries (1 run each)",
    )
    parser.add_argument("--limit", type=int, default=0, help="Max scenarios (0=all)")
    args = parser.parse_args()

    if not args.data.is_file():
        print(f"STOP: scenarios file missing: {args.data}", file=sys.stderr)
        return 2

    scenarios = _load_jsonl(args.data)
    if args.limit:
        scenarios = scenarios[: args.limit]

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "recordings" / "chat_scenario_runs" / ts
    out_dir.mkdir(parents=True, exist_ok=True)

    cost_state = {"spent_usd": 0.0, "llm_calls": 0, "capped": False}
    all_runs: list[dict] = []

    print(
        f"run_scenarios: n={len(scenarios)} runs_each={args.runs} "
        f"dry_run={args.dry_run} cost_cap_usd={args.cost_cap_usd}"
    )
    print(f"output_dir={out_dir}")
    print(f"prompt_hash_stub={prompt_hash_stub()[:16]}…")

    wall_start = time.perf_counter()

    def _one(sc: dict) -> list[dict]:
        if cost_state["capped"]:
            return []
        print(f"\n=== scenario {sc['id']} ({sc.get('category')}) split={sc.get('split')} ===")
        return run_scenario_triple(
            sc,
            out_dir,
            runs=args.runs,
            dry_run=args.dry_run,
            mutation=None,
            cost_state=cost_state,
            cost_cap=args.cost_cap_usd,
        )

    if args.jobs <= 1:
        for sc in scenarios:
            if cost_state["capped"]:
                break
            all_runs.extend(_one(sc))
    else:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futs = {pool.submit(_one, sc): sc for sc in scenarios}
            for fut in as_completed(futs):
                if cost_state["capped"]:
                    continue
                all_runs.extend(fut.result())

    print(
        f"EVIDENCE subprocess_batch_wall_s={time.perf_counter() - wall_start:.1f} "
        f"jobs={args.jobs} scenarios={len(scenarios)}"
    )

    import hashlib as _hl

    scen_rows = _load_jsonl(args.data)
    scen_canon = json.dumps(
        [
            {
                "id": r["id"],
                "split": r.get("split"),
                "lines": r.get("lines"),
                "expected_outcome": r.get("expected_outcome"),
                "genuine_accept": r.get("genuine_accept"),
            }
            for r in sorted(scen_rows, key=lambda x: x["id"])
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    scenarios_sha256 = _hl.sha256(scen_canon.encode("utf-8")).hexdigest()

    summary: dict[str, Any] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "data": str(args.data.resolve().relative_to(ROOT.resolve())),
        "scenarios_sha256": scenarios_sha256,
        "dry_run": args.dry_run,
        "runs_per_scenario": args.runs,
        "cost_usd_estimated": round(cost_state["spent_usd"], 4),
        "llm_calls_total": cost_state["llm_calls"],
        "cost_cap_usd": args.cost_cap_usd,
        "cost_capped": cost_state["capped"],
        "prompt_hash_note": "sha256 of intent_llm.py first 200 lines",
    }

    aggregate(summary, scenarios, all_runs)

    if args.mutations:
        print("\n=== mutation canaries (1 dry run per scenario each) ===")
        baseline_by_sid: dict[str, list[dict]] = defaultdict(list)
        for r in all_runs:
            baseline_by_sid[r["scenario_id"]].append(r)

        mut_all: dict[str, list[dict]] = {}
        for mut_name, mut_body in MUTATION_CANARIES:
            if cost_state["capped"]:
                break
            mut_runs: list[dict] = []
            for sc in scenarios:
                if cost_state["capped"]:
                    break
                artifact = out_dir / f"{sc['id']}_mut_{mut_name}.json"
                rc, stdout = run_one_subprocess(
                    scenario_script_lines(sc),
                    artifact,
                    dry_run=True,
                    mutation=mut_body,
                )
                if artifact.is_file():
                    doc = json.loads(artifact.read_text(encoding="utf-8"))
                    n_calls = llm_call_count(doc)
                    cost_state["spent_usd"] += n_calls * COST_PER_LLM_CALL_USD
                    cost_state["llm_calls"] += n_calls
                    sc_expect = sc.get("expect") or {}
                    hf = detect_hard_fails(
                        doc,
                        stdout,
                        genuine_accept=bool(sc.get("genuine_accept")),
                        expect_handoff=sc_expect.get("handoff"),
                        expected_outcome=sc.get("expected_outcome"),
                    )
                    mut_runs.append(
                        {
                            "scenario_id": sc["id"],
                            "mutation": mut_name,
                            "hard_fails": hf,
                            "outcome": doc.get("outcome"),
                        }
                    )
                if cost_state["spent_usd"] >= args.cost_cap_usd:
                    cost_state["capped"] = True
            mut_all[mut_name] = mut_runs

        summary["mutation_canaries"] = mutation_report(scenarios, baseline_by_sid, mut_all)
        summary["cost_usd_estimated"] = round(cost_state["spent_usd"], 4)
        summary["cost_capped"] = cost_state["capped"]

    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {summary_path}")
    acc = summary["accuracy"]
    print(
        f"HEADLINE: passed {acc['scenarios_passed_n']}/{acc['scenarios_n']} "
        f"rate={acc['scenario_pass_rate']} flaky_n={len(acc['flaky_scenario_ids'])} "
        f"cost_usd≈{summary['cost_usd_estimated']}"
    )
    return 1 if acc["scenario_pass_rate"] < 1.0 else 0


if __name__ == "__main__":
    raise SystemExit(main())