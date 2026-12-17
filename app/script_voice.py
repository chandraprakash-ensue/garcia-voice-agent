"""Load and validate the English scripted-voice JSON (script/lines.json).

Each clip has required ``text`` (what we show / record) and optional
``tts_text`` (pronunciation-only override for Sarvam). No Hindi script here.

Accepts version 1 or 2 (same schema). Validates against the active SCRIPT_FLOW
clip list; extra JSON keys are warnings, not errors.
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from pathlib import Path

from clip_set import CLIP_NAMES, clip_names_for_flow
from loguru import logger


@dataclass(frozen=True)
class ClipLine:
    name: str
    text: str
    tts_text: str | None = None
    kind: str | None = None
    states: tuple[str, ...] = ()
    when_to_use: str = ""
    yes_means: str = "continue"
    router_allowed: bool = False

    def spoken_for_tts(self) -> str:
        """String sent to the TTS API (tts_text if set, else text)."""
        if self.tts_text is not None and self.tts_text.strip():
            return self.tts_text.strip()
        return self.text


@dataclass
class ScriptLines:
    version: int
    clips: dict[str, ClipLine]
    path: Path
    required_names: tuple[str, ...] = CLIP_NAMES

    def text_for(self, name: str) -> str:
        return self.clips[name].text

    def tts_input_for(self, name: str) -> str:
        return self.clips[name].spoken_for_tts()

    def names(self) -> tuple[str, ...]:
        return tuple(self.clips.keys())


def load_script_lines(
    path: Path | str,
    *,
    script_flow: str = "v3",
    required_names: tuple[str, ...] | None = None,
) -> ScriptLines:
    """Load lines.json for the active flow. Raises on missing/blank required clips."""
    root = Path(path)
    if not root.is_file():
        raise FileNotFoundError(f"Script lines not found: {root}")
    try:
        data = json.loads(root.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {root}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{root}: top level must be an object")
    version = data.get("version", 1)
    if not isinstance(version, int):
        raise ValueError(f"{root}: version must be an integer")
    if version == 1:
        logger.warning(f"{root}: script version 1; prefer version 2")
        warnings.warn(f"{root}: script version 1; prefer version 2", UserWarning, stacklevel=2)
    elif version not in (1, 2):
        raise ValueError(f"{root}: unsupported version {version} (expected 1 or 2)")
    clips_raw = data.get("clips")
    if not isinstance(clips_raw, dict):
        raise ValueError(f"{root}: clips must be an object")

    required = required_names if required_names is not None else clip_names_for_flow(script_flow)
    missing: list[str] = []
    blank: list[str] = []
    extra = sorted(set(clips_raw) - set(required))
    clips: dict[str, ClipLine] = {}
    for name in required:
        entry = clips_raw.get(name)
        if entry is None:
            missing.append(name)
            continue
        if not isinstance(entry, dict):
            raise ValueError(f"{root}: clips.{name} must be an object")
        text = entry.get("text")
        if not isinstance(text, str) or not text.strip():
            blank.append(name)
            continue
        tts_raw = entry.get("tts_text")
        tts_text: str | None = None
        if tts_raw is not None:
            if not isinstance(tts_raw, str):
                raise ValueError(f"{root}: clips.{name}.tts_text must be a string")
            tts_text = tts_raw.strip() or None
        kind = entry.get("kind")
        if kind is not None and not isinstance(kind, str):
            raise ValueError(f"{root}: clips.{name}.kind must be a string")
        states_raw = entry.get("states")
        states: tuple[str, ...] = ()
        if states_raw is not None:
            if not isinstance(states_raw, list) or not all(
                isinstance(s, str) for s in states_raw
            ):
                raise ValueError(f"{root}: clips.{name}.states must be a string list")
            states = tuple(states_raw)
        when = entry.get("when_to_use", "")
        when_to_use = when.strip() if isinstance(when, str) else ""
        yes_means = entry.get("yes_means", "continue")
        if yes_means is not None and not isinstance(yes_means, str):
            raise ValueError(f"{root}: clips.{name}.yes_means must be a string")
        yes_means = (yes_means or "continue").strip()
        ra = entry.get("router_allowed", False)
        router_allowed = bool(ra) if isinstance(ra, bool) else False
        clips[name] = ClipLine(
            name=name,
            text=text.strip(),
            tts_text=tts_text,
            kind=kind.strip() if isinstance(kind, str) else None,
            states=states,
            when_to_use=when_to_use,
            yes_means=yes_means,
            router_allowed=router_allowed,
        )

    problems: list[str] = []
    if missing:
        problems.append("missing clips: " + ", ".join(missing))
    if blank:
        problems.append("blank text: " + ", ".join(blank))
    if problems:
        raise ValueError(f"{root}: " + "; ".join(problems))
    if extra:
        msg = f"{root}: ignoring extra clips not in SCRIPT_FLOW={script_flow}: " + ", ".join(extra)
        logger.warning(msg)

    return ScriptLines(version=version, clips=clips, path=root, required_names=required)
