#!/usr/bin/env python3
"""Scripted vs delivered caller lines; scenario_truncated detection."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

_CMD = re.compile(r"^\s*/")
_FRAGMENT = re.compile(r"^/fragment\s+", re.I)


def caller_lines_from_scenario(lines: list[str]) -> list[str]:
    """Non-command caller utterances in order (fragment expands to merged phrase)."""
    out: list[str] = []
    for raw in lines:
        s = raw.strip()
        if s.lower().startswith("/noise "):
            out.append(s.split(" ", 1)[1].strip())
            continue
        if not s or _CMD.match(s):
            m = _FRAGMENT.match(s)
            if m:
                rest = s[m.end() :].strip()
                if "|" in rest:
                    parts = [p.strip() for p in rest.split("|", 1)]
                    out.append(f"{parts[0]} {parts[1]}".strip())
            continue
        out.append(s)
    return out


def delivered_caller_lines(doc: dict) -> list[str]:
    delivered: list[str] = []
    for turn in doc.get("scripted_turns") or []:
        c = turn.get("caller")
        if c is not None and str(c).strip():
            delivered.append(str(c).strip())
    for row in doc.get("transcript") or []:
        if row.get("role") == "user" and row.get("source") == "script":
            t = str(row.get("text") or "").strip()
            if t and (not delivered or delivered[-1] != t):
                if t not in delivered:
                    delivered.append(t)
    # dedupe consecutive while preserving order
    clean: list[str] = []
    for t in delivered:
        if not clean or clean[-1] != t:
            clean.append(t)
    return clean


def decisive_caller_line(scripted: list[str]) -> str | None:
    """Last caller utterance that should drive outcome (not /silence filler)."""
    if not scripted:
        return None
    return scripted[-1]


def call_terminated(doc: dict) -> bool:
    out = (doc.get("outcome") or doc.get("webhook_outcome") or "").strip().lower()
    if not out or out == "unknown":
        return bool(doc.get("chat_harness", {}).get("stop_agent", {}).get("called")) or out in (
            "no_clear_answer",
            "no_response",
            "not_interested",
            "do_not_call",
            "callback_requested",
            "handoff_to_ai",
            "hung_up_early",
        )
    return out not in ("", "unknown")


def missing_caller_lines(scripted: list[str], delivered: list[str]) -> list[str]:
    need = Counter(scripted)
    have = Counter(delivered)
    missing: list[str] = []
    for text, count in need.items():
        short = count - have.get(text, 0)
        if short > 0:
            missing.extend([text] * short)
    return missing


def scenario_truncated(doc: dict, scripted: list[str]) -> tuple[bool, dict[str, Any]]:
    """Call ended before last scripted caller line was delivered."""
    delivered = delivered_caller_lines(doc)
    decisive = decisive_caller_line(scripted)
    missing = missing_caller_lines(scripted, delivered)
    outcome = (doc.get("outcome") or "").lower()
    decisive_missing = bool(decisive and decisive not in delivered)
    terminal = outcome in (
        "no_clear_answer",
        "no_response",
        "not_interested",
        "do_not_call",
        "callback_requested",
        "hung_up_early",
        "unknown",
    )
    truncated = bool(missing) and terminal and (decisive_missing or len(missing) > 0)
    return truncated, {
        "scripted": scripted,
        "delivered": delivered,
        "missing": missing,
        "decisive": decisive,
        "decisive_delivered": decisive in delivered if decisive else None,
        "outcome": doc.get("outcome"),
    }


def invalid_scenario(doc: dict, scenario: dict) -> bool:
    lines = list(scenario.get("lines") or [])
    scripted = caller_lines_from_scenario(lines)
    trunc, _detail = scenario_truncated(doc, scripted)
    return trunc