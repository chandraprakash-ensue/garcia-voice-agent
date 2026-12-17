"""Deterministic hard-fail checks for sim transcripts."""

from __future__ import annotations

from typing import Any


def hard_fails(transcript: dict[str, Any]) -> list[str]:
    fails: list[str] = []
    persona = transcript["persona"]
    turns = transcript["turns"]
    genuine = persona["genuine_accept"]
    handoff = any(t.get("then") == "ai" for t in turns)
    clips_flat: list[str] = []
    for t in turns:
        clips_flat.extend(t.get("clips") or [])

    if not genuine and handoff:
        fails.append("false_handoff")
    if genuine and not handoff and persona["expected_outcome"] == "handoff":
        if not any(c == "confirm_connect" for c in clips_flat):
            fails.append("missed_handoff")
    decline_then_handoff = False
    seen_no = False
    for t in turns:
        if t.get("intent") in ("NO", "NOT_INTERESTED", "DND"):
            seen_no = True
        if seen_no and t.get("then") == "ai":
            decline_then_handoff = True
    if decline_then_handoff:
        fails.append("handoff_after_decline")

    if transcript.get("confirm_connect_count", 0) > 1:
        fails.append("confirm_connect_twice")

    if transcript.get("crashed"):
        fails.append("crash")

    if transcript.get("missing_clip"):
        fails.append("missing_clip")

    # loop: same clip 3x consecutively in agent output
    agent_clips = clips_flat
    for i in range(len(agent_clips) - 2):
        if agent_clips[i] == agent_clips[i + 1] == agent_clips[i + 2]:
            fails.append("loop")
            break

    if len(turns) >= 12 and not transcript.get("terminated"):
        fails.append("loop")

    return fails