"""What the Sarvam agent's audio looks like on arrival. No Pipecat.

Logs, once per call, the sample rate the SDK declares, chunk sizes, and the
bytes per wall-clock second over the first utterance longer than 2 s. At
16 kHz 16-bit that is 32000 B/s when Sarvam streams at real time. Slower
means the phone runs dry mid-sentence; faster is a burst we buffer.
"""

from loguru import logger

CONFIG_RATE = 16000
# Arrival gap that starts a new utterance.
UTTERANCE_GAP_SECONDS = 0.5
MEASURE_AFTER_SECONDS = 2.0


class SarvamAudioMeter:
    def __init__(self, config_rate: int = CONFIG_RATE) -> None:
        self.config_rate = config_rate
        self.first_logged = False
        self.measured: float | None = None
        self._start: float | None = None
        self._last = 0.0
        self._bytes = 0
        self._sizes: list[int] = []

    def chunk(self, now: float, nbytes: int, rate: int) -> None:
        if not self.first_logged:
            self.first_logged = True
            msg = (f"Sarvam audio: SDK declares {rate} Hz (session config {self.config_rate} Hz), "
                   f"first chunk {nbytes} bytes")
            if rate != self.config_rate:
                logger.warning(msg + "; the rates differ")
            else:
                logger.info(msg)
        if self.measured is not None:
            return
        if self._start is None or now - self._last > UTTERANCE_GAP_SECONDS:
            self._start, self._bytes, self._sizes = now, 0, []
        self._last = now
        expected = rate * 2
        if self._bytes >= expected * MEASURE_AFTER_SECONDS and now > self._start:
            self.measured = self._bytes / (now - self._start)
            sizes = sorted(self._sizes)
            detail = (f"{self.measured:.0f} B/s over the first {self._bytes / expected:.1f} s utterance "
                      f"(real time is {expected} B/s); chunks {sizes[0]}-{sizes[-1]} bytes, "
                      f"median {sizes[len(sizes) // 2]}")
            ratio = self.measured / expected
            if ratio < 0.95:
                logger.warning(f"Sarvam audio arrives slower than real time: {detail}. "
                               "The phone will hear gaps while the agent talks.")
            elif ratio > 1.05:
                logger.warning(f"Sarvam audio arrives faster than real time ({ratio:.1f}x): {detail}. "
                               "It queues ahead of playback.")
            else:
                logger.info(f"Sarvam audio arrives at real time: {detail}")
        self._bytes += nbytes
        self._sizes.append(nbytes)
