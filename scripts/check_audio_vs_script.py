#!/usr/bin/env python3
"""Compare audio/en WAVs to script/lines.json and report loudness.

Checks:
- every CLIP_NAMES entry has audio/en/<name>.wav
- every WAV name is in the script
- text hash vs manifest (reports clips whose JSON text changed)
- raw peak / RMS per WAV (recorded takes were often quiet, peak ~3000)
"""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from clip_set import CLIP_NAMES, SAMPLE_RATE  # noqa: E402
from paths import AUDIO, SCRIPT_LINES  # noqa: E402
from script_voice import load_script_lines  # noqa: E402

MANIFEST_DEFAULT = ROOT / "script" / "text_hashes.json"


def wav_stats(path: Path) -> dict:
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        channels = w.getnchannels()
        width = w.getsampwidth()
        frames = w.readframes(w.getnframes())
    samples = array.array("h")
    samples.frombytes(frames)
    if not samples:
        return {"peak": 0, "rms": 0.0, "duration_s": 0.0, "rate": rate, "channels": channels, "width": width}
    peak = max(abs(x) for x in samples)
    rms = (sum(x * x for x in samples) / len(samples)) ** 0.5
    return {
        "peak": peak,
        "rms": float(rms),
        "duration_s": len(samples) / rate,
        "rate": rate,
        "channels": channels,
        "width": width,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lines", type=Path, default=SCRIPT_LINES)
    parser.add_argument("--audio", type=Path, default=AUDIO / "en")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_DEFAULT)
    parser.add_argument("--write-manifest", action="store_true")
    args = parser.parse_args()

    lines = load_script_lines(args.lines)
    en_dir = args.audio
    status = 0

    missing_wav = [n for n in CLIP_NAMES if not (en_dir / f"{n}.wav").is_file()]
    extra_wav = sorted(
        p.stem for p in en_dir.glob("*.wav") if p.stem not in CLIP_NAMES
    ) if en_dir.is_dir() else []

    if missing_wav:
        print("MISSING WAV:", ", ".join(missing_wav))
        status = 1
    if extra_wav:
        print("EXTRA WAV (not in CLIP_NAMES):", ", ".join(extra_wav))

    hashes = {name: hashlib.sha256(lines.text_for(name).encode("utf-8")).hexdigest() for name in CLIP_NAMES}
    prev = {}
    if args.manifest.is_file():
        prev = json.loads(args.manifest.read_text(encoding="utf-8"))
        changed = [n for n in CLIP_NAMES if prev.get(n) and prev[n] != hashes[n]]
        if changed:
            print("TEXT CHANGED since last manifest:", ", ".join(changed))
            status = 1
        else:
            print("text hashes match manifest")
    else:
        print(f"no manifest at {args.manifest} (use --write-manifest)")

    if args.write_manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.manifest}")

    print("\nclip\tpeak\trms\tdur_s\trate")
    for name in CLIP_NAMES:
        path = en_dir / f"{name}.wav"
        if not path.is_file():
            continue
        s = wav_stats(path)
        note = ""
        if s["peak"] < 4000:
            note = "\t# quiet (peak < 4000; TTS target often higher)"
        print(f"{name}\t{s['peak']}\t{s['rms']:.1f}\t{s['duration_s']:.2f}\t{s['rate']}{note}")

    return status


if __name__ == "__main__":
    raise SystemExit(main())
