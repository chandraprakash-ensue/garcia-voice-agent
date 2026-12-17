"""Build a ClipSet from English script lines via the configured TTS + disk cache.

SCRIPT_TTS_PROVIDER=sarvam uses Sarvam Bulbul. elevenlabs uses the ElevenLabs
TTS API and ELEVENLABS_TTS_VOICE_ID. Populates clips["en"] only.
ClipSet.get(name, "hi") falls back to English.
No mid-call HTTP on the happy path: clips are synthesized or loaded at startup.
"""

from __future__ import annotations

import array
import asyncio
import hashlib
import os
from pathlib import Path
from typing import Awaitable, Callable

from loguru import logger

from clip_set import (
    CLIP_NAMES,
    PEAK_LIMIT,
    SAMPLE_RATE,
    TARGET_RMS,
    ClipSet,
    _normalize,
    _trim_edge_silence,
    clip_names_for_flow,
)
from script_voice import ScriptLines, load_script_lines
from speech_config import missing_tts_requirement, opening_tts

CACHE_SCHEMA_VERSION = "1"
DEFAULT_CONCURRENCY = 3

SynthesizeFn = Callable[..., Awaitable[bytes]]


def cache_key(
    tts_string: str,
    *,
    model: str,
    speaker: str,
    pace: float,
    temperature: float,
    sample_rate: int = SAMPLE_RATE,
    schema: str = CACHE_SCHEMA_VERSION,
) -> str:
    material = "|".join(
        [
            tts_string,
            model,
            speaker,
            f"{pace:.6f}",
            f"{temperature:.6f}",
            str(sample_rate),
            schema,
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def loudness_plan(pcm: bytes) -> dict:
    """Raw peak/RMS and the gain `_normalize` would apply (before writing)."""
    samples = array.array("h")
    samples.frombytes(pcm)
    if not samples:
        return {
            "raw_peak": 0,
            "raw_rms": 0.0,
            "gain": 1.0,
            "peak_cap_limited": False,
            "duration_s": 0.0,
        }
    # Match _normalize: high-pass then measure (approximate pre-HP for reporting raw).
    peak = max(abs(x) for x in samples)
    rms = (sum(x * x for x in samples) / len(samples)) ** 0.5
    if peak == 0:
        gain = 1.0
        peak_cap = False
    else:
        gain_rms = TARGET_RMS / rms if rms > 0 else 1.0
        gain_peak = PEAK_LIMIT / peak
        peak_cap = gain_peak < gain_rms
        gain = min(gain_rms, gain_peak)
    return {
        "raw_peak": peak,
        "raw_rms": float(rms),
        "gain": float(gain),
        "peak_cap_limited": peak_cap,
        "duration_s": len(samples) / SAMPLE_RATE,
    }


def read_cache(path: Path) -> bytes | None:
    """Load raw PCM from cache. Miss on missing / empty / odd / unreadable."""
    try:
        if not path.is_file():
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if not data or len(data) % 2:
        return None
    return data


def write_cache_atomic(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(pcm)
    os.replace(tmp, path)


async def _one_clip(
    name: str,
    lines: ScriptLines,
    cache_dir: Path,
    cfg: dict,
    sem: asyncio.Semaphore,
    synth: SynthesizeFn,
) -> tuple[str, bytes, dict]:
    tts_string = lines.tts_input_for(name)
    key = cache_key(
        tts_string,
        model=cfg["model"],
        speaker=cfg["speaker"],
        pace=cfg["pace"],
        temperature=cfg["temperature"],
        sample_rate=cfg["sample_rate"],
    )
    path = cache_dir / f"{key}.pcm"
    raw = read_cache(path)
    if raw is None:
        async with sem:
            raw = await synth(tts_string, clip_name=name)
        if not raw or len(raw) % 2:
            raise RuntimeError(f"clip {name}: synthesized PCM empty or odd-length")
        write_cache_atomic(path, raw)
        source = "synth"
    else:
        source = "cache"

    stats = loudness_plan(raw)
    trimmed = _trim_edge_silence(raw, SAMPLE_RATE)
    normalized = _normalize(trimmed, SAMPLE_RATE)
    logger.info(
        f"TTS clip {name}: source={source} dur={stats['duration_s']:.2f}s "
        f"raw_peak={stats['raw_peak']} raw_rms={stats['raw_rms']:.1f} "
        f"gain={stats['gain']:.3f} peak_cap={stats['peak_cap_limited']}"
    )
    return name, normalized, {**stats, "source": source, "cache_key": key}


async def build_tts_clip_set(
    script_path: Path | str,
    cache_dir: Path | str,
    *,
    synthesize_fn: SynthesizeFn | None = None,
    concurrency: int | None = None,
    script_flow: str = "v3",
    names: tuple[str, ...] | None = None,
) -> ClipSet:
    """Load JSON, fill cache, normalize, return ClipSet (English only)."""
    required = names if names is not None else clip_names_for_flow(script_flow)
    lines = load_script_lines(script_path, script_flow=script_flow, required_names=required)
    provider, cfg, default_synth = opening_tts()
    if synthesize_fn is None:
        missing = missing_tts_requirement(provider, cfg)
        if missing:
            raise RuntimeError(missing)
    logger.info(f"Clip TTS provider={provider} model={cfg['model']} speaker={cfg['speaker']}")
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    limit = concurrency or int(os.getenv("SARVAM_TTS_CONCURRENCY", str(DEFAULT_CONCURRENCY)) or DEFAULT_CONCURRENCY)
    sem = asyncio.Semaphore(max(1, limit))
    synth = synthesize_fn or default_synth

    tasks = [
        _one_clip(name, lines, cache, cfg, sem, synth) for name in required
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    clips: dict = {"en": {}, "hi": {}}
    errors: list[str] = []
    for name, result in zip(required, results):
        if isinstance(result, BaseException):
            errors.append(f"{name}: {result}")
            continue
        clip_name, pcm, _stats = result
        clips["en"][clip_name] = pcm
    if errors:
        raise RuntimeError(
            "TTS ClipSet startup failed:\n  " + "\n  ".join(errors)
        )
    clip_set = ClipSet(clips=clips, missing_hi=list(required))
    clip_set.prepare_ulaw()
    # Attach script lines for call-log (optional attribute).
    clip_set.script_lines = lines  # type: ignore[attr-defined]
    return clip_set


def build_tts_clip_set_sync(
    script_path: Path | str,
    cache_dir: Path | str,
    **kwargs,
) -> ClipSet:
    """Sync wrapper for import-time / tests."""
    return asyncio.run(build_tts_clip_set(script_path, cache_dir, **kwargs))


def fill_clip_set_tts_clips_sync(
    clip_set: ClipSet,
    script_path: Path | str,
    cache_dir: Path | str,
    names: tuple[str, ...],
    *,
    script_flow: str = "v4",
    synthesize_fn: SynthesizeFn | None = None,
) -> None:
    """Synthesize and attach PCM for ``names`` into an existing ClipSet (startup fallback)."""
    if not names:
        return

    async def _run() -> None:
        lines = load_script_lines(script_path, script_flow=script_flow, required_names=names)
        provider, cfg, default_synth = opening_tts()
        if synthesize_fn is None:
            missing = missing_tts_requirement(provider, cfg)
            if missing:
                raise RuntimeError(missing)
        cache = Path(cache_dir)
        cache.mkdir(parents=True, exist_ok=True)
        sem = asyncio.Semaphore(1)
        synth = synthesize_fn or default_synth
        for name in names:
            try:
                _name, pcm, _stats = await _one_clip(name, lines, cache, cfg, sem, synth)
                clip_set.clips.setdefault("en", {})[name] = pcm
            except BaseException as exc:
                raise RuntimeError(f"TTS fallback failed for {name}: {exc}") from exc
        clip_set.prepare_ulaw()
        if not getattr(clip_set, "script_lines", None):
            clip_set.script_lines = lines  # type: ignore[attr-defined]

    asyncio.run(_run())


async def synthesize_clip_runtime(
    name: str,
    script_lines: ScriptLines,
    cache_dir: Path | str,
    *,
    synthesize_fn: SynthesizeFn | None = None,
) -> bytes | None:
    """One clip at call time from cache or the configured TTS (None if unavailable)."""
    provider, cfg, default_synth = opening_tts()
    if synthesize_fn is None and missing_tts_requirement(provider, cfg):
        return None
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(1)
    synth = synthesize_fn or default_synth
    try:
        _name, pcm, _ = await _one_clip(name, script_lines, cache, cfg, sem, synth)
        return pcm
    except BaseException:
        return None
