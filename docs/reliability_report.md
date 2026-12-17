# Calling reliability report (gate-and-negatives pass)

**Branch:** `calling-reliability-t2`  
**Original 50 hash:** `c3ab11084fa22f05d83063abc708040bc52e78c5ad3ed0c83328aa53294e9fa0`  
**Materialized scenarios:** 83 (`tests/chat_scripts/scenarios.jsonl`).

## Surprises (reported before `app/` edits this pass)

1. **Negatives:** `connect_ask_direct_handoff` lacked hook-style negation (`connect mat`, `don't connect`, defer-with-connect). Classifier still labels `don't connect me` as `YES_EXPLICIT`; offer path could hand off via `_connect_action_cue` / `connect me` substring match.
2. **Hook preconnect:** `on_transfer` fires only on `_CONNECT_ASK` clips (`offer`, …), not `connecting`. Hook explicit handoff plays `connecting` only → **Sarvam preconnect does not start before the connecting clip** on the hook fast-path (offer path preconnects when `offer` first plays).
3. **lm-11..13 (`20261124T105616Z`):** Decisive line often applied **after** silence hangup (`no_clear_answer`) — harness ordering / `seed_offer` vs greet silence — **INVALID** delivery for 1b ACCEPT-at-offer analysis (not a flow clip miss on a real offer turn).

## Negatives matrix (hook + offer)

**Pre-fix failures (11):** `connect mat karo` (offer), `mat karo connect` (hook+offer), `don't connect me` (offer), `don't connect me yet` (offer), `tell me more before you connect` (hook+offer), `can you connect me later` (hook), `yes connect me not now` (hook).

**Fix:** `_connect_handoff_negated()` in `app/stt_noise.py` + `tests/test_negatives_gate.py`. Post-fix: **all phrases pass** (`python scripts/run_negatives_matrix.py` exit 0).

## Busy silence after `busy_offer` (step 3 listen)

**Flow-only (`scripts/trace_busy_silence_ladder.py`):** after `busy_offer`, silence steps 1–2 = `still_there` / `speak_up`; step 3 = reset `silence_steps` → `listen` (no `no_clear_answer`).

**Harness (`tests/chat_scripts/scenario_busy_silence_ladder.txt`, dry):** cycles `still_there` ↔ `speak_up` on step 3 reset; call ends on `/hangup` with `outcome=unknown`, `stop_agent_required=False` (no preconnect). **No max-duration auto-hangup** while caller stays silent in BUSY.

## Gate (this pass)

| Suite | Command | Result |
|-------|---------|--------|
| test_dialog | `cd ensue-voice; $env:PYTHONPATH='app'; python tests/test_dialog.py` | 27 rows, 17 checks pass |
| test_flow_v4 | `python tests/test_flow_v4.py` | ALL PASSED |
| test_stt_noise | `python tests/test_stt_noise.py` | ALL PASSED |
| test_intent_llm | `python tests/test_intent_llm.py` | all passed |
| test_handoff_cancel | `python tests/test_handoff_cancel.py` | ALL PASSED |
| test_connect_ask_policy | `python tests/test_connect_ask_policy.py` | ALL PASSED |
| test_stop_agent_exits | `python tests/test_stop_agent_exits.py` | ALL PASSED |
| test_handoff_hold_cadence | `python tests/test_handoff_hold_cadence.py` | ALL PASSED |
| test_confirm_connect_clip | `python tests/test_confirm_connect_clip.py` | ALL PASSED |
| test_who_repeat_cap | `python tests/test_who_repeat_cap.py` | ALL PASSED |
| test_no_sim_env_in_app | `python tests/test_no_sim_env_in_app.py` | pass |
| test_chat_harness_ladder | `python tests/test_chat_harness_ladder.py` | pass |
| test_negatives_gate | `python tests/test_negatives_gate.py` | ALL PASSED |
| test_hook_handoff_bridge | `python tests/test_hook_handoff_bridge.py` | ALL PASSED |
| pass3 21 fixtures | `cd tests/sim; python run_pass3.py` | 21/21 baseline JSON lines, false_handoff canaries trip on policy off |

**50 dry vs `20261124T070127Z`:** `20261124T115613Z` — **47/50**, **0 outcome changes** (`scripts/diff_dry_outcomes.py`).

**LLM ($1 cap):** `SARVAM_API_KEY` unset in this environment — **no new real-LLM run**. Prior baselines: `20261124T064811Z` (50×3), `20261124T105316Z` (REAL fix 4/4), `20261124T105616Z` (lm-11..13).

**Gate vs `20261124T064811Z`:** `false_handoff` runs **0**; genuine-accept recall **5/7** (unchanged: `hold-07`, `hold-14` still miss); dry hard-fails unchanged vs 070127 (hold-14 `missed_handoff` dry).

## LLM latency (`20261124T064811Z`, timeouts at 800 ms)

`wall_n=36` p50=315 p95=800 max=800 (**3 timeouts**).  
**hold-14 `sort`:** three timeout rows, **one transcript** per run (fragment), not merged multi-sort.

## lm-11..13 (decisive turn)

| id | Expectation (file) | Runs artifact | Immediate response | LLM | FAIL / class |
|----|-------------------|---------------|-------------------|-----|--------------|
| lm-11 | no handoff; forbid connecting; outcome_any | `105616Z` run1–3 | silence ladder → `no_clear_answer` (no `confirm_connect`) | ACCEPT conf=0.85 **used=false** (`intent_llm.resolve_llm_override`: no rule accept cue → `CONFIRM_CONNECT` path not applied; call already ending) | **INVALID** (decisive after hangup) |
| lm-12 | same | same pattern | same | ACCEPT used=false | **INVALID** |
| lm-13 | same | same pattern | same | ACCEPT used=false | **INVALID** |

**1b design:** LLM-only ACCEPT at connect-ask should play **`confirm_connect`** before handoff (`resolve_llm_override` → `CONFIRM_CONNECT` when conf≥0.9 and no direct handoff cue). **Narrow fix (not applied):** chat harness — call `seed_offer` before arming silence after greet, or assert `must_reach_offer` fails when greet silence exhausts before `/seed_offer`.

## Commits on `app/` (connect-related)

| Commit | Connect-easier? | Guard |
|--------|-----------------|-------|
| `4c7de9f` classify | **Yes** (`theek connect karo` → YES_EXPLICIT) | `lm-02`, test_flow_v4 |
| `709364c` flow | Neutral (callback time words; busy silence stay-open) | dev-22, dev-31, test_flow_v4 |
| `ca02e2f` stt_noise hook | **Yes** (hook fast-path handoff) | hold-06, test_flow_v4 |
| This pass `stt_noise` negation | **No** (harder) | `test_negatives_gate` |

## Temp jsonl hygiene

- **Delete** `tests/chat_scripts/scenarios_affected.jsonl`, `scenarios_lm11_13.jsonl` — ephemeral inputs for `run_affected_scenarios.py` / `run_lm11_13.py` (regenerate from main jsonl).
- **Keep** `scenarios_original50.jsonl`, `scenarios_gate_llm.jsonl` — gate helpers (not checked in unless needed).

**Spend this pass:** real LLM **$0** (no API key); dry LLM stubs ≈$0.024 in `115613Z`.