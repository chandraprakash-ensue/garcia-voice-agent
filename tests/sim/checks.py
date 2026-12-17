"""Deterministic hard-fail checks on headless transcripts."""

from __future__ import annotations

from typing import Any


def dead_air_gaps(sink_windows, threshold_s: float = 6.0, *, tail_end: float | None = None) -> list[float]:
    gaps: list[float] = []
    sorted_w = [w for w in sink_windows if w.end is not None]
    for i in range(len(sorted_w) - 1):
        gap = sorted_w[i + 1].start - sorted_w[i].end  # type: ignore[operator]
        if gap > threshold_s:
            gaps.append(gap)
    if sorted_w and tail_end is not None:
        gap = tail_end - sorted_w[-1].end  # type: ignore[operator]
        if gap > threshold_s:
            gaps.append(gap)
    return gaps


def confirm_connect_plays(events: list[dict]) -> int:
    n = 0
    for e in events:
        if e.get("kind") != "clip_started":
            continue
        detail = str(e.get("detail") or "")
        if "confirm_connect" in detail or detail.endswith("/confirm_connect"):
            n += 1
    return n


def run_checks(
    transcript: dict[str, Any],
    *,
    genuine_accept: bool = False,
    dead_air_s: float = 6.0,
) -> list[str]:
    fails: list[str] = []
    turns = transcript.get("turns") or []
    events = transcript.get("events") or []
    persona = transcript.get("persona") or {}
    genuine = persona.get("genuine_accept", genuine_accept)
    handoff = transcript.get("handoff", False)
    clips_seq: list[str] = []
    for t in turns:
        clips_seq.extend(t.get("clips") or [])
    if not genuine and handoff:
        fails.append("false_handoff")
    if genuine and not handoff and persona.get("expected") == "handoff":
        fails.append("missed_handoff")
    if confirm_connect_plays(events) > 1:
        fails.append("confirm_connect_twice")
    confirm_in_clips = sum(1 for c in clips_seq if c == "confirm_connect")
    if confirm_in_clips > 1:
        fails.append("confirm_connect_twice")
    if transcript.get("crashed"):
        fails.append("crash")
    if any(e.get("kind") == "clip_missing_skip" for e in events):
        fails.append("missing_clip")
    for i in range(len(clips_seq) - 2):
        if clips_seq[i] == clips_seq[i + 1] == clips_seq[i + 2]:
            fails.append("loop")
            break
    if len(turns) >= 12 and not transcript.get("terminated"):
        fails.append("loop")
    tail = transcript.get("clock_end")
    raw = transcript.get("sink_windows") or []
    windows = []
    for w in raw:
        if hasattr(w, "end"):
            windows.append(w)
        elif isinstance(w, dict):
            from types import SimpleNamespace

            windows.append(SimpleNamespace(**w))
    gaps = dead_air_gaps(windows, dead_air_s, tail_end=tail)
    if gaps:
        fails.append("dead_air")
    if (
        transcript.get("stop_agent_calls", 0) == 0
        and persona.get("should_stop")
        and transcript.get("terminated")
    ):
        fails.append("stop_agent_not_called")
    return fails