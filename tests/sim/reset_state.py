"""Reload app modules so fixtures do not leak patches across runs."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"


def reset_app_modules() -> None:
    """Best-effort reload of modules the sim harness patches."""
    for name in (
        "stt_noise",
        "intent_llm",
        "flow",
        "script",
    ):
        mod = sys.modules.get(name)
        if mod is None and str(APP) in sys.path:
            continue
        if name in sys.modules:
            importlib.reload(sys.modules[name])


def clear_pipecat_stubs() -> None:
    for key in list(sys.modules.keys()):
        if key == "pipecat" or key.startswith("pipecat."):
            del sys.modules[key]