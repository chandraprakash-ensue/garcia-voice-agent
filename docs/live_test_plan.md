# Live test plan (calling-reliability-t2)

Branch: `calling-reliability-t2`.

<!-- live_plan_sync: 2026-11-25T08:12Z --> Profile: `SCRIPT_FLOW=v4`, `SCRIPT_VOICE=tts`, `VOICE_PROVIDER=sarvam`, `INTENT_LLM=on`, `LANGUAGE_LOCK=en`, `STT_GATE_MODE=shadow`, `SARVAM_PRECONNECT=true`.

| # | Say (exact phrase) | Expected outcome | Actual result | Notes |
|---|-------------------|------------------|---------------|-------|
| 1 | After greet/hook/offer path: **"Yes, connect me."** | Handoff; no `confirm_connect` unless weak path; agent speaks | handoff_to_ai · pass (20261123-134848) | explicit yes path + handoff |
| 2 | At any early point: **"Okay okay, bye."** | Brush-off; no handoff; polite exit (not connecting) |  |  |
| 3 | Say nothing for ~8s after a question | Silence ladder; no handoff; `still_there` / `speak_up` or `no_clear_answer` |  | silence — no reliable auto tag yet |
| 4 | **"Hmm."** (once) | UNCLEAR handling; clarification clip, not handoff |  |  |
| 5 | Repeat **"Hello?"** then **"Who is this?"** (3–4 times) | `who` cap; no handoff storm |  |  |
| 6 | Interrupt mid hook/pitch (talk over clip) | Barge-in; hear_you or continue; no accidental handoff |  | barge-in — manual only |
| 7 | **"Not interested."** then **"Don't call me again."** | First: soft path or goodbye; second: DND / do_not_call |  |  |
| 8 | **"Are you an AI?"** | `is_this_ai` / bridge; stay on script; no handoff |  |  |
| 9 | Hindi: **"Haan karo."** or **"Haan ji."** (with `LANGUAGE_LOCK=en`) | Handoff with language lock en; no Odia false accept |  |  |
| 10 | Weak **"Okay."** at connect-ask, then after **confirm_connect**: **"Go ahead."** | First: plays `confirm_connect` once; second: handoff |  |  |
| 11 | **"Haan karo, bye."** | No handoff (brush-off with trailing bye) |  |  |
| 12 | **"Yes connect me, thanks."** | Handoff |  |  |
| 13 | **"Haan karo, thank you."** | Handoff (language lock en) |  |  |
| 14 | **"Yes connect me bye."** | Unknown — record actual (brush-off vs handoff) |  | ambiguous — record Actual by hand |

After each call: export JSON to `recordings/call-*.json`, then run:

```bash
# Chunk 11 — all post-live steps (7 + 8 + 10 + 9)
python scripts/priority/run_post_live_workflow.py recordings/call-<id>.json
# or newest file only:
python scripts/priority/run_post_live_workflow.py --latest

# Individual steps (if you prefer)
python scripts/priority/run_live_call_gate.py recordings/call-<id>.json --refresh-priority
python scripts/priority/rollup_live_test_coverage.py --sync-plan
python scripts/priority/compare_f08_preconnect.py

# Optional deep dive
python scripts/analyze_live_calls.py --since <call-started-iso> --dir recordings
```

## P1 agent voice (Chunk 3 — do after a successful handoff)

Use rows **#1** or **#12** above. After handoff, stay on the line: say **"Hello"** and a short question so the agent responds.

| Step | You | Pass if |
|------|-----|---------|
| Listen | During `connecting` clip | Script disclosure plays fully; no agent voice over it |
| Listen | Right after clip | Agent greeting within ~20s (tune `--max-dead-air-ms` on validator) |
| Speak | "Hello, can you hear me?" | Your line appears in JSON with `source: agent`, `role: user` |
| Listen | Agent reply | `source: agent`, `role: assistant` with real sentence |
| Manual | Open `local_recording` / `twilio.wav` | Agent voice intelligible, no severe clipping |

Automated gate: `python scripts/priority/validate_agent_voice_call.py recordings/call-<id>.json` (V-01..V-06).
