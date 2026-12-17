"""Opening TTS/STT provider switches. No network."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import speech_config  # noqa: E402


def test_defaults_and_rejection() -> None:
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("SCRIPT_TTS_PROVIDER", None)
        os.environ.pop("SCRIPT_STT_PROVIDER", None)
        assert speech_config.script_tts_provider() == "sarvam"
        assert speech_config.script_stt_provider() == "sarvam"
    with patch.dict(os.environ, {"SCRIPT_TTS_PROVIDER": "ElevenLabs", "SCRIPT_STT_PROVIDER": "groq"}):
        assert speech_config.script_tts_provider() == "elevenlabs"
        assert speech_config.script_stt_provider() == "groq"
    with patch.dict(os.environ, {"SCRIPT_STT_PROVIDER": "whisper"}):
        try:
            speech_config.script_stt_provider()
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "SCRIPT_STT_PROVIDER" in str(exc)
    print("speech config ok")


def test_elevenlabs_tts_requirement() -> None:
    missing = speech_config.missing_tts_requirement(
        "elevenlabs", {"api_key": "k", "voice_id": ""}
    )
    assert missing and "VOICE_ID" in missing
    assert speech_config.missing_tts_requirement(
        "elevenlabs", {"api_key": "k", "voice_id": "voice"}
    ) is None
    assert speech_config.missing_tts_requirement("sarvam", {"api_key": ""})
    print("tts requirement ok")


if __name__ == "__main__":
    test_defaults_and_rejection()
    test_elevenlabs_tts_requirement()
