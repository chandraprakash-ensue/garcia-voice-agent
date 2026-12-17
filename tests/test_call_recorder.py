"""The call recording lines up both sides and does not squash a burst."""

import asyncio
import sys
import types
import wave
from pathlib import Path

# Stand-ins so this runs without the container's packages. The recorder only
# needs these when a frame processor or a log line is constructed.
loguru = types.ModuleType("loguru")


class _Logger:
    def info(self, *args, **kwargs):
        pass

    def exception(self, *args, **kwargs):
        pass


loguru.logger = _Logger()
sys.modules.setdefault("loguru", loguru)
frames = types.ModuleType("pipecat.frames.frames")


class TTSAudioRawFrame:
    pass


frames.TTSAudioRawFrame = TTSAudioRawFrame
frames.Frame = object
fp = types.ModuleType("pipecat.processors.frame_processor")


class FrameDirection:
    DOWNSTREAM = "down"


class FrameProcessor:
    def __init__(self, **kwargs):
        pass

    async def process_frame(self, frame, direction):
        pass

    async def push_frame(self, frame, direction=None):
        pass


fp.FrameDirection = FrameDirection
fp.FrameProcessor = FrameProcessor
for name, mod in {
    "pipecat": types.ModuleType("pipecat"),
    "pipecat.frames": types.ModuleType("pipecat.frames"),
    "pipecat.frames.frames": frames,
    "pipecat.processors": types.ModuleType("pipecat.processors"),
    "pipecat.processors.frame_processor": fp,
}.items():
    sys.modules.setdefault(name, mod)

from call_recorder import RATE, WIDTH, CallRecorder, _to_16k  # noqa: E402
from twilio_clock import capture_seconds  # noqa: E402

RECORDINGS = Path(__file__).resolve().parent.parent / "recordings"


def tone(seconds: float, value: int = 1000) -> bytes:
    count = int(RATE * seconds)
    return (value.to_bytes(2, "little", signed=True)) * count


def channels(path: Path):
    with wave.open(str(path), "rb") as handle:
        assert handle.getnchannels() == 2
        assert handle.getframerate() == RATE
        assert handle.getsampwidth() == 2
        raw = handle.readframes(handle.getnframes())
    left = b"".join(raw[i : i + 2] for i in range(0, len(raw), 4))
    right = b"".join(raw[i + 2 : i + 4] for i in range(0, len(raw), 4))
    return left, right


def first_nonzero_sample(pcm: bytes) -> int | None:
    for i in range(0, len(pcm), WIDTH):
        if pcm[i : i + WIDTH] != b"\x00\x00":
            return i // WIDTH
    return None


def test_stereo_alignment_and_burst():
    folder = RECORDINGS

    async def run():
        recorder = CallRecorder(folder)
        await recorder.add_caller(tone(0.2, 1000), RATE)
        # Two bot chunks "arrive" together. They must play one after another.
        await recorder.add_bot(tone(0.2, 2000), RATE)
        await recorder.add_bot(tone(0.2, 3000), RATE)
        first = await recorder.save()
        second = await recorder.save()
        return first, second

    path, again = asyncio.run(run())
    assert again is None
    left, right = channels(path)
    assert left.count(b"\xe8\x03") > 1000  # 1000 as int16 little-endian
    # 0.4 s of bot audio, not 0.2 s squeezed into one burst.
    assert len(right) >= int(RATE * 0.35) * 2
    path.unlink()
    print("call recorder test passed")


def test_barge_in_overlap_not_serialized():
    """Caller speech mid-clip must land on the same timeline as the bot, not after it."""

    async def run():
        recorder = CallRecorder(RECORDINGS)
        t0 = 1000.0
        # Bot speaks for 1.0s in 0.2s chunks (emit-time stamps).
        for i in range(5):
            await recorder.add_bot_at(tone(0.2, 2000), RATE, t0 + i * 0.2)
        # Caller interrupts at 0.35s into the clip (ends at 0.45s).
        await recorder.add_caller(tone(0.1, 1000), RATE, end_at=t0 + 0.45)
        await recorder.drop_unplayed()  # no-op if bot_end already in the past vs wall clock
        return await recorder.save()

    path = asyncio.run(run())
    left, right = channels(path)
    left_start = first_nonzero_sample(left)
    assert left_start is not None
    # Interrupt at ~0.35s: allow ±80ms for sample rounding.
    assert abs(left_start / RATE - 0.35) < 0.08, left_start / RATE
    # Bot must still be present at that same region (overlap), not silent.
    bot_at_interrupt = right[left_start * WIDTH : (left_start + int(0.05 * RATE)) * WIDTH]
    assert any(bot_at_interrupt[i : i + WIDTH] != b"\x00\x00" for i in range(0, len(bot_at_interrupt), WIDTH))
    path.unlink()
    print("barge-in overlap test passed")


def test_late_contiguous_mic_stays_on_capture_clock():
    """A mic chunk stuck in the pipeline must not be written at the late receive time."""

    async def run():
        recorder = CallRecorder(RECORDINGS)
        t0 = 5000.0
        samples = int(RATE * 0.02)
        await recorder.add_caller(tone(0.02, 1000), RATE, end_at=t0 + 0.02, pts=0)
        # Same capture stream (pts advanced one frame) but the pipeline delivers
        # it two seconds late. It has to stay at 0.02s, next to the bot word
        # that was actually playing, not at t=2s.
        await recorder.add_bot_at(tone(0.02, 2000), RATE, t0 + 0.02)
        await recorder.add_caller(tone(0.02, 1500), RATE, end_at=t0 + 2.0, pts=samples)
        return await recorder.save()

    path = asyncio.run(run())
    left, right = channels(path)
    marker = (1500).to_bytes(2, "little", signed=True)
    idx = left.find(marker)
    assert idx >= 0
    start_s = (idx // WIDTH) / RATE
    assert abs(start_s - 0.02) < 0.01, start_s
    # Bot playout at the same moment overlaps that mic chunk.
    bot = right[idx : idx + int(RATE * 0.02) * WIDTH]
    assert any(bot[i : i + WIDTH] != b"\x00\x00" for i in range(0, len(bot), WIDTH))
    path.unlink()
    print("late contiguous mic test passed")


def test_caller_jitter_does_not_drift_late():
    """Slightly early mic chunks must overwrite in place, not queue the caller later."""

    async def run():
        recorder = CallRecorder(RECORDINGS)
        t0 = 2000.0
        # Continuous mic with 10ms early jitter each frame — old queue logic
        # would accumulate ~0.1s of delay over 10 frames.
        for i in range(10):
            end_at = t0 + (i + 1) * 0.02
            await recorder.add_caller(tone(0.02, 1000), RATE, end_at=end_at - 0.01)
        # Final speech ending at t0+0.5 must still land near 0.48 start, not ~0.58+.
        await recorder.add_caller(tone(0.05, 1500), RATE, end_at=t0 + 0.5)
        return await recorder.save()

    path = asyncio.run(run())
    left, _ = channels(path)
    # Find the 1500 tone (0xDC 0x05 little-endian)
    marker = (1500).to_bytes(2, "little", signed=True)
    idx = left.find(marker)
    assert idx >= 0
    start_s = (idx // WIDTH) / RATE
    assert abs(start_s - 0.45) < 0.05, start_s
    path.unlink()
    print("caller jitter test passed")


def test_twilio_timestamp_parse():
    assert capture_seconds(
        {"event": "media", "media": {"track": "inbound", "timestamp": "350"}}
    ) == 0.35
    assert capture_seconds(
        {"event": "media", "media": {"track": "outbound", "timestamp": "350"}}
    ) is None
    assert capture_seconds({"event": "start"}) is None
    assert capture_seconds({"event": "media", "media": {"timestamp": "nope"}}) is None
    print("twilio timestamp parse test passed")


def test_twilio_arrival_time_ignores_media_timestamp():
    """The caller's words stay next to the clip, not at Twilio's media.timestamp."""

    async def run():
        recorder = CallRecorder(RECORDINGS)
        recorder.use_twilio_clock()
        # Intro is sent at monotonic 10000 and lasts 0.5s.
        await recorder.add_bot_at(tone(0.5, 2000), RATE, 10_000.0)
        # The packet arrived at 10000.80. Twilio's timestamp says 5.0s and must
        # not move the word there. The chunk ends at arrival, so it starts at 10000.70.
        await recorder.add_caller(
            tone(0.10, 1500), RATE, capture_s=5.0, received_mono=10_000.80
        )
        # The next packet arrives 5 ms later. It continues the caller, instead
        # of being written on top of the word or at the media timestamp.
        await recorder.add_caller(
            tone(0.02, 1000), RATE, capture_s=9.0, received_mono=10_000.85
        )
        # The reply clip is sent at 10001.20, after that word arrived.
        await recorder.add_bot_at(tone(0.20, 3000), RATE, 10_001.20)
        return await recorder.save()

    path = asyncio.run(run())
    left, right = channels(path)
    yes = (1500).to_bytes(2, "little", signed=True)
    idx = left.find(yes)
    assert idx >= 0
    start_s = (idx // WIDTH) / RATE
    assert abs(start_s - 0.70) < 0.02, start_s
    nxt = (1000).to_bytes(2, "little", signed=True)
    nxt_at = left.find(nxt)
    assert nxt_at >= 0
    # Arrived at 10000.85 for 0.02s, so it starts at 0.83.
    assert abs((nxt_at // WIDTH) / RATE - 0.83) < 0.02
    reply = (3000).to_bytes(2, "little", signed=True)
    reply_at = right.find(reply)
    assert reply_at >= 0
    assert abs((reply_at // WIDTH) / RATE - 1.20) < 0.02
    # The word finishes before the reply starts.
    assert start_s + 0.10 < (reply_at // WIDTH) / RATE
    path.unlink()
    print("twilio arrival clock test passed")


def test_twilio_fast_send_plays_at_real_time():
    """Pipecat writes Twilio audio at 2x real time. The clip must keep its length."""

    async def run():
        recorder = CallRecorder(RECORDINGS)
        recorder.use_twilio_clock()
        # Ten 0.2s chunks, each written 0.1s after the previous one.
        for i in range(10):
            await recorder.add_bot_at(tone(0.2, 1000 + i * 100), RATE, 2_000.0 + i * 0.1)
        return await recorder.save()

    path = asyncio.run(run())
    _, right = channels(path)
    assert abs(len(right) / WIDTH / RATE - 2.0) < 0.02
    for i in range(10):
        value = (1000 + i * 100).to_bytes(2, "little", signed=True)
        at = right.find(value * 4)
        assert at >= 0, i
        assert abs((at // WIDTH) / RATE - i * 0.2) < 0.02, (i, at // WIDTH / RATE)
    path.unlink()
    print("twilio real-time playout test passed")


def test_twilio_burst_does_not_push_caller_late():
    """Packets that arrive together end at that arrival. They must not shove the next word late."""

    async def run():
        recorder = CallRecorder(RECORDINGS)
        recorder.use_twilio_clock()
        await recorder.add_bot_at(tone(0.5, 2000), RATE, 8_000.0)
        for i in range(5):
            await recorder.add_caller(
                tone(0.02, 1500),
                RATE,
                capture_s=1.0,
                received_mono=8_000.20 + i * 0.001,
            )
        await recorder.add_caller(
            tone(0.02, 1000), RATE, capture_s=2.0, received_mono=8_000.24
        )
        return await recorder.save()

    path = asyncio.run(run())
    left, _ = channels(path)
    nxt = (1000).to_bytes(2, "little", signed=True)
    at = left.find(nxt)
    assert at >= 0
    start_s = (at // WIDTH) / RATE
    # Arrival 0.24s minus the 20 ms packet. The old append path put this near 0.30s.
    assert start_s < 0.27, start_s
    assert abs(start_s - 0.22) < 0.03, start_s
    path.unlink()
    print("twilio burst test passed")


def test_phone_audio_keeps_source_samples():
    """8 kHz audio is repeated up to 16 kHz, not filtered chunk by chunk."""
    src = (1000).to_bytes(2, "little", signed=True) * 4
    out = _to_16k(src, 8000)
    assert len(out) == len(src) * 2
    assert out[0:4] == src[0:2] * 2
    assert _to_16k(src, RATE) == src
    print("phone upsample test passed")


def test_twilio_8k_call_is_upsampled_once_at_save():
    """Same placement as the 2x repeat, without the mirror image above 4 kHz."""
    try:
        import numpy as np
        from scipy import signal
    except ImportError:
        print("twilio save upsample test skipped: numpy is only in the container")
        return
    import call_recorder as recorder_module

    t = np.arange(int(8000 * 0.6)) / 8000
    speechy = (6000 * (np.sin(2 * np.pi * 700 * t) + 0.5 * np.sin(2 * np.pi * 2900 * t))).astype(np.int16)
    chunks = [speechy[i:i + 160].tobytes() for i in range(0, len(speechy), 160)]

    async def run(smooth):
        recorder = CallRecorder(RECORDINGS)
        recorder.use_twilio_clock()
        original = recorder_module._smooth_phone
        if not smooth:
            recorder_module._smooth_phone = lambda pcm: pcm
        try:
            for i, chunk in enumerate(chunks):
                await recorder.add_bot_at(chunk, 8000, 3_000.0 + 0.3 + i * 0.02)
            await recorder.add_caller(chunks[0] * 5, 8000, received_mono=3_000.0 + 0.2)
            return await recorder.save()
        finally:
            recorder_module._smooth_phone = original

    def measure(path):
        left, right = channels(path)
        path.unlink()
        bot = np.frombuffer(right, np.int16).astype(float)
        caller = np.frombuffer(left, np.int16).astype(float)
        f, p = signal.welch(bot, RATE, nperseg=1024)
        image = 10 * np.log10(p[f > 4200].sum() / p.sum())
        onset = lambda x: int(np.argmax(np.abs(x) > 1000)) / RATE
        return image, onset(bot), onset(caller), len(right)

    old = measure(asyncio.run(run(False)))
    new = measure(asyncio.run(run(True)))
    print(f"repeat only: image above 4.2 kHz {old[0]:.1f} dB, bot starts {old[1]:.4f}s, "
          f"caller starts {old[2]:.4f}s, {old[3]} bytes")
    print(f"upsampled:   image above 4.2 kHz {new[0]:.1f} dB, bot starts {new[1]:.4f}s, "
          f"caller starts {new[2]:.4f}s, {new[3]} bytes")
    assert new[3] == old[3]
    assert abs(new[1] - old[1]) < 0.002 and abs(new[2] - old[2]) < 0.002
    assert old[0] > -30 and new[0] < -60
    print("twilio save upsample test passed")


def test_twilio_barge_in_trims_on_stream_clock():
    """Barge-in cuts the clip at send time, not at a stalled pipeline clock."""

    async def run():
        recorder = CallRecorder(RECORDINGS)
        recorder.use_twilio_clock()
        for i in range(5):
            await recorder.add_bot_at(tone(0.2, 2000), RATE, 5_000.0 + i * 0.2)
        # Arrived at 5000.45. Twilio's timestamp is ignored. The chunk ends then,
        # so the word starts at 5000.35.
        await recorder.add_caller(
            tone(0.10, 1500), RATE, capture_s=8.0, received_mono=5_000.45
        )
        import call_recorder as recorder_module

        original = recorder_module.time.monotonic
        recorder_module.time.monotonic = lambda: 5_000.50
        try:
            await recorder.drop_unplayed()
        finally:
            recorder_module.time.monotonic = original
        return await recorder.save()

    path = asyncio.run(run())
    left, right = channels(path)
    yes = (1500).to_bytes(2, "little", signed=True)
    idx = left.find(yes)
    assert idx >= 0
    assert abs((idx // WIDTH) / RATE - 0.35) < 0.02
    # The clip was 1.0s long and is cut at 0.50s. The word still overlaps it.
    assert len(right) / WIDTH / RATE < 0.55
    bot = right[idx : idx + int(0.05 * RATE) * WIDTH]
    assert any(bot[i : i + WIDTH] != b"\x00\x00" for i in range(0, len(bot), WIDTH))
    path.unlink()
    print("twilio barge-in test passed")


if __name__ == "__main__":
    test_stereo_alignment_and_burst()
    test_barge_in_overlap_not_serialized()
    test_caller_jitter_does_not_drift_late()
    test_late_contiguous_mic_stays_on_capture_clock()
    test_twilio_timestamp_parse()
    test_twilio_arrival_time_ignores_media_timestamp()
    test_twilio_burst_does_not_push_caller_late()
    test_twilio_fast_send_plays_at_real_time()
    test_phone_audio_keeps_source_samples()
    test_twilio_8k_call_is_upsampled_once_at_save()
    test_twilio_barge_in_trims_on_stream_clock()
