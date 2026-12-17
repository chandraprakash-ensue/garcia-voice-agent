"""Twilio's own recording is accepted only from this account and filed with the call."""

import asyncio
import json
import os
import sys
import tempfile
import types
import urllib.parse
from pathlib import Path

loguru = types.ModuleType("loguru")


class _Logger:
    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def exception(self, *args, **kwargs):
        pass


loguru.logger = _Logger()
sys.modules.setdefault("loguru", loguru)

from place_call import twiml_for  # noqa: E402
from twilio_recording import (  # noqa: E402
    link_pending,
    recording_url_ok,
    request_signature,
    signature_matches,
    store_recording,
)

ACCOUNT = "AC" + "a" * 32
RECORDING = "RE" + "b" * 32
URL = f"https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Recordings/{RECORDING}"


def test_signature_matches_twilios_example():
    # Twilio's published vector: https://www.twilio.com/docs/usage/security
    token = "12345"
    uri = "https://mycompany.com/myapp.php?foo=1&bar=2"
    params = {
        "CallSid": "CA1234567890ABCDE",
        "Caller": "+14158675309",
        "Digits": "1234",
        "From": "+14158675309",
        "To": "+18005551212",
    }
    signature = request_signature(uri, params, token)
    assert signature == "RSOYDt4T1cUTdK1PDd93/VVr8B8="
    assert signature_matches(uri, params, signature, token)
    assert not signature_matches(uri, params, signature, "other")
    print("signature test passed")


def test_recording_url_is_this_account_only():
    assert recording_url_ok(URL, ACCOUNT)
    assert not recording_url_ok(URL, "AC" + "c" * 32)
    assert not recording_url_ok("https://example.com/recording.wav", ACCOUNT)
    assert not recording_url_ok(URL + ".wav", ACCOUNT)
    print("recording url test passed")


def test_twiml_starts_a_dual_recording():
    xml = twiml_for("tunnel.example.com", "+919870560334")
    assert 'channels="dual"' in xml
    assert 'trim="do-not-trim"' in xml
    assert 'recordingStatusCallback="https://tunnel.example.com/twilio/recording"' in xml
    assert 'url="wss://tunnel.example.com/ws"' in xml
    assert xml.index("<Start>") < xml.index("<Connect>")
    print("twiml test passed")


def test_recording_attaches_to_the_call_record():
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        call_sid = "CA" + "1" * 32
        record_path = folder / "call-test.json"
        record_path.write_text(json.dumps({"call_sid": call_sid, "twilio_recording": None}), encoding="utf-8")

        saved = store_recording(folder, call_sid, b"RIFF-call")
        assert saved.name == f"{call_sid}.wav"
        assert saved.read_bytes() == b"RIFF-call"
        assert json.loads(record_path.read_text(encoding="utf-8"))["twilio_recording"] == saved.name

        # Arrived before the call record: linked when the record is written.
        other = "CA" + "3" * 32
        store_recording(folder, other, b"RIFF-late")
        late = folder / "call-late.json"
        late.write_text(json.dumps({"call_sid": other}), encoding="utf-8")
        assert link_pending(folder, "call-late", other) == f"{other}.wav"
        assert json.loads(late.read_text(encoding="utf-8"))["twilio_recording"] == f"{other}.wav"
        assert link_pending(folder, "call-late", "CA" + "9" * 32) is None
    print("attach test passed")


def _post_form(app, path: str, body: bytes) -> tuple[int, bytes]:
    """Drive the ASGI app directly; no HTTP client needed."""
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
        "scheme": "https", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "server": ("tunnel.example.com", 443), "client": ("127.0.0.1", 1),
        "headers": [
            (b"host", b"tunnel.example.com"),
            (b"content-type", b"application/x-www-form-urlencoded"),
            (b"content-length", str(len(body)).encode()),
        ],
    }
    sent = {"done": False}
    status, chunks = [0], []

    async def receive():
        if not sent["done"]:
            sent["done"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            status[0] = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return status[0], b"".join(chunks)


def test_route_accepts_twilio_form_post():
    try:
        from fastapi import FastAPI
    except ImportError:
        print("route test skipped: fastapi is only in the container")
        return
    import twilio_recording

    call_sid = "CA" + "4" * 32
    form = {
        "AccountSid": ACCOUNT,
        "CallSid": call_sid,
        "RecordingSid": RECORDING,
        "RecordingUrl": URL,
        "RecordingStatus": "completed",
        "RecordingDuration": "83",
        "RecordingChannels": "2",
        "RecordingSource": "StartCallRecordingTwiML",
        "RecordingStartTime": "Fri, 13 Nov 2026 07:06:20 +0000",
        "RecordingTrack": "both",
        "ErrorCode": "0",
    }
    body = urllib.parse.urlencode(form).encode()

    async def fake_download(url, account, token):
        assert url == URL and account == ACCOUNT
        return b"RIFF-fake-wav"

    uploaded = {}

    async def fake_upload(path, phone, *, source, call_sid="", client=None, name=""):
        uploaded["phone"] = phone
        uploaded["source"] = source
        uploaded["call_sid"] = call_sid
        uploaded["name"] = name or path.name
        return f"{phone}/{path.name}"

    original = twilio_recording.download_wav
    original_upload = twilio_recording.upload_wav
    old_env = {k: os.environ.get(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN")}
    os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"] = ACCOUNT, "token"
    twilio_recording.download_wav = fake_download
    twilio_recording.upload_wav = fake_upload
    try:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / f"{call_sid}.phone").write_text("+919870560334", encoding="utf-8")
            app = FastAPI()
            twilio_recording.register_route(app, Path(d))
            status, text = _post_form(app, "/twilio/recording", body)
            assert status == 200, (status, text)
            assert (Path(d) / f"{call_sid}.wav").read_bytes() == b"RIFF-fake-wav"
            assert uploaded == {
                "phone": "+919870560334",
                "source": "twilio",
                "call_sid": call_sid,
                "name": "twilio.wav",
            }
            # Optional fields missing, not completed: still 200, nothing saved.
            status, _ = _post_form(app, "/twilio/recording", urllib.parse.urlencode(
                {"AccountSid": ACCOUNT, "CallSid": call_sid, "RecordingStatus": "in-progress"}).encode())
            assert status == 200
            # Another account is refused.
            status, _ = _post_form(app, "/twilio/recording", urllib.parse.urlencode(
                {**form, "AccountSid": "AC" + "c" * 32}).encode())
            assert status == 403
    finally:
        twilio_recording.download_wav = original
        twilio_recording.upload_wav = original_upload
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    print("route test passed")


if __name__ == "__main__":
    test_signature_matches_twilios_example()
    test_recording_url_is_this_account_only()
    test_twiml_starts_a_dual_recording()
    test_recording_attaches_to_the_call_record()
    test_route_accepts_twilio_form_post()
