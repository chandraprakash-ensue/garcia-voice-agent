"""Local delivery journal for one worker. Network and S3 I/O run outside the audio loop."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from loguru import logger

import recording_store
from java_api import DeliveryError, Identity, JavaApi, now_iso
from paths import RECORDINGS

STATUS = {
    "queued": "QUEUED", "initiated": "IN_PROGRESS", "ringing": "RINGING",
    "answered": "CONNECTED", "in-progress": "CONNECTED", "completed": "COMPLETED",
    "failed": "FAILED", "busy": "BUSY", "no-answer": "NO_ANSWER",
    "canceled": "CANCELED", "cancelled": "CANCELED", "not-connected": "NOT_CONNECTED",
}


def progress(params: dict) -> dict:
    status = STATUS[params["CallStatus"].lower()]
    fields = {"status": status}
    if params.get("SequenceNumber"):
        fields["providerSequence"] = int(params["SequenceNumber"])
    timestamp = params.get("Timestamp")
    stamp = parsedate_to_datetime(timestamp).astimezone(timezone.utc).isoformat() if timestamp else now_iso()
    if status == "CONNECTED":
        fields["answeredAt"] = stamp
    elif status not in ("QUEUED", "IN_PROGRESS", "RINGING"):
        fields["endedAt"] = stamp
        if params.get("CallDuration"):
            fields["durationSeconds"] = int(params["CallDuration"])
        if params.get("ErrorCode"):
            fields["failureReason"] = params["ErrorCode"]
    return fields


class History:
    def __init__(self, directory: Path, api: JavaApi):
        self.api = api
        self.directory = directory
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.file = directory / "pending.sqlite3"
        self.wake = threading.Event()
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS context (
                    sid TEXT PRIMARY KEY, tenant TEXT, agent TEXT, call_id TEXT UNIQUE,
                    turns INTEGER DEFAULT 0, lines INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, sid TEXT, kind TEXT, identity TEXT, body TEXT,
                    attempts INTEGER DEFAULT 0, due REAL DEFAULT 0, done INTEGER DEFAULT 0,
                    UNIQUE(sid, kind, identity)
                );
                CREATE INDEX IF NOT EXISTS due_events ON events(done, due);
            """)
            # A new process may have corrected configuration or restored connectivity.
            db.execute("UPDATE events SET due=0, attempts=0 WHERE done=0")
        for path in directory.glob("CA*.json"):
            if re.fullmatch(r"CA[0-9a-fA-F]{32}", path.stem):
                self.enqueue(path.stem, "archive", {}, "json")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def remember(self, call: Identity):
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO context (sid,tenant,agent,call_id) VALUES (?,?,?,?)",
                       (call.call_sid, call.tenant_id, call.agent_id, call.call_id))
            row = db.execute("SELECT * FROM context WHERE sid=?", (call.call_sid,)).fetchone()
            if not row or (row["tenant"], row["agent"], row["call_id"]) != (call.tenant_id, call.agent_id, call.call_id):
                raise DeliveryError(409)
        return call

    def context(self, sid: str, *, lookup=False) -> Identity:
        if not re.fullmatch(r"CA[0-9a-fA-F]{32}", sid):
            raise ValueError("Invalid CallSid")
        with self.db() as db:
            row = db.execute("SELECT * FROM context WHERE sid=?", (sid,)).fetchone()
        if row:
            return Identity(row["tenant"], row["agent"], row["call_id"], sid)
        if lookup:
            return self.remember(self.api.lookup(sid))
        raise DeliveryError(404)

    def register(self, params):
        return self.remember(self.api.register(params))

    def enqueue(self, sid, kind, fields, identity=None):
        with self.db() as db:
            if kind in ("turn", "line") and identity is None:
                counter = "turns" if kind == "turn" else "lines"
                row = db.execute(f"UPDATE context SET {counter}={counter}+1 WHERE sid=? RETURNING {counter}",
                                 (sid,)).fetchone()
                if not row:
                    raise DeliveryError(404)
                identity = row[0]
            db.execute("INSERT OR IGNORE INTO events (sid,kind,identity,body) VALUES (?,?,?,?)",
                       (sid, kind, identity, json.dumps(fields, allow_nan=False)))
        self.wake.set()
        return identity

    def turn(self, record, index=None):
        fields = {
            "userText": record.get("user_text"), "agentText": record.get("agent_text"),
            "intent": record.get("intent"), "nodeBefore": record.get("node_before"),
            "nodeAfter": record.get("node_after"), "responseSeconds": record.get("response_seconds"),
            "routeMs": record.get("route_ms"), "interrupted": bool(record.get("interrupted")),
        }
        if index:
            fields["turnIndex"] = index
            return self.enqueue(record["call_sid"], "turn-update", fields)
        return self.enqueue(record["call_sid"], "turn", fields)

    def line(self, sid, role, content, offset):
        return self.enqueue(sid, "line", {"role": role.upper(), "content": content, "offsetMs": offset})

    def status(self, params):
        sid = params["CallSid"]
        self.context(sid, lookup=True)
        fields = progress(params)
        identity = params.get("SequenceNumber") or fields["status"]
        self.enqueue(sid, "progress", fields, identity)

    def recording(self, params):
        sid = params["CallSid"]
        recording_sid = params["RecordingSid"]
        if not re.fullmatch(r"RE[0-9a-fA-F]{32}", recording_sid):
            raise ValueError("Invalid recording SID")
        self.context(sid, lookup=True)
        status = params["RecordingStatus"]
        if status == "completed":
            from twilio_recording import recording_url_ok
            url = params["RecordingUrl"]
            if not recording_url_ok(url, params["AccountSid"]) or not url.endswith("/" + recording_sid):
                raise ValueError("Invalid recording URL")
            duration = int(params["RecordingDuration"]) if params.get("RecordingDuration") else None
            self.enqueue(sid, "wav", {"url": url, "duration": duration}, recording_sid)
        elif status in ("failed", "absent", "in-progress"):
            state = "PENDING" if status == "in-progress" else "FAILED"
            self.enqueue(sid, "recording", {"status": state, "sid": recording_sid}, recording_sid + state)

    def finish(self, sid, record):
        call = self.context(sid)
        from call_store import _llm_route_latencies, _route_ms_for_scripted_turn
        latencies = _llm_route_latencies(record.get("intent_llm", {}).get("calls", []))
        cursor = [0]
        for turn in record.get("scripted_turns", []):
            route = _route_ms_for_scripted_turn(turn, llm_latencies=latencies, llm_index=cursor)
            if turn.get("turn_index"):
                if route > 0 and not turn.get("route_ms"):
                    self.turn({"call_sid": sid, "route_ms": round(route, 1)}, turn["turn_index"])
                continue
            if turn.get("reply_latency_ms") is not None:
                turn["turn_index"] = self.turn({
                    "call_sid": sid, "user_text": turn.get("caller"),
                    "agent_text": ", ".join(turn.get("clips") or []), "intent": turn.get("intent"),
                    "node_before": turn.get("state"), "node_after": turn.get("state"),
                    "response_seconds": turn["reply_latency_ms"] / 1000, "route_ms": route,
                    "interrupted": turn.get("barge_in_interrupted"),
                })
        record.update(tenantId=call.tenant_id, agentId=call.agent_id, callId=call.call_id, callSid=sid)
        temp = self.directory / (sid + ".part")
        temp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.directory / (sid + ".json"))
        self.enqueue(sid, "archive", {}, "json")
        # Provider callbacks own the final state and billed duration.
        self.enqueue(sid, "update", {"outcome": record.get("outcome"),
                     "metadata": {"language": record.get("language"), "lastState": record.get("last_state")}}, "finish")

    def upload(self, call, kind, identity, fields):
        settings = recording_store.storage_settings()
        if not settings:
            raise RuntimeError("Private recording storage unavailable")
        bucket = settings["bucket"]
        if kind == "wav":
            from twilio_recording import download_wav
            path = self.directory / f"{call.call_sid}-{identity}.wav"
            key = f"{call.root}/recordings/{identity}.wav"
            content_type = "audio/wav"
            current = self.api.recording(call, identity, {"status": "PENDING"})
            if current["status"] == "AVAILABLE":
                return path
            if not path.exists():
                audio = asyncio.run(download_wav(fields["url"], os.environ["TWILIO_ACCOUNT_SID"],
                                                os.environ["TWILIO_AUTH_TOKEN"]))
                temp = path.with_suffix(".part")
                temp.write_bytes(audio)
                temp.replace(path)
        else:
            path = self.directory / (call.call_sid + ".json")
            key = call.root + "/call.json"
            content_type = "application/json"
        with path.open("rb") as body:
            recording_store._client(settings).put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type)
        if kind == "wav":
            self.api.recording(call, identity, dict(storageBucket=bucket, storageKey=key, status="AVAILABLE",
                               contentType=content_type, sizeBytes=path.stat().st_size, durationSeconds=fields["duration"]))
        else:
            self.api.archive(call, bucket, key)
        return path

    def deliver(self, event):
        fields = json.loads(event["body"])
        kind, key = event["kind"], event["identity"]
        if kind == "outbound-update":
            self.api.update(Identity("", "", event["sid"], ""), fields)
            return None
        call = self.context(event["sid"])
        if kind in ("progress", "update"):
            self.api.update(call, fields)
        elif kind == "turn":
            self.api.turn(call, int(key), fields)
        elif kind == "turn-update":
            self.api.turn(call, fields.pop("turnIndex"), fields)
        elif kind == "line":
            self.api.line(call, int(key), fields)
        elif kind == "recording":
            self.api.recording(call, fields.pop("sid"), fields)
        elif kind in ("archive", "wav"):
            return self.upload(call, kind, key, fields)
        else:
            raise ValueError("Unknown event")

    def drain_one(self):
        with self.db() as db:
            event = db.execute("""
                SELECT * FROM events e WHERE done=0 AND due<=?
                AND (kind!='line' OR NOT EXISTS (
                    SELECT 1 FROM events p WHERE p.sid=e.sid AND p.kind='line' AND p.done=0 AND p.id<e.id
                )) ORDER BY id LIMIT 1
            """, (time.time(),)).fetchone()
        if not event:
            return False
        try:
            path = self.deliver(event)
        except Exception as exc:
            attempt = event["attempts"] + 1
            permanent = isinstance(exc, DeliveryError) and not exc.retryable
            due = None if permanent or attempt >= 8 else time.time() + min(300, 2**attempt)
            with self.db() as db:
                db.execute("UPDATE events SET attempts=?,due=? WHERE id=?", (attempt, due, event["id"]))
            logger.warning("Call history event {} pending, attempt {}, error type {}",
                           event["id"], attempt, type(exc).__name__)
        else:
            with self.db() as db:
                # Retain only provider deduplication keys after acknowledgement.
                if event["kind"] in ("turn", "line", "turn-update", "update"):
                    db.execute("DELETE FROM events WHERE id=?", (event["id"],))
                else:
                    db.execute("UPDATE events SET done=1, body='{}' WHERE id=?", (event["id"],))
            if path:
                path.unlink(missing_ok=True)
        return True

    def run(self):
        while True:
            try:
                if self.drain_one():
                    continue
            except Exception as exc:
                logger.error("History journal error: {}", type(exc).__name__)
            self.wake.wait(2)
            self.wake.clear()


_instance = None


def history() -> History:
    if _instance is None:
        raise RuntimeError("Java call history is not initialized")
    return _instance


def start():
    global _instance
    worker = os.environ["VOICE_WORKER_ID"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", worker):
        raise ValueError("Invalid VOICE_WORKER_ID")
    api = JavaApi(os.environ["JAVA_BACKEND_URL"], os.environ["JAVA_SERVICE_TOKEN"], worker)
    _instance = History(RECORDINGS / "java" / worker, api)
    threading.Thread(target=_instance.run, name="history-delivery", daemon=True).start()
