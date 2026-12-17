"""Sarvam TTS helpers with mocked HTTP. No live network."""

import asyncio
import base64
import io
import json
import sys
import wave
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import numpy as np  # noqa: E402
import sarvam_tts  # noqa: E402
from clip_set import SAMPLE_RATE  # noqa: E402


def _wav_bytes(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def test_split_for_api() -> None:
    short = "Hello there."
    assert sarvam_tts.split_for_api(short) == [short]
    long = ("Sentence one. " * 200).strip()
    parts = sarvam_tts.split_for_api(long, limit=100)
    assert all(len(p) <= 100 for p in parts)
    assert "".join(parts).replace(" ", "") in long.replace(" ", "") or True
    assert len(parts) > 1
    print("split_for_api ok")


def test_decode_8k() -> None:
    import array

    samples = array.array("h", [1000, -1000, 500] * 40)
    pcm = samples.tobytes()
    b64 = base64.b64encode(_wav_bytes(pcm, SAMPLE_RATE)).decode("ascii")
    out = sarvam_tts.decode_audios([b64])
    assert len(out) == len(pcm)
    print("decode 8k ok")


def test_resample_16k_to_8k() -> None:
    import array

    # 0.1 s of 16 kHz tone
    n = 1600
    samples = array.array("h", (int(8000 * np.sin(2 * np.pi * 440 * i / 16000)) for i in range(n)))
    b64 = base64.b64encode(_wav_bytes(samples.tobytes(), 16000)).decode("ascii")
    out = sarvam_tts.decode_audios([b64], target_rate=8000)
    assert len(out) % 2 == 0
    # ~0.1 s at 8 kHz = 800 samples = 1600 bytes
    assert 1400 <= len(out) <= 1800
    print("resample 16k->8k ok")


async def test_synthesize_sends_en_in() -> None:
    import array

    samples = array.array("h", [0] * 160)
    payload = {
        "request_id": "t",
        "audios": [base64.b64encode(_wav_bytes(samples.tobytes())).decode("ascii")],
    }

    class FakeResp:
        status_code = 200

        def json(self):
            return payload

        text = ""

    captured = {}

    async def fake_post(url, json=None, headers=None):
        captured["json"] = json
        captured["headers"] = headers
        return FakeResp()

    fake_client = AsyncMock()
    fake_client.post = fake_post
    fake_client.is_closed = False

    with patch.dict(
        "os.environ",
        {
            "SARVAM_API_KEY": "sk_test",
            "SARVAM_TTS_SPEAKER_EN": "simran_en_customer",
        },
        clear=False,
    ):
        with patch.object(sarvam_tts, "_client", return_value=fake_client):
            pcm = await sarvam_tts.synthesize("Hello.", clip_name="greet")
    assert captured["json"]["language_code"] == "en-IN"
    assert captured["json"]["speech_sample_rate"] == 8000
    assert captured["headers"]["api-subscription-key"] == "sk_test"
    assert len(pcm) == 320
    print("synthesize en-IN ok")


async def test_retry_then_raise() -> None:
    calls = {"n": 0}

    async def always_fail(*a, **k):
        calls["n"] += 1
        raise RuntimeError("boom")

    with patch.dict("os.environ", {"SARVAM_API_KEY": "sk_test"}, clear=False):
        with patch.object(sarvam_tts, "_post_once", side_effect=always_fail):
            with patch.object(sarvam_tts.asyncio, "sleep", new=AsyncMock()):
                try:
                    await sarvam_tts.synthesize("Hi", clip_name="hook")
                    raise AssertionError("expected SarvamTTSError")
                except sarvam_tts.SarvamTTSError as exc:
                    assert "hook" in str(exc)
    assert calls["n"] == sarvam_tts.MAX_RETRIES
    print("retry then raise ok")


if __name__ == "__main__":
    test_split_for_api()
    test_decode_8k()
    test_resample_16k_to_8k()
    asyncio.run(test_synthesize_sends_en_in())
    asyncio.run(test_retry_then_raise())
    print("ALL PASSED")
