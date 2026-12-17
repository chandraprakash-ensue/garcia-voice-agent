"""Regression: no hold clip after agent_live; hold cadence cancelled on handoff complete."""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "sim"))

from test_hold_cadence_advanced import (  # noqa: E402
    _build_clip_dir,
    test_mid_hold_connect_release_once,
)

if __name__ == "__main__":
    asyncio.run(test_mid_hold_connect_release_once())
    print("post_agent_hold_regression ok")
    print("ALL PASSED")