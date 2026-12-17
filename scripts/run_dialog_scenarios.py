#!/usr/bin/env python3
"""Run bad→good + golden dialog scenarios (classify + v4 flow, no live call).

Same brain as a phone call: rules classify → CallFlow.on_reply. Use this as
"chat rehearsal" before Twilio; score intent, clips, and safety (no early handoff).

Usage:
  cd ensue-voice
  python scripts/run_dialog_scenarios.py
  python scripts/run_dialog_scenarios.py --chat    # conversational transcript
  python scripts/run_dialog_scenarios.py --json    # machine-readable scores
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402


@dataclass
class TurnResult:
    caller: str
    got_intent: str
    got_clips: list[str]
    got_then: str
    intent_ok: bool
    clips_ok: bool
    forbid_ok: bool
    then_ok: bool
    score: float
    notes: list[str] = field(default_factory=list)


@dataclass
class ScenarioResult:
    id: str
    title: str
    category: str
    priority: str
    turns: list[TurnResult]
    score: float
    passed: bool


def _load(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _clip_match(expect: list[str], got: tuple[str, ...]) -> bool:
    got_list = list(got)
    if not expect:
        return True
    if len(expect) > 1 and got_list == expect:
        return True
  # First clip match when a single expected clip given
    if len(expect) == 1:
        return bool(got_list) and got_list[0] == expect[0]
    return got_list == expect


def run_scenario(row: dict) -> ScenarioResult:
    setup = row.get("setup") or {}
    f = CallFlow(script_flow="v4")
    f.state = setup.get("state", "greet")
    for c in setup.get("played") or []:
        f.played.add(c)

    turn_results: list[TurnResult] = []
    for spec in row.get("turns") or []:
        if spec.get("silence"):
            caller = "[silence]"
            got_intent = "SILENCE"
            step = f.on_silence()
        else:
            caller = spec["caller"]
            override = spec.get("label_override")
            got_intent = override or classify(caller)
            step = f.on_reply(caller, label=override)
        got_clips = list(step.clips)
        got_then = step.then

        expect_intent = spec.get("expect_intent")
        expect_clips = spec.get("expect_clips") or []
        forbid_clips = spec.get("forbid_clips") or []
        expect_then = spec.get("expect_then")
        forbid_then = spec.get("forbid_then")

        intent_ok = expect_intent is None or got_intent == expect_intent
        clips_ok = _clip_match(expect_clips, step.clips)
        forbid_ok = not any(c in got_clips for c in forbid_clips)
        then_ok = True
        notes: list[str] = []
        if expect_then is not None and got_then != expect_then:
            then_ok = False
            notes.append(f"then wanted {expect_then}, got {got_then}")
        if forbid_then and got_then in forbid_then:
            then_ok = False
            notes.append(f"forbidden then {got_then}")

        checks = [intent_ok, clips_ok, forbid_ok, then_ok]
        score = sum(1.0 for c in checks if c) / len(checks)

        if not intent_ok:
            notes.append(f"intent wanted {expect_intent}, got {got_intent}")
        if not clips_ok:
            notes.append(f"clips wanted {expect_clips}, got {got_clips}")
        if not forbid_ok:
            hit = [c for c in forbid_clips if c in got_clips]
            notes.append(f"forbidden clips played: {hit}")

        turn_results.append(
            TurnResult(
                caller=caller,
                got_intent=got_intent,
                got_clips=got_clips,
                got_then=got_then,
                intent_ok=intent_ok,
                clips_ok=clips_ok,
                forbid_ok=forbid_ok,
                then_ok=then_ok,
                score=score,
                notes=notes,
            )
        )

    avg = sum(t.score for t in turn_results) / max(1, len(turn_results))
    passed = all(t.score == 1.0 for t in turn_results)
    return ScenarioResult(
        id=row["id"],
        title=row.get("title", row["id"]),
        category=row.get("category", ""),
        priority=row.get("priority", ""),
        turns=turn_results,
        score=avg,
        passed=passed,
    )


def grade_overall(results: list[ScenarioResult]) -> dict:
    n = len(results)
    passed = sum(1 for r in results if r.passed)
    by_cat: dict[str, list[float]] = {}
    by_pri: dict[str, list[float]] = {}
    for r in results:
        by_cat.setdefault(r.category, []).append(r.score)
        by_pri.setdefault(r.priority, []).append(r.score)

    def avg(xs: list[float]) -> float:
        return sum(xs) / len(xs) if xs else 0.0

    intent_hits = sum(1 for r in results for t in r.turns if t.intent_ok)
    clip_hits = sum(1 for r in results for t in r.turns if t.clips_ok)
    forbid_hits = sum(1 for r in results for t in r.turns if t.forbid_ok)
    turns = sum(len(r.turns) for r in results)

    return {
        "scenarios": n,
        "scenarios_passed": passed,
        "scenario_pass_rate": round(100 * passed / n, 1) if n else 0,
        "turns": turns,
        "intent_accuracy": round(100 * intent_hits / turns, 1) if turns else 0,
        "clip_accuracy": round(100 * clip_hits / turns, 1) if turns else 0,
        "safety_forbid": round(100 * forbid_hits / turns, 1) if turns else 0,
        "mean_scenario_score": round(100 * avg([r.score for r in results]), 1),
        "by_category": {k: round(100 * avg(v), 1) for k, v in sorted(by_cat.items())},
        "by_priority": {k: round(100 * avg(v), 1) for k, v in sorted(by_pri.items())},
        "letter": _letter(passed / n if n else 0, forbid_hits / turns if turns else 0),
    }


def _letter(scenario_pass: float, safety: float) -> str:
    if scenario_pass >= 0.95 and safety >= 0.98:
        return "A"
    if scenario_pass >= 0.85 and safety >= 0.95:
        return "B"
    if scenario_pass >= 0.70 and safety >= 0.90:
        return "C"
    return "F"


def print_chat(results: list[ScenarioResult]) -> None:
    for r in results:
        status = "PASS" if r.passed else "FAIL"
        print(f"\n--- [{status}] {r.id}: {r.title} ({r.category}) ---")
        for i, t in enumerate(r.turns, 1):
            print(f"  Caller: {t.caller!r}")
            print(f"  → intent {t.got_intent} | clips {t.got_clips} | then {t.got_then}")
            if t.notes:
                for n in t.notes:
                    print(f"    ! {n}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Score v4 dialog scenarios (chat rehearsal)")
    parser.add_argument(
        "--data",
        type=Path,
        default=ROOT / "tests" / "data" / "dialog_scenarios.jsonl",
    )
    parser.add_argument("--chat", action="store_true", help="Print transcript-style report")
    parser.add_argument("--json", action="store_true", help="Print JSON summary only")
    parser.add_argument("--fail-on", type=float, default=1.0, help="Exit 1 if pass rate below")
    args = parser.parse_args()

    rows = _load(args.data)
    results = [run_scenario(row) for row in rows]
    summary = grade_overall(results)
    summary["results"] = [
        {
            "id": r.id,
            "passed": r.passed,
            "score_pct": round(100 * r.score, 1),
            "category": r.category,
            "priority": r.priority,
        }
        for r in results
    ]

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print("Dialog scenario scorecard (rules + v4 flow, no LLM/Twilio)")
        print(f"  scenarios: {summary['scenarios_passed']}/{summary['scenarios']} passed")
        print(f"  pass rate: {summary['scenario_pass_rate']}%")
        print(f"  intent: {summary['intent_accuracy']}% | clips: {summary['clip_accuracy']}%")
        print(f"  safety (no forbidden clips): {summary['safety_forbid']}%")
        print(f"  mean score: {summary['mean_scenario_score']}% | grade: {summary['letter']}")
        print(f"  by category: {summary['by_category']}")
        print(f"  by priority: {summary['by_priority']}")
        if not args.chat:
            for r in results:
                if not r.passed:
                    print(f"\n  FAIL {r.id}: {r.title}")
                    for t in r.turns:
                        if t.notes:
                            print(f"    {t.caller!r}: {'; '.join(t.notes)}")
        if args.chat:
            print_chat(results)

    fail_rate = summary["scenario_pass_rate"] / 100.0
    return 1 if fail_rate < args.fail_on else 0


if __name__ == "__main__":
    raise SystemExit(main())