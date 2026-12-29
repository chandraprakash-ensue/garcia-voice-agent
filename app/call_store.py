"""Persist calls and transcripts to Supabase for the voice dashboard (Chandra-server)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from java_api import java_mode, now_iso
from loguru import logger

_lock = threading.Lock()
_bg_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="call-store")

_state: dict[str, "CallState"] = {}
_agent_id_cache: str | None = None


@dataclass
class CallState:
    call_id: str
    turn_index: int = 0
    transcript_seq: int = 0
    sum_response_sec: float = 0.0
    resp_turn_count: int = 0
    sum_route_ms: float = 0.0
    route_turn_count: int = 0
    turn_count: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_mono: float = field(default_factory=time.monotonic)


def _enabled() -> bool:
    return not java_mode() and bool(_supabase_url() and _service_key())


def _supabase_url() -> str:
    """PostgREST for call logs / transcript — dashboard project only (not recording S3 project)."""
    return (
        os.getenv("SUPABASE_DASHBOARD_URL", "").strip()
        or os.getenv("SUPABASE_URL", "").strip()
    ).rstrip("/")


def _service_key() -> str:
    return (
        os.getenv("SUPABASE_DASHBOARD_SERVICE_ROLE_KEY", "").strip()
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    )


def recording_sign_bucket() -> str:
    return os.getenv("SUPABASE_RECORDING_BUCKET", "").strip() or os.getenv(
        "RECORDING_S3_BUCKET", "voice_agent_call_recording"
    )


def _headers() -> dict[str, str]:
    key = _service_key()
    headers = {"apikey": key, "Content-Type": "application/json"}
    # Legacy JWT keys use Bearer; new sb_secret_* keys go on apikey only (Supabase docs).
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _client() -> httpx.Client:
    return httpx.Client(base_url=f"{_supabase_url()}/rest/v1", timeout=15.0)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _agent_slug() -> str:
    return os.getenv("VOICE_AGENT_SLUG", "chandra-server").strip() or "chandra-server"


def _agent_display_name() -> str:
    return os.getenv("VOICE_AGENT_NAME", "Chandra-server").strip() or "Chandra-server"


def dashboard_sync_configured() -> bool:
    ok, _ = verify_supabase_connection()
    return ok


def _project_ref_from_url() -> str:
    host = _supabase_url().removeprefix("https://").removeprefix("http://")
    return host.split(".")[0] if host else ""


def _project_ref_from_jwt(key: str) -> str | None:
    if not key.startswith("eyJ"):
        return None
    try:
        import base64
        import json

        payload = key.split(".")[1]
        padding = "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload + padding))
        ref = data.get("ref")
        return str(ref) if ref else None
    except Exception:
        return None


def verify_supabase_connection() -> tuple[bool, str | None]:
    """Accept legacy service_role JWT (eyJ) or new secret key (sb_secret_*)."""
    if not _enabled():
        return False, "Set SUPABASE_DASHBOARD_URL + SUPABASE_DASHBOARD_SERVICE_ROLE_KEY in ensue-voice/.env"
    key = _service_key()
    if not (key.startswith("eyJ") or key.startswith("sb_secret_")):
        return (
            False,
            "SUPABASE_DASHBOARD_SERVICE_ROLE_KEY must be sb_secret_* or service_role JWT (eyJ).",
        )
    url_ref = _project_ref_from_url()
    jwt_ref = _project_ref_from_jwt(key)
    if url_ref and jwt_ref and url_ref != jwt_ref:
        return (
            False,
            f"Project mismatch: SUPABASE_DASHBOARD_URL is {url_ref!r} but the service_role JWT is for "
            f"{jwt_ref!r}. Use a key from the same project as voice-agent-poc/dashboard.",
        )
    try:
        with _client() as client:
            r = client.get(
                "/voice_agents",
                params={"select": "id", "limit": "1"},
                headers=_headers(),
            )
            if r.status_code == 401:
                return False, "Supabase rejected the API key (401). Wrong key or wrong project URL."
            if r.status_code >= 400:
                return False, f"Supabase error {r.status_code}: {r.text[:160]}"
        return True, None
    except Exception as exc:
        return False, f"Supabase unreachable: {exc}"[:200]


def dashboard_sync_status() -> dict[str, object]:
    """Summary for /health and startup logs (dashboard call logs + live transcript)."""
    ok, err = verify_supabase_connection()
    return {
        "configured": _enabled(),
        "connected": ok,
        "supabase_url_set": bool(_supabase_url()),
        "service_role_set": bool(_service_key()),
        "agent_slug": _agent_slug(),
        "error": err,
    }


def _resolve_agent_id(client: httpx.Client) -> str | None:
    global _agent_id_cache
    if _agent_id_cache:
        return _agent_id_cache
    slug = _agent_slug()
    r = client.get(
        "/voice_agents",
        params={"slug": f"eq.{slug}", "select": "id", "limit": "1"},
        headers=_headers(),
    )
    if r.status_code >= 400:
        logger.warning(f"Supabase voice_agents lookup failed: {r.status_code} {r.text[:200]}")
        return None
    rows = r.json()
    if not rows:
        return None
    _agent_id_cache = rows[0]["id"]
    return _agent_id_cache


def _ensure_agent_id(client: httpx.Client) -> str | None:
    agent_id = _resolve_agent_id(client)
    if agent_id:
        return agent_id
    slug = _agent_slug()
    name = _agent_display_name()
    r = client.post(
        "/voice_agents",
        headers={**_headers(), "Prefer": "return=representation"},
        json={"slug": slug, "name": name},
    )
    if r.status_code >= 400:
        logger.warning(
            f"Could not create voice_agents row slug={slug!r}: {r.status_code} {r.text[:300]}. "
            "Add the row in Supabase SQL editor or set SUPABASE_SERVICE_ROLE_KEY."
        )
        return None
    rows = r.json()
    if isinstance(rows, list) and rows:
        global _agent_id_cache
        _agent_id_cache = rows[0]["id"]
        logger.info(f"Created voice_agents row slug={slug!r} id={_agent_id_cache}")
        return _agent_id_cache
    return None


def log_dashboard_sync_status() -> None:
    st = dashboard_sync_status()
    if st.get("connected"):
        logger.info(f"Dashboard Supabase sync OK (agent_slug={st['agent_slug']!r})")
    elif st["configured"]:
        logger.warning(f"Dashboard Supabase sync misconfigured: {st.get('error')}")
    else:
        logger.warning(
            "Dashboard Supabase sync is OFF — call logs and live transcript will not appear. "
            "Set SUPABASE_DASHBOARD_URL and SUPABASE_DASHBOARD_SERVICE_ROLE_KEY in ensue-voice/.env "
            "(same project as voice-agent-poc/dashboard). Ensure voice_agents slug="
            f"{st['agent_slug']!r} exists."
        )


def _upsert_call_row(payload: dict[str, Any]) -> str | None:
    if not _enabled():
        return None
    try:
        with _client() as client:
            agent_id = _ensure_agent_id(client)
            if agent_id:
                payload.setdefault("agent_id", agent_id)
            r = client.post(
                "/voice_calls",
                headers={**_headers(), "Prefer": "resolution=merge-duplicates,return=representation"},
                params={"on_conflict": "call_sid"},
                json=payload,
            )
            if r.status_code >= 400 and "direction" in payload and "direction" in r.text.lower():
                logger.warning("Supabase voice_calls missing 'direction' column; retrying without it")
                fallback_payload = {k: v for k, v in payload.items() if k != "direction"}
                r = client.post(
                    "/voice_calls",
                    headers={**_headers(), "Prefer": "resolution=merge-duplicates,return=representation"},
                    params={"on_conflict": "call_sid"},
                    json=fallback_payload,
                )
            if r.status_code >= 400:
                logger.warning(f"Supabase voice_calls upsert failed: {r.status_code} {r.text[:300]}")
                return None
            rows = r.json()
            if isinstance(rows, list) and rows:
                return rows[0]["id"]
            return None
    except Exception as exc:
        logger.warning(f"Supabase call upsert error: {exc}")
        return None


def _patch_call(call_id: str, fields: dict[str, Any]) -> None:
    if not _enabled():
        return
    try:
        with _client() as client:
            r = client.patch(
                f"/voice_calls?id=eq.{call_id}",
                headers=_headers(),
                json=fields,
            )
            if r.status_code >= 400:
                logger.warning(f"Supabase voice_calls patch failed: {r.status_code} {r.text[:200]}")
    except Exception as exc:
        logger.warning(f"Supabase call patch error: {exc}")


def _patch_call_by_sid(call_sid: str, fields: dict[str, Any]) -> None:
    if not _enabled() or not call_sid:
        return
    try:
        with _client() as client:
            r = client.patch(
                "/voice_calls",
                headers=_headers(),
                params={"call_sid": f"eq.{call_sid}"},
                json=fields,
            )
            if r.status_code >= 400:
                logger.warning(f"Supabase voice_calls patch by sid failed: {r.status_code} {r.text[:200]}")
    except Exception as exc:
        logger.warning(f"Supabase call patch by sid error: {exc}")


def on_dialout_initiated(
    call_sid: str,
    *,
    to_number: str,
    from_number: str,
    customer_name: str,
    company_name: str,
) -> None:
    if not call_sid:
        return
    if not _enabled():
        logger.warning(
            "Dial-out ok but dashboard sync skipped: configure SUPABASE_DASHBOARD_URL + "
            "SUPABASE_DASHBOARD_SERVICE_ROLE_KEY in ensue-voice/.env"
        )
        return
    payload = {
        "call_sid": call_sid,
        "to_number": to_number,
        "from_number": from_number,
        "customer_name": customer_name,
        "company_name": company_name,
        "status": "in_progress",
        "started_at": _now_iso(),
    }
    call_id = _upsert_call_row(payload)
    if not call_id:
        return
    with _lock:
        _state[call_sid] = CallState(call_id=call_id)


def _get_or_create_state(call_sid: str, *, started_at: str | None = None) -> CallState | None:
    with _lock:
        st = _state.get(call_sid)
        if st is not None:
            return st
    call_id = _upsert_call_row(
        {
            "call_sid": call_sid,
            "status": "connected",
            "started_at": started_at or _now_iso(),
        }
    )
    if not call_id:
        return None
    with _lock:
        st = _state.get(call_sid)
        if st is None:
            st = CallState(call_id=call_id)
            _state[call_sid] = st
        return st


def flush_pending_writes(timeout: float = 3.0) -> None:
    """Wait for any queued background Supabase writes to finish."""
    try:
        fut = _bg_executor.submit(lambda: None)
        fut.result(timeout=timeout)
    except Exception:
        pass


def persist_turn_from_latency_async(record: dict[str, Any]) -> int | None:
    """Non-blocking background turn persistence (preserves FIFO order per call)."""
    if java_mode():
        from java_history import history
        return history().turn(record)
    if not _enabled() or not record.get("call_sid"):
        return
    try:
        _bg_executor.submit(persist_turn_from_latency, dict(record))
    except Exception as exc:
        logger.debug(f"Background turn submit skipped: {exc}")


def persist_transcript_line_async(call_sid: str, role: str, content: str, offset_ms=None) -> None:
    """Non-blocking background transcript persistence (preserves FIFO seq order)."""
    if java_mode():
        from java_history import history
        history().line(call_sid, role, content, offset_ms)
        return
    if not _enabled() or not call_sid or not (content or "").strip():
        return
    try:
        _bg_executor.submit(persist_transcript_line, call_sid, role, content)
    except Exception as exc:
        logger.debug(f"Background transcript submit skipped: {exc}")


def persist_turn_from_latency(record: dict[str, Any]) -> None:
    """Insert voice_call_turns and roll up avg_response_seconds / avg_route_ms on voice_calls."""
    if not _enabled():
        return
    call_sid = str(record.get("call_sid") or "")
    if not call_sid:
        return
    st = _get_or_create_state(call_sid, started_at=record.get("ts_utc"))
    if st is None:
        return
    with _lock:
        st.turn_index += 1
        turn_index = st.turn_index
        response_sec = max(0.0, float(record.get("response_seconds") or 0))
        route_ms = max(0.0, float(record.get("route_ms") or 0))
        st.turn_count += 1
        if response_sec > 0:
            st.sum_response_sec += response_sec
            st.resp_turn_count += 1
        if route_ms > 0:
            st.sum_route_ms += route_ms
            st.route_turn_count += 1
        call_id = st.call_id

    row = {
        "call_id": call_id,
        "turn_index": turn_index,
        "user_text": record.get("user_text") or "",
        "agent_text": record.get("agent_text") or "",
        "intent": record.get("intent") or "",
        "node_before": record.get("node_before") or "",
        "node_after": record.get("node_after") or "",
        "response_seconds": response_sec,
        "route_ms": route_ms,
        "interrupted": bool(record.get("interrupted")),
        "created_at": record.get("ts_utc") or _now_iso(),
    }
    try:
        with _client() as client:
            r = client.post(
                "/voice_call_turns",
                headers={**_headers(), "Prefer": "return=minimal"},
                json=row,
            )
            if r.status_code >= 400:
                logger.warning(f"Supabase turn insert failed: {r.status_code} {r.text[:200]}")
    except Exception as exc:
        logger.warning(f"Supabase turn insert error: {exc}")

    with _lock:
        st = _state.get(call_sid)
        if st is None:
            return
        avg_resp = (
            round(st.sum_response_sec / st.resp_turn_count, 3)
            if st.resp_turn_count
            else None
        )
        avg_route = (
            round(st.sum_route_ms / st.route_turn_count, 1)
            if st.route_turn_count
            else None
        )
        turn_count = st.turn_count
        patch_id = st.call_id

    patch: dict[str, Any] = {
        "turn_count": turn_count,
        "status": "connected",
    }
    if avg_resp is not None:
        patch["avg_response_seconds"] = avg_resp
    if avg_route is not None:
        patch["avg_route_ms"] = avg_route
    _patch_call(patch_id, patch)


def latency_metrics_snapshot() -> dict[str, object]:
    """In-flight call latency rollups (dashboard KPIs use Supabase voice_calls)."""
    with _lock:
        calls: list[dict[str, object]] = []
        total_turns = 0
        total_resp_turns = 0
        total_route_turns = 0
        sum_resp = 0.0
        sum_route = 0.0
        for sid, st in _state.items():
            avg_resp = (
                round(st.sum_response_sec / st.resp_turn_count, 3)
                if st.resp_turn_count
                else None
            )
            avg_route = (
                round(st.sum_route_ms / st.route_turn_count, 1)
                if st.route_turn_count
                else None
            )
            calls.append(
                {
                    "call_sid": sid,
                    "turn_count": st.turn_count,
                    "avg_response_seconds": avg_resp,
                    "avg_route_ms": avg_route,
                }
            )
            total_turns += st.turn_count
            total_resp_turns += st.resp_turn_count
            total_route_turns += st.route_turn_count
            sum_resp += st.sum_response_sec
            sum_route += st.sum_route_ms
    return {
        "active_calls": len(calls),
        "turn_count": total_turns,
        "avg_response_seconds": (
            round(sum_resp / total_resp_turns, 3) if total_resp_turns else None
        ),
        "avg_route_ms": (
            round(sum_route / total_route_turns, 1) if total_route_turns else None
        ),
        "calls": calls,
    }


def on_call_connected(call_sid: str, context: dict[str, str]) -> None:
    if java_mode():
        from java_history import history
        history().enqueue(call_sid, "update", {"status": "CONNECTED", "answeredAt": now_iso()}, "connect")
        return
    if not call_sid or not _enabled():
        return
    direction = (
        context.get("direction")
        or ("inbound" if os.getenv("CALL_DIRECTION", "").strip().lower() == "inbound" else "outbound")
    )
    payload = {
        "call_sid": call_sid,
        "to_number": context.get("to_number") or "",
        "from_number": context.get("from_number") or "",
        "customer_name": context.get("customer_name") or ("Caller" if direction == "inbound" else "there"),
        "company_name": context.get("company_name") or ("" if direction == "inbound" else "your team"),
        "direction": direction,
        "status": "connected",
        "started_at": _now_iso(),
    }
    call_id = _upsert_call_row(payload)
    if not call_id:
        return
    with _lock:
        if call_sid not in _state:
            _state[call_sid] = CallState(call_id=call_id)


def persist_transcript_line(call_sid: str, role: str, content: str) -> None:
    if not _enabled() or not call_sid or not (content or "").strip():
        return
    st = _get_or_create_state(call_sid)
    if st is None:
        return
    with _lock:
        st.transcript_seq += 1
        seq = st.transcript_seq
        call_id = st.call_id

    try:
        with _client() as client:
            r = client.post(
                "/voice_transcript_lines",
                headers={**_headers(), "Prefer": "return=minimal"},
                json={
                    "call_id": call_id,
                    "seq": seq,
                    "role": role,
                    "content": content[:4000],
                },
            )
            if r.status_code >= 400:
                logger.warning(
                    f"Supabase transcript insert failed: {r.status_code} {r.text[:200]}"
                )
    except Exception as exc:
        logger.warning(f"Supabase transcript insert error: {exc}")


def _llm_route_latencies(intent_llm_stats: list[dict[str, Any]] | None) -> list[float]:
    return [
        float(s.get("latency_ms") or 0)
        for s in (intent_llm_stats or [])
        if s.get("used")
    ]


def _route_ms_for_scripted_turn(
    turn: dict[str, Any],
    *,
    llm_latencies: list[float],
    llm_index: list[int],
) -> float:
    if turn.get("route_ms") is not None:
        return float(turn["route_ms"])
    source = (turn.get("intent_source") or "rules").strip()
    if source in ("intent_llm", "llm"):
        idx = llm_index[0]
        if idx < len(llm_latencies):
            llm_index[0] += 1
            return llm_latencies[idx]
    return 0.0


def backfill_scripted_turns(
    call_sid: str,
    turns: list[dict[str, Any]],
    *,
    intent_llm_stats: list[dict[str, Any]] | None = None,
) -> None:
    """When live turn sync missed, import scripted_turns from call JSON at hangup."""
    if not _enabled() or not call_sid or not turns:
        return
    with _lock:
        st = _state.get(call_sid)
        if st is not None and st.turn_count > 0:
            return

    llm_latencies = _llm_route_latencies(intent_llm_stats)
    llm_index = [0]
    for turn in turns:
        reply_ms = turn.get("reply_latency_ms")
        if reply_ms is None:
            continue
        clips = turn.get("clips") or []
        agent_text = ", ".join(str(c) for c in clips) if clips else str(turn.get("router_clip") or "")
        persist_turn_from_latency(
            {
                "call_sid": call_sid,
                "ts_utc": turn.get("at"),
                "user_text": (turn.get("caller") or "")[:500],
                "agent_text": agent_text[:500],
                "intent": turn.get("intent") or "",
                "node_before": turn.get("state") or "",
                "node_after": turn.get("state") or "",
                "response_seconds": round(float(reply_ms) / 1000.0, 3),
                "route_ms": _route_ms_for_scripted_turn(
                    turn, llm_latencies=llm_latencies, llm_index=llm_index
                ),
                "interrupted": bool(turn.get("barge_in_interrupted")),
            }
        )


def repair_call_route_latencies(
    call_sid: str,
    turns: list[dict[str, Any]],
    *,
    intent_llm_stats: list[dict[str, Any]] | None = None,
) -> None:
    """Patch turn route_ms when live sync stored 0 (e.g. intent_source was 'llm')."""
    if not _enabled() or not call_sid or not turns:
        return
    with _lock:
        st = _state.get(call_sid)
        if st is None or st.turn_count == 0 or st.sum_route_ms > 0:
            return
        call_id = st.call_id

    llm_latencies = _llm_route_latencies(intent_llm_stats)
    llm_index = [0]
    turn_index = 0
    patches: list[tuple[int, float]] = []
    for turn in turns:
        if turn.get("reply_latency_ms") is None:
            continue
        turn_index += 1
        route_ms = _route_ms_for_scripted_turn(
            turn, llm_latencies=llm_latencies, llm_index=llm_index
        )
        if route_ms > 0:
            patches.append((turn_index, route_ms))

    if not patches:
        return

    try:
        with _client() as client:
            headers = _headers()
            for idx, route_ms in patches:
                r = client.patch(
                    "/voice_call_turns",
                    headers=headers,
                    params={
                        "call_id": f"eq.{call_id}",
                        "turn_index": f"eq.{idx}",
                    },
                    json={"route_ms": round(route_ms, 1)},
                )
                if r.status_code >= 400:
                    logger.warning(
                        f"Supabase turn route patch failed: {r.status_code} {r.text[:200]}"
                    )
    except Exception as exc:
        logger.warning(f"Supabase turn route patch error: {exc}")
        return

    with _lock:
        st = _state.get(call_sid)
        if st is None:
            return
        st.sum_route_ms += sum(ms for _, ms in patches)
        st.route_turn_count += len(patches)
        avg_route = round(st.sum_route_ms / max(1, st.route_turn_count), 1)

    _patch_call(call_id, {"avg_route_ms": avg_route})


def on_call_ended(call_sid: str) -> None:
    if not call_sid or not _enabled():
        return
    flush_pending_writes(timeout=3.0)
    with _lock:
        st = _state.pop(call_sid, None)
    if st is None:
        ended_at = _now_iso()
        call_id = _upsert_call_row(
            {
                "call_sid": call_sid,
                "status": "completed",
                "ended_at": ended_at,
            }
        )
        if call_id:
            _patch_call(call_id, {"status": "completed", "ended_at": ended_at})
        return

    # Wall-clock subtraction goes negative when the container clock steps
    # backward between dial and hangup. Monotonic elapsed does not.
    duration_sec = max(0.0, time.monotonic() - st.started_mono)
    ended_at = (st.started_at + timedelta(seconds=duration_sec)).isoformat()
    fields: dict[str, Any] = {
        "status": "completed",
        "ended_at": ended_at,
        "duration_seconds": round(duration_sec, 1),
    }
    if st.turn_count:
        fields["turn_count"] = st.turn_count
    if st.resp_turn_count:
        fields["avg_response_seconds"] = round(st.sum_response_sec / st.resp_turn_count, 3)
    if st.route_turn_count:
        fields["avg_route_ms"] = round(st.sum_route_ms / st.route_turn_count, 1)
    _patch_call(st.call_id, fields)


def delete_voice_call(call_id: str) -> tuple[bool, str | None]:
    """Delete one call and dependent rows (service_role)."""
    if not _enabled() or not call_id:
        return False, "Supabase not configured"
    try:
        with _client() as client:
            headers = _headers()
            for table, col in (
                ("voice_transcript_lines", "call_id"),
                ("voice_call_turns", "call_id"),
            ):
                r = client.delete(f"/{table}", headers=headers, params={col: f"eq.{call_id}"})
                if r.status_code >= 400:
                    return False, f"{table} delete: {r.status_code} {r.text[:120]}"
            r = client.delete(
                "/voice_calls",
                headers={**headers, "Prefer": "return=representation"},
                params={"id": f"eq.{call_id}"},
            )
            if r.status_code >= 400:
                return False, f"voice_calls delete: {r.status_code} {r.text[:120]}"
            rows = r.json()
            if not rows:
                return False, "Call not found"
        return True, None
    except Exception as exc:
        return False, str(exc)[:200]


def set_recording_storage_path(call_sid: str, storage_path: str) -> None:
    if not call_sid or not storage_path:
        return
    _patch_call_by_sid(
        call_sid,
        {
            "recording_storage_path": storage_path.lstrip("/"),
        },
    )


def create_signed_recording_url(
    storage_path: str,
    expires_sec: int = 3600,
    *,
    public_base: str | None = None,
) -> str | None:
    if not storage_path:
        return None
    from recording_store import presigned_recording_url, recording_playback_url

    if public_base:
        playback = recording_playback_url(storage_path, public_base, expires_sec)
        if playback:
            return playback
    s3_url = presigned_recording_url(storage_path, expires_sec)
    if s3_url:
        return s3_url
    if not _enabled():
        return None
    bucket = recording_sign_bucket()
    try:
        with httpx.Client(base_url=f"{_supabase_url()}/storage/v1", timeout=15.0) as client:
            r = client.post(
                f"/object/sign/{bucket}/{storage_path.lstrip('/')}",
                headers=_headers(),
                json={"expiresIn": expires_sec},
            )
            if r.status_code >= 400:
                logger.warning(
                    f"Dashboard Supabase sign url failed: {r.status_code} {r.text[:200]}"
                )
                return None
            data = r.json()
            signed = data.get("signedURL") or data.get("signedUrl")
            if not signed:
                return None
            if signed.startswith("http"):
                return signed
            return f"{_supabase_url()}/storage/v1{signed}"
    except Exception as exc:
        logger.warning(f"Dashboard Supabase sign url error: {exc}")
        return None