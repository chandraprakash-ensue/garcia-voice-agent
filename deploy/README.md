# Deploying to AWS EC2

One instance runs all three repos behind nginx with Let's Encrypt TLS.

```
https://app.example.com      the web app (client-panel)
     /api/v1/*               -> 127.0.0.1:8081  java_voice_agent_backend
     /api/v1/internal/*      -> 404 (private)
https://voice.example.com    Twilio only: /ws, /twilio/*  -> 127.0.0.1:7860 (outbound)
https://inbound.example.com  Twilio only: /ws, /twilio/*  -> 127.0.0.1:7862 (inbound, optional)
```

Java and the voice agents call each other over a private Docker network,
`voice-net`. Java stores everything in PostgreSQL, which is not on the instance.

## 1. Before you start

| Need | Notes |
|---|---|
| EC2 instance | Ubuntu Server 24.04 (x86), 8 GB RAM such as `m7i.large`, 40 GB gp3, an Elastic IP |
| Security group | 22 from your IP only; 80 and 443 from anywhere. Do not open 7860-7863, 8081 or 9091 |
| DNS | A records for the hosts above, pointing at the Elastic IP |
| PostgreSQL | RDS, or Supabase through its **session** pooler (port 5432, not 6543) |
| S3 bucket | Private, for call recordings |
| ElevenLabs, Twilio | API key; account SID, auth token and a phone number |
| Resend, Twilio Verify | Email and SMS codes. A tenant cannot call until both are verified |

## 2. Prepare the instance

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
git clone <java-repo-url> java_voice_agent_backend
```

Clone the reviewed commits fresh. Don't copy a working folder from a laptop.

## 3. Configuration: `server/.env`

This is the only settings file. The other two repos need none: `deploy.sh`
passes them what they need, and ignores any `.env` or `local-secrets.properties`
in the Java checkout.

```bash
cp /opt/voice-agent/server/.env.production.example /opt/voice-agent/server/.env
nano /opt/voice-agent/server/.env
```

Replace every `CHANGE_ME`, and set these. Edit a line that already exists rather
than adding a second copy.

```dotenv
APP_ENV=production

# deploy.sh takes the hosts from these URLs. They must all be different.
TWILIO_PUBLIC_URL=https://voice.example.com
DASHBOARD_CORS_ORIGINS=https://app.example.com

DB_URL=jdbc:postgresql://<host>:5432/<database>?sslmode=require
DB_USERNAME=
DB_PASSWORD=

TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_FROM_NUMBER=+1...
ELEVENLABS_API_KEY=

RESEND_API_KEY=
RESEND_FROM_EMAIL=
TWILIO_VERIFY_SERVICE_SID=

KEEP_LOCAL_RECORDINGS=false
RECORDING_S3_ENDPOINT=https://s3.ap-south-1.amazonaws.com
RECORDING_S3_REGION=ap-south-1
RECORDING_S3_BUCKET=
RECORDING_S3_ACCESS_KEY=
RECORDING_S3_SECRET_KEY=
```

`deploy.sh` stops with a list of anything required that is missing, before it
builds anything. It generates `JWT_SECRET`, `JAVA_DISPATCH_TOKEN`,
`JAVA_SERVICE_TOKEN` and `OUTBOUND_JAVA_SERVICE_TOKEN` if they are empty, and
saves them in this file. Keep them: changing `JWT_SECRET` signs everyone out.

Optional: `LETSENCRYPT_EMAIL`, and `CLIENT_PANEL_DIR` / `JAVA_DIR` if the other
checkouts are not next to `server/`.

## 4. Create the super admin

```bash
cd /opt/voice-agent/server
bash deploy/deploy.sh --create-admin
```

It asks for an email and password. This first run also creates the database
tables.

## 5. Deploy

```bash
bash deploy/deploy.sh
```

The order is Java, voice agents, web app, certificates and nginx, then checks.
If Java does not become healthy, it stops there and leaves the web app and nginx
as they were. Running it accepts the Let's Encrypt terms of service.

## 6. Let an agent make calls

Java needs an explicit route for every agent, so repeat this for each new one:

1. Sign up as a tenant in the web app, then verify the email and phone.
2. As super admin, approve the tenant. This grants the free credit.
3. As the tenant, create a draft agent with an ElevenLabs voice ID.
4. Find the IDs in the browser's address bar: the tenant ID when a super admin
   opens that tenant's agents (`/accounts/<tenant id>/agents`), and the agent ID
   when the tenant edits the agent (`/agents/<agent id>/edit`).
5. Add the pair to `server/.env` and run `bash deploy/deploy.sh` again:
   ```dotenv
   OUTBOUND_ROUTES=<tenant id>:<agent id>,<tenant id>:<another agent id>:+12025550100
   ```
   The caller number is `TWILIO_FROM_NUMBER` unless the entry gives its own.
6. Publish the agent in the web app and place a call.

## 7. Inbound calls (optional)

```dotenv
INBOUND_TWILIO_PUBLIC_URL=https://inbound.example.com
CALL_HISTORY_MODE=java
INBOUND_ROUTES=<tenant id>:<agent id>:+<the Twilio number people call>
```

Re-run `deploy.sh`. In Twilio, set the number's "A call comes in" webhook to
`POST https://inbound.example.com/twilio/inbound`, and its call status callback
to `POST https://inbound.example.com/twilio/status`.

With `CALL_HISTORY_MODE=legacy` the inbound agent runs without Java and logs to
Supabase, so its calls do not appear in the web app.

## Updating

```bash
cd /opt/voice-agent
for r in server client-panel java_voice_agent_backend; do git -C $r pull --ff-only; done
bash server/deploy/deploy.sh
```

A deploy that changes the voice agents restarts them and drops calls in
progress. Java applies its own database migrations when it starts, so take a
database backup before updating it.

## Operating

```bash
docker ps
docker logs -f --tail 200 $(docker ps -qf name=agent-server)      # Java
docker logs -f --tail 200 $(docker ps -qf name=server-agent)      # outbound
docker logs -f --tail 200 $(docker ps -qf name=server-inbound)    # inbound
curl -s http://127.0.0.1:9091/actuator/health                     # Java health
sudo certbot renew --dry-run                                      # renewals run on a timer
```

Don't start the services with a plain `docker compose up`. That skips the
production overlays (`compose.java.yml`, `compose.python.yml`), which keep the
ports private and turn off Java's `dev` profile.

## Notes

* **Scaling.** Live call state is held in memory, so scale up to a larger
  instance, not out to several.
* **`server/recordings/`** holds the voice agents' delivery journal as well as
  audio. Don't delete it: calls not yet sent to Java would be lost.
* **Prometheus and Grafana** are in the Java repo's compose file. `deploy.sh`
  does not start them.
