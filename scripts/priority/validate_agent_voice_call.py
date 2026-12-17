#!/usr/bin/env python3
"""Validate live call-*.json for P1 agent voice checks (V-01..V-06)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _events(doc: dict) -> list[dict]:
    return list((doc.get("call") or {}).get("events") or [])


def _init(doc: dict) -> list[dict]:
    return list(doc.get("initialization") or [])


def _transcript(doc: dict) -> list[dict]:
    return list(doc.get("transcript") or [])


def _last_t_ms(rows: list[dict], event: str, *, substr: str = "") -> float | None:
    t = None
    for row in rows:
        if row.get("event") != event:
            continue
        msg = row.get("message") or ""
        if substr and substr not in msg:
            continue
        if row.get("t_ms") is not None:
            t = float(row["t_ms"])
    return t


def _lines_after(rows: list[dict], t_min: float, *, source: str = "", role: str = "") -> list[dict]:
    out: list[dict] = []
    for row in rows:
        t = row.get("t_ms")
        if t is None or float(t) < t_min:
            continue
        if source and row.get("source") != source:
            continue
        if role and row.get("role") != role:
            continue
        out.append(row)
    return out


def validate(
    doc: dict,
    json_path: Path,
    *,
    max_dead_air_ms: float,
) -> list[tuple[str, str, str]]:
    """Return (check_id, status, detail) where status is PASS|FAIL|WARN|SKIP."""
    out: list[tuple[str, str, str]] = []
    outcome = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    if "handoff" not in outcome:
        return [("V-ALL", "SKIP", f"not a handoff call ({outcome or '?'})")]

    ev = _events(doc)
    init = _init(doc)
    trans = _transcript(doc)
    handoff_ms = _last_t_ms(ev, "handoff_complete")
    conn_end = _last_t_ms(ev, "clip_ended", substr="connecting")
    yes_ms = _last_t_ms(ev, "yes_detected")

    # V-01 Agent path starts after connecting disclosure
    if handoff_ms is not None and conn_end is not None:
        ok = handoff_ms >= conn_end - 50
        out.append(
            (
                "V-01 handoff after connecting clip",
                "PASS" if ok else "FAIL",
                f"clip_end={conn_end} handoff_complete={handoff_ms} delta={handoff_ms - conn_end:.0f}ms",
            )
        )
    else:
        out.append(("V-01 handoff after connecting clip", "FAIL", "missing handoff_complete or connecting clip_end"))

    # V-02 Held buffer until yes (preconnect path)
    held = False
    for row in init:
        if row.get("event") != "first_agent_audio":
            continue
        msg = row.get("message") or ""
        held = "held until the yes" in msg.lower()
        break
    out.append(
        (
            "V-02 agent audio was held pre-yes",
            "PASS" if held else "WARN",
            "first_agent_audio marked held" if held else "no held marker (cold dial or no preconnect audio)",
        )
    )

    # V-03 Agent audio sent to Twilio post-handoff
    twilio = (doc.get("call") or {}).get("twilio_send") or {}
    chunks = int(twilio.get("chunks") or 0)
    out.append(
        (
            "V-03 outbound audio chunks",
            "PASS" if chunks > 0 else "FAIL",
            f"twilio_send.chunks={chunks} clears={twilio.get('clears', 0)}",
        )
    )

    # V-04 Agent spoke (assistant lines on agent source)
    agent_assistant = [
        r
        for r in trans
        if r.get("source") == "agent" and r.get("role") == "assistant" and (r.get("text") or r.get("content"))
    ]
    ai_rows = doc.get("ai_transcript") or []
    text_ok = bool(agent_assistant) or any(
        r.get("role") == "assistant" and (r.get("content") or "").strip() for r in ai_rows
    )
    sample = ""
    if agent_assistant:
        sample = str(agent_assistant[0].get("text") or agent_assistant[0].get("content"))[:80]
    elif ai_rows:
        for r in ai_rows:
            if r.get("role") == "assistant":
                sample = str(r.get("content", ""))[:80]
                break
    out.append(
        (
            "V-04 agent assistant transcript",
            "PASS" if text_ok else "FAIL",
            f"lines={len(agent_assistant)} ai_transcript={len(ai_rows)} sample={sample!r}",
        )
    )

    # V-05 Dead air: handoff_complete → first agent assistant line
    if handoff_ms is not None:
        after = _lines_after(trans, handoff_ms, source="agent", role="assistant")
        if not after:
            after = [
                r
                for r in ai_rows
                if r.get("role") == "assistant" and float(r.get("t_ms") or 0) >= handoff_ms
            ]
        if after:
            first_t = float(after[0].get("t_ms") or 0)
            gap = first_t - handoff_ms
            if gap <= max_dead_air_ms:
                st = "PASS"
            else:
                st = "WARN"
            out.append(
                (
                    "V-05 handoff to first agent speech",
                    st,
                    f"gap_ms={gap:.0f} (limit {max_dead_air_ms:.0f}) first_at={first_t}",
                )
            )
        else:
            out.append(("V-05 handoff to first agent speech", "FAIL", "no agent assistant line after handoff"))
    else:
        out.append(("V-05 handoff to first agent speech", "FAIL", "no handoff_complete"))

    # V-06 Caller heard by agent (user lines on agent source after handoff)
    user_agent = _lines_after(trans, handoff_ms or 0, source="agent", role="user")
    ai_user = [r for r in ai_rows if r.get("role") == "user"]
    bidir = bool(user_agent) or bool(ai_user)
    out.append(
        (
            "V-06 caller on agent leg (listen-back)",
            "PASS" if bidir else "WARN",
            f"transcript_user_agent={len(user_agent)} ai_transcript_user={len(ai_user)}",
        )
    )

    wav_name = doc.get("local_recording") or doc.get("twilio_recording")
    wav_path = None
    if wav_name:
        cand = json_path.parent / Path(wav_name).name
        if cand.is_file():
            wav_path = cand
    if wav_path:
        out.append(("V-04b local wav for manual listen", "PASS", str(wav_path)))
    else:
        out.append(
            (
                "V-04b local wav for manual listen",
                "WARN",
                f"file missing next to json ({wav_name or 'no name in json'})",
            )
        )

    if yes_ms is not None and handoff_ms is not None:
        out.append(
            (
                "V-timing yes→handoff",
                "PASS",
                f"{handoff_ms - yes_ms:.0f}ms (mostly connecting clip)",
            )
        )

    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json", type=Path, nargs="+")
    ap.add_argument(
        "--max-dead-air-ms",
        type=float,
        default=20000.0,
        help="V-05: WARN if first agent speech is later than this after handoff_complete",
    )
    args = ap.parse_args()
    failures = 0
    for path in args.json:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"{path.name}: SKIP {e}", file=sys.stderr)
            failures += 1
            continue
        print(f"=== {path.name} (P1 agent voice) ===")
        rows = validate(doc, path, max_dead_air_ms=args.max_dead_air_ms)
        for check, status, detail in rows:
            print(f"  [{status}] {check}: {detail}")
            if status == "FAIL":
                failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())