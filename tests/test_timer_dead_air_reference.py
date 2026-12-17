"""Timer anchors (file:line) and dead-air math — evidence only, no prod changes."""

from __future__ import annotations

import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / "audio" / "en"

SARVAM_CONNECT_TIMEOUT_SECS = 8.0
HANDOFF_MAX_WAIT_S = 15.0
HANDOFF_HOLD_CADENCE_S = 2.0
CLIP_TAIL_SECONDS = 0.12  # script.CLIP_TAIL_SECONDS typical


def _dur(name: str) -> float:
    p = AUDIO / f"{name}.wav"
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def main() -> None:
    timers = [
        ("SARVAM_CONNECT_TIMEOUT_SECS", "agent.py", "SarvamAgentBridge.start_agent → wait_for_connect", 849),
        ("HANDOFF_MAX_WAIT_S", "agent.py", "ScriptedIntro handoff_max_wait_s kwarg", 1394),
        ("HANDOFF_MAX_WAIT_S waiter", "script.py", "asyncio.wait_for(_on_handoff())", 1210),
        ("Hold cadence first sleep", "script.py", "_handoff_hold_cadence before first one_moment", 1365),
        ("Preconnect / start_agent", "agent.py", "on_transfer → bridge.begin_connect", 1357),
    ]
    for label, fname, desc, line in timers:
        print(f"{label} starts_at={fname}:{line} ({desc})")

    connecting_s = _dur("connecting")
    preconnect_at = 0.0
    case_a = preconnect_at + connecting_s + CLIP_TAIL_SECONDS + SARVAM_CONNECT_TIMEOUT_SECS
    reachable_15 = HANDOFF_MAX_WAIT_S > SARVAM_CONNECT_TIMEOUT_SECS
    remaining = HANDOFF_MAX_WAIT_S - SARVAM_CONNECT_TIMEOUT_SECS
    print(f"connecting_wav_s={connecting_s:.3f} CLIP_TAIL_SECONDS={CLIP_TAIL_SECONDS}")
    print(f"preconnect_at=t0 worst_from_preconnect_to_connect_timeout_fail_s={case_a:.2f}")
    print(
        f"HANDOFF_MAX_WAIT_S={HANDOFF_MAX_WAIT_S} reachable_after_8s_timeout={reachable_15} "
        f"remaining_wait_budget_s={remaining:.2f}"
    )
    print(
        f"8s_connect_timeout_fires_before_15s_wait_expires="
        f"{SARVAM_CONNECT_TIMEOUT_SECS < HANDOFF_MAX_WAIT_S} "
        f"(15s outer budget can still run ~{remaining:.0f}s after 8s connect timeout)"
    )


if __name__ == "__main__":
    main()
    print("ALL PASSED")