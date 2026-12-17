# Production environment

| File | Use |
|------|-----|
| `production.env` | **Send / copy-paste:** full production values (secrets). **Not in git.** |
| `.env.production` | Same content as `production.env` (alternate name). **Not in git.** |
| `.env.production.example` | Structure only — safe to share in repo |
| `.env` | Local dev (keep recordings on disk) |

**On the server:** paste the file contents into `ensue-voice/.env` (or whatever your process loads).

**Recording behavior:** `KEEP_LOCAL_RECORDINGS=false` + `RECORDING_S3_*` uploads call WAVs to S3 and drops local copies after upload.

**Before go-live:** set real `TWILIO_PUBLIC_URL` / `LOCAL_SERVER_URL` (not ngrok) and `DASHBOARD_CORS_ORIGINS`.