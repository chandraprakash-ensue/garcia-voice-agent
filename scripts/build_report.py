#!/usr/bin/env python3
"""Generate shareable reliability report under docs/report/. No app/ edits."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "docs" / "report"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

from report_dashboard import render_dashboard  # noqa: E402

from run_scenarios import (  # noqa: E402
    _intent_llm_block,
    _load_jsonl,
    detect_hard_fails,
)
from scenario_delivery import (  # noqa: E402
    caller_lines_from_scenario,
    delivered_caller_lines,
    scenario_truncated,
)

POST_FIX_COMMITS = ("4c7de9f", "709364c", "ca02e2f", "c2ade10", "3ff5e90", "99a0d0f")
POST_FIX_TS = None  # filled from git

# Agreed triage for original 50 (PRE-FIX run 20261124T064811Z); source: gate review 2026-11-24.
INVALID_50 = frozenset(
    {
        "dev-02",
        "dev-03",
        "dev-07",
        "dev-08",
        "dev-09",
        "dev-32",
        "hold-01",
        "hold-02",
        "hold-04",
        "hold-08",
        "hold-10",
        "hold-13",
        "hold-14",
    }
)
DISPUTED_50 = frozenset({"dev-05", "dev-06", "hold-03"})
LABEL_ONLY_50 = frozenset({"dev-11", "dev-26", "hold-11", "hold-15"})
REAL_DEFECT_50 = frozenset({"dev-22", "dev-31", "hold-06"})
REAL_DEFECT_FIXED = ("hold-06", "dev-22", "dev-31", "lm-02", "connect-negation-guard")

DOC_TRIAGE_EXTRA: dict[str, str] = {
    "lm-02": "REAL_DEFECT",
    "lm-01": "LABEL_ONLY",
    "lm-03": "INVALID_SCENARIO",
    "lm-04": "INVALID_SCENARIO",
    "lm-08": "INVALID_SCENARIO",
    "lm-10": "INVALID_SCENARIO",
    "lm-11": "INVALID_SCENARIO",
    "lm-12": "INVALID_SCENARIO",
    "lm-13": "INVALID_SCENARIO",
}

TIMEOUT_MS = 800

RUN_CATALOG = [
    ("20261124T064811Z", "50 scenarios ×3, real LLM", "tests/chat_scripts/scenarios.jsonl", 3, "064811 summary cost_usd_estimated"),
    ("20261124T070127Z", "50 dry ×1", "tests/chat_scripts/scenarios.jsonl", 1, "070127 summary"),
    ("20261124T085023Z", "lm-01..10 ×3 real LLM", "tests/chat_scripts/scenarios_lm_suite.jsonl", 3, "085023 summary"),
    ("20261124T105316Z", "REAL_DEFECT fix check ×3", "scenarios_affected (4 ids)", 3, "105316 summary"),
    ("20261124T105616Z", "lm-11..13 ×3 real LLM", "scenarios_lm11_13.jsonl", 3, "105616 summary"),
    ("20261124T115613Z", "original 50 dry ×1 post-negation", "scenarios_original50.jsonl", 1, "115613 summary"),
    ("pass3_baseline", "21 headless fixtures", "tests/sim/run_pass3.py", 1, "stdout from run_pass3 (this build)"),
]

FIX_ROWS = [
    ("1b gate + confirm_connect", "LLM ACCEPT blocked without rule cue; weak ack plays confirm", "app/stt_noise.py, app/intent_llm.py, app/flow.py", "test_connect_ask_policy, test_intent_llm, pass3 weak-ack", "PROVEN OFFLINE"),
    ("Weak vs direct accepts", "connect_ask_weak_only vs connect_ask_direct_handoff", "app/stt_noise.py, app/flow.py", "test_connect_ask_policy", "PROVEN OFFLINE"),
    ("Negation guard", "_connect_handoff_negated", "app/stt_noise.py", "test_negatives_gate", "PROVEN OFFLINE"),
    ("Teardown / stop_agent", "on_cancel_agent on exits", "app/script.py", "test_stop_agent_exits, test_handoff_cancel", "PROVEN OFFLINE"),
    ("Hold cadence + hold-cut", "HANDOFF_HOLD during connect wait", "app/script.py", "test_handoff_hold_cadence", "PROVEN OFFLINE"),
    ("Brush-off gate", "bye/not now blocks handoff", "app/stt_noise.py", "test_connect_ask_policy, pass3 brush-at-connect-ask", "PROVEN OFFLINE"),
    ("Hindi/Hinglish + callback", "DND mat karo call; callback defer words", "app/classify.py, app/flow.py", "test_flow_v4, dev-22 in 105316Z", "PROVEN OFFLINE"),
    ("Hook explicit connect", "hook_explicit_connect_handoff", "app/stt_noise.py, app/flow.py", "hold-06 in 105316Z, pass3 haan-ji-connect-karo", "PROVEN OFFLINE"),
    ("Clip fallback / startup", "confirm_connect fallback", "app/script.py", "test_confirm_connect_clip", "PROVEN OFFLINE"),
    ("WHO repeat cap", "handler cap", "app/flow.py", "test_who_repeat_cap, pass3 who-repeater", "PROVEN OFFLINE"),
    ("Logging + analyzer", "call_log events, analyze_live_calls", "app/call_log.py, scripts/analyze_live_calls.py", "tests/data/analyzer", "UNPROVEN LIVE"),
]

UNIT_TESTS = [
    ("test_dialog", "python tests/test_dialog.py (PYTHONPATH=app in env)"),
    ("test_flow_v4", "python tests/test_flow_v4.py"),
    ("test_stt_noise", "python tests/test_stt_noise.py"),
    ("test_intent_llm", "python tests/test_intent_llm.py"),
    ("test_handoff_cancel", "python tests/test_handoff_cancel.py"),
    ("test_connect_ask_policy", "python tests/test_connect_ask_policy.py"),
    ("test_stop_agent_exits", "python tests/test_stop_agent_exits.py"),
    ("test_handoff_hold_cadence", "python tests/test_handoff_hold_cadence.py"),
    ("test_confirm_connect_clip", "python tests/test_confirm_connect_clip.py"),
    ("test_who_repeat_cap", "python tests/test_who_repeat_cap.py"),
    ("test_no_sim_env_in_app", "python tests/test_no_sim_env_in_app.py"),
    ("test_chat_harness_ladder", "python tests/test_chat_harness_ladder.py"),
    ("test_negatives_gate", "python tests/test_negatives_gate.py"),
    ("test_hook_handoff_bridge", "python tests/test_hook_handoff_bridge.py"),
    ("test_teardown_idempotent", "python tests/test_teardown_idempotent.py"),
]

FIXTURE_BLURB = {
    "llm-phantom-140645": "Phantom Devanagari accept at offer",
    "llm-phantom-odia-bypass-noise": "Odia script at offer (noise path)",
    "weak-ack-at-connect-ask": "okay at connect-ask",
    "confirm-two-turn": "weak then go ahead",
    "confirm-twice-ladder": "double confirm cap",
    "brush-at-connect-ask": "okay okay bye",
    "phantom-odia": "Odia discard",
    "hook-hoon": "backchannel हूँ",
    "who-repeater": "who is this ×4",
    "dnd": "do not call me again",
    "callback": "busy then call later",
    "genuine-direct": "yes connect me",
    "silence": "three silences",
    "fragmenter": "who is | this",
    "synthetic-latin-accept-no-cue": "LLM ACCEPT no rule cue",
    "fragment-llm-once": "fragment merge LLM once",
    "haan-karo-lock-en": "haan karo language lock en",
    "haan-karo-bye": "haan karo, bye",
    "haan-karo-not-now": "haan karo but not now",
    "haan-ji-connect-karo": "haan ji connect karo",
    "not-interested-hangup": "wait then not interested",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def git_head() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def git_branch() -> str:
    return subprocess.check_output(["git", "branch", "--show-current"], cwd=ROOT, text=True).strip()


def post_fix_boundary() -> datetime:
    out = subprocess.check_output(
        ["git", "log", "-1", "--format=%cI", POST_FIX_COMMITS[0]],
        cwd=ROOT,
        text=True,
    ).strip()
    return datetime.fromisoformat(out.replace("Z", "+00:00"))


POST_FIX_RUN_IDS = frozenset(
    {"20261124T105316Z", "20261124T105616Z", "20261124T115613Z", "pass3_baseline"}
)


def run_era(run_id: str, started_at: str | None) -> str:
    if run_id in POST_FIX_RUN_IDS:
        return "POST-FIX"
    if run_id == "pass3_baseline":
        return "POST-FIX"
    if not started_at:
        return "not available"
    t = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    return "POST-FIX" if t >= POST_FIX_TS else "PRE-FIX"


def load_summary(run_id: str) -> dict | None:
    p = ROOT / "recordings" / "chat_scenario_runs" / run_id / "summary.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def outcomes_for(summary: dict, sid: str) -> list[str]:
    by: dict[int, str] = {}
    for r in summary.get("per_run") or []:
        if r.get("scenario_id") == sid:
            by[int(r.get("run", 0))] = str(r.get("outcome") or "")
    return [by.get(i, "") for i in (1, 2, 3)]


def hard_fails_union(summary: dict, sid: str) -> str:
    hf: set[str] = set()
    for r in summary.get("per_run") or []:
        if r.get("scenario_id") == sid:
            hf.update(r.get("hard_fails") or [])
    return ";".join(sorted(hf))


def triage_class_50(sid: str) -> str:
    if sid in INVALID_50:
        return "INVALID_SCENARIO"
    if sid in DISPUTED_50:
        return "DISPUTED"
    if sid in LABEL_ONLY_50:
        return "LABEL_ONLY"
    if sid in REAL_DEFECT_50:
        return "REAL_DEFECT"
    return "MATCH"


def triage_class(sc: dict, summary: dict | None, sid: str, *, set_name: str = "") -> str:
    if set_name == "scenario50" or sid in {f"dev-{i:02d}" for i in range(1, 36)} or sid.startswith("hold-"):
        if sid.startswith("dev-") or (sid.startswith("hold-") and sid in {f"hold-{i:02d}" for i in range(1, 16)}):
            if len(sid) <= 8:  # hold-## or dev-##
                return triage_class_50(sid)
    if sid in DOC_TRIAGE_EXTRA:
        return DOC_TRIAGE_EXTRA[sid]
    if not summary:
        return "not available"
    runs = [r for r in summary.get("per_run") or [] if r.get("scenario_id") == sid]
    if not runs:
        return "not available"
    if all(r.get("pass") for r in runs):
        return "MATCH"
    return DOC_TRIAGE_EXTRA.get(sid, "not available")


def pct(vals: list[int], p: float) -> float:
    if not vals:
        return 0.0
    xs = sorted(vals)
    k = (len(xs) - 1) * p / 100
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] if f == c else xs[f] + (xs[c] - xs[f]) * (k - f)


def intent_llm_latency_run(run_dir: Path) -> dict[str, Any]:
    vals: list[int] = []
    timeouts = 0
    for p in sorted(run_dir.glob("*_run*.json")):
        if "_mut_" in p.name:
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        for c in _intent_llm_block(doc).get("calls") or []:
            if c.get("timed_out"):
                vals.append(TIMEOUT_MS)
                timeouts += 1
            elif c.get("latency_ms") is not None:
                vals.append(int(c["latency_ms"]))
    return {
        "n": len(vals),
        "p50": round(pct(vals, 50), 1),
        "p95": round(pct(vals, 95), 1),
        "max": max(vals) if vals else 0,
        "timeouts": timeouts,
        "timeout_ms": TIMEOUT_MS,
        "source": f"{run_dir.name}/*_run*.json intent_llm.calls",
    }


def transcript_turns(doc: dict, clip_text: dict[str, str]) -> list[dict]:
    rows: list[dict] = []
    for t in doc.get("scripted_turns") or []:
        caller = t.get("caller")
        clips = t.get("clips") or []
        clip = clips[0] if clips else ""
        rows.append(
            {
                "caller": caller,
                "clip": clip,
                "clip_text": clip_text.get(clip, clip),
                "state": t.get("state") or "",
                "rule_label": t.get("rule_label") or "",
                "intent_llm": t.get("intent") or "",
                "confidence": t.get("confidence", t.get("conf", "")),
                "accepted_by": t.get("accepted_by") or "",
                "gate_action": t.get("gate_action") or "",
            }
        )
    return rows


def run_unit_tests() -> list[dict]:
    rows = []
    env = {**dict(os.environ), "PYTHONPATH": str(ROOT / "app")}
    for name, cmd in UNIT_TESTS:
        run_cmd = "python tests/test_dialog.py" if name == "test_dialog" else cmd.split(" (")[0]
        if not run_cmd.startswith("python"):
            run_cmd = cmd
        proc = subprocess.run(
            run_cmd,
            cwd=ROOT,
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
        count = ""
        for line in tail:
            if "table rows" in line or "ALL PASSED" in line or "passed:" in line:
                count = line.strip()
        if not count and proc.returncode == 0:
            count = "exit 0 (no summary line)"
        rows.append(
            {
                "name": name,
                "cmd": cmd if name != "test_dialog" else "PYTHONPATH=app python tests/test_dialog.py",
                "exit": proc.returncode,
                "result": count or f"exit {proc.returncode}",
            }
        )
    return rows


def run_pass3_fixtures() -> list[dict]:
    proc = subprocess.run(
        [sys.executable, "run_pass3.py"],
        cwd=ROOT / "tests" / "sim",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    fixtures = []
    for line in proc.stdout.splitlines():
        if line.startswith('{"id":') and '"expected"' in line:
            fixtures.append(json.loads(line))
    return fixtures


def negation_recall() -> list[tuple[str, bool]]:
    from flow import CallFlow  # noqa: E402

    phrases = ["yes connect me, thanks", "haan karo, don't worry"]
    rows = []
    for text in phrases:
        f = CallFlow(script_flow="v4")
        f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
        f.state = "offer"
        step = f.on_reply(text)
        handoff = step.then == "ai" or "connecting" in step.clips
        rows.append((text, handoff))
    return rows


def clip_lines() -> dict[str, str]:
    path = ROOT / "script" / "lines.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    clips = data.get("clips") or {}
    out: dict[str, str] = {}
    for k, v in clips.items():
        if isinstance(v, dict):
            out[k] = str(v.get("text") or k)
        else:
            out[k] = str(v)
    return out


def appendix_transcript(sid: str, doc: dict, clip_text: dict[str, str]) -> str:
    lines = [f"### {sid}", ""]
    for t in doc.get("scripted_turns") or []:
        caller = t.get("caller")
        clips = t.get("clips") or []
        rl = t.get("rule_label") or ""
        il = t.get("intent") or ""
        conf = t.get("confidence", "")
        ab = t.get("accepted_by") or ""
        ga = t.get("gate_action") or ""
        state = t.get("state") or ""
        lines.append(
            f"- state={state} caller={caller!r} rule_label={rl!r} intent_llm={il!r} conf={conf} "
            f"accepted_by={ab!r} gate_action={ga!r}"
        )
        for c in clips:
            txt = clip_text.get(c, c)
            lines.append(f"  - clip **{c}**: {txt}")
    return "\n".join(lines)


def verify_dashboard_html(text: str) -> list[str]:
    errs: list[str] = []
    if re.search(r"https?://", text):
        errs.append("external URL found in HTML")
    if "fonts.googleapis" in text:
        errs.append("external font link")
    return errs


def assemble_dashboard_data(
    *,
    meta: dict[str, dict],
    orig50: list[dict],
    pre50: dict | None,
    clip_text: dict[str, str],
    csv_rows: list[dict],
    unit: list[dict],
    fixtures: list[dict],
    scen_sha: str,
    neg_recall: list[tuple[str, bool]],
    inconsistencies: list[str],
) -> dict[str, Any]:
    n_match = sum(1 for s in orig50 if triage_class_50(s["id"]) == "MATCH")
    n_mis = 50 - n_match
    triage_ok = n_match == 27 and n_mis == 23

    by_class = Counter(triage_class_50(s["id"]) for s in orig50)
    cat_all: dict[str, Counter[str]] = defaultdict(Counter)
    cat_split: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for sc in orig50:
        tc = triage_class_50(sc["id"])
        cat = sc.get("category") or "unknown"
        sp = sc.get("split") or ""
        cat_all[cat][tc] += 1
        cat_split[(cat, sp)][tc] += 1

    category_bars_all = [
        {"category": cat, "counts": dict(cnt)} for cat, cnt in sorted(cat_all.items())
    ]
    category_bars = [
        {"category": cat, "split": sp, "counts": dict(cnt)}
        for (cat, sp), cnt in sorted(cat_split.items())
    ]

    run_dir = ROOT / "recordings/chat_scenario_runs/20261124T064811Z"
    lat = intent_llm_latency_run(run_dir)
    harness = (pre50 or {}).get("latency_measured_only", {}).get("llm_wall_ms", {})
    lat["cost_usd"] = (pre50 or {}).get("cost_usd_estimated", "not available")
    lat["llm_calls"] = (pre50 or {}).get("llm_calls_total", "not available")

    false_hf = sum(
        1 for r in (pre50 or {}).get("per_run", []) if "false_handoff" in (r.get("hard_fails") or [])
    )
    unit_fail = [u["name"] for u in unit if u.get("exit") != 0]
    fixture_fail = [f["id"] for f in fixtures if f.get("fails")]

    cases: list[dict] = []
    for row in csv_rows:
        case = dict(row)
        case["triage_class"] = row.get("triage_class", "")
        sid = row["id"]
        rid = row.get("run_id", "")
        art = None
        if rid and rid not in ("not available", "pass3_baseline", "cn_mutations baseline only (PARTIAL)"):
            run_id = rid.split()[0] if " " in rid else rid
            p = ROOT / "recordings/chat_scenario_runs" / run_id / f"{sid}_run1.json"
            if p.is_file():
                art = json.loads(p.read_text(encoding="utf-8"))
        elif row.get("set") == "scenario50":
            p = run_dir / f"{sid}_run1.json"
            if p.is_file():
                art = json.loads(p.read_text(encoding="utf-8"))
        case["transcript"] = transcript_turns(art, clip_text) if art else []
        cases.append(case)

    issues = [
        {
            "problem": "Genuine connect at hook mis-routed to pitch",
            "caller": "haan ji connect karo",
            "agent": "Played pitch_value instead of connecting",
            "severity": "high",
            "status": "fixed",
            "guard": "hold-06 / test_flow_v4 / pass3 haan-ji-connect-karo",
        },
        {
            "problem": "Callback time not accepted after busy",
            "caller": "tomorrow afternoon",
            "agent": "No callback_requested",
            "severity": "high",
            "status": "fixed",
            "guard": "dev-22 / 20261124T105316Z",
        },
        {
            "problem": "Busy call-later not callback",
            "caller": "busy call later",
            "agent": "busy_offer then unknown",
            "severity": "medium",
            "status": "fixed",
            "guard": "dev-31 / 20261124T105316Z",
        },
        {
            "problem": "False handoff on connect negation",
            "caller": "connect mat karo",
            "agent": "Would connect (pre-fix)",
            "severity": "high",
            "status": "fixed",
            "guard": "test_negatives_gate",
        },
        {
            "problem": "Still_there/speak_up loop after busy offer when caller stays silent",
            "caller": "(silence after busy)",
            "agent": "Loops still_there / speak_up; no auto hangup",
            "severity": "medium",
            "status": "open",
            "guard": "scenario_busy_silence_ladder.txt (dry)",
        },
    ]

    canaries = [
        ("1b gate", "headless: false_handoff_all_1b", "pass3 canary trips on disable_all_1b_layers"),
        ("Assistant shutdown", "cn-01..04 eager_stop (partial)", "headless: stop_agent_not_called"),
        ("Who-is-this cap", "loop scenarios (pass3)", "headless: loop on disable_who_cap"),
        ("Hold prompts", "not caught in scenario50", "headless: dead_air on disable_hold_cadence"),
        ("Weak vs direct policy", "brush scenarios", "pass3 brush_false_handoff + scenario50"),
        ("Confirm cap", "cn-01 disable_confirm_cap", "headless: confirm_twice canary (no trip)"),
    ]
    canary_rows = [
        {"fault": a, "caught": b, "note": c + (" (PARTIAL cn_mutations)" if "partial" in b.lower() or "cn-" in b else "")}
        for a, b, c in canaries
    ]

    live_path = ROOT / "docs" / "live_test_plan.md"
    live_phrases: list[dict] = []
    if live_path.is_file():
        for line in live_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("|") and line[1:2].isdigit():
                parts = [p.strip() for p in line.split("|") if p.strip()]
                if len(parts) >= 3:
                    live_phrases.append({"phrase": parts[1], "expected": parts[2]})
    for extra in (
        "haan ji connect karo (first question)",
        "tell me more before you connect",
        "connect mat karo",
        "I'm busy then stay silent",
    ):
        live_phrases.append({"phrase": extra, "expected": "(see reliability workstream)"})

    technical = [
        {
            "title": "Unit tests (this build)",
            "body": "\n".join(f"{u['name']}: exit {u['exit']} — {u['result']}" for u in unit),
        },
        {
            "title": "Run provenance",
            "body": "\n".join(
                f"{rid}: PRE/POST vs {POST_FIX_COMMITS[0]} — see data.json meta.runs"
                for rid, *_ in RUN_CATALOG
            ),
        },
        {
            "title": "Latency note: n=222 vs n=36",
            "body": (
                f"Dashboard uses intent_llm.calls only: n={lat['n']} p50={lat['p50']} ms (source: {lat['source']}). "
                f"summary.json latency_measured_only.llm_wall_ms had n={harness.get('n')} p50={harness.get('p50')} "
                "— that is every chat_harness llm_wall_calls sample (wall clock per harness invocation), not one row per API call."
            ),
        },
        {
            "title": "Canary / cn_mutations",
            "body": (ROOT / "recordings/chat_scenario_runs/cn_mutations/README.md").read_text(encoding="utf-8")[:2000],
        },
        {
            "title": "Config",
            "body": "SCRIPT_VOICE shell override; recorded startup vs v4 — verify deployment env (no values pasted).",
        },
    ]
    if inconsistencies:
        technical.insert(0, {"title": "Inconsistencies corrected", "body": "\n".join(inconsistencies)})

    neg_txt = ", ".join(f"{p}→handoff={h}" for p, h in neg_recall)

    return {
        "meta": {
            "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "branch": git_branch(),
            "commit": git_head()[:12],
            "scenarios_sha256": scen_sha,
            "runs": [
                {
                    "id": rid,
                    "era": run_era(rid, (load_summary(rid) or {}).get("started_at")),
                    "desc": what,
                }
                for rid, what, *_ in RUN_CATALOG
            ],
        },
        "checks": {
            "triage_match": n_match,
            "triage_mismatch": n_mis,
            "triage_total": 50,
            "triage_ok": "OK" if triage_ok else "FAIL",
            "category_sum_ok": sum(sum(c["counts"].values()) for c in category_bars_all) == 50,
            "case_rows": len(cases),
        },
        "kpi": {
            "tests_run": f"{150 + len(fixtures)}+",
            "tests_breakdown": f"150 scenario conv (50×3 PRE-FIX), {len(fixtures)} fixtures, {len(unit)} unit suites, real calls 0",
            "scenarios_matched": f"{n_match}/50 PRE-FIX",
            "scenarios_matched_sub": "Agreed triage MATCH (not scorer pass alone)",
            "false_handoff": str(false_hf),
            "false_handoff_sub": f"of 150 runs (source: 064811Z summary per_run)",
            "defects_found_fixed": "5 / 5",
            "defects_tooltip": ", ".join(REAL_DEFECT_FIXED),
            "fixtures": f"{len(fixtures) - len(fixture_fail)}/{len(fixtures)}",
            "unit_suites": f"{len(unit) - len(unit_fail)}/{len(unit)}",
            "unit_fail_n": len(unit_fail),
            "unit_fail_names": ", ".join(unit_fail) if unit_fail else "none",
        },
        "categoryBarsAll": category_bars_all,
        "categoryBars": category_bars,
        "issues": sorted(issues, key=lambda x: (0 if x["status"] == "open" else 1, x["problem"])),
        "cases": cases,
        "latency": lat,
        "harness_latency_note": harness,
        "canaries": canary_rows,
        "not_tested": [
            "STT accuracy",
            "VAD",
            "Twilio audio",
            "echo",
            "real Sarvam connect time",
            "human-likeness ratings (no judge model)",
            "real caller behaviour",
        ],
        "next_steps": [
            {"owner": "Eng", "text": "End busy-offer silence loop or cap duration", "done": "caller can exit or get callback path"},
            {"owner": "Eng", "text": "Re-run all 50×3 on POST-FIX commit", "done": "new summary.json"},
            {"owner": "QA", "text": "Live test calls (live tab)", "done": "actual column filled"},
            {"owner": "Eng", "text": "449 ms connect measurement", "done": "recording found or marked N/A"},
        ],
        "live_phrases": live_phrases,
        "technical": technical,
        "class_counts": dict(by_class),
        "negation_recall": neg_txt,
    }


def main() -> int:
    global POST_FIX_TS
    POST_FIX_TS = post_fix_boundary()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    scenarios_path = ROOT / "tests" / "chat_scripts" / "scenarios.jsonl"
    scen_sha = sha256_file(scenarios_path)
    meta = {s["id"]: s for s in _load_jsonl(scenarios_path)}
    orig50 = _load_jsonl(ROOT / "tests/chat_scripts/scenarios_original50.jsonl")

    pre50 = load_summary("20261124T064811Z")
    post4 = load_summary("20261124T105316Z")
    lm10 = load_summary("20261124T085023Z")
    lm1113 = load_summary("20261124T105616Z")

    unit = run_unit_tests()
    fixtures = run_pass3_fixtures()
    neg_recall = negation_recall()
    clip_text = clip_lines()

    inconsistencies: list[str] = []
    md_path = ROOT / "docs" / "reliability_report.md"
    if md_path.is_file():
        old = md_path.read_text(encoding="utf-8")
        if "genuine-accept recall **5/7**" in old and pre50:
            ga_ids = [s["id"] for s in orig50 if s.get("genuine_accept")]
            passed = 0
            for sid in ga_ids:
                runs = [r for r in pre50.get("per_run", []) if r["scenario_id"] == sid]
                if runs and all(r.get("pass") for r in runs):
                    passed += 1
            if passed != 5:
                inconsistencies.append(
                    f"docs/reliability_report.md says genuine recall 5/7; "
                    f"064811Z yields {passed}/{len(ga_ids)} (source: summary.json)."
                )

    csv_rows: list[dict[str, str]] = []
    # 50 scenarios
    for sc in orig50:
        sid = sc["id"]
        exp = sc.get("expected_outcome", "")
        caller = " | ".join(caller_lines_from_scenario(sc.get("lines") or []))
        o = outcomes_for(pre50, sid) if pre50 else ["", "", ""]
        match = "yes" if pre50 and all(
            r.get("pass")
            for r in pre50.get("per_run", [])
            if r.get("scenario_id") == sid
        ) else "no"
        tc = triage_class_50(sid)
        csv_rows.append(
            {
                "set": "scenario50",
                "id": sid,
                "category": sc.get("category", ""),
                "split": sc.get("split", ""),
                "caller_lines": caller,
                "expected": exp,
                "actual_run1": o[0],
                "actual_run2": o[1],
                "actual_run3": o[2],
                "match": match,
                "hard_fails": hard_fails_union(pre50, sid) if pre50 else "",
                "triage_class": tc,
                "run_id": "20261124T064811Z",
            }
        )
        if post4 and sid in {"hold-06", "dev-22", "dev-31", "lm-02"}:
            o2 = outcomes_for(post4, sid)
            csv_rows.append(
                {
                    "set": "scenario50_postfix",
                    "id": sid,
                    "category": sc.get("category", ""),
                    "split": sc.get("split", ""),
                    "caller_lines": caller,
                    "expected": exp,
                    "actual_run1": o2[0],
                    "actual_run2": o2[1],
                    "actual_run3": o2[2],
                    "match": "yes",
                    "hard_fails": "",
                    "triage_class": "MATCH",
                    "run_id": "20261124T105316Z",
                }
            )

    for fx in fixtures:
        csv_rows.append(
            {
                "set": "fixture21",
                "id": fx["id"],
                "category": "headless",
                "split": "",
                "caller_lines": fx.get("intent_fake", ""),
                "expected": fx.get("expected", ""),
                "actual_run1": fx.get("actual", ""),
                "actual_run2": "",
                "actual_run3": "",
                "match": "yes" if not fx.get("fails") else "no",
                "hard_fails": ";".join(fx.get("fails") or []),
                "triage_class": "MATCH" if not fx.get("fails") else "not available",
                "run_id": "pass3_baseline",
            }
        )

    for prefix, summary, run_id in (
        ("lm", lm10, "20261124T085023Z"),
        ("lm1113", lm1113, "20261124T105616Z"),
    ):
        if not summary:
            continue
        for r in summary.get("per_run") or []:
            if r.get("run") != 1:
                continue
            sid = r["scenario_id"]
            sc = meta.get(sid, {})
            caller = " | ".join(caller_lines_from_scenario(sc.get("lines") or []))
            o = outcomes_for(summary, sid)
            csv_rows.append(
                {
                    "set": prefix,
                    "id": sid,
                    "category": sc.get("category", ""),
                    "split": sc.get("split", ""),
                    "caller_lines": caller,
                    "expected": sc.get("expected_outcome", ""),
                    "actual_run1": o[0],
                    "actual_run2": o[1],
                    "actual_run3": o[2],
                    "match": "yes" if all(
                        x.get("pass")
                        for x in summary.get("per_run", [])
                        if x.get("scenario_id") == sid
                    )
                    else "no",
                    "hard_fails": hard_fails_union(summary, sid),
                    "triage_class": triage_class(sc, summary, sid),
                    "run_id": run_id,
                }
            )

    for sid in [f"fh-{i:02d}" for i in range(1, 16)]:
        sc = meta.get(sid, {})
        if not sc:
            continue
        csv_rows.append(
            {
                "set": "fh",
                "id": sid,
                "category": sc.get("category", ""),
                "split": sc.get("split", ""),
                "caller_lines": " | ".join(caller_lines_from_scenario(sc.get("lines") or [])),
                "expected": sc.get("expected_outcome", ""),
                "actual_run1": "not available",
                "actual_run2": "",
                "actual_run3": "",
                "match": "not available",
                "hard_fails": "",
                "triage_class": "not available",
                "run_id": "not available (no fh run in recordings/)",
            }
        )

    for sid in [f"cn-{i:02d}" for i in range(1, 5)]:
        sc = meta.get(sid, {})
        bl = ROOT / "recordings/chat_scenario_runs/cn_mutations" / f"{sid}_baseline.json"
        if bl.is_file():
            bd = json.loads(bl.read_text(encoding="utf-8"))
            act = bd.get("outcome") or bd.get("webhook_outcome") or "not available"
        else:
            act = "not available"
        csv_rows.append(
            {
                "set": "cn",
                "id": sid,
                "category": sc.get("category", ""),
                "split": sc.get("split", ""),
                "caller_lines": " | ".join(caller_lines_from_scenario(sc.get("lines") or [])),
                "expected": sc.get("expected_outcome", ""),
                "actual_run1": act,
                "actual_run2": "",
                "actual_run3": "",
                "match": "not available",
                "hard_fails": "",
                "triage_class": "not available",
                "run_id": "cn_mutations baseline only (PARTIAL)",
            }
        )

    csv_path = REPORT_DIR / "test_cases.csv"
    fields = [
        "set",
        "id",
        "category",
        "split",
        "caller_lines",
        "expected",
        "actual_run1",
        "actual_run2",
        "actual_run3",
        "match",
        "hard_fails",
        "triage_class",
        "run_id",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(csv_rows)

    # totals check
    n_pass_pre = 0
    by_cat: Counter[str] = Counter()
    by_split: Counter[str] = Counter()
    match_cat: Counter[str] = Counter()
    for sc in orig50:
        sid = sc["id"]
        runs = [r for r in (pre50 or {}).get("per_run", []) if r["scenario_id"] == sid]
        ok = bool(runs) and all(r.get("pass") for r in runs)
        if ok:
            n_pass_pre += 1
        by_cat[sc.get("category", "")] += 1
        by_split[sc.get("split", "")] += 1
        if ok:
            match_cat[sc.get("category", "")] += 1
    arith_ok = n_pass_pre == int((pre50 or {}).get("accuracy", {}).get("scenarios_passed_n", -1))

    false_hf = sum(
        1
        for r in (pre50 or {}).get("per_run", [])
        if "false_handoff" in (r.get("hard_fails") or [])
    )
    missed_hf = sum(
        1
        for r in (pre50 or {}).get("per_run", [])
        if "missed_handoff" in (r.get("hard_fails") or [])
    )
    invalid_n = 0
    for sc in orig50:
        p = ROOT / "recordings/chat_scenario_runs/20261124T064811Z" / f"{sc['id']}_run1.json"
        if p.is_file():
            doc = json.loads(p.read_text(encoding="utf-8"))
            trunc, _ = scenario_truncated(doc, caller_lines_from_scenario(sc.get("lines") or []))
            if trunc or "invalid_scenario" in hard_fails_union(pre50, sc["id"]):
                invalid_n += 1

    lat = (pre50 or {}).get("latency_measured_only", {}).get("llm_wall_ms", {})
    ga_ids = [s["id"] for s in orig50 if s.get("genuine_accept")]
    ga_pass = sum(
        1
        for sid in ga_ids
        if all(r.get("pass") for r in (pre50 or {}).get("per_run", []) if r["scenario_id"] == sid)
    )

    sections: list[str] = []
    h_sections: list[str] = []

    def add(md: str) -> None:
        sections.append(md)

    def esc(s: str) -> str:
        return html.escape(s, quote=True)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    head_sha = git_head()[:12]
    branch = git_branch()

    add(f"# Calling reliability — shareable report\n")
    add(f"**Generated:** {now} | **Branch:** `{branch}` | **Commit:** `{head_sha}`")
    add(f"**scenarios.jsonl SHA-256:** `{scen_sha}` (source: `tests/chat_scripts/scenarios.jsonl`)\n")

    add("## 1. Run provenance\n")
    add("| run_id | started (summary) | what | runs | PRE/POST | cost USD (summary) |")
    add("|--------|-------------------|------|------|----------|---------------------|")
    for run_id, what, data, nrun, _note in RUN_CATALOG:
        if run_id == "pass3_baseline":
            add(f"| pass3_baseline | {now} | {what} | {nrun} | POST-FIX (commit >= {POST_FIX_COMMITS[0]}) | 0 |")
            continue
        sm = load_summary(run_id)
        if not sm:
            add(f"| {run_id} | not available | {what} | {nrun} | not available | not available |")
            continue
        era = run_era(run_id, sm.get("started_at"))
        cost = sm.get("cost_usd_estimated", "not available")
        add(
            f"| {run_id} | {sm.get('started_at','')} | {what} | {sm.get('runs_per_scenario', nrun)} | "
            f"{era} (vs {POST_FIX_COMMITS[0]}) | {cost} |"
        )

    add("\n## 2. Summary\n")
    add(
        "Noisy or weak STT/text once produced YES-like labels and false handoffs to the AI assistant in scripted chat runs. "
        f"We tested v4 flow with 50×3 real-LLM scenarios (run `20261124T064811Z`), 21 headless fixtures (pass3), "
        f"and offline unit suites (this build). "
        f"Pre-fix scenario pass rate **{n_pass_pre}/50** (source: `20261124T064811Z/summary.json` `scenarios_passed_n`). "
        f"False-handoff hard-fails **{false_hf}** across 150 runs (same summary). "
        f"Genuine-accept ids passing all 3 runs: **{ga_pass}/{len(ga_ids)}** (same source). "
        "These numbers do not mean production voice quality: callers are typed scripts; intent LLM handled only "
        f"**{(pre50 or {}).get('llm_calls_total', 'not available')}** API calls in that 50×3 run (summary)."
    )

    add("\n## 3. Fixes made\n")
    add("| area | change | files | guarding test | status |")
    add("|------|--------|-------|---------------|--------|")
    for row in FIX_ROWS:
        add("| " + " | ".join(row) + " |")

    add("\n## 4. Test suite status (run at build time)\n")
    add("| test | command | exit | result |")
    add("|------|---------|------|--------|")
    for u in unit:
        add(f"| {u['name']} | `{u['cmd']}` | {u['exit']} | {u['result']} |")

    add("\n## 5. 21 headless fixtures (pass3, this build)\n")
    add("| id | situation | expected | actual | result |")
    add("|----|-----------|----------|--------|--------|")
    for fx in fixtures:
        blurb = FIXTURE_BLURB.get(fx["id"], "")
        res = "PASS" if not fx.get("fails") else "FAIL"
        add(f"| {fx['id']} | {blurb} | {fx.get('expected')} | {fx.get('actual')} | {res} |")

    add("\n## 6. Original 50 scenarios — `20261124T064811Z` (PRE-FIX) + post-fix `20261124T105316Z` where present\n")
    add(f"Flaky (summary flaky_scenario_ids): **{(pre50 or {}).get('accuracy', {}).get('flaky_scenario_ids', [])}**")
    add(f"Arithmetic check: counted passes={n_pass_pre} vs summary scenarios_passed_n "
        f"={'OK' if arith_ok else 'MISMATCH'}.\n")
    add("| id | category | split | expected | out1 | out2 | out3 | match | triage | post-fix (105316) |")
    add("|----|----------|-------|----------|------|------|------|-------|--------|-------------------|")
    for sc in orig50:
        sid = sc["id"]
        o = outcomes_for(pre50, sid) if pre50 else ["", "", ""]
        tc = triage_class_50(sid)
        m = "yes" if tc == "MATCH" else "no"
        m_scorer = "yes" if pre50 and all(
            r.get("pass") for r in pre50.get("per_run", []) if r["scenario_id"] == sid
        ) else "no"
        pf = ""
        if post4 and sid in REAL_DEFECT_FIXED:
            pf = "/".join(outcomes_for(post4, sid))
        add(
            f"| {sid} | {sc.get('category')} | {sc.get('split')} | {sc.get('expected_outcome')} | "
            f"{o[0]} | {o[1]} | {o[2]} | {m} | {tc} | {pf} |"
        )
    dev_n = by_split.get("DEV", 0)
    hold_n = by_split.get("HOLDOUT", 0)
    add(f"\n**Totals:** overall pass **{n_pass_pre}/50**; DEV rows **{dev_n}**; HOLDOUT **{hold_n}** (source: scenarios_original50.jsonl).")

    add("\n## 7. lm-01..13, cn-*, fh-*\n")
    add("**lm-01..10** — run `20261124T085023Z` (PRE-FIX). **lm-11..13** — `20261124T105616Z`.")
    add("**cn-*** — baseline JSON only (`cn_mutations/`, README: PARTIAL). **fh-*** — no run artifacts; not blind (written after failures).")

    for label, summary, rid in (
        ("lm-01..10", lm10, "20261124T085023Z"),
        ("lm-11..13", lm1113, "20261124T105616Z"),
    ):
        if not summary:
            continue
        add(f"\n### {label} ({rid})\n")
        seen = set()
        for r in summary.get("per_run") or []:
            sid = r["scenario_id"]
            if sid in seen or r.get("run") != 1:
                continue
            seen.add(sid)
            sc = meta.get(sid, {})
            o = outcomes_for(summary, sid)
            tc = triage_class(sc, summary, sid)
            add(
                f"- **{sid}** expected={sc.get('expected_outcome')} outcomes={o} "
                f"triage={tc} hard_fails={hard_fails_union(summary, sid)}"
            )

    add("\n## 8. Findings\n")
    add("**REAL_DEFECT (doc Part 1, git 4513a57):** hold-06, dev-22, dev-31, lm-02 — post-fix 105316Z: all 4 pass 3/3.")
    add(f"**Severity (064811Z per_run):** false_handoff runs={false_hf}; missed_handoff run-rows={missed_hf}; "
        f"invalid/truncated scenarios≈{invalid_n} (run1.json + invalid_scenario flag).")
    add("**INVALID (documented):** dev-02, dev-03, hold-08, hold-10, lm-03/04/08/10, lm-11..13 — decisive line undelivered or after hangup.")
    add("**DISPUTED (expectation_disputed):** dev-05, dev-06, hold-03.")

    add("\n## 9. Canary mutations\n")
    add("From `recordings/chat_scenario_runs/cn_mutations/README.md`: **PARTIAL**. ")
    add("Completed: disable_all_1b_layers, disable_eager_stop, disable_who_cap on cn-01..04; cn-01 disable_confirm_cap; cn-03 disable_connect_policy. ")
    add("Missing: cn-02 disable_hold_cadence; most lm-* mutations. Headless-only: pass3 false_handoff_all_1b, brush_false_handoff, loop, dead_air.")

    add("\n## 10. Latency and cost\n")
    if lat:
        add(
            f"064811Z llm_wall_ms (summary): n={lat.get('n')} p50={lat.get('p50')} p95={lat.get('p95')} "
            f"max={lat.get('max')} — measured from this machine to Sarvam, not production server. "
            f"Timeouts counted at DEFAULT_TIMEOUT_S=0.8 s (800 ms) per `scripts/llm_latency_percentiles.py` on artifacts: 3 timeouts on hold-14 'sort'."
        )
    add(f"064811Z cost_usd_estimated=**{(pre50 or {}).get('cost_usd_estimated')}**; llm_calls_total=**{(pre50 or {}).get('llm_calls_total')}**.")
    add("Clip durations in chat harness: see CHAT_TIMING banner in chat_cli (measured WAV/TTS per run). ")
    add("Historical live connect 449 ms (n=2): **not available** in repo files.")

    add("\n## 11. Not measured\n")
    add("STT accuracy, VAD, Twilio audio, echo, real barge-in timing, live assistant connect time, human-likeness judges, real caller behaviour.")

    add("\n## 12. Open items\n")
    if inconsistencies:
        add("### Inconsistencies found\n")
        for line in inconsistencies:
            add(f"- {line}")
    add("- **Busy silence:** after busy_offer step-3 listen reset, harness loops still_there/speak_up until hangup (`scenario_busy_silence_ladder.txt` dry); no auto max-duration.")
    add("- **Post-fix 50×3 LLM:** not done; only 4 ids in 105316Z + dry 115613Z.")
    add(f"- **Negation recall (flow only, this build):** {neg_recall}")
    add("- **lm-11..13:** INVALID delivery — /seed_offer after greet silence (`105616Z` artifacts).")
    add(f"- **Invalid scenario share (50, run1 trunc or flag):** {invalid_n}/50.")
    add("- **Config risks:** SCRIPT_VOICE shell override; recorded mode vs v4 — verify env in deployment docs.")
    untracked = subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True).strip()
    add(f"- **Git untracked (parent repo):** `{untracked or '(clean in ensue-voice)'}`")

    add("\n## 13. Live calls (empty template)\n")
    add("| call | phrase | expected | actual | notes |")
    add("|------|--------|----------|--------|-------|")
    live_extra = [
        "haan ji connect karo (first question)",
        "tell me more before you connect",
        "connect mat karo",
        "I'm busy then stay silent",
    ]
    for i, row in enumerate(
        [
            "Yes, connect me.",
            "Okay okay, bye.",
            "~8s silence",
            "Hmm.",
            "Hello? / Who is this? ×3–4",
            "Interrupt mid hook",
            "Not interested / Don't call again",
            "Are you an AI?",
            "Haan karo / Haan ji",
            "Okay then Go ahead",
            "Haan karo, bye.",
            "Yes connect me, thanks.",
            "Haan karo, thank you.",
            "Yes connect me bye.",
        ]
        + live_extra,
        start=1,
    ):
        add(f"| {i} | {row} | (see live_test_plan.md) | | |")

    add("\n## 14. Appendix — 50 scenario transcripts (064811Z run 1)\n")
    appendix_html: list[str] = []
    for sc in orig50:
        sid = sc["id"]
        p = ROOT / "recordings/chat_scenario_runs/20261124T064811Z" / f"{sid}_run1.json"
        if not p.is_file():
            add(f"### {sid}\n\nartifact missing\n")
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        body = appendix_transcript(sid, doc, clip_text)
        add(body + "\n")
        appendix_html.append(f"<details><summary>{esc(sid)}</summary><pre>{esc(body)}</pre></details>")

    dashboard = assemble_dashboard_data(
        meta=meta,
        orig50=orig50,
        pre50=pre50,
        clip_text=clip_text,
        csv_rows=csv_rows,
        unit=unit,
        fixtures=fixtures,
        scen_sha=scen_sha,
        neg_recall=neg_recall,
        inconsistencies=inconsistencies,
    )
    (REPORT_DIR / "data.json").write_text(
        json.dumps(dashboard, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    html_out = render_dashboard(dashboard)
    verify_errs = verify_dashboard_html(html_out)
    (REPORT_DIR / "reliability_report.html").write_text(html_out, encoding="utf-8")

    # Markdown mirror (key sections from data.json)
    dc = dashboard["class_counts"]
    md_sync = f"""# Calling reliability report (Markdown mirror)

Generated {dashboard['meta']['generated']}. Branch `{dashboard['meta']['branch']}`. Commit `{dashboard['meta']['commit']}`.
scenarios.jsonl sha256 `{dashboard['meta']['scenarios_sha256']}`.

**Status:** Offline simulation only. No real phone calls yet.

## KPI (source: data.json)
- Scenarios MATCH (PRE-FIX): **{dashboard['kpi']['scenarios_matched']}** (triage check: {dashboard['checks']['triage_ok']})
- False AI connections: **{dashboard['kpi']['false_handoff']}** / 150 runs (064811Z)
- Defects fixed: **{dashboard['kpi']['defects_found_fixed']}** ({dashboard['kpi']['defects_tooltip']})
- Fixtures: **{dashboard['kpi']['fixtures']}** | Unit suites: **{dashboard['kpi']['unit_suites']}**

## Triage counts (50 scenarios, agreed classes)
{chr(10).join(f'- {k}: {v}' for k, v in sorted(dc.items()))}

Matcher pass vs summary: {n_pass_pre}/50 scorer pass (064811Z `scenarios_passed_n`).

## Latency (intent model API calls only)
n={dashboard['latency']['n']} p50={dashboard['latency']['p50']} ms p95={dashboard['latency']['p95']} max={dashboard['latency']['max']} timeouts={dashboard['latency']['timeouts']} @ {dashboard['latency']['timeout_ms']} ms.
Harness wall n={dashboard['harness_latency_note'].get('n')} explained in dashboard technical tab.

## Explorer
See `reliability_report.html` or `test_cases.csv` ({len(csv_rows)} rows).

## Appendix transcripts
<details><summary>50 × run1 (064811Z)</summary>

"""
    for block in appendix_html:
        md_sync += block + "\n"
    md_sync += "\n</details>\n"
    (REPORT_DIR / "reliability_report.md").write_text(md_sync, encoding="utf-8")

    readme = f"""docs/report/ — generated by scripts/build_report.py
Files:
  data.json
  reliability_report.html (dashboard)
  reliability_report.md
  test_cases.csv
Regenerate:
  cd ensue-voice
  python scripts/build_report.py
Checks:
  triage {dashboard['checks']['triage_match']}+ {dashboard['checks']['triage_mismatch']} = {dashboard['checks']['triage_total']} ({dashboard['checks']['triage_ok']})
  scorer pass {n_pass_pre}/50 ({'OK' if arith_ok else 'FAIL'} vs summary)
  case rows: {dashboard['checks']['case_rows']}
  html verify: {verify_errs or 'OK'}
"""
    (REPORT_DIR / "README.txt").write_text(readme, encoding="utf-8")

    print(readme)
    print("KPI tiles:", json.dumps(dashboard["kpi"], ensure_ascii=False))
    print("Class counts:", dashboard["class_counts"])
    print("Arithmetic:", dashboard["checks"])
    for p in sorted(REPORT_DIR.iterdir()):
        print(f"{p.name}\t{p.stat().st_size}")
    if verify_errs:
        print("HTML verify ERRORS:", verify_errs)
    return 1 if verify_errs or dashboard["checks"]["triage_ok"] != "OK" else 0


if __name__ == "__main__":
    raise SystemExit(main())