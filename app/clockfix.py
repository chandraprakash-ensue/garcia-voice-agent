"""Make time.time() immune to wall-clock jumps.

Docker Desktop on Windows (WSL2) can have a clock that is minutes off and gets
re-synced every ~30 s. For a fraction of a second time.time() then reads ~209 s
EARLIER. aiortc paces every audio frame with ``time.time()`` ("sleep until the
next frame is due"), so a read inside that window makes the track sleep ~209 s:
the browser hears nothing and the bot hears nothing. Calls longer than ~30 s
always hit it.

This replaces time.time() with "wall clock at start + monotonic elapsed", which
never jumps. Import this module before anything else.
"""

import time

if not getattr(time, "_ensue_clock_fixed", False):
    _wall0 = time.time()
    _mono0 = time.monotonic()
    _monotonic = time.monotonic

    def _steady_time() -> float:
        return _wall0 + (_monotonic() - _mono0)

    time.time = _steady_time
    time._ensue_clock_fixed = True
