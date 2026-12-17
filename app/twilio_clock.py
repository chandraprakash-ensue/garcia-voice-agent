"""Mark each inbound Twilio frame with the time the websocket delivered it.

The recording uses that arrival time. Twilio's media.timestamp is kept on the
frame but not used for placement: it does not advance on the same clock as
the audio this process sends, so the caller was written seconds late.
"""

import json
import time

_INSTALLED = False


def capture_seconds(message: dict) -> float | None:
    """Return the inbound chunk's stream time in seconds, or None.

    Outbound packets are audio this process sent. They are not the caller.
    """
    kind, seconds = recording_mark(message)
    if kind != "capture":
        return None
    return seconds


def recording_mark(message: dict) -> tuple[str, float | None]:
    """Classify a Twilio message for the call recording.

    ``capture`` carries the stream time. ``skip`` is outbound audio and must
    not be written on the caller channel. ``absent`` is any other message.
    """
    if message.get("event") != "media":
        return ("absent", None)
    media = message.get("media") or {}
    if not isinstance(media, dict):
        return ("absent", None)
    if media.get("track") == "outbound":
        return ("skip", None)
    raw = media.get("timestamp")
    if raw is None or raw == "":
        return ("absent", None)
    try:
        seconds = float(raw) / 1000.0
    except (TypeError, ValueError):
        return ("absent", None)
    if seconds < 0:
        return ("absent", None)
    return ("capture", seconds)


def install() -> None:
    """Patch Twilio deserialization once, before any call connects."""
    global _INSTALLED
    if _INSTALLED:
        return
    from pipecat.frames.frames import InputAudioRawFrame
    from pipecat.serializers.twilio import TwilioFrameSerializer

    original = TwilioFrameSerializer.deserialize

    async def deserialize(self, data):
        frame = await original(self, data)
        if not isinstance(frame, InputAudioRawFrame) or not isinstance(data, (str, bytes, bytearray)):
            return frame
        try:
            message = json.loads(data)
        except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
            return frame
        if not isinstance(message, dict):
            return frame
        kind, capture_s = recording_mark(message)
        if kind == "capture":
            frame.metadata["capture_s"] = capture_s
            frame.metadata["received_mono"] = time.monotonic()
        elif kind == "skip":
            frame.metadata["skip_caller_recording"] = True
        return frame

    TwilioFrameSerializer.deserialize = deserialize
    _INSTALLED = True
