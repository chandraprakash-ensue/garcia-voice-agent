"""Append draft clip proposals from UNCLEAR turns in call-*.json (offline)."""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = ROOT / "recordings"
OUT = ROOT / "script" / "candidates.jsonl"

_PHONE_RE = re.compile(r"\+?\d{10,}")
_SID_RE = re.compile(r"CA[a-f0-9]{32}", re.I)


def redact(text: str) -> str:
    text = _SID_RE.sub("[call]", text)
    return _PHONE_RE.sub("[phone]", text)


def main() -> None:
    by_key: dict[str, list[str]] = defaultdict(list)
    for path in sorted(RECORDINGS.glob("call-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for turn in data.get("scripted_turns") or data.get("turns") or []:
            if turn.get("intent") != "UNCLEAR":
                continue
            lr = turn.get("line_router") or {}
            if lr.get("would_have_played") or turn.get("router_clip"):
                continue
            txt = redact((turn.get("caller") or "").strip())
            if not txt:
                continue
            by_key[txt.lower()].append(txt)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    with OUT.open("a", encoding="utf-8") as fh:
        for norm, samples in by_key.items():
            if len(samples) < 2:
                continue
            proposal = {
                "proposed_clip_id": f"candidate_{norm[:24].replace(' ', '_')}",
                "text": "",
                "states": ["offer"],
                "example_transcripts": samples[:5],
                "count_from_calls": len(samples),
                "status": "draft",
            }
            fh.write(json.dumps(proposal, ensure_ascii=False) + "\n")
            added += 1
    print(f"Appended {added} proposals to {OUT}")


if __name__ == "__main__":
    main()