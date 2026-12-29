"""Twilio inbound Voice webhook returning <Start><Recording> + <Connect><Stream> TwiML."""

from __future__ import annotations

import asyncio
import html
from java_api import DeliveryError, java_mode
import os

from fastapi import Request, Response
from loguru import logger

from dashboard_api import public_host
from twilio_recording import verify_twilio_http_request
from ws_auth import mint_ws_token


def _inbound_signature_strict() -> bool:
    raw = os.getenv("STRICT_TWILIO_SIGNATURE", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return True


def _twiml_host_for_request(request: Request) -> str:
    try:
        return public_host()
    except ValueError:
        hdrs = {k.lower(): v for k, v in request.headers.items()}
        host = (hdrs.get("x-forwarded-host") or hdrs.get("host") or "").strip()
        if host:
            return host.rstrip("/")
        raise


def build_inbound_twiml(
    host: str,
    *,
    caller: str,
    called: str,
    call_sid: str = "",
    stream_token: str = "",
    record_calls: bool = True,
) -> str:
    """Return TwiML that starts dual recording and streams audio to /ws/{token}."""
    safe_host = html.escape(host.removeprefix("https://").removeprefix("http://").rstrip("/"), quote=True)
    safe_caller = html.escape(caller, quote=True)
    safe_called = html.escape(called, quote=True)
    safe_sid = html.escape(call_sid, quote=True)
    ws_path = f"/ws/{html.escape(stream_token, quote=True)}" if stream_token else "/ws"

    recording_block = ""
    if record_calls:
        recording_block = (
            "  <Start>\n"
            '    <Recording channels="dual" trim="do-not-trim"\n'
            f'               recordingStatusCallback="https://{safe_host}/twilio/recording"\n'
            '               recordingStatusCallbackEvent="completed" />\n'
            "  </Start>\n"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f"{recording_block}"
        "  <Connect>\n"
        f'    <Stream url="wss://{safe_host}{ws_path}">\n'
        f'      <Parameter name="user_phone_number" value="{safe_caller}" />\n'
        f'      <Parameter name="from_number" value="{safe_caller}" />\n'
        f'      <Parameter name="to_number" value="{safe_called}" />\n'
        f'      <Parameter name="call_direction" value="inbound" />\n'
        f'      <Parameter name="inbound_call_sid" value="{safe_sid}" />\n'
        '      <Parameter name="customer_name" value="Caller" />\n'
        '      <Parameter name="company_name" value="" />\n'
        "    </Stream>\n"
        "  </Connect>\n"
        "</Response>"
    )


def register_inbound_routes(app) -> None:
    """Attach POST /twilio/inbound for incoming Twilio Toll-Free / DID calls."""

    if java_mode():
        @app.post("/twilio/status")
        async def progress_callback(request: Request) -> Response:
            from java_history import history
            params = {key: str(value) for key, value in (await request.form()).items()}
            valid, _ = verify_twilio_http_request(dict(request.headers), str(request.url), request.url.path, params)
            if not valid:
                return Response(status_code=403)
            try:
                await asyncio.to_thread(history().status, params)
            except (KeyError, ValueError, TypeError):
                return Response(status_code=400)
            except DeliveryError as exc:
                return Response(status_code=503 if exc.retryable else 403)
            return Response(status_code=204)

    @app.post("/twilio/inbound")
    async def twilio_inbound_webhook(request: Request) -> Response:
        form = await request.form()
        params = {key: str(value) for key, value in form.items()}
        ok, reason = verify_twilio_http_request(
            dict(request.headers.items()),
            str(request.url),
            request.url.path,
            params,
        )
        if not ok:
            if java_mode() or reason == "account_mismatch" or _inbound_signature_strict():
                logger.warning(f"Twilio inbound webhook rejected ({reason})")
                return Response(content="forbidden", status_code=403, media_type="text/plain")
            logger.warning("Twilio inbound webhook signature did not match (STRICT_TWILIO_SIGNATURE=false)")

        caller = params.get("From", "").strip()
        called = params.get("To", "").strip()
        call_sid = params.get("CallSid", "").strip()
        try:
            host = public_host() if java_mode() else _twiml_host_for_request(request)
        except ValueError as exc:
            logger.error(f"Inbound TwiML host unresolved: {exc}")
            return Response(content=str(exc), status_code=500, media_type="text/plain")

        if java_mode():
            from java_history import history
            try:
                await asyncio.to_thread(history().register, params)
            except DeliveryError as exc:
                return Response(status_code=503 if exc.retryable else 403)
            except (KeyError, ValueError):
                return Response(status_code=400)

        token = mint_ws_token(call_sid)
        record_flag = os.getenv("TWILIO_RECORD_CALLS", "true").strip().lower() not in (
            "0",
            "false",
            "no",
            "off",
        )
        twiml = build_inbound_twiml(
            host,
            caller=caller,
            called=called,
            call_sid=call_sid,
            stream_token=token,
            record_calls=record_flag,
        )
        logger.info(f"Inbound call accepted call_sid={call_sid} from={caller} to={called}")
        return Response(content=twiml, media_type="application/xml")
