"""Servers the dashboard may dial, health-check, and filter calls by.

This process always advertises itself from VOICE_AGENT_SLUG / VOICE_AGENT_NAME /
CALL_DIRECTION. Its api_url is the host the dashboard called, then
TWILIO_PUBLIC_URL or LOCAL_SERVER_URL. Optional peers live in DASHBOARD_SERVERS, a
JSON array, so the panel does not hardcode host names.
"""

from __future__ import annotations

import json
import os
from typing import Any

from loguru import logger


def _direction() -> str:
    raw = os.getenv("CALL_DIRECTION", "outbound").strip().lower() or "outbound"
    if raw not in ("outbound", "inbound"):
        raise RuntimeError("CALL_DIRECTION must be outbound or inbound.")
    return raw


def _base_url(*candidates: str) -> str:
    for value in candidates:
        text = (value or "").strip().rstrip("/")
        if text:
            return text
    return ""


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off"):
            return False
    return default


def self_server(*, fallback_api_url: str = "") -> dict[str, Any]:
    """The process answering this request."""
    direction = _direction()
    slug = os.getenv("VOICE_AGENT_SLUG", "").strip() or "voice-agent"
    label = os.getenv("VOICE_AGENT_NAME", "").strip() or slug
    api_url = _base_url(
        fallback_api_url,
        os.getenv("TWILIO_PUBLIC_URL", ""),
        os.getenv("LOCAL_SERVER_URL", ""),
    )
    return {
        "id": slug,
        "label": label,
        "agent_slug": slug,
        "api_url": api_url,
        "supports_dialout": direction != "inbound",
        "direction": direction,
    }


def _peer(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    server_id = str(item.get("id") or item.get("agent_slug") or item.get("agentSlug") or "").strip()
    if not server_id:
        return None
    slug = str(item.get("agent_slug") or item.get("agentSlug") or item.get("slug") or server_id).strip()
    label = str(item.get("label") or item.get("name") or server_id).strip() or server_id
    direction = str(item.get("direction") or "outbound").strip().lower() or "outbound"
    if direction not in ("outbound", "inbound"):
        direction = "outbound"
    if "supports_dialout" in item:
        dial = _as_bool(item.get("supports_dialout"), direction != "inbound")
    elif "supportsDialout" in item:
        dial = _as_bool(item.get("supportsDialout"), direction != "inbound")
    else:
        dial = direction != "inbound"
    api_url = _base_url(
        str(item.get("api_url") or ""),
        str(item.get("apiUrl") or ""),
    )
    return {
        "id": server_id,
        "label": label,
        "agent_slug": slug or server_id,
        "api_url": api_url,
        "supports_dialout": dial,
        "direction": direction,
    }


def _configured_peers() -> list[dict[str, Any]]:
    raw = os.getenv("DASHBOARD_SERVERS", "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("DASHBOARD_SERVERS is not valid JSON; ignoring extra servers")
        return []
    if not isinstance(parsed, list):
        logger.warning("DASHBOARD_SERVERS must be a JSON array; ignoring extra servers")
        return []
    peers: list[dict[str, Any]] = []
    for item in parsed:
        peer = _peer(item)
        if peer:
            peers.append(peer)
    return peers


def list_servers(*, fallback_api_url: str = "") -> list[dict[str, Any]]:
    """This process first, then peers from DASHBOARD_SERVERS. Duplicate ids are dropped."""
    servers = [self_server(fallback_api_url=fallback_api_url)]
    seen = {str(servers[0]["id"])}
    for peer in _configured_peers():
        peer_id = str(peer["id"])
        if peer_id in seen:
            continue
        seen.add(peer_id)
        servers.append(peer)
    return servers


def request_public_base(request) -> str:
    """Origin the browser used, so a local process still reports a usable api_url."""
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    forwarded_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    proto = forwarded_proto or getattr(request.url, "scheme", "") or "http"
    host = forwarded_host or (request.headers.get("host") or "").split(",")[0].strip()
    if host:
        return f"{proto}://{host}".rstrip("/")
    base = str(getattr(request, "base_url", "") or "").strip().rstrip("/")
    return base
