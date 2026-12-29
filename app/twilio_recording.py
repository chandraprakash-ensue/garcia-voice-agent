"""Save the recording Twilio made of the call.

Twilio records what the phone played and posts here when the file is ready.
That file is the call as heard. The local WAV is a separate mix.
"""

import asyncio
import base64
from java_api import DeliveryError, java_mode
import hashlib
import hmac
import json
import os
import re
from email.utils import parsedate_to_datetime
from pathlib import Path

from loguru import logger

from paths import RECORDINGS
from recording_store import (
    object_key,
    phone_for_call,
    schedule_upload,
    storage_settings,
    upload_finished_call,
    upload_wav,
)

# Only this shape is downloaded. Anything else is refused.
_RECORDING_URL = re.compile(
    r"^https://api\.twilio\.com/2010-04-01/Accounts/(AC[0-9a-fA-F]{32})/Recordings/(RE[0-9a-fA-F]{32})$"
)


def request_signature(url: str, params: dict[str, str], token: str) -> str:
    """Twilio's X-Twilio-Signature for a form POST."""
    payload = url + "".join(key + params[key] for key in sorted(params))
    digest = hmac.new(token.encode(), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def signature_matches(url: str, params: dict[str, str], signature: str, token: str) -> bool:
    if not signature or not token:
        return False
    expected = request_signature(url, params, token)
    return hmac.compare_digest(expected, signature)


def recording_url_ok(url: str, account_sid: str) -> bool:
    """True when the URL is a Twilio recording on this account."""
    match = _RECORDING_URL.match(url)
    return bool(match and match.group(1) == account_sid)


def callback_urls(headers: dict[str, str], request_url: str, path: str) -> list[str]:
    """Public URLs Twilio may have signed.

    Behind a tunnel the request the process sees is not the URL Twilio called.
    """
    found: list[str] = []
    public = os.getenv("TWILIO_PUBLIC_URL", "").strip().rstrip("/")
    if public:
        found.append(public + path)
    host = headers.get("x-forwarded-host") or headers.get("host")
    proto = headers.get("x-forwarded-proto")
    if proto and host:
        found.append(f"{proto}://{host}{path}")
    if host:
        found.append(f"https://{host}{path}")
    if request_url:
        found.append(request_url.split("?", 1)[0])
    unique: list[str] = []
    for url in found:
        if url and url not in unique:
            unique.append(url)
    return unique


def _stem_for_call(directory: Path, call_sid: str) -> str | None:
    for path in directory.glob("call-*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if record.get("call_sid") == call_sid:
            return path.stem
    return None


def recording_started_iso(raw: str) -> str:
    """Twilio's RecordingStartTime, as an ISO timestamp. The raw text if it will not parse."""
    if not raw:
        return ""
    try:
        return parsedate_to_datetime(raw).isoformat()
    except (TypeError, ValueError, IndexError, OverflowError):
        return raw


def remember_recording_start(directory: Path, call_sid: str, started_at: str) -> None:
    """Keep the recording's start time until the call JSON exists."""
    if not call_sid or not started_at:
        return
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{call_sid}.recording-started").write_text(started_at, encoding="utf-8")


def recording_start_for(directory: Path, call_sid: str) -> str:
    if not call_sid:
        return ""
    path = directory / f"{call_sid}.recording-started"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def attach_remote_recording(
    directory: Path, call_sid: str, key: str, started_at: str = ""
) -> Path | None:
    """Point the call JSON at the bucket object. Returns the JSON path, or None."""
    stem = _stem_for_call(directory, call_sid)
    if not stem:
        return None
    path = directory / f"{stem}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    record["recording"] = key
    if started_at:
        record["recording_started_at"] = started_at
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _set_twilio_recording(directory: Path, stem: str, filename: str) -> None:
    path = directory / f"{stem}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    record["twilio_recording"] = filename
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def store_recording(directory: Path, call_sid: str, audio: bytes) -> Path:
    """Write Twilio's WAV as <CallSid>.wav and point the call record at it."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{call_sid}.wav"
    path.write_bytes(audio)
    stem = _stem_for_call(directory, call_sid)
    if stem:
        _set_twilio_recording(directory, stem, path.name)
    return path


def link_pending(directory: Path, stem: str, call_sid: str) -> str | None:
    """Attach a recording that arrived before the call record was written."""
    if not call_sid:
        return None
    path = directory / f"{call_sid}.wav"
    if not path.exists():
        return None
    _set_twilio_recording(directory, stem, path.name)
    return path.name


async def download_wav(url: str, account_sid: str, token: str) -> bytes:
    """Download the dual-channel WAV. Raises if Twilio does not return one."""
    if not recording_url_ok(url, account_sid):
        raise ValueError("Refusing a recording URL that is not this account's Twilio recording")
    import aiohttp

    wav_url = url if url.endswith(".wav") else url + ".wav"
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(wav_url, auth=aiohttp.BasicAuth(account_sid, token)) as resp:
            body = await resp.read()
            if resp.status != 200:
                raise RuntimeError(f"Twilio recording download HTTP {resp.status}")
    if not body.startswith(b"RIFF"):
        raise RuntimeError("Twilio did not return a WAV")
    return body


def strict_twilio_signature_required() -> bool:
    """Reject HTTP requests whose X-Twilio-Signature fails verification."""
    raw = os.getenv("STRICT_TWILIO_SIGNATURE", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    direction = os.getenv("CALL_DIRECTION", "outbound").strip().lower()
    app_env = os.getenv("APP_ENV", "").strip().lower() or os.getenv("ENV", "").strip().lower()
    return direction == "inbound" or app_env == "production"


def verify_twilio_http_request(
    headers: dict[str, str],
    request_url: str,
    path: str,
    params: dict[str, str],
) -> tuple[bool, str]:
    """Verify Twilio AccountSid and X-Twilio-Signature for form webhooks."""
    account = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not account or not token or params.get("AccountSid") != account:
        return False, "account_mismatch"

    lowered = {k.lower(): v for k, v in headers.items()}
    signature = lowered.get("x-twilio-signature", "")
    urls = callback_urls(lowered, request_url, path)
    candidates: list[str] = []
    for url in urls:
        candidates.append(url)
        alt = url + "/" if not url.endswith("/") else url.rstrip("/")
        if alt not in candidates:
            candidates.append(alt)
    if not any(signature_matches(url, params, signature, token) for url in candidates):
        return False, "signature_mismatch"
    return True, "ok"


def register_route(app, directory: Path | None = None) -> None:
    """POST /twilio/recording — Twilio's recordingStatusCallback."""
    folder = directory or RECORDINGS

    from starlette.requests import Request

    # Twilio posts application/x-www-form-urlencoded. Without the Request type
    # FastAPI reads `request` as a query parameter and answers 422.
    @app.post("/twilio/recording")
    async def twilio_recording_callback(request: Request):
        form = await request.form()
        params = {key: str(value) for key, value in form.items()}
        account = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
        token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
        ok, reason = verify_twilio_http_request(
            dict(request.headers.items()),
            str(request.url),
            request.url.path,
            params,
        )
        if not ok and reason == "account_mismatch":
            logger.warning("Twilio recording callback rejected: account did not match")
            return _text(403, "forbidden")
        if not ok and reason == "signature_mismatch":
            logger.warning(
                "Twilio recording signature did not match. "
                "Set TWILIO_PUBLIC_URL to the https tunnel host if this repeats."
            )
            if java_mode() or strict_twilio_signature_required():
                return _text(403, "forbidden")

        if java_mode():
            from java_history import history
            try:
                await asyncio.to_thread(history().recording, params)
            except (ValueError, KeyError):
                return _text(400, "bad recording")
            except DeliveryError as exc:
                return _text(503 if exc.retryable else 403, "unavailable")
            return _text(200, "ok")

        status = params.get("RecordingStatus", "")
        if status != "completed":
            logger.info(f"Twilio recording status {status or 'unknown'}; nothing to save")
            return _text(200, "ok")

        url = params.get("RecordingUrl", "")
        call_sid = params.get("CallSid", "")
        if not call_sid.startswith("CA") or not recording_url_ok(url, account):
            logger.warning("Twilio recording callback had no usable recording URL")
            return _text(400, "bad recording")
        try:
            audio = await download_wav(url, account, token)
            path = store_recording(folder, call_sid, audio)
        except Exception:
            logger.exception("Could not save the Twilio recording")
            return _text(500, "download failed")
        logger.info(f"Saved Twilio recording {path.name} for {call_sid}")
        phone = phone_for_call(folder, call_sid)
        started = recording_started_iso(params.get("RecordingStartTime", ""))
        remember_recording_start(folder, call_sid, started)
        key = object_key(phone, "twilio.wav", call_sid)
        json_path = attach_remote_recording(folder, call_sid, key, started)
        try:
            from call_store import set_recording_storage_path

            set_recording_storage_path(call_sid, key)
        except Exception:
            logger.debug("call_store recording path skipped")
        try:
            if storage_settings() is None:
                # Development / unconfigured: leave the WAV on disk for the call record.
                logger.info(
                    "Keeping Twilio recording on disk "
                    f"({path.name}); S3 upload is off"
                )
            elif json_path is not None:
                # Background retries. The HTTP reply does not wait out the backoff.
                schedule_upload(upload_finished_call, folder, json_path, path, phone, call_sid)
            else:
                # The call JSON is not written yet. Upload the WAV; finish() attaches JSON later.
                await upload_wav(path, phone, source="twilio", call_sid=call_sid, name="twilio.wav")
        except Exception:
            logger.exception("Could not upload the Twilio recording")
            return _text(500, "upload failed")
        return _text(200, "ok")


def _text(status: int, body: str):
    from starlette.responses import PlainTextResponse

    return PlainTextResponse(body, status_code=status)
