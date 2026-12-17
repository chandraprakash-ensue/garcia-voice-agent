"""Recorded v4 boot without Sarvam: confirm_connect missing must not crash."""

import os
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from clip_set import clip_names_for_flow, load_clip_set  # noqa: E402


def make_wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 200)


def boot_like_agent(audio: Path, script: Path, cache: Path, *, api_key: str | None) -> tuple[str, list[str]]:
    """Mirror agent.py recorded branch (no full agent import)."""
    os.environ["SARVAM_API_KEY"] = api_key or ""
    logs: list[str] = []
    names = clip_names_for_flow("v4")
    missing = [n for n in names if not (audio / "en" / f"{n}.wav").is_file()]
    allow = frozenset()
    tts_fill: tuple[str, ...] = ()
    if missing == ["confirm_connect"]:
        allow = frozenset({"confirm_connect"})
        tts_fill = ("confirm_connect",)
    elif missing:
        raise RuntimeError(f"unexpected missing {missing}")
    cs = load_clip_set(audio, allow_missing_hi=True, names=names, allow_missing_en=allow)
    if tts_fill:
        try:
            from tts_clip_set import fill_clip_set_tts_clips_sync

            fill_clip_set_tts_clips_sync(
                cs, script, cache, tts_fill, script_flow="v4"
            )
            pcm = cs.get("confirm_connect", "en")
            if pcm:
                from clip_set import SAMPLE_RATE, SAMPLE_WIDTH

                logs.append(f"confirm_connect_duration_s={len(pcm)/(SAMPLE_RATE*SAMPLE_WIDTH):.3f}")
        except RuntimeError as exc:
            logs.append(f"startup_clip_unavailable={exc}")
    return "ok", logs


def test_no_api_no_crash() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        audio = root / "audio"
        cache = root / "cache"
        script = Path(__file__).resolve().parents[1] / "script" / "lines.json"
        for name in clip_names_for_flow("v4"):
            if name != "confirm_connect":
                make_wav(audio / "en" / f"{name}.wav")
        status, logs = boot_like_agent(audio, script, cache, api_key=None)
        assert status == "ok"
        assert any("startup_clip_unavailable" in x for x in logs), logs
        cs = load_clip_set(
            audio, allow_missing_hi=True, names=clip_names_for_flow("v4"), allow_missing_en=frozenset({"confirm_connect"})
        )
        assert cs.get("confirm_connect", "en") is None
    print("boot_no_api:", logs)
    print("no_api_no_crash ok")


def test_confirm_connect_line_text() -> None:
    from script_voice import load_script_lines

    lines = load_script_lines(
        Path(__file__).resolve().parents[1] / "script" / "lines.json", script_flow="v4"
    )
    text = lines.text_for("confirm_connect")
    print(f"confirm_connect_script_text={text!r}")
    print("line_text ok")


if __name__ == "__main__":
    test_confirm_connect_line_text()
    test_no_api_no_crash()
    print("ALL PASSED")