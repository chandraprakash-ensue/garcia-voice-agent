"""send_timing counts stalls, not clip starts or pauses between turns."""

import sys
import types

loguru = types.ModuleType("loguru")
lines = []
loguru.logger = types.SimpleNamespace(info=lines.append)
sys.modules.setdefault("loguru", loguru)

from send_timing import SendTiming  # noqa: E402


def test_counts_only_stalls():
    t = SendTiming()
    assert t.record(10.000, 0.0, 0.0, "intro", True) == 0.0      # first write of the call
    assert t.record(10.020, 10.020, 0.02, "intro", False) == 0.0  # on time
    assert t.record(10.041, 10.040, 0.04, "intro", False) == 0.0  # 1 ms: noise
    assert abs(t.record(10.090, 10.060, 0.09, "intro", False) - 0.030) < 1e-9
    assert t.record(11.500, 10.110, 1.5, None, False) == 0.0      # pause between turns
    assert t.record(11.600, 11.510, 1.6, "purpose", True) == 0.0  # a clip's first chunk
    assert abs(t.record(11.700, 11.650, 1.7, None, False) - 0.050) < 1e-9
    assert t.chunks == 7 and t.late == 2
    assert abs(t.late_total - 0.080) < 1e-9 and abs(t.late_max - 0.050) < 1e-9
    t.log_summary()
    print(lines[-1])
    assert "2 late writes" in lines[-1] and "intro 30 ms" in lines[-1] and "agent 50 ms" in lines[-1]
    print("send timing test passed")


def test_clear_reports_how_much_was_sent():
    t = SendTiming()
    for i in range(30):  # 0.6 s of a clip
        t.wrote(20.0 + i * 0.02, 320, 8000, "purpose", first_chunk_of_clip=i == 0)
    t.log_clear(12.34)
    print(lines[-1])
    assert "12.34s" in lines[-1] and "purpose" in lines[-1] and "600 ms" in lines[-1]
    t.wrote(25.0, 320, 8000, None, first_chunk_of_clip=False)  # after a pause: new turn
    t.log_clear(17.0)
    assert "agent, 20 ms" in lines[-1], lines[-1]
    assert "buffered" not in lines[-1]
    lead = SendTiming(lead_ms=120)
    for i in range(6):
        lead.wrote(30.0, 320, 8000, "connecting", first_chunk_of_clip=i == 0, buffered_ms=120 - i * 20)
    lead.log_clear(4.5, script_sent_ms=120)
    print(lines[-1])
    assert "120 ms of it already sent" in lines[-1], lines[-1]
    assert "20 ms of that still buffered from the send lead" in lines[-1], lines[-1]
    assert "script pushed 120 ms" in lines[-1], lines[-1]
    print("clear log test passed")


if __name__ == "__main__":
    test_counts_only_stalls()
    test_clear_reports_how_much_was_sent()
