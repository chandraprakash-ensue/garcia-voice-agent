"""Authenticated internal call API. Only registration is on the inbound request path."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

import httpx


def java_mode() -> bool:
    mode = os.getenv("CALL_HISTORY_MODE", "legacy").strip().lower()
    if mode not in ("legacy", "java"):
        raise ValueError("CALL_HISTORY_MODE must be legacy or java")
    return mode == "java"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DeliveryError(Exception):
    def __init__(self, status: int = 0):
        super().__init__(f"Call history request failed ({status})")
        self.status = status
        self.retryable = status in (0, 408, 429) or status >= 500


@dataclass(frozen=True)
class Identity:
    tenant_id: str
    agent_id: str
    call_id: str
    call_sid: str

    @classmethod
    def parse(cls, data: dict, sid: str):
        if data.get("callSid") != sid:
            raise DeliveryError(409)
        return cls(*(str(UUID(data[k])) for k in ("tenantId", "agentId", "callId")), sid)

    @property
    def root(self) -> str:
        return f"tenants/{self.tenant_id}/agents/{self.agent_id}/calls/{self.call_id}"


class JavaApi:
    def __init__(self, base_url: str, token: str, worker: str, *, transport=None):
        if not base_url.startswith(("https://", "http://")) or not token or not worker:
            raise ValueError("Configure JAVA_BACKEND_URL, JAVA_SERVICE_TOKEN and VOICE_WORKER_ID")
        self.http = httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            headers={"Authorization": "Bearer " + token, "X-Worker-Id": worker},
            timeout=httpx.Timeout(3.0, connect=1.5), transport=transport, follow_redirects=False,
        )

    def request(self, method: str, path: str, payload=None):
        for attempt in range(3):
            try:
                route = "api/v1/internal/calls" + ("/" + path if path else "")
                response = self.http.request(method, route, json=payload)
                if response.is_success:
                    return response.json()
                error = DeliveryError(response.status_code)
            except (httpx.TransportError, ValueError):
                error = DeliveryError()
            if not error.retryable or attempt == 2:
                raise error
            time.sleep(0.15 * 2**attempt)

    def register(self, params: dict) -> Identity:
        sid = params["CallSid"]
        payload = dict(callSid=sid, direction="INBOUND", twilioAccountSid=params["AccountSid"],
                       fromNumber=params.get("From"), toNumber=params["To"], startedAt=datetime.now(timezone.utc).replace(microsecond=0).isoformat())
        result = self.request("POST", "", payload)
        if result.get("status") not in ("QUEUED", "IN_PROGRESS", "RINGING", "CONNECTED"):
            raise DeliveryError(409)
        return Identity.parse(result, sid)

    def lookup(self, sid: str) -> Identity:
        return Identity.parse(self.request("GET", "by-sid/" + sid), sid)

    def update(self, call: Identity, fields: dict):
        return self.request("PATCH", call.call_id, fields)

    def turn(self, call: Identity, index: int, fields: dict):
        return self.request("PUT", f"{call.call_id}/turns/{index}", fields)

    def line(self, call: Identity, seq: int, fields: dict):
        return self.request("PUT", f"{call.call_id}/transcript-lines/{seq}", fields)

    def recording(self, call: Identity, sid: str, fields: dict):
        return self.request("PUT", f"{call.call_id}/recordings/{sid}", fields)

    def archive(self, call: Identity, bucket: str, key: str):
        return self.update(call, dict(callJsonBucket=bucket, callJsonStorageKey=key))
