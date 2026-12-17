# Priority testing scripts (chunks 1–18)

Run from **`ensue-voice/`** with `python scripts/priority/<script>.py`.

| Entry point | Purpose |
|-------------|---------|
| `run_weekly_priority.py` | Regression (chunk 6) + optional latest live |
| `run_post_live_workflow.py` | After each call export |
| `run_live_chunk_gate.py` | Phase 2 status + HTML |
| `run_phase2_chunk.py` | One phase-2 chunk brief + validators |

Validators and reports live here; general repo tools stay in `scripts/` (e.g. `latency_audit.py`, `analyze_live_calls.py`).