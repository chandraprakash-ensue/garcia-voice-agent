"""Recorded startup tolerates missing confirm_connect.wav (TTS fill at load)."""

import sys
import tempfile
import wave
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from clip_set import clip_names_for_flow, load_clip_set  # noqa: E402
from tts_clip_set import fill_clip_set_tts_clips_sync  # noqa: E402


def make_wav(path: Path, n: int = 400) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * n)


def test_load_recorded_missing_confirm_connect_then_tts_fill() -> None:
    names = clip_names_for_flow("v4")

    async def fake_synth(tts_string: str, clip_name: str = "") -> bytes:
        return b"\x01\x00" * 800

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cache = root / "cache"
        script = Path(__file__).resolve().parents[1] / "script" / "lines.json"
        for name in names:
            if name == "confirm_connect":
                continue
            make_wav(root / "en" / f"{name}.wav")
        cs = load_clip_set(
            root, allow_missing_hi=True, names=names, allow_missing_en=frozenset({"confirm_connect"})
        )
        assert getattr(cs, "missing_en_fallback", []) == ["confirm_connect"]
        assert cs.get("confirm_connect", "en") is None
        fill_clip_set_tts_clips_sync(
            cs,
            script,
            cache,
            ("confirm_connect",),
            script_flow="v4",
            synthesize_fn=fake_synth,
        )
        pcm = cs.get("confirm_connect", "en")
        assert pcm is not None and len(pcm) > 100
        print("recorded startup confirm_connect TTS fill ok")


if __name__ == "__main__":
    test_load_recorded_missing_confirm_connect_then_tts_fill()
    print("ALL PASSED")