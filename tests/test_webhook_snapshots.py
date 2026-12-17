"""Webhook outcome payload snapshots — guard finished=True / handoff timing changes."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from flow import webhook_outcome  # noqa: E402

# Frozen n8n contract (seven values + extras). Must stay identical after CONNECTING changes.
SNAPSHOTS = {
    "handoff_to_ai": ("handoff_to_ai", {}),
    "send_info": ("handoff_to_ai", {"intent": "send_details"}),
    "agent_unavailable": (
        "callback_requested",
        {"call_summary": "Assistant unavailable after transfer"},
    ),
    "no_response": ("no_response", {}),
    "do_not_call": ("do_not_call", {}),
}


def test_webhook_snapshots() -> None:
    for internal, expected in SNAPSHOTS.items():
        got = webhook_outcome(internal)
        assert got == expected, (internal, got, expected)
    # no_response must never collapse to DNC
    assert webhook_outcome("no_response")[0] == "no_response"
    assert webhook_outcome("do_not_call")[0] == "do_not_call"
    print("webhook snapshots ok")


if __name__ == "__main__":
    test_webhook_snapshots()
    print("ALL PASSED")
