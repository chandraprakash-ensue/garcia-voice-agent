"""One-time dashboard DB setup for Chandra-server (service_role required).

Run from ensue-voice/:

  set SUPABASE_SERVICE_ROLE_KEY=<from Supabase Dashboard → Settings → API>
  python scripts/setup_dashboard_supabase.py

Uses SUPABASE_URL from .env or the same default as voice-agent-poc/dashboard.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)

URL = (
    os.getenv("SUPABASE_DASHBOARD_URL")
    or os.getenv("SUPABASE_URL")
    or "https://chgqrvzgkiqdkaxlkinp.supabase.co"
).rstrip("/")
KEY = (
    os.getenv("SUPABASE_DASHBOARD_SERVICE_ROLE_KEY")
    or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
).strip()
SLUG = os.getenv("VOICE_AGENT_SLUG", "chandra-server").strip() or "chandra-server"
NAME = os.getenv("VOICE_AGENT_NAME", "Chandra-server").strip() or "Chandra-server"


def main() -> int:
    if not KEY:
        print("Set SUPABASE_SERVICE_ROLE_KEY (Supabase → Settings → API → service_role).", file=sys.stderr)
        return 1
    headers: dict[str, str] = {
        "apikey": KEY,
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    if KEY.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {KEY}"
    with httpx.Client(base_url=f"{URL}/rest/v1", timeout=20.0) as client:
        r = client.get("/voice_agents", params={"slug": f"eq.{SLUG}", "select": "id,slug,name"}, headers=headers)
        if r.status_code >= 400:
            print(f"voice_agents lookup failed: {r.status_code} {r.text}", file=sys.stderr)
            return 1
        rows = r.json()
        if rows:
            print(f"OK: voice_agents already has {SLUG!r} ({rows[0].get('id')})")
            return 0
        r = client.post("/voice_agents", headers=headers, json={"slug": SLUG, "name": NAME})
        if r.status_code >= 400:
            print(f"Insert voice_agents failed: {r.status_code} {r.text}", file=sys.stderr)
            return 1
        created = r.json()
        row = created[0] if isinstance(created, list) else created
        print(f"Created voice_agents slug={SLUG!r} id={row.get('id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())