"""Clip manifest, startup validation and loading. No Pipecat.

Clips live in audio/en/ and audio/hi/ with identical names. Every file is
8 kHz, mono, 16-bit WAV. Each take is trimmed, high-passed and levelled once,
at load time. Startup fails with the full list of missing files.
With ALLOW_MISSING_HI=true, a missing Hindi file falls back to English and is
reported as a warning. It is never silent.
"""

import array
import math
import sys
import wave
from dataclasses import dataclass, field
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from inbound.config import INBOUND_CLIP_NAMES as CLIP_NAMES_INBOUND  # noqa: E402

SAMPLE_RATE = 8000  # Twilio and Exotel streams are 8 kHz mono
SAMPLE_WIDTH = 2  # 16-bit PCM

# Takes arrive with about half a second of digital silence on each end.
EDGE_SILENCE_SECONDS = 0.6
# One gain for the whole clip, after a high-pass. No sample is reshaped:
# bending the loud part of a word crackles once Twilio turns it into u-law.
# The peak cap is about -4 dB, where that codec is still fine.
TARGET_RMS = 5200
PEAK_LIMIT = 20000
HIGHPASS_HZ = 150

# The 17 clip names in the speak-first scenario (v3). Unchanged for production.
CLIP_NAMES = (
    "greet",
    "hook",
    "intro_short",
    "offer",
    "offer_short",
    "connecting",
    "about",
    "is_this_ai",
    "bridge_ai",
    "send_info",
    "hear_you",
    "clarify",
    "busy_offer",
    "callback_ok",
    "goodbye",
    "dnd",
    "agent_down",
)
# v4 = v3 + 24 new names (SCRIPT_FLOW=v4). Order: v3 first, then the new set.
_CLIP_NAMES_V4_EXTRA = (
    "still_there",
    "speak_up",
    "pitch_value",
    "pitch_demo",
    "offer_alt",
    "offer_final",
    "confirm_connect",
    "one_moment",
    "hold_2",
    "wait_2",
    "hear_2",
    "hear_3",
    "clarify_2",
    "ack_great",
    "ack_understood",
    "ack_fair",
    "ack_thanks",
    "what_does_it_do",
    "how_it_works",
    "price",
    "industry_fit",
    "already_have",
    "in_house",
    "not_decision_maker",
    "number_source",
    "human_request",
    "trust_quality",
    "soft_rebuttal",
    "wrong_person",
    "no_clear_answer",
)
CLIP_NAMES_V4 = CLIP_NAMES + _CLIP_NAMES_V4_EXTRA
LANGUAGES = ("en", "hi")


def clip_names_for_flow(script_flow: str = "v3") -> tuple[str, ...]:
    """Active clip inventory for SCRIPT_FLOW=v3|v4|inbound."""
    if script_flow == "v4":
        return CLIP_NAMES_V4
    if script_flow == "inbound":
        return CLIP_NAMES_INBOUND
    return CLIP_NAMES


def _trim_edge_silence(pcm: bytes, sample_rate: int) -> bytes:
    """Drop digital silence at each end, up to EDGE_SILENCE_SECONDS.

    A clip that is entirely silence is returned unchanged.
    """
    samples = array.array("h")
    samples.frombytes(pcm)
    if not samples:
        return pcm
    limit = int(sample_rate * EDGE_SILENCE_SECONDS)
    start = 0
    while start < limit and start < len(samples) and samples[start] == 0:
        start += 1
    end = len(samples)
    removed = 0
    while removed < limit and end > start and samples[end - 1] == 0:
        end -= 1
        removed += 1
    if start >= end:
        return pcm
    return samples[start:end].tobytes()


def _highpass(samples: array.array, sample_rate: int) -> array.array:
    """Drop rumble below HIGHPASS_HZ. A phone speaker cannot use it, and it
    eats the peak budget that should go to the voice.
    """
    rc = 1.0 / (2 * math.pi * HIGHPASS_HZ)
    alpha = rc / (rc + 1.0 / sample_rate)
    out = array.array("h")
    prev_x = 0.0
    prev_y = 0.0
    for x in samples:
        y = alpha * (prev_y + x - prev_x)
        prev_x = x
        prev_y = y
        out.append(max(-32768, min(32767, round(y))))
    return out


def _normalize(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Make a clip loud enough for a phone line without bending the waveform.

    Silence is returned unchanged. The result aims at TARGET_RMS and never
    lets a peak pass PEAK_LIMIT.
    """
    samples = array.array("h")
    samples.frombytes(pcm)
    if not samples:
        return pcm
    samples = _highpass(samples, sample_rate)
    peak = max(abs(x) for x in samples)
    if peak == 0:
        return pcm
    rms = (sum(x * x for x in samples) / len(samples)) ** 0.5
    gain = min(TARGET_RMS / rms, PEAK_LIMIT / peak)
    out = array.array(
        "h",
        (max(-32768, min(32767, round(x * gain))) for x in samples),
    )
    return out.tobytes()


def read_clip(path: Path, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Raw PCM of a WAV, unchanged. Must be mono, 16-bit, at sample_rate."""
    with wave.open(str(path), "rb") as w:
        fmt = (w.getframerate(), w.getnchannels(), w.getsampwidth())
        if fmt != (sample_rate, 1, SAMPLE_WIDTH):
            raise ValueError(
                f"{path.name} is {fmt[0]} Hz / {fmt[1]} ch / {fmt[2] * 8}-bit. "
                f"Convert it: ffmpeg -i in.wav -ar {sample_rate} -ac 1 -sample_fmt s16 out.wav"
            )
        return w.readframes(w.getnframes())


def load_clip(path: Path, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Read a take and process it for the phone."""
    pcm = read_clip(path, sample_rate)
    return _normalize(_trim_edge_silence(pcm, sample_rate), sample_rate)


# Twilio plays 8 kHz u-law. One 20 ms frame is 160 bytes.
ULAW_FRAME_BYTES = 160
ULAW_SILENCE = 0xFF  # u-law for a sample of 0

_ULAW_BIAS = 0x84
_ULAW_CLIP = 32635
_ULAW_TABLE: bytes | None = None


def _ulaw_byte(sample: int) -> int:
    """ITU-T G.711 u-law for one 16-bit sample."""
    sign = 0x80 if sample < 0 else 0x00
    if sample < 0:
        sample = -sample
    if sample > _ULAW_CLIP:
        sample = _ULAW_CLIP
    sample += _ULAW_BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and not sample & mask:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


def _ulaw_table() -> bytes:
    """u-law byte for every 16-bit value, indexed by sample + 32768. Built once."""
    global _ULAW_TABLE
    if _ULAW_TABLE is None:
        _ULAW_TABLE = bytes(_ulaw_byte(v) for v in range(-32768, 32768))
    return _ULAW_TABLE


def pcm_to_ulaw(pcm: bytes) -> bytes:
    """8 kHz 16-bit mono PCM to u-law, padded with u-law silence to whole 20 ms frames.

    This is exactly what Twilio plays. Sending these bytes unchanged means no
    resampler or per-packet conversion sits between the clip and the phone.
    """
    if len(pcm) % 2:
        pcm = pcm[:-1]
    samples = array.array("h")
    samples.frombytes(pcm)
    table = _ulaw_table()
    out = bytearray(table[s + 32768] for s in samples)
    short = -len(out) % ULAW_FRAME_BYTES
    if short:
        out.extend(bytes([ULAW_SILENCE]) * short)
    return bytes(out)


@dataclass
class ClipSet:
    clips: dict  # lang -> {name: pcm}
    missing_hi: list = field(default_factory=list)  # filled when the fallback is used
    _ulaw: dict = field(default_factory=dict, repr=False)  # (lang, name) -> u-law bytes

    def get(self, name: str, lang: str) -> bytes | None:
        """PCM for a clip in `lang`. Hindi falls back to English when missing."""
        pcm = self.clips.get(lang, {}).get(name)
        if pcm is None and lang != "en":
            pcm = self.clips["en"].get(name)
        return pcm

    def get_ulaw(self, name: str, lang: str) -> bytes | None:
        """The clip as u-law frames, converted once and kept."""
        source = lang if self.clips.get(lang, {}).get(name) is not None else "en"
        pcm = self.clips.get(source, {}).get(name)
        if pcm is None:
            return None
        key = (source, name)
        cached = self._ulaw.get(key)
        if cached is None:
            cached = pcm_to_ulaw(pcm)
            self._ulaw[key] = cached
        return cached

    def prepare_ulaw(self) -> int:
        """Convert every clip now, so no call pays for it. Returns the clip count."""
        count = 0
        for lang, table in self.clips.items():
            for name in table:
                if self.get_ulaw(name, lang) is not None:
                    count += 1
        return count


def load_clip_set(
    root: Path | str,
    allow_missing_hi: bool = False,
    *,
    names: tuple[str, ...] | None = None,
    allow_missing_en: frozenset[str] | None = None,
) -> ClipSet:
    """Load WAVs for ``names`` (default: v3 CLIP_NAMES)."""
    root = Path(root)
    required = names if names is not None else CLIP_NAMES
    skip_en = allow_missing_en or frozenset()
    paths = {(lang, name): root / lang / f"{name}.wav" for lang in LANGUAGES for name in required}
    missing = {
        lang: [
            p.relative_to(root).as_posix()
            for (l, name), p in paths.items()
            if l == lang and not p.is_file() and not (l == "en" and name in skip_en)
        ]
        for lang in LANGUAGES
    }
    missing_en, missing_hi = missing["en"], missing["hi"]
    if missing_en or (missing_hi and not allow_missing_hi):
        raise FileNotFoundError(
            f"Missing clip files under {root}: " + ", ".join(sorted(missing_en + missing_hi))
        )

    clips: dict = {lang: {} for lang in LANGUAGES}
    for (lang, name), path in paths.items():
        if path.is_file():
            clips[lang][name] = load_clip(path)
    missing_en_logged = sorted(
        name
        for name in required
        if name in skip_en and not (root / "en" / f"{name}.wav").is_file()
    )
    cs = ClipSet(clips=clips, missing_hi=missing_hi)
    if missing_en_logged:
        cs.missing_en_fallback = list(missing_en_logged)  # type: ignore[attr-defined]
    return cs
