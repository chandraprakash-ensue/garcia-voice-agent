"""Dedicated inbound Twilio voice agent package for ensue-voice."""

from __future__ import annotations

import sys
from pathlib import Path

INBOUND_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = INBOUND_ROOT.parent
APP_ROOT = PROJECT_ROOT / "app"

for _p in (str(PROJECT_ROOT), str(APP_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inbound.config import (  # noqa: E402
    INBOUND_CLIP_NAMES,
    INBOUND_LINES_PATH,
    InboundSettings,
    apply_inbound_env_defaults,
    load_inbound_settings,
    resolve_inbound_lines_path,
    runtime_environment,
)
from inbound.prompts import (  # noqa: E402
    DEFAULT_INBOUND_AI_PROMPT,
    DEFAULT_INBOUND_HANDOFF_NOTE,
    inbound_ai_prompt,
    inbound_handoff_note,
)

__all__ = [
    "APP_ROOT",
    "DEFAULT_INBOUND_AI_PROMPT",
    "DEFAULT_INBOUND_HANDOFF_NOTE",
    "INBOUND_CLIP_NAMES",
    "INBOUND_LINES_PATH",
    "INBOUND_ROOT",
    "InboundSettings",
    "PROJECT_ROOT",
    "apply_inbound_env_defaults",
    "inbound_ai_prompt",
    "inbound_handoff_note",
    "load_inbound_settings",
    "resolve_inbound_lines_path",
    "runtime_environment",
]
