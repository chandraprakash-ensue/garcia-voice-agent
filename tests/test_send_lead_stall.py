"""Underruns on a 9 s clip when the event loop stalls.

A chunk underruns when it reaches Twilio after the audio already sent has
finished playing. Playback is taken to start at the first packet. The clock
is SendSchedule, the same one a clip uses. With TWILIO_SEND_LEAD_MS > 0 that
clock is monotonic even if CLIP_PACING=legacy.
"""

import numpy as np

from send_schedule import SendSchedule, pacing_is_monotonic

CLIP_S = 9.0
CHUNKS = int(CLIP_S / 0.02)  # 450
SEED = 0
N_STALLS = 8


def _stalls():
    rng = np.random.default_rng(SEED)
    # Not on the first packet. Eight stalls across the clip, each 30 or 50 ms.
    indexes = np.sort(rng.choice(np.arange(1, CHUNKS), size=N_STALLS, replace=False))
    amounts = rng.choice(np.array([0.030, 0.050]), size=N_STALLS)
    return {int(i): float(a) for i, a in zip(indexes, amounts)}


def replay(pacing: str, lead_s: float, stalls: dict[int, float]):
    monotonic = pacing_is_monotonic(lead_s, pacing)
    sched = SendSchedule(lead_s, monotonic)
    clock = 0.0
    t0 = None
    underruns = 0
    gap_s = 0.0
    last_late = 0.0
    for i in range(CHUNKS):
        wait = sched.seconds_until_send(clock, 0.02)
        if wait > 0:
            clock += wait
        # The event loop was stuck on this turn. Added after the planned sleep,
        # including a turn that did not plan to sleep.
        clock += stalls.get(i, 0.0)
        if t0 is None:
            t0 = clock
        elapsed = clock - t0
        sent_before = i * 0.02
        late = elapsed - sent_before
        if late > 1e-9:
            underruns += 1
            gap_s += late
        last_late = late
        sched.committed(clock, 0.02)
    return {
        "pacing": pacing,
        "lead_ms": lead_s * 1000,
        "clock": "monotonic" if monotonic else "legacy",
        "underruns": underruns,
        "gap_ms": gap_s * 1000,
        "last_ms": last_late * 1000,
    }


def test_stalls_and_the_lead():
    stalls = _stalls()
    print(
        f"9 s clip, {CHUNKS} chunks of 20 ms. Seed {SEED}. "
        f"{N_STALLS} stalls, each added to that chunk's turn after the planned sleep."
    )
    for i, ms in stalls.items():
        print(f"  chunk {i}: {ms * 1000:.0f} ms")
    print(
        "gap_ms is the sum of how late each underrun chunk was. "
        "last_ms is how late the final chunk was."
    )
    print(f"{'pacing':<12} {'lead_ms':>8} {'clock':<12} {'underruns':>10} {'gap_ms':>10} {'last_ms':>10}")
    rows = []
    for pacing in ("legacy", "monotonic"):
        for lead in (0.0, 0.120):
            row = replay(pacing, lead, stalls)
            rows.append(row)
            print(
                f"{row['pacing']:<12} {row['lead_ms']:8.0f} {row['clock']:<12} "
                f"{row['underruns']:10d} {row['gap_ms']:10.1f} {row['last_ms']:10.1f}"
            )
    by = {(r["pacing"], r["lead_ms"]): r for r in rows}
    # The lead is there to absorb a stall. Monotonic with no lead cannot.
    assert by[("legacy", 0.0)]["underruns"] == 442
    assert abs(by[("legacy", 0.0)]["last_ms"] - 380.0) < 0.1
    assert by[("monotonic", 0.0)]["underruns"] == 23
    assert abs(by[("monotonic", 0.0)]["last_ms"]) < 0.1
    assert by[("legacy", 120.0)]["underruns"] == 0
    assert by[("monotonic", 120.0)]["underruns"] == 0
    assert abs(by[("monotonic", 120.0)]["last_ms"] + 100.0) < 0.1
    # A lead uses the monotonic clock, so the pacing flag does not change it.
    assert by[("legacy", 120.0)]["clock"] == "monotonic"
    assert by[("legacy", 120.0)]["underruns"] == by[("monotonic", 120.0)]["underruns"]
    print("stall underrun test passed")


if __name__ == "__main__":
    test_stalls_and_the_lead()
