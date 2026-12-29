"""Durable single-call outbound dispatch and signed Twilio callbacks."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from loguru import logger
from pydantic import BaseModel, Field
from twilio.base.exceptions import TwilioRestException
from twilio.http.http_client import TwilioHttpClient

from agent_runtime import CallRuntime, require_worker
from dashboard_api import DialoutRequest, _twiml_for, create_twilio_call, public_host
from java_api import DeliveryError
from java_history import history, progress
from twilio_recording import verify_twilio_http_request
from ws_auth import mint_ws_token


class DispatchRequest(DialoutRequest):
    callId: UUID
    tenantId: UUID
    agentId: UUID
    workerId: str
    runtime: CallRuntime
    maxDurationSeconds: int | None = Field(default=None, ge=1, le=14400)
    to_number: str = Field(pattern=r"^\+[1-9][0-9]{1,14}$")
    from_number: str = Field(pattern=r"^\+[1-9][0-9]{1,14}$")
    customer_name: str | None = Field(default=None, max_length=200)
    company_name: str | None = Field(default=None, max_length=200)


class Outbound:
    def __init__(self, journal):
        self.journal = journal
        self.wake = threading.Event()
        with journal.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS outbound (
                id TEXT PRIMARY KEY, body TEXT NOT NULL, state TEXT NOT NULL, sid TEXT UNIQUE
            )""")

    def reserve(self, request: DispatchRequest):
        call_id = str(request.callId)
        body = request.model_dump_json()
        with self.journal.db() as db:
            db.execute("INSERT OR IGNORE INTO outbound (id, body, state) VALUES (?, ?, 'queued')", (call_id, body))
            saved = db.execute("SELECT body FROM outbound WHERE id=?", (call_id,)).fetchone()
            if saved["body"] != body:
                raise DeliveryError(409)
        self.wake.set()

    def for_call(self, sid: str) -> DispatchRequest:
        with self.journal.db() as db:
            row = db.execute("SELECT body FROM outbound WHERE sid=? AND state='bound'", (sid,)).fetchone()
        if not row:
            raise DeliveryError(404)
        return DispatchRequest.model_validate_json(row["body"])

    def bind(self, call_id: str, sid: str, account: str) -> DispatchRequest:
        if account != os.environ["TWILIO_ACCOUNT_SID"] or not re.fullmatch(r"CA[0-9a-fA-F]{32}", sid):
            raise DeliveryError(403)
        with self.journal.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM outbound WHERE id=?", (call_id,)).fetchone()
            if not row or row["state"] == "queued":
                raise DeliveryError(404)
            if row["sid"] is not None and row["sid"] != sid:
                raise DeliveryError(409)
            request = DispatchRequest.model_validate_json(row["body"])
            tenant, agent = str(request.tenantId), str(request.agentId)
            db.execute("INSERT OR IGNORE INTO context (sid,tenant,agent,call_id) VALUES (?,?,?,?)",
                       (sid, tenant, agent, call_id))
            saved = db.execute("SELECT tenant,agent,call_id FROM context WHERE sid=?", (sid,)).fetchone()
            if not saved or tuple(saved) != (tenant, agent, call_id):
                raise DeliveryError(409)
            db.execute("UPDATE outbound SET state='bound', sid=? WHERE id=?", (sid, call_id))
            db.execute("INSERT OR IGNORE INTO events (sid,kind,identity,body) VALUES (?,?,?,?)",
                       (call_id, "outbound-update", "attach", json.dumps({"callSid": sid})))
        self.journal.wake.set()
        return request

    def publish_state(self, call_id, identity, **fields):
        self.journal.enqueue(call_id, "outbound-update", fields, identity)

    def note_failure(self, call_id, reason, *, definitive):
        with self.journal.db() as db:
            if not db.execute("UPDATE outbound SET state=? WHERE id=? AND sid IS NULL",
                              ("failed" if definitive else "unknown", call_id)).rowcount:
                return
            fields = {"failureReason": reason}
            if definitive:
                fields["status"] = "FAILED"
            db.execute("INSERT OR IGNORE INTO events (sid,kind,identity,body) VALUES (?,?,?,?)",
                       (call_id, "outbound-update", reason, json.dumps(fields)))
        self.journal.wake.set()

    def dispatch_one(self):
        with self.journal.db() as db:
            row = db.execute("""UPDATE outbound SET state='dialing' WHERE id=(
                SELECT id FROM outbound WHERE state='queued' ORDER BY rowid LIMIT 1
            ) AND state='queued' RETURNING id, body""").fetchone()
        if not row:
            return False
        call_id = row["id"]
        try:
            request = DispatchRequest.model_validate_json(row["body"])
            host = public_host()
            account = os.environ["TWILIO_ACCOUNT_SID"]
            auth = os.environ["TWILIO_AUTH_TOKEN"]
            callbacks = f"https://{host}/twilio/outbound/{call_id}"
            twiml = _twiml_for(
                host, to_number=request.to_number, from_number=request.from_number,
                customer_name=request.customer_name or "there", company_name=request.company_name or "your team",
                stream_token=mint_ws_token(call_id, ttl_s=600), recording_callback=callbacks + "/recording",
            )
            provider_http = TwilioHttpClient(timeout=10, max_retries=0)
        except (ValueError, KeyError):
            self.note_failure(call_id, "OUTBOUND_CONFIGURATION_ERROR", definitive=True)
            return True

        try:
            self.publish_state(call_id, "dialing", status="IN_PROGRESS")
            duration_limit = (
                {"time_limit": request.maxDurationSeconds} if request.maxDurationSeconds is not None else {}
            )
            result = create_twilio_call(
                account, auth, request.to_number, request.from_number, twiml, http_client=provider_http,
                status_callback=callbacks + "/status", status_callback_method="POST",
                status_callback_event=["initiated", "ringing", "answered", "completed"],
                **duration_limit,
            )
            self.bind(call_id, result.sid, account)
        except TwilioRestException as exc:
            if exc.status in (400, 401, 403, 404, 422, 429):
                self.note_failure(call_id, "TWILIO_REJECTED", definitive=True)
            else:
                self.note_failure(call_id, "TWILIO_DISPATCH_UNCONFIRMED", definitive=False)
        except Exception:
            # An interrupted provider request may have created a call. The reservation is never dialed again.
            self.note_failure(call_id, "TWILIO_DISPATCH_UNCONFIRMED", definitive=False)
        return True

    def run(self):
        while True:
            try:
                if self.dispatch_one():
                    continue
            except Exception as exc:
                logger.error("Outbound dispatch journal error: {}", type(exc).__name__)
            self.wake.wait(1)
            self.wake.clear()


def register_dispatch_route(app, authorize, outbound):
    @app.post("/dialout", status_code=202, dependencies=[Depends(authorize)])
    def dialout(body: DispatchRequest):
        require_worker(body.workerId)
        try:
            outbound.reserve(body)
        except DeliveryError as exc:
            raise HTTPException(exc.status) from None
        return {"callId": body.callId}


def register_callbacks(app, outbound):
    @app.post("/twilio/outbound/{call_id}/{kind}")
    async def callback(call_id: UUID, kind: str, request: Request):
        if kind not in ("status", "recording"):
            return Response(status_code=404)
        params = {key: str(value) for key, value in (await request.form()).items()}
        valid, _ = verify_twilio_http_request(dict(request.headers), str(request.url), request.url.path, params)
        if not valid:
            return Response(status_code=403)

        def deliver():
            sid, account = params["CallSid"], params["AccountSid"]
            if kind == "status":
                fields = progress(params)
                identity = params.get("SequenceNumber") or fields["status"]
            outbound.bind(str(call_id), sid, account)
            if kind == "status":
                # Include the SID so ingestion can reconcile even after an attachment response is lost.
                fields["callSid"] = sid
                outbound.journal.enqueue(sid, "progress", fields, identity)
            else:
                outbound.journal.recording(params)

        try:
            await asyncio.to_thread(deliver)
        except (KeyError, ValueError, TypeError):
            return Response(status_code=400)
        except DeliveryError as exc:
            return Response(status_code=503 if exc.retryable else exc.status)
        return Response(status_code=204)


def start_outbound():
    outbound = Outbound(history())
    threading.Thread(target=outbound.run, daemon=True, name="outbound-dispatch").start()
    return outbound


def call_context(sid: str) -> DispatchRequest:
    if not _active:
        raise RuntimeError("Outbound dispatch is unavailable")
    return _active.for_call(sid)


def bind_media(call_id: str, sid: str, account: str):
    if not _active:
        raise RuntimeError("Outbound dispatch is unavailable")
    _active.bind(call_id, sid, account)


_active: Outbound | None = None


def start(app):
    global _active
    _active = start_outbound()
    register_callbacks(app, _active)
    return _active
