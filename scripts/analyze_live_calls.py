#!/usr/bin/env python3
"""Post-call analyzer for call-*.json recordings (live or local)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def parse_iso(s: str) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def call_started(doc: dict) -> datetime | None:
    raw = doc.get("started_at")
    if raw:
        try:
            return parse_iso(raw)
        except ValueError:
            pass
    init = doc.get("initialization") or []
    for row in init:
        if row.get("at"):
            try:
                return parse_iso(row["at"])
            except ValueError:
                continue
    return None


def handoff_yes(doc: dict) -> bool:
    out = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    return "handoff" in out or out == "connected_to_ai"


def duration_s(doc: dict) -> tuple[float | None, str]:
    """Span from earliest to latest t_ms on call.events, else scripted_turns."""
    events = (doc.get("call") or {}).get("events") or []
    event_ts = [e["t_ms"] for e in events if e.get("t_ms") is not None]
    if len(event_ts) >= 2:
        return (max(event_ts) - min(event_ts)) / 1000.0, "call.events first/last t_ms"
    if len(event_ts) == 1:
        return 0.0, "call.events single t_ms (span 0)"
    turn_ts = [t["t_ms"] for t in doc.get("scripted_turns") or [] if t.get("t_ms") is not None]
    if len(turn_ts) >= 2:
        return (max(turn_ts) - min(turn_ts)) / 1000.0, "scripted_turns first/last t_ms (no call.events)"
    if len(turn_ts) == 1:
        return 0.0, "scripted_turns single t_ms (span 0)"
    return None, "no t_ms on call.events or scripted_turns"


def confirm_connect_plays(doc: dict) -> int:
    n = 0
    for turn in doc.get("scripted_turns") or []:
        for c in turn.get("clips") or []:
            if c == "confirm_connect":
                n += 1
    return n


def clip_sequence(doc: dict) -> list[str]:
    seq: list[str] = []
    for turn in doc.get("scripted_turns") or []:
        for c in turn.get("clips") or []:
            seq.append(c)
    trans = doc.get("transcript") or []
    for row in trans:
        if row.get("source") == "clip" and row.get("text"):
            seq.append(str(row["text"]))
    return seq


def intent_llm_for_text(doc: dict, text: str) -> str:
    il = doc.get("intent_llm") or (doc.get("call") or {}).get("intent_llm") or {}
    calls = il.get("calls") if isinstance(il, dict) else []
    if not calls:
        return ""
    for row in calls:
        if (row.get("transcript") or "").strip() == text.strip():
            return row.get("intent") or row.get("flow_label") or ""
    return ""


def gate_events(doc: dict) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for row in (doc.get("call") or {}).get("events") or []:
        if row.get("event") == "gate_would_drop":
            out.append((row.get("t_ms", 0), row.get("message") or ""))
    return out


def agent_live_t_ms(doc: dict) -> int | None:
    for row in (doc.get("call") or {}).get("events") or []:
        if row.get("event") in ("agent_connect", "handoff_complete", "agent_live"):
            return row.get("t_ms")
    return None


def rule_cue_handoff_events(doc: dict) -> bool:
    for row in (doc.get("call") or {}).get("events") or []:
        ev = row.get("event") or ""
        if ev in ("yes_detected", "confirm_accept", "handoff_start", "preconnect_start"):
            return True
    return False


def stop_agent_called(doc: dict) -> bool:
    for row in (doc.get("call") or {}).get("events") or []:
        if row.get("event") == "stop_agent":
            return True
    return False


def clip_timing_table(doc: dict) -> tuple[list[dict], list[dict]]:
    """Split chat_harness clip durations into measured vs estimated (latency tables)."""
    harness = doc.get("chat_harness") or {}
    rows = (harness.get("clip_durations") or {}).items() if isinstance(harness, dict) else []
    measured: list[dict] = []
    estimated: list[dict] = []
    for name, meta in rows:
        if not isinstance(meta, dict):
            continue
        timing = meta.get("timing") or meta.get("source") or ""
        row = {"clip": name, "duration_s": meta.get("duration_s"), "source": timing}
        if timing == "estimated" or meta.get("source") == "estimated":
            estimated.append(row)
        else:
            measured.append(row)
    return measured, estimated


def dead_air_gaps_measured(doc: dict, *, threshold_ms: int = 6000) -> list[str]:
    """Gaps between clip_ended events using measured-duration clock only."""
    harness = doc.get("chat_harness") or {}
    durations = harness.get("clip_durations") or {}
    events = (doc.get("call") or {}).get("events") or []
    clip_ends: list[tuple[int, str]] = []
    for row in events:
        if row.get("event") == "clip_ended":
            clip_ends.append((int(row.get("t_ms") or 0), str(row.get("message") or "")))
    flags: list[str] = []
    for i in range(1, len(clip_ends)):
        gap = clip_ends[i][0] - clip_ends[i - 1][0]
        clip = clip_ends[i - 1][1]
        meta = durations.get(clip) or {}
        if (meta.get("timing") or meta.get("source")) == "estimated":
            continue
        if gap > threshold_ms:
            flags.append(
                f"dead_air_measured>{threshold_ms}ms {gap}ms after clip {clip!r} "
                f"(measured clock only; estimated clips excluded)"
            )
    # Fallback when no chat_harness: scripted_turn t_ms with warning
    if not durations and not flags:
        turns = [t for t in (doc.get("scripted_turns") or []) if t.get("t_ms") is not None]
        for i in range(1, len(turns)):
            gap = turns[i]["t_ms"] - turns[i - 1]["t_ms"]
            if gap > threshold_ms:
                flags.append(
                    f"dead_air>{gap}ms between turns {i-1} and {i} "
                    "(unverified: no chat_harness clip timing; may mix estimated)"
                )
    return flags


def analyze_one(path: Path) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    cid = path.stem.replace("call-", "", 1) if path.name.startswith("call-") else path.stem
    out = doc.get("outcome") or doc.get("webhook_outcome") or "?"
    ho = handoff_yes(doc)
    dur, dur_note = duration_s(doc)
    ccp = confirm_connect_plays(doc)
    seq = clip_sequence(doc)
    print("=" * 72)
    dur_disp = dur if dur is not None else f"n/a ({dur_note})"
    print(
        f"call_id={cid}\toutcome={out}\thandoff={ho}\t"
        f"duration_s={dur_disp}\t"
        f"confirm_connect_plays={ccp}\tclip_count={len(seq)}"
    )
    if dur is not None and dur_note:
        print(f"duration_note: {dur_note}")
    print("clip_sequence:", " -> ".join(seq) if seq else "(empty)")

    measured, estimated = clip_timing_table(doc)
    if measured or estimated:
        print(f"clip_timing measured n={len(measured)} estimated n={len(estimated)} (latency tables: measured only)")
        for row in sorted(measured, key=lambda r: r["clip"])[:8]:
            print(f"  measured {row['clip']}: {row['duration_s']:.3f}s ({row['source']})")
        if len(measured) > 8:
            print(f"  ... +{len(measured) - 8} more measured")
        for row in sorted(estimated, key=lambda r: r["clip"]):
            print(f"  estimated {row['clip']}: {row['duration_s']:.3f}s (excluded from latency tables)")
    llm_note = (doc.get("chat_harness") or {}).get("llm_wall_clock_note")
    if llm_note:
        print(f"llm_wall_clock: {llm_note}")

    for turn in doc.get("scripted_turns") or []:
        if not turn.get("caller"):
            continue
        text = turn["caller"]
        rule = turn.get("rule_label") or turn.get("intent") or ""
        llm = intent_llm_for_text(doc, text)
        acc = turn.get("accepted_by") or ""
        gate = turn.get("gate_action") or ""
        print(
            f"  turn state={turn.get('state')} text={text!r} "
            f"rule_label={rule!r} intent_llm={llm!r} "
            f"accepted_by={acc!r} gate_action={gate!r}"
        )

    flags: list[str] = []
    if ho and not rule_cue_handoff_events(doc) and ccp == 0:
        flags.append("handoff without rule cue or confirm_connect in events")
    for t_ms, msg in gate_events(doc):
        flags.append(f"gate_would_drop t_ms={t_ms}: {msg}")
    for f in dead_air_gaps_measured(doc):
        flags.append(f)
    # Same clip 3+ in a row
    prev = None
    run = 0
    same_clip_flagged: set[str] = set()
    for c in seq:
        if c == prev:
            run += 1
            if run >= 3 and c not in same_clip_flagged:
                same_clip_flagged.add(c)
                flags.append(f"same_clip_3x: {c}")
        else:
            prev = c
            run = 1
    if (seq and (doc.get("outcome") or "").endswith("goodbye")) or "goodbye" in seq[-3:]:
        after_goodbye = False
        for row in doc.get("transcript") or []:
            if after_goodbye and row.get("role") == "assistant":
                flags.append("agent_speech_after_goodbye")
            if row.get("source") == "clip" and row.get("text") == "goodbye":
                after_goodbye = True
    if (doc.get("outcome") or "") == "agent_unavailable":
        flags.append("outcome=agent_unavailable")
    if not ho and out not in ("handoff_to_ai", "connected_to_ai") and not stop_agent_called(doc):
        # Non-handoff exit should tear down agent if preconnect started
        pre = any(
            (r.get("event") == "preconnect_start")
            for r in (doc.get("call") or {}).get("events") or []
        )
        if pre:
            flags.append("stop_agent not logged on non-handoff exit (preconnect was started)")
    live = agent_live_t_ms(doc)
    if live is not None:
        for turn in doc.get("scripted_turns") or []:
            t_ms = turn.get("t_ms") or 0
            if t_ms > live:
                for c in turn.get("clips") or []:
                    if c in ("one_moment", "hold_2", "wait_2"):
                        flags.append(f"hold clip {c} after agent_live t_ms={t_ms}")

    print("FLAGGED:")
    if flags:
        for f in flags:
            print(f"  - {f}")
    else:
        print("  (none)")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--since", required=True, help="ISO timestamp (UTC); only calls at or after this time")
    p.add_argument("--dir", default="recordings", help="Directory with call-*.json")
    args = p.parse_args()
    since = parse_iso(args.since)
    root = Path(args.dir)
    if not root.is_dir():
        print(f"ERROR: not a directory: {root}", file=sys.stderr)
        return 2
    paths = sorted(root.glob("call-*.json"))
    if not paths:
        # Also accept redacted fixtures named call_*.json under tests/data
        paths = sorted(root.glob("call_*.json"))
    matched = 0
    for path in paths:
        doc = json.loads(path.read_text(encoding="utf-8"))
        started = call_started(doc)
        if started is None:
            # Fixtures without started_at: include if filename suggests a date.
            started = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            print(f"NOTE: {path.name} using file mtime as started_at", file=sys.stderr)
        if started < since:
            continue
        matched += 1
        analyze_one(path)
    if matched == 0:
        print(f"No call JSON under {root} at or after {since.isoformat()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())