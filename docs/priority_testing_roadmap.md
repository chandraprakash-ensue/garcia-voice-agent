# Priority testing — chunked plan

**Branch:** `calling-reliability-t2`  
**Order of concern:** (1) agent voice after handoff, (2) call forwarding + caller/agent can hear each other, (3) intent accuracy.

Work one chunk at a time; refresh the single-page report after each chunk.

| Chunk | Focus | Deliverable | Commands / artifacts |
|-------|--------|-------------|----------------------|
| **1** | Test catalog + report shell | `docs/report/priority_test_one_page.html` (this matrix) | Open in browser → Print to PDF |
| **2** | Forwarding & listen (automated) | ✅ Headless split handoff; `scripts/priority/validate_forwarding_call.py` on `call-*.json` | `python tests/sim/run_pass3.py`; `python scripts/priority/validate_forwarding_call.py recordings/call-*.json` |
| **3** | Agent voice (live / recorded) | ✅ `scripts/priority/validate_agent_voice_call.py` + P1 section in `live_test_plan.md` | `python scripts/priority/validate_agent_voice_call.py recordings/call-*.json` |
| **4** | Intent accuracy gate | ✅ `scripts/priority/run_intent_accuracy_suite.py` → `docs/report/intent_suite_summary.json` | `python scripts/priority/run_intent_accuracy_suite.py` |
| **5** | Report auto-fill | ✅ `scripts/priority/fill_priority_report.py` → HTML KPI + `priority_test_status.json` | `python scripts/priority/fill_priority_report.py` |
| **6** | One-command automation gate | ✅ `scripts/priority/run_priority_gates.py` → `priority_gate_run.json` | `python scripts/priority/run_priority_gates.py` |
| **7** | Post-live call gate | ✅ `scripts/priority/run_live_call_gate.py` → `live_call_gate.json` | `python scripts/priority/run_live_call_gate.py recordings/call-<id>.json [--refresh-priority]` |
| **8** | Live plan coverage rollup | ✅ `scripts/priority/rollup_live_test_coverage.py` → `live_test_plan_coverage.{json,html}` | `python scripts/priority/rollup_live_test_coverage.py` |
| **9** | F-08 preconnect A/B | ✅ `scripts/priority/compare_f08_preconnect.py` → `f08_preconnect_ab.{json,html}` | `python scripts/priority/compare_f08_preconnect.py` (needs two **handoff** JSONs: on + off) |
| **10** | Sync live plan markdown | ✅ `scripts/priority/sync_live_test_plan.py` patches `live_test_plan.md` | `python scripts/priority/sync_live_test_plan.py [--refresh]` |
| **11** | Post-live workflow | ✅ `scripts/priority/run_post_live_workflow.py` → `post_live_workflow.json` | `python scripts/priority/run_post_live_workflow.py [--latest]` |
| **12** | Weekly priority (6 + 11) | ✅ `scripts/priority/run_weekly_priority.py` → `weekly_priority_summary.{json,html}` | `python scripts/priority/run_weekly_priority.py` |
| **13** | F-04 parallel + batch live | ✅ fixed `test_handoff_parallel_concurrency.py`; `--all-recordings` on chunk 11 | `run_priority_gates` includes F-04; `run_post_live_workflow.py --all-recordings` |

**Testing status (after chunk 13):** Regression includes **F-04** parallel cases. Batch live gate on all JSONs.

**Phase 2 (chunks 14–22):** see **`docs/priority_phase2_roadmap.md`**. Brief: `python scripts/priority/live_row_brief.py --chunk 14` · Status: `python scripts/priority/run_live_chunk_gate.py --rollup`.

**Rules (unchanged):** `STT_GATE_MODE=shadow`, no prod deploy, fake intent in headless (no LLM spend), do not change scenario expectations without explicit approval.

**Single source for “what to run this week”:** `python scripts/priority/run_weekly_priority.py` → `python scripts/priority/run_live_chunk_gate.py --chunk 14 --chunk 18` → `weekly_priority_summary.html`.