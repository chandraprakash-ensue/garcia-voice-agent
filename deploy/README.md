# Deploying to AWS EC2

One instance runs everything: the outbound agent, the inbound agent, the
dashboard, and nginx with Let's Encrypt TLS.

```
https://voice.example.com      Twilio only: /ws, /twilio/*, /health  -> 127.0.0.1:7860 (outbound)
https://inbound.example.com    Twilio only: /ws, /twilio/*, /health  -> 127.0.0.1:7862 (inbound)
https://dashboard.example.com  nginx login, then the dashboard
     /voice/outbound/(api/*|dialout|health)                          -> 127.0.0.1:7860
     /voice/inbound/(api/*|health)                                   -> 127.0.0.1:7862
```

The voice processes only listen on 127.0.0.1. The dashboard never holds the
voice server's admin password. nginx checks the dashboard login, then adds
`ADMIN_USERNAME`/`ADMIN_PASSWORD` to the request it forwards.

## 1. Launch the instance

| Setting | Value |
|---|---|
| Region | `ap-south-1` (Mumbai) |
| AMI | Ubuntu Server 24.04 LTS, 64-bit (x86) |
| Type | `c7i.large` for production, `t3.medium` for a trial |
| Storage | 30 GB gp3 |
| Elastic IP | Allocate one and associate it |

Security group, inbound rules:

| Port | Source |
|---|---|
| 22 | Your IP only (or none, if you use SSM Session Manager) |
| 80 | 0.0.0.0/0 and ::/0 |
| 443 | 0.0.0.0/0 and ::/0 |

Do not open 7860 or 7862.

## 2. DNS

Create A records for `voice.`, `inbound.` and `dashboard.` pointing at the
Elastic IP. Wait until they resolve. The certificate step needs them.

## 3. Prepare the instance

```bash
ssh ubuntu@<elastic-ip>
sudo apt-get update && sudo apt-get install -y git
git clone <server-repo-url> /tmp/server && sudo bash /tmp/server/deploy/setup-ec2.sh && rm -rf /tmp/server
exit   # log back in so the docker group applies
```

```bash
cd /opt/voice-agent
git clone <server-repo-url> server
git clone <client-panel-repo-url> client-panel
```

Clone the reviewed commits fresh. Don't copy a working folder from a laptop.

## 4. Configuration: `server/.env`

All settings live in one file, `server/.env`. docker compose and `deploy.sh`
both read it.

```bash
cp /opt/voice-agent/server/.env.production.example /opt/voice-agent/server/.env
nano /opt/voice-agent/server/.env
```

Replace every `CHANGE_ME` with **newly rotated** keys. Then set these values,
replacing `example.com` with your domains. Edit the line if it already exists
rather than adding a second copy.

```dotenv
APP_ENV=production
ENV=production

# deploy.sh takes the three domains from these URLs.
TWILIO_PUBLIC_URL=https://voice.example.com
INBOUND_TWILIO_PUBLIC_URL=https://inbound.example.com    # leave out to skip the inbound agent
DASHBOARD_CORS_ORIGINS=https://dashboard.example.com

# Long random values, e.g.  openssl rand -hex 24
ADMIN_USERNAME=voice-admin
ADMIN_PASSWORD=

# Lets the dashboard list the inbound agent, through the dashboard host.
DASHBOARD_SERVERS=[{"id":"inbound-server","label":"Inbound","agent_slug":"inbound-server","api_url":"https://dashboard.example.com/voice/inbound","direction":"inbound"}]

# Optional, used only by deploy.sh:
# LETSENCRYPT_EMAIL=you@example.com       # certificate expiry notices; none if left out
# VITE_SUPABASE_ANON_KEY=...              # if client-panel/.env doesn't already have it
# VITE_SUPABASE_URL=https://<project>.supabase.co   # default: SUPABASE_DASHBOARD_URL
# CLIENT_PANEL_DIR=/opt/voice-agent/client-panel    # default: ../client-panel

# Recordings go to S3 (create the bucket in ap-south-1 first).
KEEP_LOCAL_RECORDINGS=false
RECORDING_S3_REGION=ap-south-1
RECORDING_S3_BUCKET=
RECORDING_S3_ACCESS_KEY=
RECORDING_S3_SECRET_KEY=
```

```bash
chmod 600 /opt/voice-agent/server/.env
```

The dashboard needs the Supabase **anon** key at build time. `deploy.sh` looks
for `VITE_SUPABASE_ANON_KEY` in `server/.env`, then in `client-panel/.env`.
Put it in either one. It ends up in the public JavaScript, so `deploy.sh`
refuses a service-role key.

`deploy.sh` checks these values first and stops with a list of anything that is
missing, before it builds anything. Write each line as `KEY=value`, with no
spaces around `=`.

Never put `VITE_ADMIN_USERNAME` or `VITE_ADMIN_PASSWORD` in any client-panel
`.env` file. Vite bakes `VITE_*` values into the public JavaScript, and
`deploy.sh` refuses to build if it finds them.

## 5. Deploy

```bash
cd /opt/voice-agent/server
bash deploy/deploy.sh
```

On the first run it asks for a dashboard username and password, which are stored
as a bcrypt hash in `/etc/nginx/voice-dashboard.htpasswd`. It then gets the TLS
certificates. Running it accepts the Let's Encrypt terms of service for
`LETSENCRYPT_EMAIL`.

## 6. Twilio

* Inbound number, Voice, "A call comes in": Webhook, `POST`,
  `https://inbound.example.com/twilio/inbound`
* Outbound calls are placed from the dashboard. The TwiML points Twilio at
  `wss://voice.example.com/ws/<token>` on its own.

## Updating

```bash
cd /opt/voice-agent/server && git pull
cd /opt/voice-agent/client-panel && git pull
cd /opt/voice-agent/server && bash deploy/deploy.sh
```

## Operating

```bash
cd /opt/voice-agent/server
docker compose --profile inbound ps
docker compose --profile inbound logs -f --tail 200 agent
docker compose --profile inbound logs -f --tail 200 inbound-agent
sudo certbot renew --dry-run          # renewals run on a systemd timer
sudo htpasswd -B /etc/nginx/voice-dashboard.htpasswd <user>   # add or reset a dashboard login
```

If you change `ADMIN_PASSWORD`, re-run `deploy.sh` so nginx forwards the new value.

## Notes

* **Scaling.** Live call state is held in memory, so scale up to a larger
  instance (for example `c7i.xlarge`), not out to several. Load-test concurrent
  calls before go-live.
* **Local recordings.** With `KEEP_LOCAL_RECORDINGS=true`, playback links point
  at `/api/recordings/play` on the public voice host, which this setup closes.
  Use S3 in production.
* **Supabase.** The dashboard reads calls directly with the anon key. Make sure
  row-level security limits what that key can read.
