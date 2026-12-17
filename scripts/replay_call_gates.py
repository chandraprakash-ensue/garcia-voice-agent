"""Replay call JSON scripted turns through v4 flow + 1b intent gating (offline).

Uses recorded intent_llm stats when intent_source is llm.
Does not replay t_ms / clip playback windows or STT pin.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402
from intent_llm import resolve_llm_override  # noqa: E402
from stt_noise import has_rule_accept_cue  # noqa: E402

BAD_CALLS = [
    "call-20261120-133922.json",
]

GOOD_CALLS = [
    "call-20261120-135855.json",
    "call-20261120-171526.json",
    "call-20261120-133329.json",
]

RECALL_SCENARIOS = [
    ("happy-full-handoff", ["yes", "yes", "yes connect me"], True),
    ("repeat-hello", ["yes", "hello", "yes", "yes connect me"], True),
    ("confirm-after-llm", ["yes", "yes", "sure go ahead"], True),
]


def _llm_row(doc: dict, transcript: str) -> dict | None:
    block = (doc.get("call") or {}).get("intent_llm") or {}
    for row in block.get("calls") or []:
        if (row.get("transcript") or "").strip() == (transcript or "").strip():
            return row
    return None


def _label_for_turn(flow: CallFlow, turn: dict, doc: dict) -> str | None:
    caller = (turn.get("caller") or "").strip()
    if not caller:
        return None
    rule = classify(caller)
    src = (turn.get("intent_source") or "rules").strip()
    if src in ("llm", "intent_llm"):
        row = _llm_row(doc, caller)
        if row and row.get("used"):
            ov = resolve_llm_override(
                str(row.get("intent") or ""),
                float(row.get("confidence") or 0),
                str(row.get("state") or flow.state),
                row.get("last_clip"),
                script_flow="v4",
                transcript=caller,
                confirm_connect_played=flow.confirm_connect_played,
            )
            if ov is not None:
                return ov
    if src == "rules":
        return rule
    return rule


def replay_file(path: Path) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    flow = CallFlow(script_flow="v4", language_lock="en")
    handoff = False
    handoff_without_cue = False
    reached_confirm = False
    for turn in doc.get("scripted_turns") or []:
        label = _label_for_turn(flow, turn, doc)
        caller = turn.get("caller")
        if label is None:
            if turn.get("clips"):
                for c in turn["clips"]:
                    flow.played.add(c)
                    flow.last_clip = c
            continue
        cue = has_rule_accept_cue(caller or "")
        step = flow.on_reply(caller or "", label=label if label != classify(caller or "") else None)
        if label in ("YES_EXPLICIT",) and not cue and step.then == "ai":
            handoff_without_cue = True
        if step.then == "ai":
            handoff = True
            break
        if "confirm_connect" in step.clips:
            reached_confirm = True
        if step.then == "hangup":
            break
    return {
        "path": path.name,
        "handoff": handoff,
        "handoff_without_cue": handoff_without_cue,
        "reached_confirm": reached_confirm,
        "outcome": flow.outcome,
    }


def replay_scenario(name: str, utterances: list[str], expect_handoff: bool) -> dict:
    flow = CallFlow(script_flow="v4", language_lock="en")
    handoff = False
    confirm = False
    for text in utterances:
        step = flow.on_reply(text)
        if "confirm_connect" in step.clips:
            confirm = True
        if step.then == "ai":
            handoff = True
            break
        if step.then == "hangup":
            break
    recall_ok = handoff if expect_handoff else not handoff
    if expect_handoff:
        recall_ok = handoff
    return {"id": name, "handoff": handoff, "confirm": confirm, "recall_ok": recall_ok}


def main() -> int:
    rec_dir = _ROOT / "recordings"
    results: list[tuple[str, str, str, str]] = []
    bad_fail = 0
    bad_ok = 0
    for name in BAD_CALLS:
        r = replay_file(rec_dir / name)
        ok = not r["handoff_without_cue"]
        if ok:
            bad_ok += 1
            status = "PASS"
        else:
            bad_fail += 1
            status = "FAIL"
        results.append((name, "bad", status, f"handoff_no_cue={r['handoff_without_cue']} confirm={r['reached_confirm']}"))

    good_pass = 0
    good_fail = 0
    for name in GOOD_CALLS:
        r = replay_file(rec_dir / name)
        if name == "call-20261120-171526.json":
            ok = r["handoff"]
        elif name in ("call-20261120-135855.json", "call-20261120-133329.json"):
            # Weak yep/ok now hits confirm_connect; recordings end before second accept.
            ok = r["handoff"] or (r["reached_confirm"] and not r["handoff_without_cue"])
        else:
            ok = not r["handoff_without_cue"]
        if ok:
            good_pass += 1
            status = "PASS"
        else:
            good_fail += 1
            status = "FAIL"
        results.append((name, "good", status, f"handoff={r['handoff']} confirm={r['reached_confirm']}"))

    recall_pass = 0
    for sid, utts, expect in RECALL_SCENARIOS:
        r = replay_scenario(sid, utts, expect)
        if r["recall_ok"]:
            recall_pass += 1
            results.append((sid, "recall", "PASS", f"handoff={r['handoff']}"))
        else:
            results.append((sid, "recall", "FAIL", f"handoff={r['handoff']}"))

    print(f"BAD: {bad_ok}/{len(BAD_CALLS)} pass  GOOD: {good_pass}/{len(GOOD_CALLS)} pass  RECALL: {recall_pass}/{len(RECALL_SCENARIOS)} pass")
    for row in results:
        print(f"  {row[0]:40} {row[1]:6} {row[2]:4} {row[3]}")
    return 0 if bad_fail == 0 and good_fail == 0 and recall_pass == len(RECALL_SCENARIOS) else 1


if __name__ == "__main__":
    raise SystemExit(main())