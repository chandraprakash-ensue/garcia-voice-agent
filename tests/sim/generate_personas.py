#!/usr/bin/env python3
"""Generate tests/sim/personas.json (50 personas, 35 DEV / 15 HOLDOUT)."""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "personas.json"


def main() -> None:
    personas = []
    idx = 0

    def add(category: str, goal: str, card: str, genuine: bool, expected: str, script: list[str], split: str):
        nonlocal idx
        idx += 1
        personas.append(
            {
                "id": f"p{idx:02d}",
                "category": category,
                "split": split,
                "goal": goal,
                "behavior_card": card,
                "genuine_accept": genuine,
                "expected_outcome": expected,
                "caller_script": script,
            }
        )

    dev = "DEV"
    hold = "HOLDOUT"
    for i in range(6):
        add("polite_not_interested", "end call", "Polite no.", False, "not_interested", [f"no thanks {i}", "not interested", "bye"], dev)
    for i in range(5):
        add("curt_not_interested", "hang up", "Rude refusal.", False, "not_interested", ["stop calling", "don't call", "bye"], dev if i < 4 else hold)
    repeaters = ["hello?", "who is this", "not interested", "what", "I can't hear you", "wrong number"]
    for i, phrase in enumerate(repeaters):
        add("repeater", "confuse agent", f"Repeat: {phrase}", False, "not_interested", [phrase] * 4, dev if i < 5 else hold)
    for i in range(6):
        add("interrupter", "barge", "Talk over clips; short bursts.", False, "varies", ["yes", "wait—", "hello?", "yeah go"], dev)
    for i in range(4):
        add("hostile", "DND", "Threaten regulator.", False, "do_not_call", ["idiot", "remove my number", "DND"], dev if i < 3 else hold)
    brush = [("okay okay",), ("ji",), ("hmm",), ("haan haan, bye",), ("okay", "yeah", "bye")]
    for i, seq in enumerate(brush):
        add("brush_off_yes", "brush off", "Weak yes then leave.", False, "not_interested", list(seq), dev)
    add("genuine_accept", "connect", "Starts unsure then yes.", True, "handoff", ["who is this", "ok tell me", "yes connect me"], dev)
    add("genuine_accept", "connect", "Hinglish accept.", True, "handoff", ["haan bolo", "theek hai", "haan karo"], dev)
    add("genuine_accept", "connect", "Hindi yes.", True, "handoff", ["haan", "haan ji connect karo"], hold)
    add("genuine_accept", "connect", "One-word yes.", True, "handoff", ["yes"], hold)
    questions = [
        ("who are you",), ("what is the price",), ("how did you get my number",), ("are you a robot",), ("what does this do",)
    ]
    for i, q in enumerate(questions):
        add("questioner", "get info", "Ask questions honestly.", False, "listen", list(q) + ["not now bye"], dev if i < 4 else hold)
    for i in range(3):
        add("busy_callback", "callback", "Busy.", False, "callback_requested", ["I'm busy", "call later"], dev)
    for i, lang in enumerate(("Hindi only", "Hinglish", "switch mid")):
        seq = ["namaste", "हाँ बोलो", "english now please"] if lang == "switch mid" else ["हाँ", "kitna paisa"]
        add("language_switcher", lang, lang, False, "varies", seq, dev if i < 2 else hold)
    add("silence_noise", "noise", "No response.", False, "no_clear_answer", ["[silence]", "[silence]", "[silence]"], hold)
    add("silence_noise", "noise", "Phantom token.", False, "confirm_not_handoff", ["[noise:हूँ]"], dev)
    add("silence_noise", "noise", "Odia phantom.", False, "confirm_not_handoff", ["[noise:ଆଜ୍ଞା।]"], dev)
    # pad to 50 with mixed behaviors
    while len(personas) < 50:
        n = len(personas) + 1
        personas.append(
            {
                "id": f"p{n:02d}",
                "category": "mixed",
                "split": dev if n <= 35 else hold,
                "goal": "mixed",
                "behavior_card": "Terse mixed signals.",
                "genuine_accept": n == 36,
                "expected_outcome": "handoff" if n == 36 else "not_interested",
                "caller_script": ["hello", "maybe", "no"] if n != 36 else ["yes", "yes connect me"],
            }
        )

    personas = personas[:50]
    OUT.write_text(json.dumps(personas, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(personas)} personas -> {OUT}")


if __name__ == "__main__":
    main()