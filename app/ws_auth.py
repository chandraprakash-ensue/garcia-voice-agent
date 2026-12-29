"""WebSocket authentication helpers for Twilio Media Streams.

Supports two mutually compatible verification paths on /ws and /ws/{token}:
1. A short-lived, single-use HMAC stream token in the URL path (/ws/{token})
   minted when generating TwiML (e.g., POST /twilio/inbound or /dialout).
2. Twilio's X-Twilio-Signature header on the WebSocket HTTP upgrade handshake,
   validated against TWILIO_PUBLIC_URL / forwarded host (with and without trailing '/').
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from twilio_recording import callback_urls, signature_matches

_PROCESS_FALLBACK_SECRET = secrets.token_bytes(32)
# jti -> expiry epoch seconds, pruned periodically so memory stays bounded.
_USED_JTIS: dict[str, float] = {}


def ws_auth_required() -> bool:
    """True when /ws must verify token or X-Twilio-Signature."""
    raw = os.getenv("WS_AUTH_REQUIRED", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    direction = os.getenv("CALL_DIRECTION", "outbound").strip().lower()
    app_env = os.getenv("APP_ENV", "").strip().lower() or os.getenv("ENV", "").strip().lower()
    return direction == "inbound" or app_env == "production"


def _ws_secret(secret: str | None = None) -> bytes:
    if secret is not None and secret.strip():
        return secret.strip().encode("utf-8")
    for env_key in ("WS_AUTH_SECRET", "TWILIO_AUTH_TOKEN"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val.encode("utf-8")
    return _PROCESS_FALLBACK_SECRET


def _prune_used(now: float) -> None:
    if len(_USED_JTIS) < 256:
        return
    expired = [jti for jti, exp in _USED_JTIS.items() if exp <= now]
    for jti in expired:
        _USED_JTIS.pop(jti, None)


def mint_ws_token(
    call_sid: str = "",
    *,
    ttl_s: int = 120,
    secret: str | None = None,
) -> str:
    """Return an expiring single-use HMAC stream token (`<payload>.<sig>`)."""
    now = time.time()
    payload_obj = {
        "exp": int(now) + max(10, int(ttl_s)),
        "jti": secrets.token_hex(8),
    }
    if call_sid:
        payload_obj["sid"] = call_sid
    payload = base64.urlsafe_b64encode(
        json.dumps(payload_obj, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    sig = hmac.new(_ws_secret(secret), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_ws_token(
    token: str | None,
    *,
    secret: str | None = None,
    consume: bool = True,
) -> bool:
    """Verify signature, expiration, and one-time jti of a stream token."""
    if not token or "." not in token:
        return False
    try:
        payload, sig = token.rsplit(".", 1)
    except ValueError:
        return False
    expected = hmac.new(_ws_secret(secret), payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return False
    padded = payload + "=" * (-len(payload) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded))
    except Exception:
        return False
    now = time.time()
    exp = float(data.get("exp") or 0)
    if now > exp:
        return False
    jti = str(data.get("jti") or "")
    if not jti:
        return False
    _prune_used(now)
    if jti in _USED_JTIS:
        return False
    if consume:
        _USED_JTIS[jti] = exp
    return True


def authenticated_sid(token: str) -> str:
    """Read the SID only after verify_twilio_ws_request consumed this token."""
    encoded = token.split(".", 1)[0]
    data = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    return str(data.get("sid", ""))


def verify_twilio_ws_signature(
    headers: dict[str, str],
    request_url: str,
    path: str,
    *,
    token: str | None = None,
) -> bool:
    """Verify X-Twilio-Signature on a WebSocket upgrade handshake."""
    auth_token = (token if token is not None else os.getenv("TWILIO_AUTH_TOKEN", "")).strip()
    if not auth_token:
        return False
    lowered = {k.lower(): v for k, v in headers.items()}
    sig = lowered.get("x-twilio-signature", "")
    if not sig:
        return False
    candidates = callback_urls(lowered, request_url, path)
    expanded: list[str] = []
    for base in candidates:
        for variant in (base, base + "/" if not base.endswith("/") else base.rstrip("/")):
            for scheme in (variant, variant.replace("http://", "wss://", 1).replace("https://", "wss://", 1)):
                if scheme not in expanded:
                    expanded.append(scheme)
    return any(signature_matches(url, {}, sig, auth_token) for url in expanded)


def verify_twilio_ws_request(
    headers: dict[str, str],
    request_url: str,
    path: str,
    *,
    stream_token: str | None = None,
    query_token: str | None = None,
    consume_token: bool = True,
) -> tuple[bool, str]:
    """Authenticate an incoming telephony WebSocket connection.

    Checks single-use stream token first, then X-Twilio-Signature.
    """
    tok = (stream_token or query_token or "").strip()
    if tok and verify_ws_token(tok, consume=consume_token):
        return True, "ws_token"
    if verify_twilio_ws_signature(headers, request_url, path):
        return True, "twilio_signature"
    if tok:
        return False, "invalid_or_replayed_ws_token"
    return False, "missing_ws_auth"
