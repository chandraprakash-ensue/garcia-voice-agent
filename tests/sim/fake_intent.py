"""Deterministic intent_llm fake from recordings (no API)."""

from __future__ import annotations

import json
from pathlib import Path

FAKE_LOG_LINE = "intent_llm_mode=fake_recording_map_no_api"

RECORDED_INTENT_FILE = "tests/data/recorded_intent_llm.json"


def _load_committed_intent_rows(root: Path) -> dict[str, dict]:
    path = root / RECORDED_INTENT_FILE
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    table: dict[str, dict] = {}
    for row in data.get("entries") or []:
        text = (row.get("caller_text") or "").strip()
        if not text:
            continue
        src_name = row.get("source") or RECORDED_INTENT_FILE
        table[text] = {
            "intent": row.get("intent") or "ACCEPT",
            "confidence": float(row.get("confidence") or 0.9),
            "state": row.get("state") or "offer",
            "last_clip": row.get("last_clip") or "offer",
            "flow_label": row.get("flow_label") or row.get("label") or row.get("intent") or "ACCEPT",
            "source": f"recorded_intent:{src_name}",
        }
    return table


def _llm_calls(data: dict) -> list[dict]:
    block = data.get("intent_llm") or {}
    if not block.get("calls"):
        for nest in ("call", "call_log", "log"):
            sub = data.get(nest) or {}
            block = sub.get("intent_llm") or block
            if block.get("calls"):
                break
    return list(block.get("calls") or [])


def build_fake_intent_map(root: Path) -> dict[str, dict]:
    table: dict[str, dict] = _load_committed_intent_rows(root)
    for path in sorted((root / "recordings").glob("call-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for row in _llm_calls(data):
            text = (row.get("transcript") or "").strip()
            if not text or row.get("used") is False:
                continue
            table[text] = {
                "intent": row.get("intent") or "ACCEPT",
                "confidence": float(row.get("confidence") or 0.9),
                "state": row.get("state") or "offer",
                "last_clip": row.get("last_clip") or "offer",
                "flow_label": row.get("flow_label") or row.get("intent") or "ACCEPT",
                "source": f"recording:{path.name}",
            }
        for turn in data.get("scripted_turns") or data.get("turns") or []:
            text = (turn.get("caller") or "").strip()
            if not text:
                continue
            il = turn.get("intent_llm") or {}
            if il.get("used") or (turn.get("intent_source") or "") in ("llm", "intent_llm"):
                table.setdefault(
                    text,
                    {
                        "intent": il.get("intent") or turn.get("intent") or "ACCEPT",
                        "confidence": float(il.get("confidence") or 0.93),
                        "state": turn.get("state") or "offer",
                        "last_clip": turn.get("playing_clip") or turn.get("last_clip") or "offer",
                        "flow_label": il.get("flow_label") or "ACCEPT",
                        "source": f"scripted_turn:{path.name}",
                    },
                )
        stats = data.get("intent_llm_stats") or []
        for row in stats:
            text = (row.get("transcript") or "").strip()
            if not text or row.get("used") is False:
                continue
            table.setdefault(
                text,
                {
                    "intent": row.get("intent") or "ACCEPT",
                    "confidence": float(row.get("confidence") or 0.9),
                    "state": row.get("state") or "offer",
                    "last_clip": row.get("last_clip") or "offer",
                    "flow_label": row.get("flow_label") or row.get("intent") or "ACCEPT",
                    "source": f"stats:{path.name}",
                },
            )
    return table