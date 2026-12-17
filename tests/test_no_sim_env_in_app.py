"""Production app/ must not read SIM_* environment variables."""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
PATTERN = re.compile(
    r"os\.(?:getenv|environ)|os\.environ\.get",
    re.MULTILINE,
)


def test_app_tree_has_no_sim_env_reads() -> None:
    offenders: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if 'getenv("SIM_' in text or "getenv('SIM_" in text:
            offenders.append(f"{path.relative_to(APP.parent)}: SIM_* getenv")
        if re.search(r'environ\[["\']SIM_', text):
            offenders.append(f"{path.relative_to(APP.parent)}: SIM_* environ[]")
        if re.search(r'environ\.get\(["\']SIM_', text):
            offenders.append(f"{path.relative_to(APP.parent)}: SIM_* environ.get")
    assert not offenders, "SIM_* in app/: " + "; ".join(offenders)
    print("OK: 1 check (app/ has no SIM_* env reads)")