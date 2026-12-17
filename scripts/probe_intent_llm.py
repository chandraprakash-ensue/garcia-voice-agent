#!/usr/bin/env python3
"""One real Sarvam intent-LLM call to verify SARVAM_API_KEY (never prints the key)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

from project_env import load_project_dotenv  # noqa: E402


async def main() -> int:
    load_project_dotenv()
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        print("PROBE_FAIL: SARVAM_API_KEY missing after load_project_dotenv(.env)")
        return 2
    print(f"PROBE: SARVAM_API_KEY present len={len(key)} source=ensue-voice/.env")
    os.environ.setdefault("INTENT_LLM", "on")
    from intent_llm import classify_unclear  # noqa: E402

    row = await classify_unclear("zzq ambiguous probe", "offer", "offer", timeout_s=20.0)
    if row is None:
        print("PROBE_FAIL: classify_unclear returned None")
        return 3
    print(
        f"PROBE_OK: intent={row.get('intent')!r} confidence={row.get('confidence')} "
        f"latency_ms={row.get('latency_ms')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))