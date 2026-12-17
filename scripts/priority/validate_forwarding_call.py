#!/usr/bin/env python3
"""Validate live call-*.json for P2 forwarding / listen checks (F-01..F-05)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _events(doc: dict) -> list[dict]:
    return list((doc.get("call") or {}).get("events") or [])


def _init(doc: dict) -> list[dict]:
    return list(doc.get("initialization") or [])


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


def validate(doc: dict) -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []
    outcome = (doc.get("outcome") or doc.get("webhook_outcome") or "").lower()
    ev = _events(doc)
    init = _init(doc)

    # F-01
    handoff = "handoff" in outcome
    out.append(
        (
            "F-01 handoff outcome",
            handoff,
            outcome or "missing outcome",
        )
    )

    # F-02 bridge markers
    agent_conn = _last_t_ms(init, "agent_connected")
    handoff_done = _last_t_ms(ev, "handoff_complete")
    ok02 = handoff and agent_conn is not None and handoff_done is not None
    out.append(
        (
            "F-02 agent_connected + handoff_complete",
            ok02,
            f"agent_connected={agent_conn} handoff_complete={handoff_done}",
        )
    )

    # F-03 preconnect (optional)
    pre = _last_t_ms(init, "preconnect_started")
    start_agent = _last_t_ms(init, "start_agent")
    if pre is not None:
        out.append(
            (
                "F-03 preconnect_started before start_agent",
                start_agent is not None and start_agent >= pre,
                f"pre={pre} start_agent={start_agent}",
            )
        )
    else:
        out.append(("F-03 preconnect", True, "no preconnect_started (cold path)"))

    # F-04 release after connecting clip (agent audio gate)
    conn_start = _last_t_ms(ev, "clip_started", substr="connecting")
    conn_end = _last_t_ms(ev, "clip_ended", substr="connecting")
    ok04 = True
    detail04 = "n/a"
    if handoff and conn_start is not None and handoff_done is not None:
        ok04 = handoff_done >= (conn_end or conn_start)
        detail04 = f"clip_end={conn_end} handoff_complete={handoff_done}"
    out.append(("F-04 handoff after connecting clip", ok04, detail04))

    # F-05 caller/agent transcript after handoff (heuristic)
    trans = doc.get("ai_transcript") or []
    call_say = [
        r
        for r in (doc.get("transcript") or [])
        if r.get("role") in ("user", "assistant") and (r.get("source") == "agent" or r.get("source") == "script")
    ]
    post = trans or [r for r in call_say if (r.get("t_ms") or 0) >= (handoff_done or 0)]
    out.append(
        (
            "F-05 post-handoff transcript lines",
            (not handoff) or len(post) > 0,
            f"ai_transcript={len(trans)} post_lines={len(post)}",
        )
    )

    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json", type=Path, nargs="+")
    args = ap.parse_args()
    failed = 0
    for path in args.json:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"{path.name}: SKIP {e}", file=sys.stderr)
            failed += 1
            continue
        print(f"=== {path.name} ===")
        for check, ok, detail in validate(doc):
            tag = "PASS" if ok else "FAIL"
            print(f"  [{tag}] {check}: {detail}")
            if not ok:
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())