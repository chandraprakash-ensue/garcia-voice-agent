"""Connect clock and close reason. No Pipecat."""

import sys
import time
import types

lines = []
loguru = types.ModuleType("loguru")
loguru.logger = types.SimpleNamespace(info=lines.append)
sys.modules.setdefault("loguru", loguru)

from call_timing import CloseReason, ConnectClock  # noqa: E402


def test_close_reason_keeps_the_first():
    close = CloseReason()
    assert close.note("our_hangup", "scripted end")
    assert not close.note("twilio_stop", "event stop")
    assert not close.note("websocket_disconnect")
    assert close.reason == "our_hangup"
    assert "our_hangup" in lines[-1] and "twilio_stop" not in lines[-1]
    print("close reason test passed:", lines[-1])


def test_clock_is_call_relative():
    clock = ConnectClock()
    first = clock.mark("caller connected")
    time.sleep(0.05)
    second = clock.mark("yes detected")
    print(f"clock: caller connected {first:.0f} ms, yes detected {second:.0f} ms")
    assert first < 20
    assert second >= 50
    print("connect clock test passed")


if __name__ == "__main__":
    test_close_reason_keeps_the_first()
    test_clock_is_call_relative()
