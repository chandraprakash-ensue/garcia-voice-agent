# Inbound Voice Agent Architecture & Migration Guide

This document explains how the Twilio US Toll-Free (`+1 8xx`) inbound replica in `ensue-voice` is structured, how `ENVIRONMENT=development` vs `ENVIRONMENT=production` controls the India testing bridge, what to configure in Twilio Console and `.env`, and how to migrate or expand later to Indian numbers via **Exotel** or **Plivo**.

---

## 1. Current Architecture (Two Replicas, One Core Engine)

Outbound (`Chandra-server`) and Inbound (`Inbound-TollFree`) run as separate Docker Compose services backed by the same core Pipecat + Sarvam/ElevenLabs/Groq pipeline in `app/`, with inbound-only orchestration isolated in `inbound/`.

```mermaid
flowchart LR
    USCaller["US / Canada Caller (+1 8xx)"] --> TwilioUS["Twilio US Toll-Free"]
    TwilioUS -->|"POST /twilio/inbound (HTTPS)"| TunnelIn["Inbound Public HTTPS Host (:7862)"]
    TunnelIn -->|"X-Twilio-Signature verified TwiML + single-use wss://.../ws/{token}"| InboundSrv["inbound-agent (python -m inbound)"]
    InboundSrv -->|"SecurityGateASGI + ScriptedIntro (0s welcome_clip) + Sarvam/Groq"| Core["Shared Core Engine (app/)"]
    Core --> Supabase["Supabase (voice_calls direction=inbound) + S3 Recordings"]

    AdminDev["Developer Phone (+91) in ENVIRONMENT=development"] -.->|"inbound.dev_bridge calls +91 via US Local DID"| TwilioLocal["Twilio US Local DID"]
    TwilioLocal -.->|"On Answer: TwiML Dial"| TwilioUS

    Dash["React Dashboard (port 5173)"] -->|"Scope: Chandra-server (:7860)"| OutboundSrv["agent (python -m agent)"]
    Dash -->|"Scope: Inbound-TollFree (:7862, dialout disabled)"| InboundSrv
```

### Package Responsibilities

* **`inbound/` (Inbound-only code & assets)**
  * [`inbound/__main__.py`](../inbound/__main__.py) & [`inbound/server.py`](../inbound/server.py): Bootstraps `python -m inbound` with inbound defaults, verifies `ADMIN_USERNAME`/`ADMIN_PASSWORD` at startup, and calls `agent.serve()`.
  * [`inbound/config.py`](../inbound/config.py): Loads `INBOUND_*` overrides, `inbound/.env`, `.env.inbound`, and safe inbound defaults before falling back to shared keys in `.env`. Exposes `runtime_environment()` (`ENVIRONMENT` / `ENVIROMENT` -> `"development"` or `"production"`).
  * [`inbound/prompts.py`](../inbound/prompts.py): Inbound assistant system prompt and live-agent handoff instruction.
  * [`inbound/webhook.py`](../inbound/webhook.py): `POST /twilio/inbound` webhook returning `<Start><Recording channels="dual">` and `<Connect><Stream url="wss://.../ws/{token}">`.
  * [`inbound/startup.py`](../inbound/startup.py): Immediate `0 s` pickup welcome (`inbound_greet` from [`inbound/script/lines.json`](../inbound/script/lines.json)) running in parallel with Sarvam/ElevenLabs connection, hold reassurance cadence (`one_moment`, `wait_2`), and `direct_ai` (`PLAY_RECORDINGS=false`) support.
  * [`inbound/fallback.py`](../inbound/fallback.py): Twilio `<Dial>` transfer to `INBOUND_FALLBACK_NUMBER` and `agent_down` fallback playback when live AI times out (`HANDOFF_MAX_WAIT_S=20`, `SARVAM_CONNECT_TIMEOUT_SECS=15`).
  * [`inbound/dev_bridge.py`](../inbound/dev_bridge.py): Dev-only call bridge (`python -m inbound.dev_bridge` CLI and `POST /dev/inbound-bridge` HTTP route) active only when `ENVIRONMENT=development`.
* **`app/` (Shared core & security middleware)**
  * [`app/ws_auth.py`](../app/ws_auth.py) & [`app/server_security.py`](../app/server_security.py): `SecurityGateASGI` blocks unauthenticated playground routes (`/`, `/client/*`, `/start`, `/api/offer`, `/ws-client*`) and authenticates `/ws` upgrades via single-use HMAC stream token or `X-Twilio-Signature`.
  * [`app/twilio_recording.py`](../app/twilio_recording.py): Strict `X-Twilio-Signature` validation (`403` when strict) on `POST /twilio/recording`.
  * [`app/dashboard_api.py`](../app/dashboard_api.py): Omits `POST /dialout` when `CALL_DIRECTION=inbound`; enforces HTTP Basic Auth on `/api/recordings/play`, `/api/recordings/signed-url`, `/api/metrics/latency`, and `DELETE /api/calls/{call_id}`.
  * [`app/call_store.py`](../app/call_store.py) & [`voice-agent-poc/supabase/schema.sql`](../../voice-agent-poc/supabase/schema.sql): Stores `direction` (`inbound`/`outbound`) and separates logs under `voice_agents.slug = inbound-server` (`Inbound-TollFree`).

---

## 2. `ENVIRONMENT=development` vs `ENVIRONMENT=production`

| Behavior | `ENVIRONMENT=development` | `ENVIRONMENT=production` |
| :--- | :--- | :--- |
| **Indian-phone dev bridge CLI (`python -m inbound.dev_bridge`)** | **Enabled** — calls `+91...` from your US local DID and `<Dial>`s `+1 8xx...` on answer. | **Disabled (fails closed)** — raises `RuntimeError` so calls cannot bridge to `+91`. |
| **`POST /dev/inbound-bridge`** | **Registered** (protected by Basic Auth `require_admin`). | **Not registered (`404`)**. |
| **`POST /dialout` & Browser Playground** | **Disabled** (stays off on `inbound-agent`). | **Disabled**. |
| **Webhook & `/ws` Auth (`APP_ENV=production`)** | **Enforced** (`X-Twilio-Signature` + HMAC `/ws/{token}` stay active so Twilio webhooks work securely). | **Enforced**. |

> Keep `APP_ENV=production` in `inbound/.env` (or `.env`) even while setting `ENVIRONMENT=development` for bridge testing. That way `POST /twilio/inbound`, `/twilio/recording`, `/ws`, and `/api/recordings/play` remain hardened while `dev_bridge` is unlocked only for testing.

---

## 3. `.env` Variables & Twilio Console Setup

### A. Variables to paste into `ensue-voice/.env` (or `inbound/.env`)
Copy from the bottom of [`ensue-voice/.env.example`](../.env.example) (or copy [`inbound/.env.example`](../inbound/.env.example) to `inbound/.env`):

1. `ENVIRONMENT=development` during India bridge testing (`ENVIRONMENT=production` before public launch).
2. `INBOUND_TWILIO_PUBLIC_URL=https://<your-inbound-https-host>` and `INBOUND_LOCAL_SERVER_URL=https://<your-inbound-https-host>` (pointing to host port `7862`, separate from outbound's port `7860` host).
3. `TWILIO_INBOUND_NUMBER=+18XXXXXXXXX` (your newly purchased Twilio US Toll-Free number).
4. `DEV_BRIDGE_FROM_NUMBER=+1XXXXXXXXXX` (your existing Twilio US local DID; falls back to `TWILIO_FROM_NUMBER` if run locally via CLI).
5. `INBOUND_FALLBACK_NUMBER=` (optional E.164 human transfer destination if Sarvam/ElevenLabs is unavailable).
6. `INBOUND_SARVAM_AGENT_API_KEY`, `INBOUND_SARVAM_ORG_ID`, `INBOUND_SARVAM_WORKSPACE_ID`, `INBOUND_SARVAM_APP_ID` (your inbound-prompt Sarvam dashboard agent).
7. `ADMIN_USERNAME` and `ADMIN_PASSWORD` (required on startup).
8. In `voice-agent-poc/dashboard/.env`, add `VITE_INBOUND_API_URL=https://<your-inbound-https-host>` and apply `voice-agent-poc/supabase/schema.sql`.

### B. Exact Settings in Twilio Console (after buying `+1 8xx`)
Go to **Twilio Console -> Phone Numbers -> Manage -> Active Numbers -> [Your +1 8xx Number] -> Configure**:

* **Voice Configuration -> Configure with:** `Webhook, TwiML Bin, Function, Studio Flow, Proxy Service`
* **A Call Comes In:** `Webhook` | URL: `https://<INBOUND_TWILIO_PUBLIC_URL>/twilio/inbound` | HTTP Method: `HTTP POST`
* **Primary handler fails (optional):** Leave blank unless you have a static TwiML Bin saying the line is temporarily unavailable.
* **Call Status Changes (optional):** Not needed for call recordings — `<Start><Recording>` in TwiML already passes `recordingStatusCallback="https://<INBOUND_TWILIO_PUBLIC_URL>/twilio/recording"` per call.
* **Voice Geo-Permissions:** No special international outbound permission is needed for customers calling *in* to `+1 8xx`, **except** while testing `ENVIRONMENT=development` with `dev_bridge` ringing `+91` India (ensure **India** is enabled under **Voice -> Settings -> Geo Permissions** in Twilio Console).

---

## 4. Migrating / Expanding Later to India (`Exotel` or `Plivo`)

### Why US (`+1 8xx`) and India (`1800` / `+91`) must stay segregated
1. **Domestic Toll-Free Scope:** US `+1 8xx` is reachable within US/Canada (and blocked/billed from India); Indian `1800` / `+91 800` is domestic-only and unreachable reliably from outside India.
2. **TRAI / DoT Compliance & KYC:** Twilio `+91 800` requires an outside-India termination address and caller ISD support, making it unsuitable for standard domestic India support. Production Indian `1800` or Indian virtual DIDs should be provisioned via an Indian TRAI-compliant provider such as **Exotel** (or **Plivo** India) after business KYC (COI, PAN, GST/MSME, authorized signatory).
3. **Separate Prompts, Accents, Fallbacks & Slugs:** US callers (`LANGUAGE_LOCK=en`, US greeting/hours, US fallback DID) should stay isolated from Indian callers (English + optional Hindi/Hinglish switching, Indian Sarvam TTS voice, `+91` fallback queue, separate `VOICE_AGENT_SLUG` like `inbound-in`).

### How the current architecture supports Exotel / Plivo cleanly

The Pipecat voice pipeline (`app/agent.py`, `SarvamAgentBridge`, `ElevenLabsAgentBridge`, `ScriptedIntro`, `call_store.py`, `recording_store.py`, and dashboard `direction` filtering) is **already provider-agnostic** — Pipecat 1.15.0 also ships built-in transport serializers for `twilio`, `plivo`, and `exotel`.

To add an India inbound replica alongside `inbound-agent` without breaking US inbound:

| Component | Twilio US (`inbound/`, port `7862`) | Plivo India Migration | Exotel India Migration |
| :--- | :--- | :--- | :--- |
| **Webhook Endpoint** | `POST /twilio/inbound` -> TwiML `<Start><Recording>` + `<Connect><Stream>` | `POST /plivo/inbound` returning Plivo XML `<Stream>` + record callback, validated via `X-Plivo-Signature`. | Exotel App Bazaar **Voicebot Applet** (connects via `wss://.../ws-exotel` + HTTP Passthru metadata). |
| **Audio Wire & Clips** | `ClipWire` (`CLIP_DELIVERY=buffered`, whole u-law clips + Twilio `mark` events). | Plivo WebSocket frame serializer (`-t plivo`) + audio pacing tuned to Plivo stream chunking. | Exotel WebSocket serializer (`-t exotel`, 8 kHz 16-bit base64 PCM `media` frames) with `CLIP_DELIVERY=paced` (`20 ms` pacing already implemented in [`app/script.py`](../app/script.py)). |
| **Recording & Fallback** | `POST /twilio/recording` + Twilio REST `<Dial>` transfer. | Plivo recording callback + Plivo REST live call transfer XML. | Exotel `StatusCallback` / recording download API + Exotel call transfer applet/API. |
| **Deployment** | Container `inbound-agent` (`VOICE_AGENT_SLUG=inbound-server`). | Separate Compose service (e.g. `inbound-india`, port `7863`, `VOICE_AGENT_SLUG=inbound-in`, dedicated `inbound_india/` package or provider adapter). | Same segregated Compose service (`inbound-india`, port `7863`), reusing `app/` + Supabase `voice_calls`. |
