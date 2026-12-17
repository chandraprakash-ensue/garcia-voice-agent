"""Save one stereo WAV of a call, without changing what the caller hears.

Left channel is the caller. Right channel is the recorded clips plus the voice
agent. Both are kept at 16 kHz, 16-bit. On a Twilio call everything is 8 kHz,
so each channel is upsampled once with an image-rejecting filter at save.

On a Twilio call both sides use one clock: time.monotonic() at the network
edge. Caller audio ends when the websocket delivered it, not when
speech-to-text finished and not at Twilio's media.timestamp. Packets that
arrive together are one burst and end at that delivery, so a burst cannot
push the caller's later words out past the clip. Clips are placed when they
are sent.

Other calls keep the earlier rules. Caller chunks use the capture clock when
frame.pts is a sample count, and bot audio is stamped when it is sent.
"""

import array
import asyncio
import time
import wave
from pathlib import Path

from loguru import logger
from pipecat.frames.frames import Frame, TTSAudioRawFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

RATE = 16000
WIDTH = 2  # 16-bit


def _to_16k(audio: bytes, sample_rate: int) -> bytes:
    """Resample 16-bit mono PCM to 16 kHz. 16 kHz audio is returned unchanged.

    8 kHz phone and clip audio is an exact 2x repeat of each sample. Doing
    that per chunk keeps the recorded voice identical to the source. A fresh
    resampler on every 20 ms packet softens the consonants and clicks.
    """
    if not audio or sample_rate == RATE:
        return audio
    if sample_rate > 0 and RATE % sample_rate == 0:
        if len(audio) % 2:
            audio = audio[:-1]
        factor = RATE // sample_rate
        src = array.array("h")
        src.frombytes(audio)
        out = array.array("h", [0]) * (len(src) * factor)
        for i in range(factor):
            out[i::factor] = src
        return out.tobytes()
    import numpy as np
    import soxr

    samples = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
    converted = soxr.resample(samples, sample_rate, RATE, quality="HQ")
    converted = np.clip(converted, -1.0, 1.0)
    return (converted * 32767.0).astype(np.int16).tobytes()


def _pcm(audio: bytes, sample_rate: int) -> bytes:
    """16 kHz mono PCM, or empty when there is nothing to store."""
    if not audio or sample_rate <= 0:
        return b""
    if len(audio) % 2:
        audio = audio[:-1]
    return _to_16k(audio, sample_rate)


def _smooth_phone(pcm16k: bytes) -> bytes:
    """Redo a whole channel built from 2x-repeated 8 kHz chunks with one
    image-rejecting resample. Every sample pair is equal, so [::2] is exactly
    the 8 kHz audio; the repeat itself leaves a mirror image above 4 kHz."""
    import numpy as np
    import soxr

    narrow = np.frombuffer(pcm16k, dtype=np.int16)[::2]
    if not len(narrow):
        return pcm16k
    samples = narrow.astype(np.float64) / 32768.0
    wide_f = soxr.resample(samples, 8000, 16000, quality="VHQ")
    wide = np.clip(np.round(wide_f * 32767.0), -32768, 32767).astype(np.int16)
    return wide.tobytes().ljust(len(pcm16k), b"\x00")[: len(pcm16k)]


def _write_stereo(path: Path, left: bytes, right: bytes, smooth: bool) -> None:
    if smooth:
        left, right = _smooth_phone(left), _smooth_phone(right)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(WIDTH)
        handle.setframerate(RATE)
        handle.writeframes(_interleave(left, right))


def _interleave(left: bytes, right: bytes) -> bytes:
    """Left, right, left, right. Both inputs are the same length."""
    caller = array.array("h")
    caller.frombytes(left)
    bot = array.array("h")
    bot.frombytes(right)
    stereo = array.array("h", [0]) * (len(caller) * 2)
    stereo[0::2] = caller
    stereo[1::2] = bot
    return stereo.tobytes()


class CallRecorder:
    def __init__(self, directory: str | Path):
        self._dir = Path(directory)
        self._caller = bytearray()
        self._bot = bytearray()
        self._caller_end: float | None = None
        self._bot_end: float | None = None
        self._origin: float | None = None
        self._caller_pts: int | None = None
        self._caller_pts_step: int = 0
        self._twilio = False
        self._caller_burst = bytearray()
        self._caller_burst_when: float | None = None
        self._lock = asyncio.Lock()
        self._saved = False
        self._rates: set[int] = set()

    def use_twilio_clock(self) -> None:
        """Place caller audio at websocket arrival, on the same clock as the clips."""
        self._twilio = True

    def uses_twilio_clock(self) -> bool:
        return self._twilio

    async def add_caller(
        self,
        audio: bytes,
        sample_rate: int,
        *,
        end_at: float | None = None,
        pts: int | None = None,
        capture_s: float | None = None,
        received_mono: float | None = None,
    ) -> None:
        """Place caller audio on the capture clock.

        ``received_mono`` is when the Twilio websocket delivered this packet.
        ``capture_s`` is Twilio's own media timestamp and is not used: it does
        not stay aligned with when clips are sent. ``end_at`` is when a
        non-Twilio chunk reached the pipeline. ``pts`` is a WebRTC capture
        timestamp in samples.
        """
        if self._twilio or received_mono is not None:
            when = received_mono if received_mono is not None else time.monotonic()
            await self._buffer_caller(audio, sample_rate, when)
            return
        await self._add(
            self._caller,
            "_caller_end",
            audio,
            sample_rate,
            at_start=False,
            end_at=end_at,
            queue=False,
            pts=pts,
        )

    async def add_bot(self, audio: bytes, sample_rate: int) -> None:
        """Queue bot/TTS audio that may arrive faster than it is played."""
        if self._twilio:
            await self.add_bot_at(audio, sample_rate, time.monotonic())
            return
        await self._add(
            self._bot, "_bot_end", audio, sample_rate, at_start=True, queue=True
        )

    async def add_bot_at(self, audio: bytes, sample_rate: int, start_at: float) -> None:
        """Place bot audio where the caller hears it.

        ``start_at`` is ``time.monotonic()`` when the chunk is written. Pipecat's
        websocket output writes audio at twice real time, and Twilio plays it
        at real time. On a Twilio call each chunk therefore goes after the
        previous one, so a clip keeps its length and does not overwrite itself.
        """
        await self._add(
            self._bot,
            "_bot_end",
            audio,
            sample_rate,
            at_start=True,
            start_at=start_at,
            queue=self._twilio,
        )

    async def _buffer_caller(self, audio: bytes, sample_rate: int, when: float) -> None:
        """Hold caller packets and place a burst so it ends at ``when``.

        Twilio often delivers several 20 ms packets in one read. Stamping
        each at that same instant and then appending it makes every later
        word land late. The burst is spoken audio that has already happened,
        so the whole burst finishes at the delivery time.
        """
        if len(audio) % 2:
            audio = audio[:-1]
        pcm = _pcm(audio, sample_rate)
        if not pcm:
            return
        self._rates.add(sample_rate)
        async with self._lock:
            if (
                self._caller_burst_when is not None
                and when - self._caller_burst_when > 0.012
            ):
                self._flush_caller_burst()
            self._caller_burst.extend(pcm)
            self._caller_burst_when = when

    def _flush_caller_burst(self) -> None:
        """Write the held caller burst. Caller must hold ``self._lock``."""
        pcm = bytes(self._caller_burst)
        when = self._caller_burst_when
        self._caller_burst.clear()
        self._caller_burst_when = None
        if not pcm or when is None:
            return
        duration = len(pcm) / (RATE * WIDTH)
        start = when - duration
        end = self._caller_end
        # Join a few milliseconds of pacing jitter. Do not append a burst
        # past the time the packet actually arrived.
        if end is not None and 0 <= start - end <= 0.025:
            start = end
        elif end is not None and 0 < end - start <= 0.025 and end <= when + 0.005:
            start = end
        self._place(self._caller, start, pcm)
        new_end = start + duration
        if end is None or new_end > end:
            self._caller_end = new_end

    async def drop_unplayed(self) -> None:
        """Drop bot audio that was recorded but not played, after a barge-in."""
        async with self._lock:
            now = time.monotonic()
            if self._bot_end is None or self._origin is None:
                return
            if self._bot_end <= now:
                return
            end_pos = int(round((now - self._origin) * RATE)) * WIDTH
            if end_pos <= 0:
                self._bot.clear()
                self._bot_end = now
                return
            if end_pos < len(self._bot):
                del self._bot[end_pos:]
            self._bot_end = now

    async def _add(
        self,
        buf: bytearray,
        end_name: str,
        audio: bytes,
        sample_rate: int,
        at_start: bool,
        start_at: float | None = None,
        end_at: float | None = None,
        queue: bool = True,
        pts: int | None = None,
    ) -> None:
        if len(audio) % 2:
            audio = audio[:-1]
        pcm = _pcm(audio, sample_rate)
        if not pcm:
            return
        self._rates.add(sample_rate)
        duration = len(pcm) / (RATE * WIDTH)
        input_samples = len(audio) // 2
        async with self._lock:
            if end_at is not None:
                start = end_at - duration
            elif start_at is not None:
                start = start_at
            else:
                now = time.monotonic()
                start = now if at_start else now - duration
            if end_name == "_caller_end":
                start = self._caller_start(start, pts, input_samples)
            end = getattr(self, end_name)
            # Queue only for bot bursts. Applying this to the caller pushes
            # overlapping mic chunks later and makes barge-ins look delayed.
            if queue and end is not None and start < end - 0.005:
                start = end
            self._place(buf, start, pcm)
            new_end = start + duration
            if end is None or new_end > end:
                setattr(self, end_name, new_end)

    def _caller_start(self, wall_start: float, pts: int | None, samples: int) -> float:
        """Keep late but capture-contiguous mic audio on the capture timeline."""
        start = wall_start
        if (
            pts is not None
            and self._caller_pts is not None
            and self._caller_end is not None
            and self._caller_pts_step > 0
        ):
            delta = pts - self._caller_pts
            step = self._caller_pts_step
            contiguous = 0 < delta <= step * 2 and abs(delta - step) <= max(1, step // 4)
            # Also accept a delta equal to this chunk when pts points at the
            # previous frame's end.
            if not contiguous and samples > 0:
                contiguous = 0 < delta <= samples * 2 and abs(delta - samples) <= max(1, samples // 4)
            if contiguous and wall_start > self._caller_end + 0.05:
                start = self._caller_end
        if pts is not None:
            self._caller_pts = pts
            if samples > 0:
                self._caller_pts_step = samples
        return start

    def _place(self, buf: bytearray, start: float, pcm: bytes) -> None:
        if not pcm:
            return
        if self._origin is None:
            self._origin = start
        elif start < self._origin:
            # Audio captured before the current start of the file. Shift both
            # channels together so the earlier audio does not cover them.
            shift = int(round((self._origin - start) * RATE)) * WIDTH
            if shift > 0:
                blank = b"\x00" * shift
                self._caller[:0] = blank
                self._bot[:0] = blank
                self._origin = start
        pos = int(round((start - self._origin) * RATE)) * WIDTH
        if pos < 0:
            pcm = pcm[-pos:]
            pos = 0
            if not pcm:
                return
        end = pos + len(pcm)
        if len(buf) < end:
            buf.extend(b"\x00" * (end - len(buf)))
        buf[pos:end] = pcm

    async def save(self) -> Path | None:
        """Write the WAV once. Returns the path, or None when there is no audio."""
        async with self._lock:
            self._flush_caller_burst()
            if self._saved:
                return None
            self._saved = True
            if not self._caller and not self._bot:
                return None
            length = max(len(self._caller), len(self._bot))
            length -= length % WIDTH
            left = bytes(self._caller).ljust(length, b"\x00")[:length]
            right = bytes(self._bot).ljust(length, b"\x00")[:length]
            smooth = self._twilio and self._rates == {8000}
            path = self._dir / f"call-{time.strftime('%Y%m%d-%H%M%S')}.wav"
            # Resampling and writing a long call takes a moment; keep it off
            # the event loop so another call's audio keeps flowing.
            await asyncio.to_thread(_write_stereo, path, left, right, smooth)
        seconds = length / (RATE * WIDTH)
        logger.info(f"Saved call recording {path.name} ({seconds:.1f}s, 16 kHz stereo)")
        return path


class BotVoiceTap(FrameProcessor):
    """Record TTS audio on the Groq path. Clips are recorded by ScriptedIntro."""

    def __init__(self, recorder: CallRecorder, **kwargs):
        super().__init__(**kwargs)
        self._recorder = recorder

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSAudioRawFrame) and frame.audio:
            await self._recorder.add_bot(frame.audio, frame.sample_rate or RATE)
        await self.push_frame(frame, direction)
