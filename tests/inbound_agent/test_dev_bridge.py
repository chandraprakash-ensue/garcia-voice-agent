"""Tests for inbound dev bridge CLI, TwiML builder, and optional admin-gated HTTP route."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"
for _p in (str(ROOT), str(APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import FastAPI  # noqa: E402

from inbound import dev_bridge  # noqa: E402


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


def _run_http(
    app,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, bytes]:
    hdrs = [(b"host", b"inbound.example.com"), *(headers or [])]
    if body:
        hdrs.extend(
            [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ]
        )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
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


def test_build_bridge_twiml_and_validation() -> None:
    xml = dev_bridge.build_bridge_twiml(
        "+18005550100",
        caller_id="+17402674070",
        announce="Testing <Agent> & Bridge",
    )
    assert "<Say>Testing &lt;Agent&gt; &amp; Bridge</Say>" in xml
    assert '<Dial callerId="+17402674070" answerOnBridge="true">' in xml
    assert "<Number>+18005550100</Number>" in xml

    xml_no_say = dev_bridge.build_bridge_twiml("+18005550100", caller_id="+17402674070", announce="")
    assert "<Say>" not in xml_no_say

    for bad in ("8005550100", "+0123", "not-a-phone"):
        try:
            dev_bridge.build_bridge_twiml(bad)
            raise AssertionError(f"Expected ValueError for {bad}")
        except ValueError:
            pass
    print("bridge twiml + validation ok")


def test_place_dev_bridge_call_uses_env_and_posts_form() -> None:
    captured: list[tuple[str, str, dict[str, str]]] = []

    def fake_post(sid: str, token: str, form: dict[str, str]) -> dict[str, object]:
        captured.append((sid, token, form))
        return {"sid": "CA" + "4" * 32, "status": "queued"}

    def run() -> None:
        res = dev_bridge.place_dev_bridge_call(
            phone_number="+919870560334",
            post_fn=fake_post,
        )
        assert res["call_sid"] == "CA" + "4" * 32
        assert res["status"] == "queued"
        assert res["to_number"] == "+919870560334"
        assert res["from_number"] == "+17402674070"
        assert res["target_number"] == "+18005550100"
        assert len(captured) == 1
        sid, token, form = captured[0]
        assert sid == "AC" + "1" * 32
        assert token == "tok"
        assert form["To"] == "+919870560334"
        assert form["From"] == "+17402674070"
        assert "<Number>+18005550100</Number>" in form["Twiml"]
        assert 'callerId="+17402674070"' in form["Twiml"]

    _with_env(
        {
            "ENVIRONMENT": "development",
            "ENVIROMENT": None,
            "ENABLE_DEV_BRIDGE": None,
            "TWILIO_ACCOUNT_SID": "AC" + "1" * 32,
            "TWILIO_AUTH_TOKEN": "tok",
            "DEV_BRIDGE_FROM_NUMBER": "",
            "TWILIO_FROM_NUMBER": "+17402674070",
            "TWILIO_INBOUND_NUMBER": "+18005550100",
        },
        run,
    )

    # Spelling alias ENVIROMENT=development also enables the bridge when ENVIRONMENT is unset
    _with_env(
        {
            "ENVIRONMENT": None,
            "ENVIROMENT": "development",
            "ENABLE_DEV_BRIDGE": None,
            "TWILIO_ACCOUNT_SID": "AC" + "1" * 32,
            "TWILIO_AUTH_TOKEN": "tok",
            "DEV_BRIDGE_FROM_NUMBER": "",
            "TWILIO_FROM_NUMBER": "+17402674070",
            "TWILIO_INBOUND_NUMBER": "+18005550100",
        },
        lambda: dev_bridge.place_dev_bridge_call(phone_number="+919870560334", post_fn=fake_post),
    )

    # ENVIRONMENT=production refuses bridging even with valid credentials
    def run_prod_blocked() -> None:
        try:
            dev_bridge.place_dev_bridge_call(phone_number="+919870560334", post_fn=fake_post)
            raise AssertionError("Expected RuntimeError when ENVIRONMENT=production")
        except RuntimeError:
            pass

    _with_env(
        {
            "ENVIRONMENT": "production",
            "ENVIROMENT": None,
            "ENABLE_DEV_BRIDGE": None,
            "TWILIO_ACCOUNT_SID": "AC" + "1" * 32,
            "TWILIO_AUTH_TOKEN": "tok",
            "TWILIO_FROM_NUMBER": "+17402674070",
            "TWILIO_INBOUND_NUMBER": "+18005550100",
        },
        run_prod_blocked,
    )
    print("place_dev_bridge_call env + post ok")


def test_dev_bridge_route_disabled_by_default_and_auth_gated() -> None:
    payload = json.dumps(
        {
            "phone_number": "+919870560334",
            "target_number": "+18005550100",
            "from_number": "+17402674070",
        }
    ).encode("utf-8")

    # Production / unset by default -> 404
    def run_disabled() -> None:
        app = FastAPI()
        dev_bridge.register_dev_bridge_routes(app)
        st, _ = _run_http(app, "POST", "/dev/inbound-bridge", body=payload)
        assert st == 404, st

    _with_env({"ENVIRONMENT": "production", "ENVIROMENT": None, "ENABLE_DEV_BRIDGE": None}, run_disabled)

    # ENVIRONMENT=development enables route -> requires Basic Auth (401 without, 200 with)
    orig_post = dev_bridge._post_twilio_call

    def fake_post(sid: str, token: str, form: dict[str, str]) -> dict[str, object]:
        return {"sid": "CA" + "8" * 32, "status": "queued"}

    def run_enabled() -> None:
        dev_bridge._post_twilio_call = fake_post  # type: ignore[assignment]
        app = FastAPI()
        dev_bridge.register_dev_bridge_routes(app)

        st_unauth, _ = _run_http(app, "POST", "/dev/inbound-bridge", body=payload)
        assert st_unauth == 401, st_unauth

        auth = base64.b64encode(b"admin:secret").decode("ascii")
        st_ok, raw = _run_http(
            app,
            "POST",
            "/dev/inbound-bridge",
            body=payload,
            headers=[(b"authorization", f"Basic {auth}".encode("ascii"))],
        )
        assert st_ok == 200, (st_ok, raw)
        body = json.loads(raw.decode("utf-8"))
        assert body["call_sid"] == "CA" + "8" * 32
        assert body["target_number"] == "+18005550100"

    try:
        _with_env(
            {
                "ENVIRONMENT": "development",
                "ENVIROMENT": None,
                "ENABLE_DEV_BRIDGE": None,
                "APP_ENV": "production",
                "CALL_DIRECTION": "inbound",
                "ADMIN_USERNAME": "admin",
                "ADMIN_PASSWORD": "secret",
                "TWILIO_ACCOUNT_SID": "AC" + "1" * 32,
                "TWILIO_AUTH_TOKEN": "tok",
            },
            run_enabled,
        )
    finally:
        dev_bridge._post_twilio_call = orig_post  # type: ignore[assignment]
    print("dev bridge route gating + auth ok")


if __name__ == "__main__":
    test_build_bridge_twiml_and_validation()
    test_place_dev_bridge_call_uses_env_and_posts_form()
    test_dev_bridge_route_disabled_by_default_and_auth_gated()
    print("ALL PASSED")
