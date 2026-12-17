"""script/lines.json loader validation."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from clip_set import CLIP_NAMES, CLIP_NAMES_V4, clip_names_for_flow  # noqa: E402
from script_voice import load_script_lines  # noqa: E402


def _minimal_clips(names=CLIP_NAMES, **overrides) -> dict:
    clips = {name: {"text": f"Line for {name}."} for name in names}
    clips.update(overrides)
    return clips


def test_load_v1_ok() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        path.write_text(
            json.dumps({"version": 1, "clips": _minimal_clips()}),
            encoding="utf-8",
        )
        lines = load_script_lines(path, script_flow="v3")
        assert lines.version == 1
        assert lines.text_for("greet") == "Line for greet."
    print("load v1 ok")


def test_load_v2_ok() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        path.write_text(
            json.dumps({"version": 2, "clips": _minimal_clips()}),
            encoding="utf-8",
        )
        lines = load_script_lines(path, script_flow="v3")
        assert lines.version == 2
    print("load v2 ok")


def test_tts_text_preferred() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        clips = _minimal_clips(
            greet={"text": "Ensue Soft", "tts_text": "In-sue Soft"},
        )
        path.write_text(json.dumps({"version": 2, "clips": clips}), encoding="utf-8")
        lines = load_script_lines(path)
        assert lines.text_for("greet") == "Ensue Soft"
        assert lines.tts_input_for("greet") == "In-sue Soft"
    print("tts_text preferred ok")


def test_missing_english_fails() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        clips = _minimal_clips()
        del clips["greet"]
        path.write_text(json.dumps({"version": 2, "clips": clips}), encoding="utf-8")
        try:
            load_script_lines(path, script_flow="v3")
            raise AssertionError("expected ValueError")
        except ValueError as exc:
            assert "greet" in str(exc)
    print("missing clip fails ok")


def test_blank_text_fails() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        clips = _minimal_clips(hook={"text": "   "})
        path.write_text(json.dumps({"version": 2, "clips": clips}), encoding="utf-8")
        try:
            load_script_lines(path)
            raise AssertionError("expected ValueError")
        except ValueError as exc:
            assert "hook" in str(exc)
    print("blank text fails ok")


def test_extra_clips_are_warning_not_error() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        clips = _minimal_clips()
        clips["pitch_value"] = {"text": "extra for v3 flow"}
        path.write_text(json.dumps({"version": 2, "clips": clips}), encoding="utf-8")
        lines = load_script_lines(path, script_flow="v3")
        assert "pitch_value" not in lines.clips
        assert "greet" in lines.clips
    print("extra clips warning ok")


def test_v4_requires_new_names() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        path.write_text(
            json.dumps({"version": 2, "clips": _minimal_clips(CLIP_NAMES)}),
            encoding="utf-8",
        )
        try:
            load_script_lines(path, script_flow="v4")
            raise AssertionError("expected ValueError")
        except ValueError as exc:
            assert "pitch_value" in str(exc) or "still_there" in str(exc)
    print("v4 missing names fails ok")


def test_v4_full_load() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lines.json"
        path.write_text(
            json.dumps({"version": 2, "clips": _minimal_clips(CLIP_NAMES_V4)}),
            encoding="utf-8",
        )
        lines = load_script_lines(path, script_flow="v4")
        assert len(lines.clips) == len(CLIP_NAMES_V4)
    print("v4 full load ok")


def test_repo_lines_json() -> None:
    root = Path(__file__).resolve().parents[1] / "script" / "lines.json"
    # Default v3: only needs the 17 production names (extras ignored).
    lines_v3 = load_script_lines(root, script_flow="v3")
    for name in CLIP_NAMES:
        assert lines_v3.text_for(name).strip()
    lines_v4 = load_script_lines(root, script_flow="v4")
    for name in CLIP_NAMES_V4:
        assert lines_v4.text_for(name).strip()
    from script_meta import validate_v4_router_metadata

    validate_v4_router_metadata(lines_v4)
    assert clip_names_for_flow("v3") == CLIP_NAMES
    assert len(clip_names_for_flow("v4")) == len(CLIP_NAMES_V4)
    print("repo lines.json ok")


def test_v4_recorded_missing_check() -> None:
    """Mirror agent.py: v4 + recorded without WAVs must name missing clips."""
    from pathlib import Path as P

    audio = P(__file__).resolve().parents[1] / "audio" / "en"
    missing = [n for n in CLIP_NAMES_V4 if not (audio / f"{n}.wav").is_file()]
    assert len(missing) >= 24, missing
    assert "pitch_value" in missing
    print("v4 recorded would fail fast ok")


if __name__ == "__main__":
    test_load_v1_ok()
    test_load_v2_ok()
    test_tts_text_preferred()
    test_missing_english_fails()
    test_blank_text_fails()
    test_extra_clips_are_warning_not_error()
    test_v4_requires_new_names()
    test_v4_full_load()
    test_repo_lines_json()
    test_v4_recorded_missing_check()
    print("ALL PASSED")
