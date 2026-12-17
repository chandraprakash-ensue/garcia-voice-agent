"""TTS ClipSet: cache, normalize, English fallback. No live Sarvam."""

import array
import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from clip_set import CLIP_NAMES, SAMPLE_RATE, _trim_edge_silence  # noqa: E402
from script_voice import load_script_lines  # noqa: E402
import tts_clip_set  # noqa: E402


def _tone(seconds: float = 0.2, amp: int = 4000) -> bytes:
    n = int(SAMPLE_RATE * seconds)
    samples = array.array("h", (amp if (i // 40) % 2 == 0 else -amp for i in range(n)))
    return samples.tobytes()


def _write_lines(path: Path) -> None:
    clips = {name: {"text": f"Text for {name}."} for name in CLIP_NAMES}
    clips["greet"] = {"text": "Ensue Soft", "tts_text": "In-sue Soft"}
    path.write_text(json.dumps({"version": 1, "clips": clips}), encoding="utf-8")


def test_cache_key_changes() -> None:
    a = tts_clip_set.cache_key("hello", model="m", speaker="s", pace=1.0, temperature=0.6)
    b = tts_clip_set.cache_key("hello!", model="m", speaker="s", pace=1.0, temperature=0.6)
    c = tts_clip_set.cache_key("hello", model="m2", speaker="s", pace=1.0, temperature=0.6)
    d = tts_clip_set.cache_key("hello", model="m", speaker="s2", pace=1.0, temperature=0.6)
    assert a != b and a != c and a != d
    print("cache key changes ok")


def test_cache_miss_rules() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "x.pcm"
        assert tts_clip_set.read_cache(p) is None
        p.write_bytes(b"")
        assert tts_clip_set.read_cache(p) is None
        p.write_bytes(b"\x00")  # odd length
        assert tts_clip_set.read_cache(p) is None
        good = b"\x00\x01" * 10
        tts_clip_set.write_cache_atomic(p, good)
        assert tts_clip_set.read_cache(p) == good
    print("cache miss rules ok")


def test_edge_silence_trim() -> None:
    silence = array.array("h", [0] * int(SAMPLE_RATE * 0.3)).tobytes()
    voice = _tone(0.1)
    pcm = silence + voice + silence
    trimmed = _trim_edge_silence(pcm, SAMPLE_RATE)
    assert len(trimmed) < len(pcm)
    assert len(trimmed) >= len(voice) - 4
    print("edge silence trim ok")


async def test_build_with_mock_synth() -> None:
    calls = {"n": 0}

    async def fake_synth(text, *, clip_name="", **kwargs):
        calls["n"] += 1
        # First call for greet should see tts_text pronunciation.
        if clip_name == "greet":
            assert text == "In-sue Soft"
        return _tone(0.15, amp=3000)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        lines_path = root / "lines.json"
        cache = root / "cache"
        _write_lines(lines_path)
        clip_set = await tts_clip_set.build_tts_clip_set(
            lines_path, cache, synthesize_fn=fake_synth, concurrency=4
        )
        assert calls["n"] == len(CLIP_NAMES)
        en = clip_set.get("greet", "en")
        hi = clip_set.get("greet", "hi")
        assert en is not None and hi is not None
        assert en == hi  # English fallback
        ulaw = clip_set.get_ulaw("offer", "en")
        assert ulaw is not None and len(ulaw) % 160 == 0

        # Second build: all cache hits, zero synth calls.
        calls["n"] = 0
        clip_set2 = await tts_clip_set.build_tts_clip_set(
            lines_path, cache, synthesize_fn=fake_synth, concurrency=4
        )
        assert calls["n"] == 0
        assert clip_set2.get("greet", "en") is not None
        assert hasattr(clip_set2, "script_lines")
        assert load_script_lines(lines_path).tts_input_for("greet") == "In-sue Soft"
    print("build + cache hit ok")


async def test_synth_failure_raises() -> None:
    async def boom(text, *, clip_name="", **kwargs):
        raise RuntimeError(f"fail {clip_name}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        lines_path = root / "lines.json"
        _write_lines(lines_path)
        try:
            await tts_clip_set.build_tts_clip_set(
                lines_path, root / "cache", synthesize_fn=boom
            )
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "TTS ClipSet startup failed" in str(exc)
    print("synth failure raises ok")


if __name__ == "__main__":
    test_cache_key_changes()
    test_cache_miss_rules()
    test_edge_silence_trim()
    asyncio.run(test_build_with_mock_synth())
    asyncio.run(test_synth_failure_raises())
    print("ALL PASSED")
