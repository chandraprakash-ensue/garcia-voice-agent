"""GET /api/servers payload: this process plus optional DASHBOARD_SERVERS peers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "app"))

from server_registry import list_servers, self_server


def test_self_server_uses_agent_slug_and_public_url(monkeypatch):
    monkeypatch.setenv("CALL_DIRECTION", "outbound")
    monkeypatch.setenv("VOICE_AGENT_SLUG", "Garcia-agent")
    monkeypatch.setenv("VOICE_AGENT_NAME", "Garcia")
    monkeypatch.setenv("TWILIO_PUBLIC_URL", "https://tunnel.example/")
    monkeypatch.delenv("LOCAL_SERVER_URL", raising=False)
    monkeypatch.delenv("DASHBOARD_SERVERS", raising=False)

    servers = list_servers()

    assert servers == [
        {
            "id": "Garcia-agent",
            "label": "Garcia",
            "agent_slug": "Garcia-agent",
            "api_url": "https://tunnel.example",
            "supports_dialout": True,
            "direction": "outbound",
        }
    ]


def test_inbound_process_cannot_dial(monkeypatch):
    monkeypatch.setenv("CALL_DIRECTION", "inbound")
    monkeypatch.setenv("VOICE_AGENT_SLUG", "inbound-server")
    monkeypatch.setenv("VOICE_AGENT_NAME", "Inbound")
    monkeypatch.setenv("LOCAL_SERVER_URL", "https://inbound.example")
    monkeypatch.delenv("TWILIO_PUBLIC_URL", raising=False)

    row = self_server()

    assert row["supports_dialout"] is False
    assert row["api_url"] == "https://inbound.example"


def test_request_host_is_the_dashboard_api_url(monkeypatch):
    monkeypatch.setenv("CALL_DIRECTION", "outbound")
    monkeypatch.setenv("VOICE_AGENT_SLUG", "Garcia-agent")
    monkeypatch.setenv("VOICE_AGENT_NAME", "Garcia")
    monkeypatch.setenv("TWILIO_PUBLIC_URL", "https://tunnel.example")

    row = self_server(fallback_api_url="http://127.0.0.1:7860/")

    assert row["api_url"] == "http://127.0.0.1:7860"


def test_peers_merge_and_duplicates_are_dropped(monkeypatch):
    monkeypatch.setenv("CALL_DIRECTION", "outbound")
    monkeypatch.setenv("VOICE_AGENT_SLUG", "Garcia-agent")
    monkeypatch.setenv("VOICE_AGENT_NAME", "Garcia")
    monkeypatch.setenv("TWILIO_PUBLIC_URL", "https://garcia.example")
    monkeypatch.setenv(
        "DASHBOARD_SERVERS",
        json.dumps(
            [
                {"id": "Garcia-agent", "api_url": "https://ignored.example"},
                {
                    "id": "inbound-server",
                    "label": "Inbound",
                    "agent_slug": "inbound-server",
                    "apiUrl": "https://inbound.example/",
                    "direction": "inbound",
                },
                "not-an-object",
                {"label": "missing-id"},
            ]
        ),
    )

    servers = list_servers()

    assert [row["id"] for row in servers] == ["Garcia-agent", "inbound-server"]
    inbound = servers[1]
    assert inbound["api_url"] == "https://inbound.example"
    assert inbound["supports_dialout"] is False
    assert inbound["direction"] == "inbound"


def test_invalid_dashboard_servers_json_keeps_self(monkeypatch):
    monkeypatch.setenv("CALL_DIRECTION", "outbound")
    monkeypatch.setenv("VOICE_AGENT_SLUG", "Garcia-agent")
    monkeypatch.setenv("VOICE_AGENT_NAME", "Garcia")
    monkeypatch.setenv("TWILIO_PUBLIC_URL", "https://garcia.example")
    monkeypatch.setenv("DASHBOARD_SERVERS", "{not json")

    servers = list_servers()

    assert len(servers) == 1
    assert servers[0]["id"] == "Garcia-agent"


def test_bad_call_direction_raises(monkeypatch):
    monkeypatch.setenv("CALL_DIRECTION", "sideways")
    with pytest.raises(RuntimeError):
        self_server()
