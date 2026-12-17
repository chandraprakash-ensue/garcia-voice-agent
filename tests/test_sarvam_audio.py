"""The Sarvam audio meter reports the arrival rate of the first long utterance."""

import sys
import types

lines = []
loguru = types.ModuleType("loguru")
loguru.logger = types.SimpleNamespace(
    info=lambda m: lines.append(("info", m)), warning=lambda m: lines.append(("warning", m))
)
sys.modules.setdefault("loguru", loguru)

from sarvam_audio import SarvamAudioMeter  # noqa: E402


def feed(meter, start, seconds_of_audio, speed, chunk=640, rate=16000):
    """Chunks of `chunk` bytes arriving at `speed` x real time."""
    now = start
    for _ in range(int(seconds_of_audio * rate * 2 / chunk)):
        meter.chunk(now, chunk, rate)
        now += chunk / (rate * 2) / speed
    return now


def test_real_time_slow_and_fast():
    for speed, level, word in ((1.0, "info", "at real time"), (0.8, "warning", "slower"), (3.0, "warning", "faster")):
        lines.clear()
        m = SarvamAudioMeter()
        end = feed(m, 0.0, 1.0, speed)           # short first utterance: not measured
        assert m.measured is None
        feed(m, end + 1.0, 3.0, speed)           # gap, then a 3 s utterance
        assert m.measured is not None
        print(f"speed {speed}x: {m.measured:.0f} B/s -> {lines[-1][0]}: {lines[-1][1][:70]}...")
        assert abs(m.measured - 32000 * speed) / (32000 * speed) < 0.02
        assert lines[-1][0] == level and word in lines[-1][1]
    print("sarvam meter test passed")


def test_declared_rate_mismatch_warns():
    lines.clear()
    m = SarvamAudioMeter()
    m.chunk(0.0, 480, 24000)
    assert lines[0][0] == "warning" and "24000 Hz" in lines[0][1], lines
    print("sarvam declared rate test passed")


if __name__ == "__main__":
    test_real_time_slow_and_fast()
    test_declared_rate_mismatch_warns()
