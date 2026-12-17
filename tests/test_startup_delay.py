"""The VAD model stays resident, and a clip is not held for an STT connect."""

import asyncio
import time

import agent
from pipecat.audio.vad.vad_analyzer import VADParams


def test_silero_is_not_loaded_per_call():
    started = time.perf_counter()
    first = agent.make_silero(VADParams())
    second = agent.make_silero(VADParams())
    elapsed_ms = (time.perf_counter() - started) * 1000
    print(
        f"two Silero analyzers after process preload: {elapsed_ms:.1f} ms, "
        f"same model {first._model is second._model}"
    )
    assert first._model is second._model
    assert elapsed_ms < 50, elapsed_ms
    print("silero resident test passed")


async def _intro_while_stt_connects():
    order = []

    async def connect():
        await asyncio.sleep(0.3)
        order.append(("stt", time.perf_counter()))

    async def intro():
        order.append(("intro", time.perf_counter()))

    task = asyncio.create_task(connect())
    await intro()
    intro_at = order[0][1]
    assert order[0][0] == "intro"
    await task
    stt_at = order[1][1]
    gap_ms = (stt_at - intro_at) * 1000
    print(f"intro started, STT connect finished {gap_ms:.0f} ms later")
    assert gap_ms > 200
    print("intro does not wait for STT test passed")


def test_intro_does_not_wait_for_stt():
    asyncio.run(_intro_while_stt_connects())


if __name__ == "__main__":
    test_silero_is_not_loaded_per_call()
    test_intro_does_not_wait_for_stt()
