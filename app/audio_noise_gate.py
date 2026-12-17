"""Caller audio noise reduction: high-pass + RMS noise gate + VAD-aware STT gate.

Prevents background hum, fan/AC noise, line hiss, and distant chatter from:
  1. Triggering false Silero VAD / barge-in cuts during clips.
  2. Reaching Sarvam streaming STT when the caller is not speaking.
  3. Bleeding into the live Sarvam / ElevenLabs voice agent after handoff.
"""

from __future__ import annotations

from collections import deque
import math
import os
import time

import numpy as np
from pipecat.frames.frames import (
    InputAudioRawFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from scipy.signal import lfilter


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


AUDIO_NOISE_FILTER = _env_bool("AUDIO_NOISE_FILTER", True)
NOISE_HIGHPASS_HZ = _env_float("NOISE_HIGHPASS_HZ", 120.0)
NOISE_GATE_RMS = _env_float("NOISE_GATE_RMS", 220.0)
NOISE_GATE_HANGOVER_MS = _env_float("NOISE_GATE_HANGOVER_MS", 350.0)
VAD_STT_GATE = _env_bool("VAD_STT_GATE", True)
VAD_STT_PRE_ROLL_MS = _env_float("VAD_STT_PRE_ROLL_MS", 300.0)
VAD_STT_POST_ROLL_MS = _env_float("VAD_STT_POST_ROLL_MS", 400.0)


def _clone_audio_frame(frame: InputAudioRawFrame, audio: bytes) -> InputAudioRawFrame:
    cloned = InputAudioRawFrame(
        audio=audio,
        sample_rate=frame.sample_rate,
        num_channels=frame.num_channels,
    )
    if getattr(frame, "pts", None) is not None:
        cloned.pts = frame.pts
    if getattr(frame, "metadata", None):
        cloned.metadata = dict(frame.metadata)
    return cloned


class CallerAudioNoiseFilter(FrameProcessor):
    """Stateful 1-pole high-pass filter + RMS noise gate with hangover."""

    def __init__(
        self,
        *,
        highpass_hz: float = NOISE_HIGHPASS_HZ,
        rms_threshold: float = NOISE_GATE_RMS,
        hangover_ms: float = NOISE_GATE_HANGOVER_MS,
        attenuation: float = 0.0,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._highpass_hz = max(0.0, float(highpass_hz))
        self._rms_threshold = max(0.0, float(rms_threshold))
        self._hangover_s = max(0.0, float(hangover_ms) / 1000.0)
        self._attenuation = max(0.0, min(1.0, float(attenuation)))
        self._hp_rate: int = 0
        self._hp_b: np.ndarray | None = None
        self._hp_a: np.ndarray | None = None
        self._hp_zi: np.ndarray | None = None
        self._hangover_remaining_s: float = 0.0
        self.frames_total: int = 0
        self.frames_gated: int = 0

    def _ensure_hpf(self, sample_rate: int) -> None:
        if self._highpass_hz <= 0.0 or sample_rate <= 0:
            self._hp_b = None
            self._hp_a = None
            self._hp_zi = None
            self._hp_rate = sample_rate
            return
        if self._hp_rate == sample_rate and self._hp_b is not None:
            return
        rc = 1.0 / (2.0 * math.pi * self._highpass_hz)
        dt = 1.0 / float(sample_rate)
        alpha = rc / (rc + dt)
        self._hp_b = np.array([alpha, -alpha], dtype=np.float32)
        self._hp_a = np.array([1.0, -alpha], dtype=np.float32)
        self._hp_zi = np.zeros(1, dtype=np.float32)
        self._hp_rate = sample_rate

    def filter_pcm(self, audio: bytes, sample_rate: int) -> bytes:
        if not audio or len(audio) < 2:
            return audio
        usable = len(audio) - (len(audio) % 2)
        if usable <= 0:
            return audio
        samples = np.frombuffer(audio[:usable], dtype=np.int16).astype(np.float32)
        if samples.size == 0:
            return audio

        self.frames_total += 1
        self._ensure_hpf(sample_rate)
        if self._hp_b is not None and self._hp_a is not None and self._hp_zi is not None:
            samples, self._hp_zi = lfilter(self._hp_b, self._hp_a, samples, zi=self._hp_zi)

        frame_s = samples.size / float(sample_rate or 8000)
        if self._rms_threshold > 0.0:
            rms = float(np.sqrt(np.mean(samples * samples)))
            if rms >= self._rms_threshold:
                self._hangover_remaining_s = self._hangover_s
            elif self._hangover_remaining_s > 0.0:
                self._hangover_remaining_s = max(0.0, self._hangover_remaining_s - frame_s)
            else:
                self.frames_gated += 1
                if self._attenuation <= 0.0:
                    return bytes(usable)
                samples = samples * self._attenuation

        out = np.clip(np.rint(samples), -32768.0, 32767.0).astype(np.int16)
        return out.tobytes()

    async def process_frame(self, frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if (
            direction == FrameDirection.DOWNSTREAM
            and isinstance(frame, InputAudioRawFrame)
            and frame.audio
        ):
            rate = frame.sample_rate or 8000
            cleaned = self.filter_pcm(frame.audio, rate)
            frame = _clone_audio_frame(frame, cleaned)
        await self.push_frame(frame, direction)


class VADAwareSTTGate(FrameProcessor):
    """Gate audio into streaming STT using Silero VAD + pre/post roll.

    Outside detected speech, sends zeroed silence of the same byte length so the
    STT WebSocket stays healthy without transcribing ambient background noise.
    """

    def __init__(
        self,
        *,
        pre_roll_ms: float = VAD_STT_PRE_ROLL_MS,
        post_roll_ms: float = VAD_STT_POST_ROLL_MS,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._pre_roll_s = max(0.0, float(pre_roll_ms) / 1000.0)
        self._post_roll_s = max(0.0, float(post_roll_ms) / 1000.0)
        self._speaking = False
        self._post_roll_until = 0.0
        self._pre_roll: deque[tuple[InputAudioRawFrame, float]] = deque()
        self._pre_roll_dur = 0.0
        self.frames_forwarded = 0
        self.frames_silenced = 0

    def _trim_pre_roll(self) -> None:
        while self._pre_roll and self._pre_roll_dur > self._pre_roll_s:
            _, dur = self._pre_roll.popleft()
            self._pre_roll_dur = max(0.0, self._pre_roll_dur - dur)

    async def process_frame(self, frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction != FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._speaking = True
            self._post_roll_until = 0.0
            # Flush buffered onset frames so the first syllable is never clipped.
            while self._pre_roll:
                buffered, _ = self._pre_roll.popleft()
                self.frames_forwarded += 1
                await self.push_frame(buffered, direction)
            self._pre_roll_dur = 0.0
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, VADUserStoppedSpeakingFrame):
            self._speaking = False
            self._post_roll_until = time.monotonic() + self._post_roll_s
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, InputAudioRawFrame) and frame.audio:
            now = time.monotonic()
            if self._speaking or now <= self._post_roll_until:
                self.frames_forwarded += 1
                await self.push_frame(frame, direction)
                return

            rate = frame.sample_rate or 8000
            channels = getattr(frame, "num_channels", 1) or 1
            dur = len(frame.audio) / float(rate * channels * 2)
            if self._pre_roll_s > 0.0:
                self._pre_roll.append((frame, dur))
                self._pre_roll_dur += dur
                self._trim_pre_roll()
            self.frames_silenced += 1
            silent = _clone_audio_frame(frame, bytes(len(frame.audio)))
            await self.push_frame(silent, direction)
            return

        await self.push_frame(frame, direction)
