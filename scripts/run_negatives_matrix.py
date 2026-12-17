#!/usr/bin/env python3
"""Negative phrase matrix at hook and offer (classify + flow handoff)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402
from stt_noise import connect_ask_direct_handoff, hook_explicit_connect_handoff  # noqa: E402


def _hook() -> CallFlow:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    f.state = "hook"
    f.last_clip = "hook"
    return f


def _offer() -> CallFlow:
    f = CallFlow(script_flow="v4")
    f.played.update({"greet", "hook", "pitch_value", "pitch_demo", "offer"})
    f.state = "offer"
    f.last_clip = "offer"
    return f


def handoffs(text: str, f: CallFlow) -> bool:
    step = f.on_reply(text)
    return step.then == "ai" or "connecting" in step.clips


MUST_NOT_HANDOFF = [
    "connect mat karo",
    "mat karo connect",
    "don't connect me",
    "don't connect me yet",
    "tell me more before you connect",
    "can you connect me later",
    "haan ji connect karo bye",
    "theek hai bye",
    "theek hai, not now",
    "yes connect me not now",
]

DND_POS = ["mat karo call", "call mat karo"]
NOT_DND = [
    ("wrong number", "wrong_person", "WRONG_PERSON"),
    ("don't stop, go on", "not_interested_or_other", None),
    ("call me later", "callback_requested", "BUSY"),
]

TIME_WORDS = ["tomorrow afternoon", "kal subah"]


def main() -> int:
    fail = 0
    print("phrase\tstate\trule_label\tdirect_handoff\thook_explicit\texpected\tpass")
    for phrase in MUST_NOT_HANDOFF:
        for state_name, mk in ("hook", _hook), ("offer", _offer):
            f = mk()
            rl = classify(phrase)
            dh = connect_ask_direct_handoff(phrase, rule_label=rl)
            he = hook_explicit_connect_handoff(phrase, rule_label=rl) if state_name == "hook" else False
            ho = handoffs(phrase, f)
            ok = not ho
            if not ok:
                fail += 1
            print(
                f"{phrase!r}\t{state_name}\t{rl}\t{dh}\t{he}\tno_handoff\t{'pass' if ok else 'FAIL'}"
            )

    for phrase in DND_POS:
        rl = classify(phrase)
        ok = rl == "DND"
        if not ok:
            fail += 1
        print(f"{phrase!r}\t—\t{rl}\t—\t—\tDND\t{'pass' if ok else 'FAIL'}")

    for phrase, exp_out, exp_lbl in NOT_DND:
        rl = classify(phrase)
        f = _hook()
        step = f.on_reply(phrase)
        if exp_lbl:
            ok = rl == exp_lbl and step.outcome != "do_not_call"
        else:
            ok = rl != "DND" and step.outcome != "do_not_call"
        if phrase == "call me later":
            ok = ok and step.outcome != "do_not_call"
        if not ok:
            fail += 1
        print(f"{phrase!r}\t—\t{rl}\t—\t—\tnot_dnd\t{'pass' if ok else 'FAIL'} outcome={step.outcome}")

    for phrase in TIME_WORDS:
        for state_name, mk in ("hook", _hook), ("offer", _offer):
            f = mk()
            step = f.on_reply(phrase)
            ok = step.outcome != "callback_requested"
            if not ok:
                fail += 1
            print(
                f"{phrase!r}\t{state_name}\t{classify(phrase)}\t—\t—\tno_callback\t"
                f"{'pass' if ok else 'FAIL'} outcome={step.outcome} clips={step.clips}"
            )

    return fail


if __name__ == "__main__":
    raise SystemExit(main())