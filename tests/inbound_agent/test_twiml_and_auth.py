"""Tests for inbound TwiML webhook, /ws auth, playground blocking, and dialout removal."""

from __future__ import annotations

import asyncio
import base64
import os
import sys
import tempfile
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"
for _p in (str(ROOT), str(APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import PlainTextResponse  # noqa: E402
from fastapi.websockets import WebSocket  # noqa: E402

import dashboard_api  # noqa: E402
import twilio_recording  # noqa: E402
from inbound import webhook as inbound_webhook  # noqa: E402
from inbound.config import (  # noqa: E402
    INBOUND_LINES_PATH,
    apply_inbound_env_defaults,
    load_inbound_settings,
    resolve_inbound_lines_path,
)
from inbound.prompts import inbound_ai_prompt, inbound_handoff_note  # noqa: E402
from server_security import SecurityGateASGI  # noqa: E402
from twilio_recording import request_signature  # noqa: E402

ACCOUNT = "AC" + "a" * 32
AUTH_TOKEN = "test-twilio-auth-token"
PUBLIC_URL = "https://inbound.example.com"


def _run_http(
    app,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, bytes]:
    hdrs = [
        (b"host", b"inbound.example.com"),
        (b"x-forwarded-proto", b"https"),
        *(headers or []),
    ]
    if body:
        hdrs.extend(
            [
                (b"content-type", b"application/x-www-form-urlencoded"),
                (b"content-length", str(len(body)).encode("ascii")),
            ]
        )
    route_path, _, qs = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": route_path,
        "raw_path": route_path.encode("ascii"),
        "query_string": qs.encode("ascii"),
        "root_path": "",
        "server": ("inbound.example.com", 443),
        "client": ("127.0.0.1", 12345),
        "headers": hdrs,
    }
    sent = {"done": False}
    status = [0]
    chunks: list[bytes] = []

    async def receive():
        if not sent["done"]:
            sent["done"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg):
        if msg["type"] == "http.response.start":
            status[0] = msg["status"]
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return status[0], b"".join(chunks)


def _run_ws(
    app,
    path: str,
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
    query_string: bytes = b"",
) -> list[dict]:
    hdrs = [
        (b"host", b"inbound.example.com"),
        (b"x-forwarded-proto", b"https"),
        *(headers or []),
    ]
    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "scheme": "wss",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string,
        "root_path": "",
        "server": ("inbound.example.com", 443),
        "client": ("127.0.0.1", 12345),
        "headers": hdrs,
    }
    messages: list[dict] = []
    incoming = asyncio.Queue()

    async def run():
        await incoming.put({"type": "websocket.connect"})
        await incoming.put({"type": "websocket.disconnect", "code": 1000})

        async def receive():
            return await incoming.get()

        async def send(msg):
            messages.append(msg)

        await app(scope, receive, send)

    asyncio.run(run())
    return messages


def _make_inbound_app(recordings_dir: Path | None = None) -> SecurityGateASGI:
    app = FastAPI()

    @app.get("/")
    async def root():
        return PlainTextResponse("playground")

    @app.get("/client/")
    async def client():
        return PlainTextResponse("client")

    @app.post("/start")
    async def start():
        return {"ok": True}

    @app.post("/api/offer")
    async def offer():
        return {"ok": True}

    @app.websocket("/ws")
    async def ws_root(websocket: WebSocket):
        await websocket.accept()
        await websocket.close(code=1000)

    @app.websocket("/ws/{token}")
    async def ws_tok(websocket: WebSocket, token: str):
        await websocket.accept()
        await websocket.close(code=1000)

    @app.websocket("/ws-client")
    async def ws_client(websocket: WebSocket):
        await websocket.accept()
        await websocket.close(code=1000)

    dashboard_api.register_dashboard_routes(app)
    twilio_recording.register_route(app, recordings_dir)
    inbound_webhook.register_inbound_routes(app)
    return SecurityGateASGI(app)


def _with_env(overrides: dict[str, str | None], fn) -> None:
    saved = {k: os.environ.get(k) for k in overrides}
    try:
        for k, v in overrides.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        fn()
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_inbound_package_config_and_prompts() -> None:
    def run():
        settings = load_inbound_settings()
        assert settings.opening_mode == "direct_ai"
        assert settings.play_recordings is False
        assert settings.fallback_number == "+14155550101"
        assert resolve_inbound_lines_path() == INBOUND_LINES_PATH
        assert INBOUND_LINES_PATH.is_file()
        assert "inbound AI voice assistant" in inbound_ai_prompt()
        assert "inbound caller" in inbound_handoff_note().lower()

    _with_env(
        {
            "INBOUND_OPENING_MODE": "direct_ai",
            "PLAY_RECORDINGS": None,
            "INBOUND_FALLBACK_NUMBER": "+14155550101",
            "SCRIPT_LINES_PATH": None,
            "AI_SYSTEM_PROMPT": None,
            "HANDOFF_NOTE": None,
        },
        run,
    )

    def run_defaults():
        apply_inbound_env_defaults()
        assert os.environ["CALL_DIRECTION"] == "inbound"
        assert os.environ["SCRIPT_FLOW"] == "inbound"
        assert os.environ["SCRIPT_LINES_PATH"] == str(INBOUND_LINES_PATH)
        assert os.environ["VOICE_AGENT_SLUG"] == "inbound-server"
        assert os.environ["ENABLE_PLAYGROUND"] == "false"
        assert os.environ["WS_AUTH_REQUIRED"] == "true"

    _with_env(
        {
            "CALL_DIRECTION": None,
            "SCRIPT_FLOW": None,
            "SCRIPT_LINES_PATH": None,
            "VOICE_AGENT_SLUG": None,
            "ENABLE_PLAYGROUND": None,
            "WS_AUTH_REQUIRED": None,
            "INBOUND_OPENING_MODE": None,
            "PLAY_RECORDINGS": None,
            "APP_ENV": None,
            "ENV": None,
        },
        run_defaults,
    )
    print("inbound config + prompts ok")


def test_inbound_webhook_signature_and_twiml() -> None:
    def run():
        app = _make_inbound_app()
        form = {
            "AccountSid": ACCOUNT,
            "CallSid": "CA" + "5" * 32,
            "From": "+14155550199",
            "To": "+18005550100",
        }
        body = urllib.parse.urlencode(form).encode("utf-8")

        # Missing signature -> 403
        st, _ = _run_http(app, "POST", "/twilio/inbound", body=body)
        assert st == 403, st

        # Wrong account -> 403
        bad_acct_form = {**form, "AccountSid": "AC" + "9" * 32}
        bad_acct_body = urllib.parse.urlencode(bad_acct_form).encode("utf-8")
        bad_sig = request_signature(f"{PUBLIC_URL}/twilio/inbound", bad_acct_form, AUTH_TOKEN)
        st, _ = _run_http(
            app,
            "POST",
            "/twilio/inbound",
            body=bad_acct_body,
            headers=[(b"x-twilio-signature", bad_sig.encode("ascii"))],
        )
        assert st == 403, st

        # Valid signature -> 200 TwiML with dual recording + tokenized stream + From param
        sig = request_signature(f"{PUBLIC_URL}/twilio/inbound", form, AUTH_TOKEN)
        st, raw_xml = _run_http(
            app,
            "POST",
            "/twilio/inbound",
            body=body,
            headers=[(b"x-twilio-signature", sig.encode("ascii"))],
        )
        assert st == 200, (st, raw_xml)
        xml = raw_xml.decode("utf-8")
        assert 'channels="dual"' in xml
        assert f'recordingStatusCallback="{PUBLIC_URL}/twilio/recording"' in xml
        assert 'url="wss://inbound.example.com/ws/' in xml
        assert '<Parameter name="user_phone_number" value="+14155550199" />' in xml
        assert '<Parameter name="from_number" value="+14155550199" />' in xml
        assert '<Parameter name="to_number" value="+18005550100" />' in xml
        assert '<Parameter name="call_direction" value="inbound" />' in xml

        # Extract token from TwiML and verify single-use /ws/{token} auth + replay block
        marker = 'url="wss://inbound.example.com'
        start = xml.index(marker) + len(marker)
        end = xml.index('"', start)
        ws_path = xml[start:end]
        msgs1 = _run_ws(app, ws_path)
        assert any(m["type"] == "websocket.accept" for m in msgs1), msgs1
        # Replay of the same token must fail with 4003 before accept
        msgs2 = _run_ws(app, ws_path)
        assert msgs2 == [{"type": "websocket.close", "code": 4003}], msgs2

    _with_env(
        {
            "CALL_DIRECTION": "inbound",
            "APP_ENV": "production",
            "TWILIO_ACCOUNT_SID": ACCOUNT,
            "TWILIO_AUTH_TOKEN": AUTH_TOKEN,
            "TWILIO_PUBLIC_URL": PUBLIC_URL,
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "secret",
            "ENABLE_PLAYGROUND": "false",
            "WS_AUTH_REQUIRED": "true",
        },
        run,
    )
    print("inbound webhook + token auth ok")


def test_ws_auth_and_playground_blocking() -> None:
    def run():
        app = _make_inbound_app()

        # Playground routes disabled -> 404 / 4003
        for p in ("/", "/client/", "/start", "/api/offer"):
            method = "GET" if p in ("/", "/client/") else "POST"
            st, _ = _run_http(app, method, p)
            assert st == 404, (p, st)
        ws_client_msgs = _run_ws(app, "/ws-client")
        assert ws_client_msgs == [{"type": "websocket.close", "code": 4003}], ws_client_msgs

        # /dialout must not be registered on inbound
        st, _ = _run_http(app, "POST", "/dialout", body=b"{}")
        assert st == 404, st

        # Unauthenticated /ws -> 4003
        msgs = _run_ws(app, "/ws")
        assert msgs == [{"type": "websocket.close", "code": 4003}], msgs

        # Valid X-Twilio-Signature on /ws (with trailing slash variant) -> accepted
        sig_slash = request_signature(f"{PUBLIC_URL}/ws/", {}, AUTH_TOKEN)
        msgs_sig = _run_ws(
            app,
            "/ws",
            headers=[(b"x-twilio-signature", sig_slash.encode("ascii"))],
        )
        assert any(m["type"] == "websocket.accept" for m in msgs_sig), msgs_sig

        # /twilio/recording strictly rejects missing signature on inbound/prod
        rec_body = urllib.parse.urlencode({"AccountSid": ACCOUNT, "RecordingStatus": "completed"}).encode()
        st_rec, _ = _run_http(app, "POST", "/twilio/recording", body=rec_body)
        assert st_rec == 403, st_rec

    _with_env(
        {
            "CALL_DIRECTION": "inbound",
            "APP_ENV": "production",
            "TWILIO_ACCOUNT_SID": ACCOUNT,
            "TWILIO_AUTH_TOKEN": AUTH_TOKEN,
            "TWILIO_PUBLIC_URL": PUBLIC_URL,
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "secret",
            "ENABLE_PLAYGROUND": "false",
            "WS_AUTH_REQUIRED": "true",
            "STRICT_TWILIO_SIGNATURE": "true",
        },
        run,
    )
    print("ws auth + playground block + no dialout ok")


def test_recordings_play_requires_admin_and_prod_fails_closed() -> None:
    with tempfile.TemporaryDirectory() as td:
        rec_dir = Path(td)
        call_sid = "CA" + "7" * 32
        (rec_dir / f"{call_sid}.wav").write_bytes(b"RIFFtest")

        # Missing ADMIN_* on inbound fails closed (503) rather than serving audio
        def run_missing_admin():
            app = _make_inbound_app(rec_dir)
            st, _ = _run_http(app, "GET", f"/api/recordings/play?path=123/{call_sid}/twilio.wav")
            assert st == 503, st
            try:
                dashboard_api.require_admin_configured()
                raise AssertionError("expected RuntimeError in production without ADMIN_*")
            except RuntimeError:
                pass

        _with_env(
            {
                "CALL_DIRECTION": "inbound",
                "APP_ENV": "production",
                "ADMIN_USERNAME": "",
                "ADMIN_PASSWORD": "",
            },
            run_missing_admin,
        )

        # With ADMIN_* configured, Basic auth is enforced (401 without, 404/200 with)
        def run_with_admin():
            app = _make_inbound_app(rec_dir)
            st, _ = _run_http(app, "GET", "/api/recordings/signed-url?path=x")
            assert st == 401, st
            st2, _ = _run_http(app, "GET", "/api/recordings/play?path=x")
            assert st2 == 401, st2
            auth = base64.b64encode(b"admin:secret").decode("ascii")
            st3, _ = _run_http(
                app,
                "GET",
                "/api/metrics/latency",
                headers=[(b"authorization", f"Basic {auth}".encode("ascii"))],
            )
            assert st3 == 200, st3

        _with_env(
            {
                "CALL_DIRECTION": "inbound",
                "APP_ENV": "production",
                "ADMIN_USERNAME": "admin",
                "ADMIN_PASSWORD": "secret",
            },
            run_with_admin,
        )
    print("admin fail-closed + recordings auth ok")


if __name__ == "__main__":
    test_inbound_package_config_and_prompts()
    test_inbound_webhook_signature_and_twiml()
    test_ws_auth_and_playground_blocking()
    test_recordings_play_requires_admin_and_prod_fails_closed()
    print("ALL PASSED")
