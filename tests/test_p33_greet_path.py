"""p33: greet -> who is this -> ok tell me (no manual state seeding beyond greet played)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from flow import CallFlow  # noqa: E402
from stt_noise import connect_ask_weak_only  # noqa: E402


def test_p33_greet_who_ok() -> None:
    f = CallFlow(script_flow="v4")
    f.played.add("greet")
    f.state = "greet"
    s1 = f.on_reply("who is this")
    print(f"after_who clips={s1.clips} state={f.state} played_offer={('offer' in f.played)} connect_ask={f._connect_ask_played()}")
    s2 = f.on_reply("ok tell me")
    print(f"after_ok clips={s2.clips} state={f.state} confirm={f.confirm_connect_played}")
    assert "about" in s1.clips
    assert not f._connect_ask_played(), "connect-ask not played before pitch"
    assert "hook" in s2.clips, s2.clips
    assert "confirm_connect" not in s2.clips
    assert connect_ask_weak_only("ok tell me") is False
    print("verdict: script/persona issue — weak ack before offer clip is hook path, not connect-ask")


if __name__ == "__main__":
    test_p33_greet_who_ok()
    print("ALL PASSED")