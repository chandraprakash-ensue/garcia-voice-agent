"""Each stage and each transcript line carries a timestamp."""

import json
import sys
import tempfile
import time
import types
from pathlib import Path

loguru = types.ModuleType("loguru")
loguru.logger = types.SimpleNamespace(
    info=lambda *a, **k: None,
    warning=lambda *a, **k: None,
    exception=lambda *a, **k: None,
)
sys.modules.setdefault("loguru", loguru)

from call_log import CallLog, note_process  # noqa: E402
from call_timing import ConnectClock  # noqa: E402
from twilio_recording import (  # noqa: E402
    attach_remote_recording,
    recording_started_iso,
)


def test_transcript_and_events_are_stamped():
    note_process("silero_vad_ms", 111)
    log = CallLog()
    clock = ConnectClock(log)
    first = clock.mark("bot entered; Twilio start already parsed")
    time.sleep(0.02)
    spoken = log.say("user", "okay", "script", intent="YES_WEAK")
    clock.mark("yes detected")
    log.event("silence", "step 1")
    time.sleep(0.02)
    clip = log.say("assistant", "intro", "clip", language="en")
    doc = log.document(
        call_sid="CA1",
        user_phone_number="+919870560334",
        recording=None,
        twilio_send={"chunks": 1, "late_writes": 0, "late_total_ms": 0, "worst_ms": 0, "clears": 0, "by_clip_ms": {}},
    )

    assert doc["process"]["silero_vad_ms"] == 111
    assert "events" not in doc
    assert doc["initialization"][0]["event"] == "bot_entered"
    assert doc["initialization"][0]["message"] == "Twilio start already parsed"
    assert doc["initialization"][0]["t_ms"] == int(round(first))
    assert doc["call"]["events"][0]["event"] == "yes_detected"
    assert doc["call"]["events"][1] == {
        "t_ms": doc["call"]["events"][1]["t_ms"],
        "at": doc["call"]["events"][1]["at"],
        "event": "silence",
        "message": "step 1",
    }
    assert doc["call"]["twilio_send"]["chunks"] == 1
    assert spoken["t_ms"] >= doc["initialization"][0]["t_ms"]
    assert clip["t_ms"] >= spoken["t_ms"]
    assert doc["transcript"][0]["text"] == "okay"
    assert doc["transcript"][0]["intent"] == "YES_WEAK"
    assert doc["transcript"][1]["source"] == "clip"
    print(
        f"call log: bot entered {doc['initialization'][0]['t_ms']} ms, "
        f"okay {spoken['t_ms']} ms, intro {clip['t_ms']} ms"
    )
    print("call log timestamp test passed")


def test_recording_start_lands_on_the_json():
    assert recording_started_iso("Fri, 13 Nov 2026 07:06:20 +0000") == "2026-11-13T07:06:20+00:00"
    assert recording_started_iso("") == ""
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        call_sid = "CA" + "5" * 32
        record = {"call_sid": call_sid, "transcript": [{"t_ms": 10, "text": "yes"}]}
        path = folder / "call-test.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        key = f"919870560334/{call_sid}/twilio.wav"
        saved = attach_remote_recording(folder, call_sid, key, "2026-11-13T07:06:20+00:00")
        assert saved == path
        updated = json.loads(path.read_text(encoding="utf-8"))
        assert updated["recording"] == key
        assert updated["recording_started_at"] == "2026-11-13T07:06:20+00:00"
        assert updated["transcript"][0]["t_ms"] == 10
    print("recording start test passed")


if __name__ == "__main__":
    test_transcript_and_events_are_stamped()
    test_recording_start_lands_on_the_json()
