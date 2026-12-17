#!/usr/bin/env python3
"""Emit a recording sheet from script/lines.json (uses text, ignores tts_text)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from clip_set import CLIP_NAMES  # noqa: E402
from paths import SCRIPT_LINES  # noqa: E402
from script_voice import load_script_lines  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lines", type=Path, default=SCRIPT_LINES)
    parser.add_argument("-o", "--out", type=Path, default=None)
    args = parser.parse_args()
    lines = load_script_lines(args.lines)
    rows = ["clip\tlanguage\ttext"]
    for name in CLIP_NAMES:
        rows.append(f"{name}\ten\t{lines.text_for(name)}")
    body = "\n".join(rows) + "\n"
    if args.out:
        args.out.write_text(body, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(body, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
