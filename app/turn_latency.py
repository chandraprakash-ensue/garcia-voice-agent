"""Per-turn latency records (Chandra): VAD end → first audio + router/LLM route_ms."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from loguru import logger

_lock = Lock()


def _enabled() -> bool:
    return os.getenv("TURN_LATENCY_LOG", "true").strip().lower() in ("1", "true", "yes", "on")


def _log_path() -> Path:
    raw = os.getenv("TURN_LATENCY_LOG_PATH", "logs/turn_latency.jsonl").strip()
    path = Path(raw)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent / path
    return path


def append_turn_latency(record: dict[str, Any]) -> None:
    if not _enabled():
        return
    path = _log_path()
    from java_api import java_mode
    if java_mode():
        record = {k: v for k, v in record.items() if k not in ("agent_text", "user_text")}
    line = json.dumps(record, ensure_ascii=False) + "\n"
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.open("a", encoding="utf-8").write(line)
    except OSError as exc:
        logger.warning(f"turn latency log write failed: {exc}")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()