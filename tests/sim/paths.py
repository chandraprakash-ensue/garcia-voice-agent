"""Reach connect-ask through greet → yes → pitch (no offer seeding)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from script import ScriptedIntro

CONNECT_ASK = frozenset(
    {
        "offer",
        "offer_short",
        "offer_alt",
        "offer_final",
        "bridge_ai",
        "send_info",
    }
)


async def advance_greet_yes_pitch_offer(intro: ScriptedIntro) -> list[str]:
    """greet played → yes at hook → pitch_value/demo/offer (connect-ask live)."""
    intro._pickup_heard = True
    intro._flow.played.update({"greet", "hook"})
    intro._flow.state = "hook"
    intro._flow.last_clip = "hook"
    notes: list[str] = [f"seed hook offer_pending={('offer' not in intro._flow.played)}"]
    await intro._on_reply("yes")
    notes.append(
        f"after yes state={intro._flow.state} offer={('offer' in intro._flow.played)} "
        f"last={intro._flow.last_clip}"
    )
    if "offer" not in intro._flow.played:
        raise RuntimeError(f"connect-ask path failed: {notes}")
    return notes