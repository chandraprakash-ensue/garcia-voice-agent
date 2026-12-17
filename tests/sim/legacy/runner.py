#!/usr/bin/env python3
"""50-persona dialog sim (reuses CallFlow + classify rules; optional intent LLM)."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

from classify import classify  # noqa: E402
from flow import CallFlow  # noqa: E402
from script_voice import load_script_lines  # noqa: E402
from scoring import hard_fails  # noqa: E402

PERSONAS = Path(__file__).resolve().parent / "personas.json"
INTENT = os.getenv("INTENT_LLM", "off")
LANG_LOCK = os.getenv("LANGUAGE_LOCK", "en")


_LINES = load_script_lines(ROOT / "script" / "lines.json", script_flow="v4")


def clip_text(name: str, lang: str = "en") -> str:
    try:
        return _LINES.text_for(name, lang=lang)
    except Exception:
        return name


def parse_event(token: str) -> tuple[str, str | None]:
    if token.startswith("[silence]"):
        return "", "silence"
    if token.startswith("[hangup]"):
        return "", "hangup"
    if token.startswith("[noise:") and token.endswith("]"):
        return token[7:-1], None
    if token == "[interrupt]":
        return "", "interrupt"
    return token, None


def run_persona(persona: dict) -> dict:
    f = CallFlow(script_flow="v4", language_lock=LANG_LOCK or None)
    f.played.add("greet")
    turns = []
    confirm_count = 0
    transfer_started = False
    terminated = False
    for raw in persona.get("caller_script") or []:
        if len(turns) >= 12:
            break
        text, ev = parse_event(raw)
        if ev == "hangup":
            break
        if ev == "silence" or not text:
            step = f.on_silence()
            label = "SILENCE"
        else:
            label = classify(text)
            step = f.on_reply(text)
        confirm_count += sum(1 for c in step.clips if c == "confirm_connect")
        if any(c in ("offer", "offer_short", "bridge_ai", "send_info") for c in step.clips):
            transfer_started = True
        clip_txt = [clip_text(c) for c in step.clips]
        turns.append(
            {
                "caller": text or "[silence]",
                "intent": f.label,
                "rule_label": label,
                "clips": list(step.clips),
                "clip_text": clip_txt,
                "then": step.then,
                "outcome": step.outcome,
                "state": f.state,
                "confirm_connect_played": f.confirm_connect_played,
            }
        )
        if step.then in ("ai", "hangup"):
            terminated = True
            break
    body = {
        "persona": persona,
        "turns": turns,
        "terminated": terminated,
        "confirm_connect_count": confirm_count,
        "transfer_started": transfer_started,
        "intent_llm_mode": INTENT,
        "language_lock": LANG_LOCK,
        "finished_outcome": f.outcome,
    }
    body["hard_fails"] = hard_fails(body)
    return body


def main() -> None:
    if not PERSONAS.exists():
        from generate_personas import main as gen

        gen()
    personas = json.loads(PERSONAS.read_text(encoding="utf-8"))
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(__file__).resolve().parent / "runs" / ts
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for p in personas:
        tr = run_persona(p)
        path = out_dir / f"{p['id']}.json"
        path.write_text(json.dumps(tr, indent=2, ensure_ascii=False), encoding="utf-8")
        results.append(tr)
    summary = {
        "run_dir": str(out_dir),
        "count": len(results),
        "hard_fail_personas": [r["persona"]["id"] for r in results if r["hard_fails"]],
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()