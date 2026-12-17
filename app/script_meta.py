"""v4 router metadata expectations vs flow.py (startup consistency check)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from clip_set import CLIP_NAMES_V4
from flow import (
    BANKS,
    BUSY,
    CONNECTING,
    GREET,
    HANDLER_LABEL_TO_CLIP,
    HOOK,
    OFFER,
    OFFER_LADDER,
    PITCH,
    SEND_INFO,
)
from script_voice import ClipLine, ScriptLines

_KINDS = frozenset({"handler", "ask", "ack", "exit", "handoff", "bank"})
_YES_MEANS = frozenset({"connect", "callback", "details", "continue", "choice"})

# Clips that must never be router-selectable.
ROUTER_FORBIDDEN = frozenset(
    {
        "connecting",
        "goodbye",
        "dnd",
        "wrong_person",
        "callback_ok",
        "no_clear_answer",
        "agent_down",
        "greet",
        "hook",
        "pitch_value",
        "pitch_demo",
        "still_there",
        "speak_up",
        "soft_rebuttal",
        "ack_great",
        "ack_understood",
        "ack_fair",
        "ack_thanks",
    }
)

_ALL_ACTIVE = (GREET, HOOK, PITCH, OFFER, BUSY, SEND_INFO, CONNECTING)
_HANDLER_STATES = (GREET, HOOK, PITCH, OFFER, BUSY, SEND_INFO)


@dataclass(frozen=True)
class ClipMetaExpectation:
    kind: str
    states: tuple[str, ...]
    yes_means: str
    router_allowed: bool
    when_to_use: str = ""


def _exp(
    kind: str,
    states: tuple[str, ...],
    yes_means: str,
    *,
    router_allowed: bool = False,
    when: str = "",
) -> ClipMetaExpectation:
    return ClipMetaExpectation(
        kind=kind,
        states=states,
        yes_means=yes_means,
        router_allowed=router_allowed,
        when_to_use=when,
    )


# Expected metadata for every v4 clip (lines.json must match for SCRIPT_FLOW=v4).
V4_CLIP_EXPECTATIONS: dict[str, ClipMetaExpectation] = {}

_HANDLER_EXPECT = _exp(
    "handler",
    _HANDLER_STATES,
    "connect",
    router_allowed=True,
    when="Objection or product question handler.",
)
for _clip in set(HANDLER_LABEL_TO_CLIP.values()):
    if _clip == "send_info":
        V4_CLIP_EXPECTATIONS[_clip] = _exp(
            "handler",
            _ALL_ACTIVE,
            "details",
            router_allowed=True,
            when="Offer to connect for details/email.",
        )
    elif _clip == "human_request":
        V4_CLIP_EXPECTATIONS[_clip] = _exp(
            "handler",
            _HANDLER_STATES,
            "callback",
            router_allowed=True,
            when="Wants a human or callback.",
        )
    elif _clip == "not_decision_maker":
        V4_CLIP_EXPECTATIONS[_clip] = _exp(
            "handler",
            _HANDLER_STATES,
            "choice",
            router_allowed=True,
            when="Not the decision maker; connect or send details.",
        )
    else:
        V4_CLIP_EXPECTATIONS[_clip] = ClipMetaExpectation(
            kind=_HANDLER_EXPECT.kind,
            states=_HANDLER_EXPECT.states,
            yes_means=_HANDLER_EXPECT.yes_means,
            router_allowed=True,
            when_to_use=_HANDLER_EXPECT.when_to_use or f"Handler clip {_clip}.",
        )

for _bank_clips in BANKS.values():
    for _name in _bank_clips:
        if _name in V4_CLIP_EXPECTATIONS:
            continue
        V4_CLIP_EXPECTATIONS[_name] = _exp(
            "bank",
            _ALL_ACTIVE if _name != "wait_2" else (CONNECTING,),
            "continue",
            router_allowed=False,
            when="Rule-driven bank (not line-router eligible).",
        )

for _name, _ym in (
    ("offer", "connect"),
    ("offer_short", "connect"),
    ("offer_alt", "choice"),
    ("offer_final", "choice"),
):
    V4_CLIP_EXPECTATIONS[_name] = _exp(
        "ask",
        (OFFER, PITCH, SEND_INFO),
        _ym,
        router_allowed=True,
        when="Connect-ask ladder.",
    )

V4_CLIP_EXPECTATIONS["intro_short"] = _exp(
    "ask",
    (GREET, HOOK),
    "continue",
    router_allowed=True,
    when="Short permission re-ask after unclear.",
)

V4_CLIP_EXPECTATIONS["busy_offer"] = _exp(
    "ask",
    _ALL_ACTIVE,
    "choice",
    router_allowed=True,
    when="Busy path: callback vs details.",
)

# Remaining v4 clips (non-router).
_defaults: dict[str, ClipMetaExpectation] = {
    "greet": _exp("ask", (GREET,), "continue", when="Opening permission ask."),
    "hook": _exp("ask", (HOOK,), "continue", when="AI disclosure permission."),
    "pitch_value": _exp("ask", (PITCH, OFFER), "continue", when="Value pitch (chained)."),
    "pitch_demo": _exp("ask", (PITCH, OFFER), "continue", when="Demo pitch (chained)."),
    "connecting": _exp("handoff", (CONNECTING,), "continue", when="Handoff in progress."),
    "still_there": _exp("ask", (GREET, HOOK, OFFER, PITCH), "continue", when="Silence ladder."),
    "speak_up": _exp("ask", (GREET, HOOK, OFFER, PITCH), "continue", when="Silence ladder."),
    "callback_ok": _exp("exit", _ALL_ACTIVE, "continue", when="Callback hangup."),
    "goodbye": _exp("exit", _ALL_ACTIVE, "continue", when="Polite exit."),
    "dnd": _exp("exit", _ALL_ACTIVE, "continue", when="DND exit."),
    "wrong_person": _exp("exit", _ALL_ACTIVE, "continue", when="Wrong number exit."),
    "no_clear_answer": _exp("exit", _ALL_ACTIVE, "continue", when="No response exit."),
    "agent_down": _exp("handoff", (CONNECTING,), "continue", when="Agent down exit."),
    "soft_rebuttal": _exp("ask", (OFFER, PITCH), "details", when="Soft rebuttal."),
}
for _name in ("ack_great", "ack_understood", "ack_fair", "ack_thanks"):
    _defaults[_name] = _exp("ack", _ALL_ACTIVE, "continue", when="Short acknowledgment.")

for _name, _meta in _defaults.items():
    V4_CLIP_EXPECTATIONS.setdefault(_name, _meta)

# Clarify bank: router-eligible (rule banks hear/hold/wait are not).
V4_CLIP_EXPECTATIONS["clarify"] = _exp(
    "bank",
    (GREET, HOOK, OFFER, PITCH, BUSY, SEND_INFO),
    "continue",
    router_allowed=True,
    when="Did not catch the reply.",
)
V4_CLIP_EXPECTATIONS["clarify_2"] = _exp(
    "bank",
    (GREET, HOOK, OFFER, PITCH, BUSY, SEND_INFO),
    "continue",
    router_allowed=True,
    when="Second clarify attempt.",
)

for _name in CLIP_NAMES_V4:
    V4_CLIP_EXPECTATIONS.setdefault(
        _name,
        _exp("ask", _ALL_ACTIVE, "continue", when=f"Clip {_name}."),
    )


def _line_meta(line: ClipLine) -> tuple[str, str, bool, tuple[str, ...]]:
    kind = line.kind or "ask"
    ym = line.yes_means or "continue"
    ra = line.router_allowed
    states = tuple(line.states) if line.states else ()
    return kind, ym, ra, states


def validate_v4_router_metadata(lines: ScriptLines) -> None:
    """Fatal if lines.json router metadata disagrees with flow.py for v4."""
    problems: list[str] = []
    checked: set[str] = set()

    def _check(name: str, exp: ClipMetaExpectation) -> None:
        checked.add(name)
        if name not in lines.clips:
            problems.append(f"{name}: missing from script lines")
            return
        line = lines.clips[name]
        kind, ym, ra, states = _line_meta(line)
        if kind not in _KINDS:
            problems.append(f"{name}: invalid kind {kind!r}")
        if ym not in _YES_MEANS:
            problems.append(f"{name}: invalid yes_means {ym!r}")
        if kind != exp.kind:
            problems.append(f"{name}: kind {kind!r} != expected {exp.kind!r}")
        if ym != exp.yes_means:
            problems.append(f"{name}: yes_means {ym!r} != expected {exp.yes_means!r}")
        if ra != exp.router_allowed:
            problems.append(
                f"{name}: router_allowed {ra!r} != expected {exp.router_allowed!r}"
            )
        exp_states = set(exp.states)
        if exp_states and set(states) != exp_states:
            problems.append(
                f"{name}: states {states!r} != expected {tuple(exp.states)!r}"
            )

    for label, clip in HANDLER_LABEL_TO_CLIP.items():
        exp = V4_CLIP_EXPECTATIONS.get(clip)
        if exp:
            _check(clip, exp)

    for _bank, clips in BANKS.items():
        for clip in clips:
            exp = V4_CLIP_EXPECTATIONS.get(clip)
            if exp:
                _check(clip, exp)

    for clip in OFFER_LADDER:
        exp = V4_CLIP_EXPECTATIONS.get(clip)
        if exp:
            _check(clip, exp)

    if problems:
        raise RuntimeError(
            "lines.json router metadata mismatch for SCRIPT_FLOW=v4:\n"
            + "\n".join(f"  - {p}" for p in problems)
        )


def clips_requiring_meta_check() -> Iterable[str]:
    seen: set[str] = set()
    for clip in HANDLER_LABEL_TO_CLIP.values():
        seen.add(clip)
    for clips in BANKS.values():
        seen.update(clips)
    seen.update(OFFER_LADDER)
    return sorted(seen)