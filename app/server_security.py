"""ASGI security gate for production and inbound deployments.

1. Blocks Pipecat's unauthenticated browser/Daily/WebRTC playground routes when
   ENABLE_PLAYGROUND is false (default when CALL_DIRECTION=inbound or
   APP_ENV=production).
2. Enforces single-use HMAC stream token or X-Twilio-Signature verification on
   /ws and /ws/{token} before websocket.accept() when WS_AUTH_REQUIRED is true.
"""

from __future__ import annotations

import asyncio
import json
import os
from java_api import java_mode
from ws_auth import authenticated_sid
import urllib.parse
from typing import Any, Callable

from loguru import logger

from ws_auth import verify_twilio_ws_request, ws_auth_required

_PLAYGROUND_EXACT = frozenset({"/", "/start", "/status", "/daily", "/daily-dialin-webhook"})
_PLAYGROUND_PREFIXES = (
    "/client",
    "/api/offer",
    "/ws-client",
    "/files",
    "/sessions",
    "/daily",
)


def playground_enabled() -> bool:
    raw = os.getenv("ENABLE_PLAYGROUND", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    direction = os.getenv("CALL_DIRECTION", "outbound").strip().lower()
    app_env = os.getenv("APP_ENV", "").strip().lower() or os.getenv("ENV", "").strip().lower()
    return direction != "inbound" and app_env != "production"


def is_playground_path(path: str) -> bool:
    if path in _PLAYGROUND_EXACT:
        return True
    for prefix in _PLAYGROUND_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def _headers_dict(scope: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw_k, raw_v in scope.get("headers") or ():
        k = raw_k.decode("latin1").lower() if isinstance(raw_k, (bytes, bytearray)) else str(raw_k).lower()
        v = raw_v.decode("latin1") if isinstance(raw_v, (bytes, bytearray)) else str(raw_v)
        out[k] = v
    return out


def _ws_request_url(scope: dict[str, Any], headers: dict[str, str]) -> str:
    scheme = scope.get("scheme") or "wss"
    host = headers.get("x-forwarded-host") or headers.get("host") or ""
    path = scope.get("path") or "/ws"
    qs = scope.get("query_string") or b""
    q_text = qs.decode("latin1") if isinstance(qs, (bytes, bytearray)) else str(qs)
    if host:
        base = f"{scheme}://{host}{path}"
    else:
        base = path
    return f"{base}?{q_text}" if q_text else base


class SecurityGateASGI:
    """Outermost ASGI gate enforcing playground disabling and /ws auth."""

    def __init__(self, app: Callable[..., Any], *, outbound: bool = False) -> None:
        self.app = app
        self.outbound = outbound

    async def __call__(self, scope: dict[str, Any], receive: Callable[..., Any], send: Callable[..., Any]) -> None:
        scope_type = scope.get("type")
        if scope_type == "http":
            path = scope.get("path") or ""
            if (java_mode() or not playground_enabled()) and is_playground_path(path):
                body = b'{"detail":"Not Found"}'
                await send(
                    {
                        "type": "http.response.start",
                        "status": 404,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
            await self.app(scope, receive, send)
            return

        if scope_type == "websocket":
            path = scope.get("path") or ""
            if (java_mode() or not playground_enabled()) and (path == "/ws-client" or path.startswith("/ws-client/")):
                logger.warning(f"Rejected disabled playground WebSocket path={path}")
                await send({"type": "websocket.close", "code": 4003})
                return

            if (path == "/ws" or path.startswith("/ws/")) and (java_mode() or ws_auth_required()):
                headers = _headers_dict(scope)
                stream_token = path[len("/ws/") :] if path.startswith("/ws/") else None
                qs = scope.get("query_string") or b""
                q_params = urllib.parse.parse_qs(
                    qs.decode("latin1") if isinstance(qs, (bytes, bytearray)) else str(qs)
                )
                query_token = (q_params.get("token") or [None])[0]
                req_url = _ws_request_url(scope, headers)
                ok, reason = verify_twilio_ws_request(
                    headers,
                    req_url,
                    path,
                    stream_token=stream_token,
                    query_token=query_token,
                )
                if not ok or (java_mode() and reason != "ws_token"):
                    logger.warning(f"Rejected unauthorized /ws connection ({reason})")
                    await send({"type": "websocket.close", "code": 4003})
                    return

                if java_mode():
                    sid = authenticated_sid(stream_token or query_token or "")
                    if not sid:
                        await send({"type": "websocket.close", "code": 4003})
                        return
                    original = receive
                    checked = False

                    async def bound_receive():
                        nonlocal checked
                        message = await original()
                        if not checked and message["type"] == "websocket.receive":
                            try:
                                event = json.loads(message.get("text") or message.get("bytes") or "")
                                if event.get("event") == "connected":
                                    return message
                                start = event["start"]
                                from java_history import history
                                if event.get("event") != "start" or start.get("accountSid") != os.environ["TWILIO_ACCOUNT_SID"]:
                                    raise ValueError("Mismatched stream")
                                if self.outbound:
                                    from outbound import bind_media
                                    await asyncio.to_thread(bind_media, sid, start["callSid"], start["accountSid"])
                                else:
                                    if start.get("callSid") != sid:
                                        raise ValueError("Mismatched stream")
                                    history().context(sid)
                                checked = True
                            except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, DeliveryError):
                                await send({"type": "websocket.close", "code": 4003})
                                return {"type": "websocket.disconnect", "code": 4003}
                        return message

                    from java_api import DeliveryError
                    receive = bound_receive
            await self.app(scope, receive, send)
            return

        await self.app(scope, receive, send)
