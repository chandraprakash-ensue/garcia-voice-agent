"""ElevenLabs clip TTS request shape. No live API call."""

import array
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import asyncio

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import elevenlabs_tts  # noqa: E402
from clip_set import SAMPLE_RATE  # noqa: E402


def _pcm(n: int = 160) -> bytes:
    return array.array("h", [1000] * n).tobytes()


def test_voice_id_fallback() -> None:
    with patch.dict(
        "os.environ",
        {"ELEVENLABS_TTS_VOICE_ID": "", "ELEVENLABS_VOICE_ID": "voice_fallback"},
        clear=False,
    ):
        assert elevenlabs_tts.voice_id() == "voice_fallback"
        cfg = elevenlabs_tts.settings()
        assert cfg["voice_id"] == "voice_fallback"
        assert cfg["model"] == "eleven_multilingual_v2"
    with patch.dict(
        "os.environ",
        {"ELEVENLABS_TTS_VOICE_ID": "voice_specific", "ELEVENLABS_VOICE_ID": "voice_fallback"},
        clear=False,
    ):
        assert elevenlabs_tts.voice_id() == "voice_specific"
    print("voice id fallback ok")


def test_synthesize_pcm_8000() -> None:
    pcm = _pcm()
    captured = {}

    class FakeResp:
        status_code = 200
        content = pcm

    async def fake_post(path, params=None, json=None, headers=None):
        captured["path"] = path
        captured["params"] = params
        captured["json"] = json
        captured["headers"] = headers
        return FakeResp()

    fake_client = AsyncMock()
    fake_client.post = fake_post
    fake_client.is_closed = False

    async def run():
        with patch.dict(
            "os.environ",
            {
                "ELEVENLABS_API_KEY": "xi_test",
                "ELEVENLABS_TTS_VOICE_ID": "voice_123",
                "ELEVENLABS_TTS_MODEL": "eleven_multilingual_v2",
            },
            clear=False,
        ):
            with patch.object(elevenlabs_tts, "_client", return_value=fake_client):
                return await elevenlabs_tts.synthesize("Hello there.", clip_name="greet")

    out = asyncio.run(run())
    assert captured["params"]["output_format"] == "pcm_8000"
    assert captured["path"] == "/v1/text-to-speech/voice_123"
    assert captured["json"]["model_id"] == "eleven_multilingual_v2"
    assert captured["json"]["text"] == "Hello there."
    assert captured["headers"]["xi-api-key"] == "xi_test"
    assert out == pcm
    assert len(out) % 2 == 0
    assert SAMPLE_RATE == 8000
    print("elevenlabs synthesize ok")


if __name__ == "__main__":
    test_voice_id_fallback()
    test_synthesize_pcm_8000()
