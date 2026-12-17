"""Upload a call's Twilio recording and JSON to S3-compatible storage.

Supabase Storage speaks this API. Files land at <phone>/<call sid>/ so the
JSON and the recording stay together, and one number's calls stay grouped.
The local mix is not uploaded. After the Twilio WAV and the JSON are both in
the bucket, those files and the local mix are removed. ENV=development skips
the upload and the delete, so the files stay in the recordings folder. A
failed upload stays on disk and is retried with exponential backoff. Uploads
run off the call audio path.
"""

import asyncio
import os
from pathlib import Path

from loguru import logger

_ENV = (
    "RECORDING_S3_ENDPOINT",
    "RECORDING_S3_REGION",
    "RECORDING_S3_BUCKET",
    "RECORDING_S3_ACCESS_KEY",
    "RECORDING_S3_SECRET_KEY",
)


def development_mode() -> bool:
    """Keep recordings local: no S3 upload and no delete after the call.

    Prefer KEEP_LOCAL_RECORDINGS=true. APP_ENV=development and ENV=development
    still work; ENV alone is easy for Docker/shell to mishandle.
    """
    flag = os.getenv("KEEP_LOCAL_RECORDINGS", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    app_env = (
        os.getenv("APP_ENV", "").strip().lower()
        or os.getenv("ENV", "").strip().lower()
    )
    return app_env == "development"


def _s3_env_values() -> dict[str, str]:
    return {name: os.getenv(name, "").strip() for name in _ENV}


def s3_playback_settings() -> dict | None:
    """S3 credentials for presigned GET (independent of KEEP_LOCAL_RECORDINGS)."""
    values = _s3_env_values()
    if not all(values.values()):
        return None
    return {
        "endpoint": values["RECORDING_S3_ENDPOINT"],
        "region": values["RECORDING_S3_REGION"],
        "bucket": values["RECORDING_S3_BUCKET"],
        "access_key": values["RECORDING_S3_ACCESS_KEY"],
        "secret_key": values["RECORDING_S3_SECRET_KEY"],
    }


def storage_settings() -> dict | None:
    """The five values an upload needs, or None when storage is not set up.

    Development mode is the single gate for both the upload and the delete
    that follows a successful upload. Callers already skip both when this is None.
    """
    if development_mode():
        return None
    settings = s3_playback_settings()
    return settings


def phone_folder(phone: str) -> str:
    """Digits only, so +91 98705-60334 and +919870560334 share one folder."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits or "unknown"


def object_key(phone: str, filename: str, call_sid: str = "") -> str:
    """<number>/<call sid>/<file>. Without a call sid, <number>/<file>."""
    name = Path(filename).name
    folder = phone_folder(phone)
    if call_sid:
        return f"{folder}/{call_sid}/{name}"
    return f"{folder}/{name}"


def remember_phone(directory: Path, call_sid: str, phone: str) -> None:
    """Keep the number next to the call so the Twilio file can use the same folder.

    Twilio posts its recording after the websocket has closed, sometimes after
    a restart. The one-line file survives that. It is not the call JSON.
    """
    if not call_sid or not phone.strip():
        return
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{call_sid}.phone").write_text(phone.strip(), encoding="utf-8")


def phone_for_call(directory: Path, call_sid: str) -> str:
    """The number stored for this CallSid, or empty when this call has none."""
    if not call_sid:
        return ""
    path = directory / f"{call_sid}.phone"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _client(settings: dict):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=settings["endpoint"],
        region_name=settings["region"],
        aws_access_key_id=settings["access_key"],
        aws_secret_access_key=settings["secret_key"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def put_bytes(
    body: bytes,
    phone: str,
    filename: str,
    *,
    call_sid: str = "",
    content_type: str,
    source: str = "",
    client=None,
) -> str | None:
    """Upload one object. Returns the key, or None when storage is not set up."""
    settings = storage_settings()
    if settings is None:
        logger.info(_kept_local_message(filename))
        return None
    key = object_key(phone, filename, call_sid)
    meta = {"phone": phone.strip() or "unknown"}
    if source:
        meta["source"] = source
    if call_sid:
        meta["call_sid"] = call_sid
    (client or _client(settings)).put_object(
        Bucket=settings["bucket"],
        Key=key,
        Body=body,
        ContentType=content_type,
        Metadata=meta,
    )
    logger.info(f"Uploaded {key} to {settings['bucket']}")
    return key


def put_wav(
    path: Path,
    phone: str,
    *,
    source: str,
    call_sid: str = "",
    name: str = "",
    client=None,
) -> str | None:
    """Upload one WAV. `name` is the object filename; the local name is the default."""
    if storage_settings() is None:
        logger.info(_kept_local_message(path.name))
        return None
    return put_bytes(
        path.read_bytes(),
        phone,
        name or path.name,
        call_sid=call_sid,
        content_type="audio/wav",
        source=source,
        client=client,
    )


def put_json_file(
    path: Path,
    phone: str,
    call_sid: str,
    *,
    client=None,
) -> str | None:
    """Upload the call JSON next to the Twilio recording."""
    return put_bytes(
        path.read_bytes(),
        phone,
        "call.json",
        call_sid=call_sid,
        content_type="application/json",
        source="call_log",
        client=client,
    )


async def upload_wav(
    path: Path,
    phone: str,
    *,
    source: str,
    call_sid: str = "",
    name: str = "",
    client=None,
) -> str | None:
    """Upload off the event loop. A long call is a few megabytes."""
    return await asyncio.to_thread(
        put_wav, path, phone, source=source, call_sid=call_sid, name=name, client=client
    )


async def upload_json_file(path: Path, phone: str, call_sid: str, *, client=None) -> str | None:
    return await asyncio.to_thread(put_json_file, path, phone, call_sid, client=client)


def _kept_local_message(name: str) -> str:
    if development_mode():
        return f"kept {name} on disk (local recordings mode; no S3 upload, no delete)"
    return f"Recording storage is not configured; kept {name} on disk"


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        logger.exception(f"Could not remove {path.name} after upload")
        return
    logger.info(f"Removed {path.name} after upload")


def remove_local_call(directory: Path, call_sid: str, json_path: Path, wav_path: Path) -> None:
    """Drop the local copies once the bucket has the Twilio WAV and the JSON.

    The local mix uses the JSON's name with a .wav suffix. It is not uploaded.
    """
    local_mix = json_path.with_suffix(".wav")
    for path in (
        wav_path,
        json_path,
        local_mix,
        directory / f"{call_sid}.phone",
        directory / f"{call_sid}.recording-started",
    ):
        _unlink(path)


def upload_finished_call(
    directory: Path,
    json_path: Path,
    wav_path: Path,
    phone: str,
    call_sid: str,
    *,
    client=None,
) -> bool:
    """Upload the Twilio WAV and the JSON, then remove the local copies.

    Both uploads must succeed. If the files are already gone, another path
    finished first and this is a success. Storage that is not configured
    leaves everything on disk.
    """
    if storage_settings() is None:
        if development_mode():
            logger.info(
                "Local recordings mode; skipped S3 upload and left files on disk"
            )
        return False
    if not wav_path.is_file() and not json_path.is_file():
        return True
    if wav_path.is_file() and not put_wav(
        wav_path, phone, source="twilio", call_sid=call_sid, name="twilio.wav", client=client
    ):
        return False
    if json_path.is_file() and not put_json_file(json_path, phone, call_sid, client=client):
        return False
    remove_local_call(directory, call_sid, json_path, wav_path)
    return True


# Eight tries: 1s, 2s, 4s, 8s, 16s, 32s, then 60s. The files stay on disk until one succeeds.
UPLOAD_ATTEMPTS = 8
UPLOAD_RETRY_BASE_S = 1.0
UPLOAD_RETRY_CAP_S = 60.0

_background: set[asyncio.Task] = set()


async def retry_upload(fn, args, kwargs, sleep=asyncio.sleep) -> bool:
    """Call fn until it succeeds. Backoff doubles and then stays at the cap."""
    delay = UPLOAD_RETRY_BASE_S
    for attempt in range(1, UPLOAD_ATTEMPTS + 1):
        try:
            result = await asyncio.to_thread(fn, *args, **kwargs)
        except Exception:
            logger.exception(f"Upload attempt {attempt} of {UPLOAD_ATTEMPTS} failed")
            result = False
        if result is not False:
            return True
        if storage_settings() is None or attempt == UPLOAD_ATTEMPTS:
            if storage_settings() is not None:
                logger.error(
                    f"Upload failed after {UPLOAD_ATTEMPTS} attempts; files kept on disk"
                )
            return False
        logger.info(
            f"Retrying upload in {delay:.0f}s (attempt {attempt} of {UPLOAD_ATTEMPTS})"
        )
        await sleep(delay)
        delay = min(delay * 2, UPLOAD_RETRY_CAP_S)
    return False


def schedule_upload(fn, *args, **kwargs) -> None:
    """Run an upload after the call has moved on. The disk file is already written."""
    task = asyncio.create_task(retry_upload(fn, args, kwargs))
    _background.add(task)
    task.add_done_callback(_background.discard)


def call_sid_from_storage_path(storage_path: str) -> str:
    key = (storage_path or "").strip().lstrip("/")
    if not key:
        return ""
    parts = key.split("/")
    if len(parts) >= 2 and parts[1].startswith("CA"):
        return parts[1]
    if key.endswith(".wav"):
        return Path(key).stem
    return ""


def resolve_local_recording(storage_path: str) -> Path | None:
    """Local Twilio WAV when KEEP_LOCAL_RECORDINGS / upload skipped (key is S3-style)."""
    from paths import RECORDINGS

    sid = call_sid_from_storage_path(storage_path)
    if not sid:
        return None
    path = RECORDINGS / f"{sid}.wav"
    return path if path.is_file() else None


def s3_recording_exists(storage_path: str) -> bool:
    settings = s3_playback_settings()
    if not settings or not storage_path:
        return False
    key = storage_path.lstrip("/")
    try:
        _client(settings).head_object(Bucket=settings["bucket"], Key=key)
        return True
    except Exception:
        return False


def presigned_recording_url(storage_path: str, expires_sec: int = 3600) -> str | None:
    """Presigned GET for RECORDING_S3_* (Supabase B / ltk project), not dashboard Postgres."""
    settings = s3_playback_settings()
    if not settings or not storage_path or not s3_recording_exists(storage_path):
        return None
    key = storage_path.lstrip("/")
    try:
        return _client(settings).generate_presigned_url(
            "get_object",
            Params={"Bucket": settings["bucket"], "Key": key},
            ExpiresIn=expires_sec,
        )
    except Exception as exc:
        logger.warning(f"S3 presign failed for {key}: {exc}")
        return None


def recording_playback_url(
    storage_path: str,
    public_base: str,
    expires_sec: int = 3600,
) -> str | None:
    """Local disk first (KEEP_LOCAL_RECORDINGS), then S3 when the object exists."""
    from urllib.parse import quote

    if public_base and resolve_local_recording(storage_path):
        base = public_base.rstrip("/")
        if not base.startswith("http"):
            base = f"https://{base}"
        return f"{base}/api/recordings/play?path={quote(storage_path.lstrip('/'), safe='/')}"
    return presigned_recording_url(storage_path, expires_sec)
