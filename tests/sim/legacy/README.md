# Legacy CallFlow-only sim (invalid for reliability pass ≥3)

This folder holds the **pre-pass-3** simulator:

- `runner.py` — drives **CallFlow + classify only** (no `script.py` reply path)
- `personas.json` — scripted utterances for that runner
- `runs/` — optional local JSON outputs (gitignored; not vendored in the repo)

**Do not use these results for calling-reliability sign-off.** They omit noise discard, fragment merge, prefetch/barge-in, eager `stop_agent`, hold cadence, `_complete_handoff`, and real intent/clip timing.

Use `tests/sim/headless.py` and `tests/sim/run_pass3.py` instead.