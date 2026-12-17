#!/usr/bin/env python3
"""LLM ACCEPT without rule cue — JSON report with per-turn evidence."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from stt_noise import has_rule_accept_cue  # noqa: E402

CONNECT_ASK = frozenset(
    {"offer", "offer_short", "bridge_ai", "send_info", "offer_alt", "offer_final", "confirm_connect"}
)


def _turns(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("scripted_turns") or data.get("turns") or []


def _llm_used(data: dict, turn: dict, index: int) -> bool:
    if turn.get("intent_llm", {}).get("used"):
        return True
    src = (turn.get("intent_source") or "").lower()
    return src in ("llm", "intent_llm") and (turn.get("intent") or "").upper() in (
        "YES_EXPLICIT",
        "YES_WEAK",
        "INTERESTED",
    )


def _evidence(
    text: str,
    state: str,
    playing: str,
    clips: list,
    connect_ask: bool,
    nxt: list[str],
) -> tuple[str, str]:
    n1 = nxt[0] if nxt else "(none)"
    n2 = nxt[1] if len(nxt) > 1 else "(none)"
    phantom = any("\u0b00" <= c <= "\u0b7f" for c in text)
    if not text.strip():
        return "unclear", f"state={state} last_clip={playing!r} empty caller; next={n1!r},{n2!r}"
    if "confirm_connect" in clips:
        return "real", (
            f"state={state} playing={playing!r} caller={text!r} -> clips={clips}; "
            f"next={n1!r},{n2!r}; routed confirm_connect after LLM UNCLEAR"
        )
    if connect_ask and "connecting" in clips and not has_rule_accept_cue(text):
        if phantom:
            return "phantom", (
                f"state={state} playing={playing!r} caller={text!r} -> {clips}; "
                f"next={n1!r},{n2!r}; Odia script at connect-ask"
            )
        return "unclear", (
            f"state={state} playing={playing!r} caller={text!r} -> {clips}; "
            f"next={n1!r},{n2!r}; LLM ACCEPT without rule cue"
        )
    if connect_ask and has_rule_accept_cue(text):
        return "real", (
            f"state={state} caller={text!r} rule cue at connect-ask -> {clips}; next={n1!r},{n2!r}"
        )
    return "unclear", (
        f"state={state} playing={playing!r} clips={clips} connect_ask={connect_ask} "
        f"caller={text!r} next={n1!r},{n2!r}"
    )


def main() -> None:
    out: list[dict] = []
    for path in sorted((ROOT / "recordings").glob("call-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        turns = _turns(path)
        for i, turn in enumerate(turns):
            if not _llm_used(data, turn, i):
                continue
            text = (turn.get("caller") or "").strip()
            if has_rule_accept_cue(text):
                continue
            state = turn.get("state") or ""
            playing = turn.get("playing_clip") or turn.get("last_clip") or ""
            clips = list(turn.get("clips") or [])
            connect_ask = (
                playing in CONNECT_ASK
                or (state.lower() == "offer" and "offer" in clips)
                or state.lower() == "offer"
            )
            nxt = [
                (turns[i + j].get("caller") or "").strip()
                for j in (1, 2)
                if i + j < len(turns)
            ]
            label, evidence = _evidence(text, state, playing, clips, connect_ask, nxt)
            out.append(
                {
                    "file": path.name,
                    "turn_index": i,
                    "state": state,
                    "playing_clip": playing,
                    "connect_ask": connect_ask,
                    "caller_text": text,
                    "clips": clips,
                    "next_caller_1": nxt[0] if nxt else "",
                    "next_caller_2": nxt[1] if len(nxt) > 1 else "",
                    "label": label,
                    "evidence": evidence,
                }
            )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    v645 = [r for r in out if r["file"] == "call-20261119-140645.json"]
    if v645:
        r0 = v645[0]
        print(
            f"\n140645 verdict ({r0['label']}): {r0['evidence']}"
        )


if __name__ == "__main__":
    main()