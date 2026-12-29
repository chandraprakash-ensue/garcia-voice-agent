"""Dashboard HTTP API: dial-out, health, signed recording URLs (Chandra-server)."""

from __future__ import annotations

import html
import os
import secrets
from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from loguru import logger
from pydantic import BaseModel
from twilio.rest import Client as TwilioClient

from call_store import (
    create_signed_recording_url,
    dashboard_sync_status,
    delete_voice_call,
    latency_metrics_snapshot,
    log_dashboard_sync_status,
    on_dialout_initiated,
)
from server_registry import list_servers, request_public_base, self_server

_basic = HTTPBasic(auto_error=False)


class DialoutRequest(BaseModel):
    to_number: str
    from_number: str | None = None
    customer_name: str = "there"
    company_name: str = "your team"


class DialoutResponse(BaseModel):
    call_sid: str
    status: str = "call_initiated"
    to_number: str
    server: str = "chandra"


def call_direction() -> str:
    raw = os.getenv("CALL_DIRECTION", "outbound").strip().lower()
    if raw not in ("outbound", "inbound"):
        raise RuntimeError("CALL_DIRECTION must be outbound or inbound.")
    return raw


def _is_production() -> bool:
    app_env = os.getenv("APP_ENV", "").strip().lower() or os.getenv("ENV", "").strip().lower()
    return app_env == "production"


def admin_auth_required() -> bool:
    raw = os.getenv("REQUIRE_ADMIN_AUTH", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return _is_production() or call_direction() == "inbound"


def _allow_insecure_local_admin() -> bool:
    return os.getenv("ALLOW_INSECURE_LOCAL_ADMIN", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def require_admin_configured() -> None:
    expected_user = os.getenv("ADMIN_USERNAME", "").strip()
    expected_password = os.getenv("ADMIN_PASSWORD", "")
    if expected_user and expected_password:
        return
    if (_is_production() or os.getenv("REQUIRE_ADMIN_AUTH", "").strip().lower() in ("1", "true", "yes", "on")) and not _allow_insecure_local_admin():
        raise RuntimeError(
            "ADMIN_USERNAME and ADMIN_PASSWORD must be set when APP_ENV=production or REQUIRE_ADMIN_AUTH=true."
        )


def require_admin(
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> None:
    expected_user = os.getenv("ADMIN_USERNAME", "").strip()
    expected_password = os.getenv("ADMIN_PASSWORD", "")
    if not expected_user or not expected_password:
        if admin_auth_required() and not _allow_insecure_local_admin():
            raise HTTPException(
                status_code=503,
                detail="ADMIN_USERNAME and ADMIN_PASSWORD must be configured",
            )
        return
    supplied_user = credentials.username if credentials else ""
    supplied_password = credentials.password if credentials else ""
    user_ok = secrets.compare_digest(supplied_user, expected_user)
    password_ok = secrets.compare_digest(supplied_password, expected_password)
    if not (user_ok and password_ok):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
            headers={"WWW-Authenticate": 'Basic realm="Voice agent"'},
        )


def public_host() -> str:
    raw = os.getenv("TWILIO_PUBLIC_URL", "").strip().rstrip("/")
    if raw:
        return raw.removeprefix("https://").removeprefix("http://").rstrip("/")
    local = os.getenv("LOCAL_SERVER_URL", "").strip().rstrip("/")
    if local:
        return local.removeprefix("https://").removeprefix("http://").rstrip("/")
    raise ValueError("Set TWILIO_PUBLIC_URL or LOCAL_SERVER_URL to the public https host (no path)")


def _public_host() -> str:
    return public_host()


def _twiml_for(
    host: str,
    *,
    to_number: str,
    from_number: str,
    customer_name: str,
    company_name: str,
    stream_token: str | None = None,
    recording_callback: str | None = None,
) -> str:
    from ws_auth import mint_ws_token, ws_auth_required

    safe_host = html.escape(host, quote=True)
    safe_number = html.escape(to_number, quote=True)
    safe_from = html.escape(from_number, quote=True)
    safe_name = html.escape(customer_name, quote=True)
    safe_company = html.escape(company_name, quote=True)
    ws_path = "/ws"
    if stream_token or ws_auth_required():
        ws_path = f"/ws/{html.escape(stream_token or mint_ws_token(), quote=True)}"
    callback = html.escape(recording_callback, quote=True) if recording_callback else f"https://{safe_host}/twilio/recording"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Start>\n"
        '    <Recording channels="dual" trim="do-not-trim"\n'
        f'               recordingStatusCallback="{callback}"\n'
        '               recordingStatusCallbackEvent="completed" />\n'
        "  </Start>\n"
        "  <Connect>\n"
        f'    <Stream url="wss://{safe_host}{ws_path}">\n'
        f'      <Parameter name="user_phone_number" value="{safe_number}" />\n'
        f'      <Parameter name="to_number" value="{safe_number}" />\n'
        f'      <Parameter name="from_number" value="{safe_from}" />\n'
        f'      <Parameter name="customer_name" value="{safe_name}" />\n'
        f'      <Parameter name="company_name" value="{safe_company}" />\n'
        "    </Stream>\n"
        "  </Connect>\n"
        "</Response>"
    )


def _default_from_number() -> str:
    from_number = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    if not from_number:
        raise ValueError("Set TWILIO_FROM_NUMBER or pass from_number in /dialout")
    return from_number


def create_twilio_call(account_sid, auth_token, to_number, from_number, twiml, *, http_client=None, **kwargs):
    client = TwilioClient(account_sid, auth_token, http_client=http_client)
    return client.calls.create(to=to_number, from_=from_number, twiml=twiml, **kwargs)


async def _make_twilio_call(req: DialoutRequest) -> dict[str, str]:
    account_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not account_sid or not auth_token:
        raise ValueError("Missing TWILIO_ACCOUNT_SID or TWILIO_AUTH_TOKEN")

    host = _public_host()
    from_number = req.from_number or _default_from_number()
    twiml = _twiml_for(
        host,
        to_number=req.to_number,
        from_number=from_number,
        customer_name=req.customer_name,
        company_name=req.company_name,
    )
    call = create_twilio_call(account_sid, auth_token, req.to_number, from_number, twiml)
    logger.info(f"Dial-out Chandra call_sid={call.sid} to={req.to_number}")
    return {"call_sid": call.sid, "to_number": req.to_number, "from_number": from_number}


def register_dashboard_routes(app) -> None:
    """Attach dashboard routes and CORS to the Pipecat FastAPI app."""

    cors_origins = os.getenv(
        "DASHBOARD_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    origins = [o.strip() for o in cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    direction = call_direction()
    identity = self_server()
    server_id = str(identity["id"])
    server_name = str(identity["label"])

    @app.on_event("startup")
    async def _dashboard_startup_log() -> None:
        require_admin_configured()
        log_dashboard_sync_status()

    @app.get("/api/servers")
    async def api_servers(request: Request) -> dict[str, object]:
        """Servers the dashboard should list. This process, plus DASHBOARD_SERVERS peers."""
        return {"servers": list_servers(fallback_api_url=request_public_base(request))}

    @app.get("/health")
    async def health() -> dict[str, object]:
        from server_info import server_details

        sync = dashboard_sync_status()
        details = server_details(
            server_id=server_id,
            server_name=server_name,
            direction=direction,
        )
        return {
            "status": "ok",
            "server": server_id,
            "name": server_name,
            "direction": direction,
            "version": details["version"],
            "updated_at": details["updated_at"],
            "started_at": details["started_at"],
            "dashboard_sync": bool(sync.get("connected")),
            "dashboard_sync_detail": sync,
            "details": details,
        }

    @app.get("/api/server-info")
    async def api_server_info() -> dict[str, object]:
        from server_info import server_details

        sync = dashboard_sync_status()
        details = server_details(
            server_id=server_id,
            server_name=server_name,
            direction=direction,
        )
        return {
            **details,
            "dashboard_sync": bool(sync.get("connected")),
            "dashboard_sync_detail": sync,
        }

    @app.delete("/api/calls/{call_id}")
    async def delete_call(
        call_id: str,
        _: None = Depends(require_admin),
    ) -> dict[str, str]:
        ok, err = delete_voice_call(call_id.strip())
        if not ok:
            raise HTTPException(status_code=400 if err and "not configured" in err else 404, detail=err or "Delete failed")
        return {"status": "deleted", "id": call_id}

    @app.get("/api/metrics/latency")
    async def metrics_latency(_: None = Depends(require_admin)) -> dict[str, object]:
        """
        Live per-call latency rollups for active calls.

        Dashboard KPIs (avg response, avg route) read Supabase voice_calls after
        persist_turn_from_latency syncs each scripted turn.
        """
        return {
            "server": server_id,
            "direction": direction,
            "metrics": latency_metrics_snapshot(),
            "definitions": {
                "response_seconds": "VAD speech-end → first outgoing audio (reply_latency_ms)",
                "route_ms": "Intent LLM or line-router latency for that turn, else 0",
            },
        }

    def _recording_public_base(request: Request) -> str:
        try:
            return f"https://{_public_host()}"
        except ValueError:
            return str(request.base_url).rstrip("/")

    @app.get("/api/recordings/play")
    async def play_recording_local(
        path: str,
        _: None = Depends(require_admin),
    ) -> FileResponse:
        from recording_store import resolve_local_recording

        local = resolve_local_recording(path)
        if local is None:
            raise HTTPException(status_code=404, detail="Recording file not found locally")
        return FileResponse(local, media_type="audio/wav", filename=local.name)

    @app.get("/api/recordings/signed-url")
    async def recording_signed_url(
        request: Request,
        path: str,
        _: None = Depends(require_admin),
    ) -> dict[str, str]:
        url = create_signed_recording_url(path, public_base=_recording_public_base(request))
        if not url:
            raise HTTPException(
                status_code=404,
                detail="Recording not found in S3 or on disk",
            )
        return {"url": url}

    if direction != "inbound":

        @app.post("/dialout", response_model=DialoutResponse)
        async def handle_dialout(
            request: Request,
            _: None = Depends(require_admin),
        ) -> DialoutResponse:
            try:
                body = await request.json()
                dial = DialoutRequest.model_validate(body)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid request: {exc}") from exc
            try:
                result = await _make_twilio_call(dial)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:
                logger.exception("Dial-out failed")
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            on_dialout_initiated(
                result["call_sid"],
                to_number=result["to_number"],
                from_number=result["from_number"],
                customer_name=dial.customer_name,
                company_name=dial.company_name,
            )
            return DialoutResponse(
                call_sid=result["call_sid"],
                to_number=result["to_number"],
                server=server_id,
            )