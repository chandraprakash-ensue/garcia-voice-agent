"""The send lead is one head start. It does not grow."""

from send_schedule import SendSchedule, parse_lead_ms

CHUNK = 0.02


def _play(sched: SendSchedule, chunks: int, stall_at: dict[int, float] | None = None):
    """Drive the schedule. The clock only moves when the schedule asks it to, plus stalls."""
    stall_at = stall_at or {}
    clock = 0.0
    times = []
    ahead = []
    for i in range(chunks):
        if i in stall_at:
            clock += stall_at[i]
        wait = sched.seconds_until_send(clock, CHUNK)
        if wait > 0:
            clock += wait
        times.append(clock)
        ahead.append(sched.committed(clock, CHUNK))
    return times, ahead


def test_rejects_a_lead_past_200ms():
    assert parse_lead_ms(None) == 0
    assert parse_lead_ms("0") == 0
    assert parse_lead_ms("200") == 200
    for bad in ("201", "1000", "-1", "nope"):
        try:
            parse_lead_ms(bad)
        except RuntimeError as exc:
            print(f"rejected {bad!r}: {exc}")
        else:
            raise AssertionError(f"{bad!r} was accepted")
    print("lead cap test passed")


def test_120ms_lead_is_six_chunks_then_real_time():
    sched = SendSchedule(0.12, True)
    times, ahead = _play(sched, 20)
    burst = [round(t, 6) for t in times[:6]]
    print(f"120 ms lead, first 8 send times: {[round(t, 4) for t in times[:8]]}")
    print(f"ahead after burst {ahead[5] * 1000:.1f} ms, after 20 chunks {ahead[-1] * 1000:.1f} ms")
    assert burst == [0.0, 0.0, 0.0, 0.0, 0.0, 0.0], burst
    assert abs(times[6] - 0.02) < 1e-9, times[6]
    assert abs(times[7] - 0.04) < 1e-9
    assert max(ahead) <= 0.12 + CHUNK + 1e-9
    # Playout of the burst is 1x from the first packet, not six stamps at t=0.
    sched2 = SendSchedule(0.12, True)
    sched2.seconds_until_send(0.0, CHUNK)
    heard = []
    for _ in range(6):
        heard.append(round(sched2.playout_at(), 6))
        sched2.committed(0.0, CHUNK)
    print(f"playout of the burst: {heard}")
    assert heard == [round(i * CHUNK, 6) for i in range(6)], heard
    print("120 ms lead test passed")


def test_a_full_buffer_is_not_given_another_lead():
    clock = 0.0
    first = SendSchedule(0.12, True)
    ahead = 0.0
    for _ in range(10):
        wait = first.seconds_until_send(clock, CHUNK)
        if wait > 0:
            clock += wait
        ahead = first.committed(clock, CHUNK)
    # No gap: the buffer is still a full lead, so the next clip waits.
    full = SendSchedule(0.12, True, already_buffered_s=ahead)
    wait = full.seconds_until_send(clock, CHUNK)
    print(f"buffer still {ahead * 1000:.1f} ms, next clip waits {wait * 1000:.1f} ms")
    assert abs(wait - CHUNK) < 1e-9, wait
    clock += wait
    ahead_full = full.committed(clock, CHUNK)
    assert ahead_full <= 0.12 + 1e-9

    gap = 0.10
    clock += gap
    residual = max(0.0, ahead - gap)
    second = SendSchedule(0.12, True, already_buffered_s=residual)
    print(f"after 100 ms gap, residual {residual * 1000:.1f} ms")
    times, ahead2 = [], []
    for _ in range(8):
        wait = second.seconds_until_send(clock, CHUNK)
        if wait > 0:
            clock += wait
        times.append(clock)
        ahead2.append(second.committed(clock, CHUNK))
    deltas = [round((times[i] - times[0]) * 1000, 1) for i in range(6)]
    print(f"top-up send deltas ms: {deltas}")
    print(f"ahead on the next clip, max {max(ahead2) * 1000:.1f} ms")
    # 20 ms was left, so 100 ms goes now and the chunk after that waits.
    assert deltas[:4] == [0.0, 0.0, 0.0, 0.0], deltas
    assert abs(deltas[5] - 20.0) < 0.1, deltas
    assert max(ahead2) <= 0.12 + CHUNK + 1e-9
    print("no stacked lead test passed")


def test_stall_does_not_raise_the_cap():
    sched = SendSchedule(0.12, True)
    times, ahead = _play(sched, 30, stall_at={8: 0.050, 15: 0.030})
    print(
        f"stalls 50 ms then 30 ms: max ahead {max(ahead) * 1000:.1f} ms, "
        f"send time of chunk 29 {times[-1] * 1000:.1f} ms"
    )
    assert max(ahead) <= 0.12 + CHUNK + 1e-9
    print("stall cap test passed")


def test_lead_off_matches_the_old_clocks():
    legacy = SendSchedule(0.0, False)
    mono = SendSchedule(0.0, True)
    overshoot = 0.003
    lc, mc = 0.0, 0.0
    lt, mt = [], []
    for _ in range(100):
        lw = legacy.seconds_until_send(lc, CHUNK)
        if lw > 0:
            lc += lw + overshoot
        lt.append(lc)
        legacy.committed(lc, CHUNK)
        mw = mono.seconds_until_send(mc, CHUNK)
        if mw > 0:
            mc += mw + overshoot
        mt.append(mc)
        mono.committed(mc, CHUNK)
    legacy_late = lt[-1] - (lt[0] + 99 * CHUNK)
    mono_late = mt[-1] - (mt[0] + 99 * CHUNK)
    print(f"lead off, 3 ms overshoot: legacy last chunk {legacy_late * 1000:.1f} ms late, "
          f"monotonic {mono_late * 1000:.1f} ms late")
    assert legacy_late > 0.25
    assert mono_late <= 0.0031
    print("lead off test passed")


if __name__ == "__main__":
    test_rejects_a_lead_past_200ms()
    test_120ms_lead_is_six_chunks_then_real_time()
    test_a_full_buffer_is_not_given_another_lead()
    test_stall_does_not_raise_the_cap()
    test_lead_off_matches_the_old_clocks()
