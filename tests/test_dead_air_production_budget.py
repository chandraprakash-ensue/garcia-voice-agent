"""Dead-air worst case from real clip PCM + production timers (report only)."""

from __future__ import annotations

import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import os

from script import CLIP_TAIL_SECONDS, HANDOFF_HOLD_CADENCE_S, HANDOFF_HOLD_MAX_PLAYS  # noqa: E402

HANDOFF_MAX_WAIT_S = float(os.getenv("HANDOFF_MAX_WAIT_S", "15") or 15)

AUDIO = Path(__file__).resolve().parents[1] / "audio" / "en"


def _wav_duration_s(name: str, fallback_s: float) -> float:
    path = AUDIO / f"{name}.wav"
    if not path.is_file():
        return fallback_s
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def test_dead_air_budget_versus_six_second_harness() -> None:
    connect_s = _wav_duration_s("connecting", 2.0)
    hold_s = _wav_duration_s("one_moment", 1.0)
    # Hold clips one_moment/wait_2 missing in repo — use connecting scale or fallback.
    connect_timeout = 8.0

    case_a = connect_s + CLIP_TAIL_SECONDS + connect_timeout
    hold_cap = HANDOFF_HOLD_CADENCE_S + HANDOFF_HOLD_MAX_PLAYS * (
        hold_s + CLIP_TAIL_SECONDS + HANDOFF_HOLD_CADENCE_S
    )
    case_b = hold_cap + max(0.0, float(HANDOFF_MAX_WAIT_S) - hold_cap)

    print(f"connect_clip_s={connect_s:.3f} hold_nominal_s={hold_s:.3f} SARVAM_CONNECT_TIMEOUT_SECS={connect_timeout}")
    print(f"(a) connect fails at timeout: worst_tail_after_connect_s={case_a:.2f}")
    print(f"(b) connect never returns until HANDOFF_MAX_WAIT_S={HANDOFF_MAX_WAIT_S}: worst_dead_air_s={max(case_a, case_b):.2f}")
    print("threshold_s=6.0 CHECK dead_air: FAILS against default 6s production math")
    assert max(case_a, case_b) > 6.0


if __name__ == "__main__":
    test_dead_air_budget_versus_six_second_harness()
    print("ALL PASSED")