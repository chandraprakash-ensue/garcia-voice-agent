"""Boot with API key present but TTS fill failing — no crash."""

import os
import sys
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from clip_set import clip_names_for_flow, load_clip_set  # noqa: E402


def _wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 100)


def boot_mirror(audio: Path, script: Path, cache: Path) -> tuple[list[str], object]:
    logs: list[str] = []
    names = clip_names_for_flow("v4")
    missing = [n for n in names if not (audio / "en" / f"{n}.wav").is_file()]
    allow = frozenset({"confirm_connect"}) if missing == ["confirm_connect"] else frozenset()
    cs = load_clip_set(audio, allow_missing_hi=True, names=names, allow_missing_en=allow)
    if missing == ["confirm_connect"]:
        try:
            from tts_clip_set import fill_clip_set_tts_clips_sync

            fill_clip_set_tts_clips_sync(
                cs, script, cache, ("confirm_connect",), script_flow="v4"
            )
        except (RuntimeError, TimeoutError) as exc:
            logs.append(f"startup_clip_unavailable={exc}")
    return logs, cs


def test_key_present_tts_fail_no_crash() -> None:
    os.environ["SARVAM_API_KEY"] = "test-key-headless-only"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        audio = root / "audio"
        cache = root / "cache"
        script = Path(__file__).resolve().parents[1] / "script" / "lines.json"
        for name in clip_names_for_flow("v4"):
            if name != "confirm_connect":
                _wav(audio / "en" / f"{name}.wav")
        with patch(
            "tts_clip_set.fill_clip_set_tts_clips_sync",
            side_effect=TimeoutError("mock TTS timeout"),
        ):
            logs, cs = boot_mirror(audio, script, cache)
    print("boot_logs:", logs)
    assert any("startup_clip_unavailable" in x for x in logs), logs
    assert cs.get("confirm_connect", "en") is None
    print("key_present_tts_fail ok")


if __name__ == "__main__":
    test_key_present_tts_fail_no_crash()
    print("ALL PASSED")