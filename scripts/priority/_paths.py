"""Shared paths for the priority testing toolkit."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
PRIORITY = SCRIPTS / "priority"
REPORT = ROOT / "docs" / "report"
DOCS = ROOT / "docs"
RECORDINGS = ROOT / "recordings"