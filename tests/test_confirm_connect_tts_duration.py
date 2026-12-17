"""Real Sarvam TTS duration for confirm_connect when API key is set."""

import os
import sys
import tempfile
import wave
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)

from clip_set import SAMPLE_RATE, SAMPLE_WIDTH, clip_names_for_flow, load_clip_set  # noqa: E402


def _wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 100)


def main() -> None:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        print("SARVAM_API_KEY: not set — skip real TTS duration")
        return
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as td:
        audio = Path(td) / "audio"
        cache = Path(td) / "cache"
        for name in clip_names_for_flow("v4"):
            if name != "confirm_connect":
                _wav(audio / "en" / f"{name}.wav")
        cs = load_clip_set(
            audio,
            allow_missing_hi=True,
            names=clip_names_for_flow("v4"),
            allow_missing_en=frozenset({"confirm_connect"}),
        )
        from tts_clip_set import fill_clip_set_tts_clips_sync

        fill_clip_set_tts_clips_sync(
            cs, root / "script" / "lines.json", cache, ("confirm_connect",), script_flow="v4"
        )
        pcm = cs.get("confirm_connect", "en")
        assert pcm
        dur = len(pcm) / (SAMPLE_RATE * SAMPLE_WIDTH)
        print(f"confirm_connect TTS duration_s={dur:.3f}")
    print("ALL PASSED")


if __name__ == "__main__":
    main()