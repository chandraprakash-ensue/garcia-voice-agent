"""Fakes for headless script.py simulation (no network)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

_REAL_ASYNCIO_SLEEP = asyncio.sleep


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def monotonic(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.t += max(0.0, seconds)
        await _REAL_ASYNCIO_SLEEP(0)


@dataclass
class ClipWindow:
    name: str
    start: float
    end: float | None = None


@dataclass
class AudioSink:
    clock: FakeClock
    windows: list[ClipWindow] = field(default_factory=list)
    current: ClipWindow | None = None
    sample_bytes: int = 0

    def clip_started(self, name: str) -> None:
        self.current = ClipWindow(name=name, start=self.clock.t)
        self.windows.append(self.current)

    def clip_ended(self) -> None:
        if self.current is not None:
            self.current.end = self.clock.t
            self.current = None

    def note_audio_bytes(self, nbytes: int, rate: int = 8000, width: int = 2) -> None:
        self.sample_bytes += nbytes
        self.clock.t += nbytes / (rate * width)


@dataclass
class MockSarvamBridge:
    connect_delay_s: float = 0.05
    fail: bool = False
    release_count: int = 0
    start_count: int = 0
    # Wall-time connect delay so FakeClock hold cadence can play before handoff completes.
    wall_clock_handoff: bool = False
    connect_at: float | None = None
    stop_agent_count: int = 0
    _stop_invoked: bool = False
    clock: FakeClock | None = None
    sink: AudioSink | None = None
    agent_audio_s: float = 1.5
    on_before_agent_live: Any = None

    async def on_handoff(self) -> None:
        self.start_count += 1
        if self.fail:
            raise TimeoutError("mock connect failed")
        if self.wall_clock_handoff:
            await _REAL_ASYNCIO_SLEEP(self.connect_delay_s)
        else:
            await asyncio.sleep(self.connect_delay_s)
        if self.clock is not None:
            self.connect_at = self.clock.t
        if self.sink is not None and self.clock is not None:
            hook = self.on_before_agent_live
            if hook is not None:
                result = hook()
                if asyncio.iscoroutine(result):
                    await result
            self.sink.clip_started("agent_live")
            await asyncio.sleep(self.agent_audio_s)
            if self.sink.current and self.sink.current.name == "agent_live":
                self.sink.clip_ended()

    async def release_audio(self) -> None:
        self.release_count += 1

    async def stop_agent(self) -> None:
        if self._stop_invoked:
            return
        self._stop_invoked = True
        self.stop_agent_count += 1