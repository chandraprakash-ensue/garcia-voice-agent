"""Call recordings upload under the caller's number, one folder per call."""

import asyncio
import os
import tempfile
from pathlib import Path

from recording_store import (
    development_mode,
    object_key,
    phone_folder,
    phone_for_call,
    put_wav,
    remember_phone,
    retry_upload,
    storage_settings,
    upload_finished_call,
)

_KEYS = (
    "RECORDING_S3_ENDPOINT",
    "RECORDING_S3_REGION",
    "RECORDING_S3_BUCKET",
    "RECORDING_S3_ACCESS_KEY",
    "RECORDING_S3_SECRET_KEY",
)


def _set_storage():
    for name in ("KEEP_LOCAL_RECORDINGS", "APP_ENV", "ENV"):
        os.environ.pop(name, None)
    os.environ["RECORDING_S3_ENDPOINT"] = "https://example.storage.supabase.co/storage/v1/s3"
    os.environ["RECORDING_S3_REGION"] = "ap-south-1"
    os.environ["RECORDING_S3_BUCKET"] = "call-recordings"
    os.environ["RECORDING_S3_ACCESS_KEY"] = "access"
    os.environ["RECORDING_S3_SECRET_KEY"] = "secret"


def test_number_becomes_the_folder():
    assert phone_folder("+91 98705-60334") == "919870560334"
    assert phone_folder("+919870560334") == "919870560334"
    assert phone_folder("") == "unknown"
    assert object_key("+919870560334", "call-20261113-181100.wav") == (
        "919870560334/call-20261113-181100.wav"
    )
    assert object_key("+919870560334", "twilio.wav", "CA" + "1" * 32) == (
        "919870560334/" + ("CA" + "1" * 32) + "/twilio.wav"
    )
    assert object_key("", "CA123.wav") == "unknown/CA123.wav"
    print("phone folder test passed")


def test_phone_is_remembered_for_the_later_twilio_file():
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        call_sid = "CA" + "1" * 32
        remember_phone(folder, call_sid, "+919870560334")
        assert phone_for_call(folder, call_sid) == "+919870560334"
        assert phone_for_call(folder, "CA" + "9" * 32) == ""
        assert not list(folder.glob("*.json"))
    print("remember phone test passed")


def test_missing_storage_keeps_the_file_local():
    saved = {k: os.environ.pop(k, None) for k in _KEYS}
    try:
        assert storage_settings() is None
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "call-20261113-181100.wav"
            path.write_bytes(b"RIFF-local")

            class _Client:
                def put_object(self, **kwargs):
                    raise AssertionError("storage is not configured")

            assert put_wav(path, "+919870560334", source="local", client=_Client()) is None
            assert path.read_bytes() == b"RIFF-local"
    finally:
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v
    print("unconfigured storage test passed")


def test_upload_uses_the_number_as_the_key():
    saved = {k: os.environ.get(k) for k in _KEYS}
    calls = []

    class _Client:
        def put_object(self, **kwargs):
            calls.append(kwargs)

    try:
        _set_storage()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "call-20261113-181100.wav"
            path.write_bytes(b"RIFF-local")
            key = put_wav(
                path,
                "+919870560334",
                source="local",
                call_sid="CA" + "2" * 32,
                client=_Client(),
            )
        assert key == "919870560334/" + ("CA" + "2" * 32) + "/call-20261113-181100.wav"
        assert calls == [{
            "Bucket": "call-recordings",
            "Key": key,
            "Body": b"RIFF-local",
            "ContentType": "audio/wav",
            "Metadata": {
                "phone": "+919870560334",
                "source": "local",
                "call_sid": "CA" + "2" * 32,
            },
        }]
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print("upload key test passed")


def test_successful_upload_removes_the_local_copies():
    saved = {k: os.environ.get(k) for k in _KEYS}

    class _Client:
        def put_object(self, **kwargs):
            pass

    try:
        _set_storage()
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            call_sid = "CA" + "8" * 32
            json_path = folder / "call-test.json"
            wav_path = folder / f"{call_sid}.wav"
            local_mix = folder / "call-test.wav"
            json_path.write_text("{}", encoding="utf-8")
            wav_path.write_bytes(b"RIFF-twilio")
            local_mix.write_bytes(b"RIFF-local")
            (folder / f"{call_sid}.phone").write_text("+919870560334", encoding="utf-8")
            assert upload_finished_call(
                folder, json_path, wav_path, "+919870560334", call_sid, client=_Client()
            )
            assert list(folder.iterdir()) == []
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print("remove after upload test passed")


def test_failed_upload_keeps_the_local_copies():
    saved = {k: os.environ.get(k) for k in _KEYS}

    class _Client:
        def put_object(self, **kwargs):
            if kwargs["ContentType"] == "application/json":
                raise RuntimeError("bucket rejected the json")

    try:
        _set_storage()
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            call_sid = "CA" + "7" * 32
            json_path = folder / "call-test.json"
            wav_path = folder / f"{call_sid}.wav"
            json_path.write_text("{}", encoding="utf-8")
            wav_path.write_bytes(b"RIFF-twilio")
            try:
                upload_finished_call(
                    folder, json_path, wav_path, "+919870560334", call_sid, client=_Client()
                )
            except RuntimeError:
                pass
            else:
                raise AssertionError("json upload should fail")
            assert json_path.read_text(encoding="utf-8") == "{}"
            assert wav_path.read_bytes() == b"RIFF-twilio"
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print("failed upload keeps files test passed")


def test_development_mode_skips_upload_and_keeps_files():
    saved = {k: os.environ.get(k) for k in _KEYS}
    saved_flags = {
        name: os.environ.get(name) for name in ("KEEP_LOCAL_RECORDINGS", "APP_ENV", "ENV")
    }

    class _Client:
        def put_object(self, **kwargs):
            raise AssertionError("development mode must not upload")

    def _clear_flags() -> None:
        for name in ("KEEP_LOCAL_RECORDINGS", "APP_ENV", "ENV"):
            os.environ.pop(name, None)

    try:
        _set_storage()
        _clear_flags()
        os.environ["KEEP_LOCAL_RECORDINGS"] = "true"
        assert development_mode() is True
        assert storage_settings() is None
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            call_sid = "CA" + "4" * 32
            json_path = folder / "call-test.json"
            wav_path = folder / f"{call_sid}.wav"
            local_mix = folder / "call-test.wav"
            json_path.write_text("{}", encoding="utf-8")
            wav_path.write_bytes(b"RIFF-twilio")
            local_mix.write_bytes(b"RIFF-local")
            assert upload_finished_call(
                folder, json_path, wav_path, "+919870560334", call_sid, client=_Client()
            ) is False
            assert put_wav(
                wav_path, "+919870560334", source="twilio", call_sid=call_sid, client=_Client()
            ) is None
            assert json_path.read_text(encoding="utf-8") == "{}"
            assert wav_path.read_bytes() == b"RIFF-twilio"
            assert local_mix.read_bytes() == b"RIFF-local"
        _clear_flags()
        os.environ["APP_ENV"] = "development"
        assert development_mode() is True
        _clear_flags()
        os.environ["ENV"] = "development"
        assert development_mode() is True
        _clear_flags()
        os.environ["KEEP_LOCAL_RECORDINGS"] = "false"
        os.environ["ENV"] = "development"
        assert development_mode() is False
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for name, value in saved_flags.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    print("development mode keeps local recordings")


def test_upload_retries_with_exponential_backoff():
    saved = {k: os.environ.get(k) for k in _KEYS}
    for name in ("KEEP_LOCAL_RECORDINGS", "APP_ENV", "ENV"):
        os.environ.pop(name, None)
    os.environ["RECORDING_S3_ENDPOINT"] = "https://example.storage.supabase.co/storage/v1/s3"
    os.environ["RECORDING_S3_REGION"] = "ap-south-1"
    os.environ["RECORDING_S3_BUCKET"] = "call-recordings"
    os.environ["RECORDING_S3_ACCESS_KEY"] = "access"
    os.environ["RECORDING_S3_SECRET_KEY"] = "secret"
    attempts = {"n": 0}
    slept = []

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("bucket down")
        return True

    async def fake_sleep(seconds):
        slept.append(seconds)

    try:
        ok = asyncio.run(retry_upload(flaky, (), {}, sleep=fake_sleep))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    assert ok is True
    assert attempts["n"] == 3
    assert slept == [1.0, 2.0]
    print("exponential retry test passed: waits 1s then 2s, third attempt succeeds")


if __name__ == "__main__":
    test_number_becomes_the_folder()
    test_phone_is_remembered_for_the_later_twilio_file()
    test_missing_storage_keeps_the_file_local()
    test_upload_uses_the_number_as_the_key()
    test_successful_upload_removes_the_local_copies()
    test_failed_upload_keeps_the_local_copies()
    test_development_mode_skips_upload_and_keeps_files()
    test_upload_retries_with_exponential_backoff()
