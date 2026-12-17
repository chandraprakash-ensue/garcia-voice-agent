#!/usr/bin/env python3
"""Trace busy_offer then silence ladder (v4 flow only)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from flow import CallFlow  # noqa: E402


def main() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    steps = []
    s = f.on_reply("no")
    steps.append(("caller: no", s.clips, s.then, s.outcome, f.state, f.silence_steps))
    f.on_reply.__doc__  # silence via on_silence
    for i in range(1, 8):
        ss = f.on_silence()
        steps.append((f"silence#{i}", ss.clips, ss.then, ss.outcome, f.state, f.silence_steps))
        if ss.then == "hangup":
            break
    for row in steps:
        print("\t".join(str(x) for x in row))
    print(f"finished={f.finished} outcome={f.outcome}")


if __name__ == "__main__":
    main()