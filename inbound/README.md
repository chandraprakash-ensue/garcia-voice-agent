# Inbound Voice Agent (`ensue-voice/inbound`)

Dedicated Twilio inbound server package sharing the core Pipecat, Sarvam/ElevenLabs/Groq, recording, and Supabase stack in `../app/`.

## Layout
- `config.py`: Inbound runtime defaults, `INBOUND_OPENING_MODE` (`welcome_clip` vs `direct_ai`), `INBOUND_FALLBACK_NUMBER`, and clip inventory.
- `prompts.py`: Inbound-specific system prompt and handoff instructions.
- `webhook.py`: `POST /twilio/inbound` webhook returning `<Start><Recording>` + tokenized `<Connect><Stream url="wss://.../ws/{token}">` TwiML with `X-Twilio-Signature` enforcement.
- `startup.py`: 0s pickup welcome clip (`inbound_greet`) + parallel live-AI connect + hold cadence (`one_moment`, `wait_2`).
- `fallback.py`: Human transfer via Twilio `<Dial>` and `agent_down` fallback playback when `PLAY_RECORDINGS=false`.
- `dev_bridge.py`: Dev-only CLI (`python -m inbound.dev_bridge`) and `POST /dev/inbound-bridge` route (active when `ENVIRONMENT=development`; disabled when `ENVIRONMENT=production`) that calls your phone from your US local DID and `<Dial>`-bridges you onto your US toll-free number on answer.
- `server.py` / `__main__.py`: Container/CLI entrypoint (`python -m inbound --host 0.0.0.0 --port 7860`), omitting `POST /dialout` and enforcing `SecurityGateASGI` + Basic auth.
- `script/lines.json`: Inbound clip script manifest.
- `.env.example`: Environment template for `inbound-agent`.

## Tests
```sh
python -u tests/inbound_agent/test_twiml_and_auth.py
python -u tests/inbound_agent/test_call_startup.py
python -u tests/inbound_agent/test_dev_bridge.py
```

## Dev Testing From Outside the US/Canada (`ENVIRONMENT=development`)
When `ENVIRONMENT=development` (or `ENVIROMENT=development`) and your mobile carrier cannot dial `+1 8xx` directly, call your phone from your existing US local Twilio DID and bridge straight into the inbound number:
```sh
python -m inbound.dev_bridge +919870560334 +18005550100
```
Set `ENVIRONMENT=production` before go-live to disable the dev bridge everywhere. See `docs/inbound_architecture.md` for Twilio Console setup and Exotel/Plivo India migration details.

## Running
```sh
docker compose --env-file inbound/.env --profile inbound up --build -d inbound-agent
```

Point Twilio Phone Number -> Voice Configuration -> **A call comes in** (Webhook `HTTP POST`) to:
`https://<INBOUND_TWILIO_PUBLIC_URL>/twilio/inbound`
