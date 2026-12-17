"""allowed_clips pure function tests."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from flow import CallFlow, allowed_clips  # noqa: E402
from script_meta import ROUTER_FORBIDDEN  # noqa: E402
from script_voice import load_script_lines  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LINES = load_script_lines(ROOT / "script" / "lines.json", script_flow="v4")
CLIP_LINES = LINES.clips


def _snap(flow: CallFlow) -> list[str]:
    return allowed_clips(
        script_flow=flow.script_flow,
        state=flow.state,
        played=set(flow.played),
        hear_count=flow.hear_count,
        hold_count=flow.hold_count,
        bank_cursors=dict(flow.bank_cursors),
        handler_count=flow.handler_count,
        clip_lines=CLIP_LINES,
    )


def test_hear_hold_not_eligible() -> None:
    f = CallFlow(script_flow="v4", clip_lines=CLIP_LINES)
    f.played.add("greet")
    f.state = "hook"
    allowed = _snap(f)
    for bank in ("hear_you", "hear_2", "hear_3", "one_moment", "hold_2", "wait_2"):
        assert bank not in allowed, bank
    print("hear/hold/wait excluded ok")


def test_forbidden_never_included() -> None:
    f = CallFlow(script_flow="v4", clip_lines=CLIP_LINES)
    allowed = _snap(f)
    for name in ROUTER_FORBIDDEN:
        assert name not in allowed, name
    print("forbidden excluded ok")


def test_played_handler_excluded() -> None:
    f = CallFlow(script_flow="v4", clip_lines=CLIP_LINES)
    f.played.update({"greet", "price"})
    f.state = "offer"
    allowed = _snap(f)
    assert "price" not in allowed
    print("played handler excluded ok")


def test_handler_cap_excludes_handlers() -> None:
    f = CallFlow(script_flow="v4", clip_lines=CLIP_LINES, handler_count=3)
    f.state = "offer"
    f.played.add("greet")
    allowed = _snap(f)
    assert "price" not in allowed
    assert "offer_alt" in allowed or "offer_final" in allowed or "offer_short" in allowed
    print("handler cap ok")


def test_v3_returns_empty() -> None:
    f = CallFlow(script_flow="v3", clip_lines=CLIP_LINES)
    assert _snap(f) == []
    print("v3 empty ok")


if __name__ == "__main__":
    test_hear_hold_not_eligible()
    test_forbidden_never_included()
    test_played_handler_excluded()
    test_handler_cap_excludes_handlers()
    test_v3_returns_empty()
    print("ALL PASSED")