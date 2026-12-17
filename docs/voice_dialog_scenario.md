# Voice Calling System – Speak-first Dialog (v3: English + Hindi)

The agent speaks first after a short pickup wait (or when the caller says hello). States are **GREET → HOOK → OFFER** with side paths **BUSY** and **SEND_INFO**. The transfer question is **OFFER**. The AI agent starts only after an explicit yes to connect. Calls open in English; a Hindi or Hinglish reply switches the call to Hindi.

## 0. Language

- Clips live in `audio/en/` and `audio/hi/` with identical file names.
- The call starts in `DEFAULT_LANGUAGE` (`en`).
- After each caller reply: set `hi` if the reply is clearly Hindi or Hinglish; set `en` if clearly English. Short neutral replies keep the current language.

## 1. Happy path

| Step | State | Clip | Caller then says | Next |
|---|---|---|---|---|
| 0 | (pickup) | wait up to 3 s | hello / speech | play `greet.wav` |
| 1 | GREET | `greet.wav` | YES, INTERESTED | HOOK via `hook.wav` |
| 1 | GREET | same | WHO, IDENTITY, LEAD_SOURCE_Q | `about.wav`, then pending ask (`hook` if still on greet, `intro_short` after hook) |
| 1 | GREET | same | Bare GREETING | `hook.wav` (same as a weak yes) |
| 1 | GREET | same | SILENCE (first) | `hook.wav` (silence ladder resets) |
| 2 | HOOK | `hook.wav` | YES, INTERESTED | OFFER via `offer.wav` |
| 2 | HOOK | same | NO, NOT_INTERESTED | `goodbye.wav`, hang up |
| 3 | OFFER | `offer.wav` | YES_EXPLICIT (or weak yes with ok/alright/theek hai on second ask) | `connecting.wav`, then AI |
| 3 | OFFER | same | NO | `goodbye.wav`, hang up |
| 3 | OFFER | same | MAYBE, PRICE, TECH, WHAT_DOES_IT_DO | `bridge_ai.wav`, then connect ask again |
| 3 | OFFER | same | YES_WEAK, UNCLEAR | `offer_short.wav` (second ask) |

A yes before OFFER only moves the call forward. It never starts the agent.

### Send-info branch

| Trigger | Clip | Caller then says | Next |
|---|---|---|---|
| SEND_INFO at any step | `send_info.wav` | YES_EXPLICIT | `connecting.wav`, AI with `intent=send_details` |
| | | YES_WEAK, UNCLEAR | `offer_short.wav` |
| | | NO | `goodbye.wav`, hang up |

### Busy branch

| Caller says | Clip | Then |
|---|---|---|
| BUSY at any step | `busy_offer.wav` | Listen |
| yes / call later | `callback_ok.wav` | Hang up, `callback_requested` |
| send details | `send_info.wav` → yes | AI handoff |
| no | `goodbye.wav` | Hang up |

## 2. Exits from any step

| Caller says | Clip | Then |
|---|---|---|
| DND | `dnd.wav` | Hang up. `do_not_call`. |
| Wrong number | `goodbye.wav` | Hang up. `wrong_person`. |
| No, not interested | `goodbye.wav` | Hang up. `not_interested`. |
| Silence after greet | `hook.wav` (first), then state retry (`intro_short` / `offer_short` / `busy_offer`), then `hear_you.wav`, keep listening | No hangup. |
| UNCLEAR | `clarify.wav` + short retry for state; second unclear → `send_info.wav` | No hangup. |
| HEAR_CHECK or later hello | `hear_you.wav` | Same state. |
| AI question | `is_this_ai.wav` + pending connect ask | Listen. |
| Voicemail / IVR on first turn | none | Hang up. `voicemail`. |
| Assistant unreachable after `connecting.wav` | `agent_down.wav` | Hang up. `agent_unavailable`. |

Connect-ask clips (preconnect may start here): `offer`, `offer_short`, `bridge_ai`, `send_info`.

## 3. Intents

Same intent table as v2 (YES_EXPLICIT, YES_WEAK, NO, NOT_INTERESTED, BUSY, DND, WRONG_PERSON, LEAD_SOURCE_Q, WHO / IDENTITY, HEAR_CHECK, GREETING, PRICE, TECH, SEND_INFO, WHAT_DOES_IT_DO / MAYBE, AI_QUESTION, VOICEMAIL, SILENCE, UNCLEAR). Precedence: DND and global exits before per-state handling; WHO and AI_QUESTION before bare YES on mixed phrases.

## 4. Rules

- `ScriptedIntro.start()` waits `PICKUP_WAIT_SECONDS` (3 s) for pickup, then plays `greet.wav`. Opening clips protected by the guard: `greet`, `hook`.
- Silence timeout 7 s per step; silence never hangs up.
- Transfer question at most twice: primary ask (`offer` / `send_info` / `bridge_ai`), then `offer_short` or `clarify`.
- Handoff payload: `language`, `last_state`, `intent`, `showed_interest`, `asked_question`, `asked_pricing`, `asked_technology`.

## 5. Clip inventory

Required in both `audio/en/` and `audio/hi/`:

`greet`, `hook`, `intro_short`, `offer`, `offer_short`, `connecting`, `about`, `is_this_ai`, `bridge_ai`, `send_info`, `hear_you`, `clarify`, `busy_offer`, `callback_ok`, `goodbye`, `dnd`, `agent_down`.

Retired v2 names live under `audio/en_retired/` and are not loaded.

## 6. Outcomes and the `call-outcome` webhook

The n8n `call-outcome` workflow routes seven values: `handoff_to_ai`, `callback_requested`, `not_interested`, `do_not_call`, `no_clear_answer`, `no_response`, `hung_up_early`. The dialog keeps its own outcome names in the call record and maps them to those seven for the webhook.

| Internal outcome | When | Webhook `outcome` | Extra fields |
|---|---|---|---|
| `handoff_to_ai` | YES_EXPLICIT at OFFER | `handoff_to_ai` | `language` |
| `send_info` | YES_EXPLICIT at `send_info.wav` | `handoff_to_ai` | `intent=send_details`, `language` |
| `not_interested` | No, or not interested | `not_interested` | |
| `wrong_person` | Wrong number or wrong person | `not_interested` | `reason=wrong_person` |
| `callback_requested` | Busy or a later callback | `callback_requested` | `call_summary`; optional `callback_datetime` |
| `do_not_call` | DND | `do_not_call` | `user_phone_number` |
| `no_clear_answer` | Both asks used without explicit yes | `no_clear_answer` | |
| `no_response` | Caller hung up without answering | `no_response` | |
| `voicemail` | Answering machine or IVR detected | `no_response` | `reason=voicemail` |
| `agent_unavailable` | Assistant unreachable after the yes | `callback_requested` | `call_summary="Assistant unavailable after transfer"` |
| `hung_up_early` | Caller hangs up during greet or hook | `hung_up_early` | |

Every webhook call also carries `user_phone_number`, `duration_seconds`, `language`, `last_state` and `scripted_turns`.

## 7. TTS scripted voice (English copy iteration)

The spoken opener can be driven by Sarvam Bulbul TTS instead of WAVs while you iterate on copy. Caller replies may still be English, Hindi, or Hinglish; only the agent’s scripted speech is English.

| Env | Meaning |
|---|---|
| `SCRIPT_VOICE=recorded` | Default. Play `audio/en/*.wav` (and `audio/hi` when present). |
| `SCRIPT_VOICE=tts` | Synthesize every clip from `script/lines.json` at startup (8 kHz, `language_code=en-IN`). Cache under `tts_cache/`. |
| `SARVAM_API_KEY` | Required for TTS mode. |
| `SARVAM_TTS_MODEL` | Default `bulbul:v4-flash`. |
| `SARVAM_TTS_SPEAKER_EN` | Persona voice id (e.g. `simran_en_customer`). |
| `SARVAM_TTS_PACE` / `SARVAM_TTS_TEMPERATURE` | Optional Bulbul knobs (included in the cache key). |
| `INTENT_LLM=on` | Preferred while iterating with TTS. Recorded production can stay `shadow` until validated. |

JSON shape (English only):

```json
{
  "version": 1,
  "clips": {
    "greet": {
      "text": "Hi, this is garcia from Ensue Soft…",
      "tts_text": "Hi, this is garcia from In-sue Soft…"
    }
  }
}
```

`tts_text` is optional and only for pronunciation. TTS uses `tts_text` when set; recording sheets use `text` only.

**Change copy:** edit `script/lines.json`, recreate the container (`docker compose up -d --force-recreate`). Cache keys include the spoken string and voice settings, so changed lines re-synthesize; unchanged lines stay cache hits. Any missing or failed clip aborts startup (no silent WAV mix).

**Flip back to recordings:** export with `python scripts/export_recording_sheet.py`, record into `audio/en/`, check with `python scripts/check_audio_vs_script.py --write-manifest`, set `SCRIPT_VOICE=recorded`. Flow, handoff, and webhook contract stay the same.

## 8. SCRIPT_FLOW=v4 (sales scenario)

Gated by `SCRIPT_FLOW=v3|v4` (default **v3**). Production stays v3 + recorded WAVs.

| Env | Meaning |
|---|---|
| `SCRIPT_FLOW=v3` | Current GREET→HOOK→OFFER dialog (17 clips). |
| `SCRIPT_FLOW=v4` | Sales path: GREET→HOOK→PITCH→OFFER ladder + handlers (41 clips in `lines.json`). Requires `SCRIPT_VOICE=tts` or WAVs for every v4 name. |
| `SCRIPT_SOFT_REBUTTAL=on` | v4 only: first plain NOT_INTERESTED plays `soft_rebuttal` once; yes → send_info route. Never rebuts DND. Default off. |

**v4 happy path:** greet → yes → hook → yes → pitch_value + pitch_demo + offer (one multi-clip step) → yes → connecting → AI.

**Offer ladder (max 4):** offer → offer_short → offer_alt → offer_final → goodbye. Only non-yes / maybe / unclear advances the ladder. Handlers (price, how_it_works, is_this_ai, …) play their clip and stay on the ask; they do not advance the ladder. Cap 3 handlers, then jump to offer_alt.

**Silence (v4):** still_there → speak_up → no_clear_answer hangup.

**Either/or** (offer_alt, offer_final, busy_offer, not_decision_maker): email/send/details → send_details handoff; call later → callback_ok; other yes → connect. `human_request` yes → callback.

**HEAR / HOLD / WAIT banks (v4):** per-bank cursors (not global `played`). HEAR (`hear_you`, `hear_2`, `hear_3`) cap **3** → goodbye `no_response`. HOLD (`one_moment`, `hold_2`) cap **2** → goodbye `no_response`. WAIT (`one_moment`, `wait_2`) only in CONNECTING handoff wait — no ack cap; exhausted → stay silent until `HANDOFF_MAX_WAIT_S` (default 25) → `agent_down` / unavailable. Hard exit in CONNECTING cancels the pending agent. Post-HEAR silence (~4.5 s) → `intro_short` / `offer_short` once; second → goodbye `no_response`.

## 9. Line router (v4, optional)

Separate from `INTENT_LLM`. Picks a **script clip** when the label is still `UNCLEAR` after rules + intent override.

| Env | Meaning |
|---|---|
| `LINE_ROUTER=off` | Default. Existing `_unclear_v4` / ladder only. |
| `LINE_ROUTER=shadow` | After an UNCLEAR turn, async Sarvam call logs `would_have_played` vs clips actually played (no added reply latency). Pending shadow tasks are awaited up to **1 s** before the call JSON is written. |
| `LINE_ROUTER=on` | Live pick when confidence ≥ 0.8 and `clip_id` ∈ `allowed_clips`. Capped by `LINE_ROUTER_MAX` (default **4**) per call. |

**Router-eligible clips** (metadata in `lines.json`): handlers, clarify bank, short asks (`intro_short`, `offer_short`), next offer-ladder step. Hear/hold/wait bank clips are **not** router-eligible (`router_allowed=false`); those paths stay rule-driven.

**Metadata fields** (optional, backward compatible): `kind`, `states`, `when_to_use`, `yes_means` (`connect` \| `callback` \| `details` \| `continue` \| `choice`), `router_allowed`. For v4 TTS startup, metadata must match `flow.py` (handlers, banks, ladder) or the process exits.

**`yes_means=choice`** (`offer_alt`, `offer_final`, `busy_offer`, `not_decision_maker`): next caller reply resolves via existing either/or rules (details vs callback vs connect).

**Candidate review (offline):** `python scripts/propose_candidates.py` appends `script/candidates.jsonl` from UNCLEAR turns with no good router pick. Humans promote approved rows into `lines.json`; nothing auto-merges.

**Replay gate** before recommending `LINE_ROUTER=on`: `python scripts/replay_router.py` — ≥50 labeled cases, ≥85% agreement, &lt;2% invalid output, p95 &lt;800 ms, zero forbidden picks, no regressions on cases the flow already handles.

## 10. Chat rehearsal (bad→good scenarios)

Before a live call, run the dialog brain offline (same `classify` + v4 `CallFlow` as the scripted phase):

```bash
cd ensue-voice
python scripts/run_dialog_scenarios.py --chat
python scripts/eval_intent.py          # single-utterance rules (tests/data/utterances.jsonl)
```

Scenarios live in `tests/data/dialog_scenarios.jsonl` (CA574 regressions, happy path, Hinglish, safety). Each turn is scored on **intent**, **clips**, **forbidden clips** (e.g. no early `connecting`), and **then** (hangup/ai). Letter grade **A** when scenario pass ≥95% and safety ≥98%. If chat rehearsal passes, the phone path should match unless STT garbles or LLM overrides differ (`INTENT_LLM=on`).

### Background noise / speaker bleed

| Env | Default | Role |
|---|---|---|
| `BARGE_IN_MIN_SPEECH_SECS` | `0.15` | Needs sustained speech before barge-in (not cough/TTS bleed). |
| `VAD_START_SECS` | `0.10` | Silero onset threshold before “user speaking”. |
| `VAD_CONFIDENCE` | `0.75` | VAD confidence (higher = less noise triggering). |
| `VAD_MIN_VOLUME` | `0.65` | Minimum level to count as speech. |
| `VAD_STOP_SECS` | `0.35` | Tail padding before STT final (cleaner segments). |

`stt_noise.py` drops filler/garbage finals when rules say `UNCLEAR`. `INTENT_LLM` **ACCEPT** on `UNCLEAR` requires a rule yes cue or **≥0.92** confidence (blocks bleed misheard as “yes” on call 140645).

**Behavior change:** bare `hello` after greet finishes is **HEAR** (not GREETING→hook). `hi` / `hey` / `namaste` stay GREETING and advance. Pickup ignore for bare hello only while **greet** is playing. Webhook `no_response` is **not** DNC.

**Call JSON:** `reply_latency_ms` = VAD speech-end → first outgoing audio frame (see call log clock notes). Turn fields include `bank`, `bank_index`, `ack_count`.

**Follow-up (not shipped):** proactive `wait_2` ~6 s after connecting if no agent audio yet.

**Fragment merge:** `FRAGMENT_MERGE_MS` (default 500). Short (≤2 words) or UNCLEAR STT finals wait for a continuation; YES_EXPLICIT and hard exits act immediately. LLM prefetch discarded if merge changes text.

**Bare NO at greet/hook:** `no` / `nahi` → `busy_offer` (later yes → webhook `callback_requested`). `not interested` / `don't call` stay hard exits. Early barge (&lt;300 ms) rewinds played/bank caps.

**Claims in copy (do not change without product review):** around the clock, leads within seconds, appointment booking, English and Hindi, details passed to the customer's team, human callback from our team, "business outreach list".

`ack_*` remain loaded in v4 TTS; HOLD/WAIT wire `one_moment` / `hold_2` / `wait_2`.