# Priority testing — phase 2 (chunks 14–22)

**Prerequisite:** Phase 1 chunks 1–13 green (`python scripts/priority/run_weekly_priority.py`).

**Branch:** `calling-reliability-t2` · **Profile:** see `docs/live_test_plan.md`.

## Live evidence (do in order)

| Chunk | Focus | Rows | Commands |
|-------|--------|------|----------|
| **14** | P0 handoff | 1, 12 | `live_row_brief --chunk 14` → call → `validate_live_handoff_call.py <json>` |
| **15** | P0 negatives | 2, 7, 11 | `live_row_brief --chunk 15` → call → `validate_live_negative_call.py <json>` |
| **16** | Routing paths | 4, 5, 8, 10, 13 | `validate_live_row_call.py --row <n> <json>` |
| **17** | Manual-hard | 3, 6, 14 | `signoff_live_manual_row.py --row <n> --note '...' <json>` |
| **18** | F-08 cold handoff | 1 @ `PRECONNECT=false` | `prepare_f08_cold_call.py` → handoff → `compare_f08 --fail-if-incomplete` |

**Chunk status (read-only):**

```bash
python scripts/priority/run_live_chunk_gate.py --rollup
python scripts/priority/run_live_chunk_gate.py --chunk 14 --chunk 15 --chunk 18
```

Artifact: `docs/report/live_chunk_status.json`.

## Engineering (after live P0)

| Chunk | Focus | Pass when |
|-------|--------|-----------|
| **19** | Commit / PR testing stack | Branch mergeable; weekly command in PR test plan |
| **20** | STT gate unify | `audit_stt_gate_shadow.py` on recordings → implement `stt-gate-unify` |
| **21** | v4 connect-ask ACCEPT | `v4-accept-policy`; live row 1 explicit yes |
| **22** | Sarvam handoff hardening | `handoff-sarvam`; preconnect teardown + env parity |

Engineering chunks are **not** auto-gated — track in PRs / todos.

## Current snapshot

Run `python scripts/priority/run_live_chunk_gate.py --chunk 14 --chunk 18` after each live session. Phase 2 is **done** when chunks **14–18** report `pass` and **19** is merged.