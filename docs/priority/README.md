# Priority testing — layout

## Run (from `ensue-voice/`)

| Goal | Command |
|------|---------|
| Weekly regression + latest live | `python scripts/priority/run_weekly_priority.py` |
| Phase 2 chunk | `python scripts/priority/run_phase2_chunk.py --chunk 14` |
| Chunk status HTML | `python scripts/priority/run_live_chunk_gate.py --rollup` |

## Code layout

```
scripts/priority/     # Gates, validators, reports (chunks 1–18)
scripts/              # General tooling (latency_audit, analyze_live_calls, build_report, …)
docs/priority/        # This index
docs/priority_testing_roadmap.md   # Phase 1 chunks
docs/priority_phase2_roadmap.md    # Phase 2 chunks
docs/report/          # Templates + data.json; gate JSON/HTML are gitignored (regenerate via scripts/priority/)
```

## Reports (open in browser)

- `docs/report/weekly_priority_summary.html`
- `docs/report/live_chunk_status.html`
- `docs/report/priority_test_one_page.html`