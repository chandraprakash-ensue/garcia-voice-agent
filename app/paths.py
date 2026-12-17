"""Locations that stay at the project root when the code lives in app/."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _path_from_env(name: str, default: Path) -> Path:
    raw = os.getenv(name, "").strip()
    return Path(raw) if raw else default


AUDIO = _path_from_env("AUDIO_DIR", ROOT / "audio")
RECORDINGS = _path_from_env("RECORDINGS_DIR", ROOT / "recordings")
SCRIPT = ROOT / "script"
_DIRECTION = os.getenv("CALL_DIRECTION", "outbound").strip().lower()
_DEFAULT_SCRIPT_LINES = (
    ROOT / "inbound" / "script" / "lines.json" if _DIRECTION == "inbound" else SCRIPT / "lines.json"
)
SCRIPT_LINES = _path_from_env("SCRIPT_LINES_PATH", _DEFAULT_SCRIPT_LINES)
TTS_CACHE = _path_from_env("TTS_CACHE_DIR", ROOT / "tts_cache")
