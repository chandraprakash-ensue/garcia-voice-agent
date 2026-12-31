#!/usr/bin/env bash
# Build and (re)deploy the Java backend, the Python voice agents, the React app,
# nginx and TLS on one EC2 instance. All settings come from server/.env.
# Run from the server checkout, as the ubuntu user:
#   bash deploy/deploy.sh                 deploy everything
#   bash deploy/deploy.sh --create-admin  create the first super admin, then exit
# Safe to re-run after every git pull.
set -euo pipefail

SERVER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY_DIR="$SERVER_DIR/deploy"
NGINX_SITE=/etc/nginx/conf.d/voice-agent.conf
WEB_ROOT=/var/www/voice-dashboard

die() { echo "ERROR: $*" >&2; exit 1; }
step() { echo; echo "==> $*"; }

MODE=deploy
case "${1:-}" in
  "") ;;
  --create-admin) MODE=create-admin ;;
  *) die "Unknown option: $1 (only --create-admin is supported)" ;;
esac

# Reads KEY from a dotenv file without executing it. Last definition wins.
# Quoted values are taken as they are; unquoted ones may end in " # comment".
env_get() {
  local key="$1" file="$2" line
  line="$(grep -E "^[[:space:]]*(export[[:space:]]+)?${key}=" "$file" | tail -n1 || true)"
  [[ -z "$line" ]] && return 0
  line="${line#*=}"
  line="${line%$'\r'}"
  if [[ "$line" =~ ^\"([^\"]*)\"[[:space:]]*(#.*)?$ || "$line" =~ ^\'([^\']*)\'[[:space:]]*(#.*)?$ ]]; then
    line="${BASH_REMATCH[1]}"
  else
    line="${line%%[[:space:]]#*}"
    line="${line%"${line##*[![:space:]]}"}"
  fi
  printf '%s' "$line"
}

# ---------------------------------------------------------------- settings
SE="$SERVER_DIR/.env"
[[ -f "$SE" ]] || die "Create server/.env with the production values (see deploy/README.md)"

# https://host[/path] -> host
host_of() { local u="${1#*://}"; u="${u%%/*}"; printf '%s' "${u%%,*}"; }

TWILIO_PUBLIC_URL="$(env_get TWILIO_PUBLIC_URL "$SE")"
INBOUND_TWILIO_PUBLIC_URL="$(env_get INBOUND_TWILIO_PUBLIC_URL "$SE")"
DASHBOARD_CORS_ORIGINS="$(env_get DASHBOARD_CORS_ORIGINS "$SE")"
VOICE_DOMAIN="$(host_of "$TWILIO_PUBLIC_URL")"
INBOUND_DOMAIN="$(host_of "$INBOUND_TWILIO_PUBLIC_URL")"
DASHBOARD_DOMAIN="$(host_of "$DASHBOARD_CORS_ORIGINS")"
LETSENCRYPT_EMAIL="$(env_get LETSENCRYPT_EMAIL "$SE")"

PARENT_DIR="$(cd "$SERVER_DIR/.." && pwd)"
CLIENT_PANEL_DIR="$(env_get CLIENT_PANEL_DIR "$SE")"
CLIENT_PANEL_DIR="${CLIENT_PANEL_DIR:-$PARENT_DIR/client-panel}"
JAVA_DIR="$(env_get JAVA_DIR "$SE")"
JAVA_DIR="${JAVA_DIR:-$PARENT_DIR/java_voice_agent_backend}"

# Exported so compose uses these exact values: a "$" in a password would
# otherwise be expanded when compose reads server/.env.
DB_URL="$(env_get DB_URL "$SE")"
DB_USERNAME="$(env_get DB_USERNAME "$SE")"
DB_PASSWORD="$(env_get DB_PASSWORD "$SE")"
export DB_URL DB_USERNAME DB_PASSWORD

TWILIO_ACCOUNT_SID="$(env_get TWILIO_ACCOUNT_SID "$SE")"
TWILIO_FROM_NUMBER="$(env_get TWILIO_FROM_NUMBER "$SE")"
OUTBOUND_ROUTES="$(env_get OUTBOUND_ROUTES "$SE")"
INBOUND_ROUTES="$(env_get INBOUND_ROUTES "$SE")"
OUTBOUND_WORKER="$(env_get OUTBOUND_VOICE_WORKER_ID "$SE")"; OUTBOUND_WORKER="${OUTBOUND_WORKER:-outbound-worker}"
INBOUND_WORKER="$(env_get VOICE_WORKER_ID "$SE")"; INBOUND_WORKER="${INBOUND_WORKER:-inbound-worker}"
INBOUND_MODE="$(env_get CALL_HISTORY_MODE "$SE")"; INBOUND_MODE="${INBOUND_MODE:-legacy}"

step "Checking server/.env"
problems=()
need() { local v; v="$(env_get "$1" "$SE")"; [[ -n "$v" && "$v" != CHANGE_ME* ]] || problems+=("$1=$2"); }

[[ "$(env_get APP_ENV "$SE")" == "production" ]] || problems+=("APP_ENV=production")
[[ "$TWILIO_PUBLIC_URL" == https://* && -n "$VOICE_DOMAIN" ]] \
  || problems+=("TWILIO_PUBLIC_URL=https://voice.yourdomain.com      (outbound agent's public host)")
[[ "$DASHBOARD_CORS_ORIGINS" == https://* && -n "$DASHBOARD_DOMAIN" ]] \
  || problems+=("DASHBOARD_CORS_ORIGINS=https://app.yourdomain.com   (the web app's address)")
[[ -z "$INBOUND_TWILIO_PUBLIC_URL" || "$INBOUND_TWILIO_PUBLIC_URL" == https://* ]] \
  || problems+=("INBOUND_TWILIO_PUBLIC_URL=https://inbound.yourdomain.com   (or leave it out to skip the inbound agent)")
[[ "$DASHBOARD_DOMAIN" != "$VOICE_DOMAIN" && ( -z "$INBOUND_DOMAIN" || ( "$INBOUND_DOMAIN" != "$VOICE_DOMAIN" && "$INBOUND_DOMAIN" != "$DASHBOARD_DOMAIN" ) ) ]] \
  || problems+=("TWILIO_PUBLIC_URL, INBOUND_TWILIO_PUBLIC_URL and DASHBOARD_CORS_ORIGINS must use different hosts")
[[ -z "$LETSENCRYPT_EMAIL" || "$LETSENCRYPT_EMAIL" == *@* ]] \
  || problems+=("LETSENCRYPT_EMAIL=you@yourdomain.com   (optional; leave it out for no expiry emails)")

for host in "$VOICE_DOMAIN" "$DASHBOARD_DOMAIN" "$INBOUND_DOMAIN"; do
  [[ "$host" != *.example.com ]] || problems+=("$host is still the example address; use your own domain")
done
if [[ "$DB_URL" != jdbc:postgresql://* || "$DB_URL" == *CHANGE_ME* ]]; then
  problems+=("DB_URL=jdbc:postgresql://<host>:5432/<database>?sslmode=require   (starts with jdbc:)")
elif [[ "$DB_URL" == *:6543/* ]]; then
  problems+=("DB_URL uses port 6543, Supabase's transaction pooler, which breaks migrations. Use the session pooler on 5432.")
fi
need DB_USERNAME "<database user>"
need DB_PASSWORD "<database password>"
need TWILIO_ACCOUNT_SID "AC..."
need TWILIO_AUTH_TOKEN "<Twilio auth token>"
need ELEVENLABS_API_KEY "<ElevenLabs key>"

[[ -f "$CLIENT_PANEL_DIR/package.json" ]] \
  || problems+=("CLIENT_PANEL_DIR=/path/to/client-panel   (no checkout at $CLIENT_PANEL_DIR)")
[[ -f "$JAVA_DIR/compose.yaml" ]] \
  || problems+=("JAVA_DIR=/path/to/java_voice_agent_backend   (no checkout at $JAVA_DIR)")

if [[ -n "$INBOUND_DOMAIN" && "$INBOUND_MODE" != "java" ]]; then
  need ADMIN_USERNAME "<any name>   (the inbound agent needs it unless CALL_HISTORY_MODE=java)"
  need ADMIN_PASSWORD "<long random value>"
fi

# OUTBOUND_ROUTES=<tenant id>:<agent id>[:+<caller number>],...
# INBOUND_ROUTES=<tenant id>:<agent id>:+<called number>,...
UUID='[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
IFS=, read -ra out_routes <<< "${OUTBOUND_ROUTES//[[:space:]]/}"
IFS=, read -ra in_routes <<< "${INBOUND_ROUTES//[[:space:]]/}"
seen_out=" "; seen_in=" "
for r in ${out_routes[@]+"${out_routes[@]}"}; do
  [[ "$r" =~ ^($UUID):($UUID)(:(\+[1-9][0-9]{1,14}))?$ ]] \
    || { problems+=("OUTBOUND_ROUTES entry '$r' is not <tenant id>:<agent id>[:+<caller number>]"); continue; }
  [[ -n "${BASH_REMATCH[6]}" || "$TWILIO_FROM_NUMBER" =~ ^\+[1-9][0-9]{1,14}$ ]] \
    || problems+=("TWILIO_FROM_NUMBER=+<your Twilio number>   (used by OUTBOUND_ROUTES entries without a number)")
  IFS=: read -r tenant agent _ <<< "$r"
  [[ "$seen_out" != *" $tenant:$agent "* ]] || problems+=("OUTBOUND_ROUTES lists agent $agent twice")
  seen_out+="$tenant:$agent "
done
for r in ${in_routes[@]+"${in_routes[@]}"}; do
  [[ "$r" =~ ^($UUID):($UUID):(\+[1-9][0-9]{1,14})$ ]] \
    || { problems+=("INBOUND_ROUTES entry '$r' is not <tenant id>:<agent id>:+<called number>"); continue; }
  number="${r##*:}"
  [[ "$seen_in" != *" $number "* ]] || problems+=("INBOUND_ROUTES lists number $number twice")
  seen_in+="$number "
done

if (( ${#problems[@]} )); then
  echo "server/.env needs these values:" >&2
  printf '  %s\n' "${problems[@]}" >&2
  exit 1
fi

# Features that stay off without these. Not fatal.
missing_opt() { local k; for k in "$@"; do [[ -n "$(env_get "$k" "$SE")" ]] || printf '%s ' "$k"; done; }
m="$(missing_opt RECORDING_S3_ENDPOINT RECORDING_S3_REGION RECORDING_S3_BUCKET RECORDING_S3_ACCESS_KEY RECORDING_S3_SECRET_KEY)"
[[ -z "$m" ]] || echo "  note: no recording playback without: $m"
m="$(missing_opt RESEND_API_KEY RESEND_FROM_EMAIL TWILIO_VERIFY_SERVICE_SID)"
[[ -z "$m" ]] || echo "  note: new tenants cannot verify email/phone, so cannot call, without: $m"

# Internal secrets nobody needs to choose. Created once and kept in server/.env.
ensure_secret() {
  local key="$1" value
  value="$(env_get "$key" "$SE")"
  if [[ -z "$value" ]]; then
    if [[ "$key" == JWT_SECRET ]]; then value="$(openssl rand -base64 48)"; else value="$(openssl rand -hex 32)"; fi
    [[ -z "$(tail -c1 "$SE")" ]] || echo >> "$SE"
    printf '%s=%s\n' "$key" "$value" >> "$SE"
    echo "  generated $key and saved it in server/.env"
  fi
  (( ${#value} >= 32 )) || die "$key in server/.env is too short. Delete the line and deploy.sh will generate one."
  export "$key=$value"
}
chmod 600 "$SE"
for key in JWT_SECRET JAVA_DISPATCH_TOKEN OUTBOUND_JAVA_SERVICE_TOKEN JAVA_SERVICE_TOKEN; do
  ensure_secret "$key"
done

# ---------------------------------------------------------- Java settings
# Worker routes tell Java which agent uses which voice worker and number. Java
# refuses to start if a worker is listed without a route, so workers appear only
# once a route exists. Tokens stay as ${...} and are read from the environment.
JAVA_PROPERTIES_FILE="$DEPLOY_DIR/.generated/java.properties"
export JAVA_PROPERTIES_FILE
mkdir -p "$DEPLOY_DIR/.generated"
{
  echo "# Generated by deploy.sh from server/.env. Do not edit."
  echo "app.auth.allowed-origins=https://$DASHBOARD_DOMAIN"
  echo "server.forward-headers-strategy=framework"
  echo "spring.jpa.show-sql=false"
  w=0
  if (( ${#out_routes[@]} )); then
    echo "app.internal.workers[$w].id=$OUTBOUND_WORKER"
    echo "app.internal.workers[$w].token=\${OUTBOUND_JAVA_SERVICE_TOKEN}"
    i=0
    for r in "${out_routes[@]}"; do
      IFS=: read -r tenant agent number <<< "$r"
      echo "app.outbound.routes[$i].tenant-id=$tenant"
      echo "app.outbound.routes[$i].agent-id=$agent"
      echo "app.outbound.routes[$i].worker-id=$OUTBOUND_WORKER"
      echo "app.outbound.routes[$i].caller-number=${number:-$TWILIO_FROM_NUMBER}"
      echo "app.outbound.routes[$i].worker-url=http://agent:7861"
      i=$((i + 1))
    done
    w=$((w + 1))
  fi
  if (( ${#in_routes[@]} )); then
    echo "app.internal.workers[$w].id=$INBOUND_WORKER"
    echo "app.internal.workers[$w].token=\${JAVA_SERVICE_TOKEN}"
    i=0
    for r in "${in_routes[@]}"; do
      IFS=: read -r tenant agent number <<< "$r"
      echo "app.internal.workers[$w].routes[$i].tenant-id=$tenant"
      echo "app.internal.workers[$w].routes[$i].agent-id=$agent"
      echo "app.internal.workers[$w].routes[$i].twilio-account-sid=$TWILIO_ACCOUNT_SID"
      echo "app.internal.workers[$w].routes[$i].called-number=$number"
      i=$((i + 1))
    done
  fi
} > "$JAVA_PROPERTIES_FILE"
chmod 644 "$JAVA_PROPERTIES_FILE"   # the container reads it as user 10001

java_compose=(docker compose --project-directory "$JAVA_DIR" --env-file "$SE"
  -f "$JAVA_DIR/compose.yaml" -f "$DEPLOY_DIR/compose.java.yml")
python_compose=(docker compose --project-directory "$SERVER_DIR" --env-file "$SE"
  -f "$SERVER_DIR/docker-compose.yml" -f "$DEPLOY_DIR/compose.python.yml")
if [[ -n "$INBOUND_DOMAIN" ]]; then python_compose+=(--profile inbound); fi

docker network inspect voice-net >/dev/null 2>&1 || docker network create voice-net >/dev/null

step "Building the Java backend"
"${java_compose[@]}" build agent-server

# ----------------------------------------------------- first super admin
if [[ "$MODE" == create-admin ]]; then
  step "Creating the super admin"
  read -rp "Admin email: " BOOTSTRAP_ADMIN_EMAIL
  read -rsp "Admin password (8 to 128 characters): " BOOTSTRAP_ADMIN_PASSWORD; echo
  export BOOTSTRAP_ADMIN_EMAIL BOOTSTRAP_ADMIN_PASSWORD
  name=voice-create-admin
  docker rm -f "$name" >/dev/null 2>&1 || true
  trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
  "${java_compose[@]}" run -d --no-deps --name "$name" \
    -e SPRING_PROFILES_ACTIVE=bootstrap-admin \
    -e BOOTSTRAP_ADMIN_EMAIL -e BOOTSTRAP_ADMIN_PASSWORD agent-server >/dev/null
  for _ in $(seq 60); do
    logs="$(docker logs "$name" 2>&1 || true)"
    if [[ "$logs" == *"Super admin provisioned successfully"* ]]; then
      echo "  Super admin created. Sign in at https://$DASHBOARD_DOMAIN"; exit 0
    elif [[ "$logs" == *"Super admin already exists"* ]]; then
      echo "  That super admin already exists. The password was not changed."; exit 0
    fi
    [[ "$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null)" == true ]] || break
    sleep 2
  done
  docker logs --tail 40 "$name" >&2 || true
  die "The super admin was not created (see the log above)"
fi

step "Starting the Java backend"
# Recreated every time: compose does not notice changes to the routes file.
"${java_compose[@]}" up -d --force-recreate agent-server
java_ok=""
for _ in $(seq 60); do
  if curl -fsS --max-time 3 http://127.0.0.1:9091/actuator/health >/dev/null 2>&1; then java_ok=1; break; fi
  sleep 2
done
if [[ -z "$java_ok" ]]; then
  "${java_compose[@]}" logs --tail 60 agent-server >&2 || true
  die "The Java backend did not become healthy within 2 minutes (see the log above). The web app and nginx were not changed."
fi
echo "  Java is healthy"

# ------------------------------------------------------- voice containers
step "Building and starting the voice agents"
mkdir -p "$SERVER_DIR/recordings" "$SERVER_DIR/tts_cache"
"${python_compose[@]}" up -d --build --remove-orphans

# ---------------------------------------------------------------- web app
step "Building the web app"
# The empty values stop anything in an old client-panel/.env from being baked
# into the public JavaScript. The app talks only to the Java API.
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e npm_config_cache=/tmp/.npm \
  -e VITE_AUTH_API_URL="https://$DASHBOARD_DOMAIN" \
  -e VITE_ADMIN_USERNAME= -e VITE_ADMIN_PASSWORD= \
  -e VITE_SUPABASE_URL= -e VITE_SUPABASE_ANON_KEY= \
  -e VITE_VOICE_API_URL= -e VITE_CHANDRA_API_URL= \
  -v "$CLIENT_PANEL_DIR":/app -w /app \
  node:22-alpine sh -c "npm ci --no-audit --no-fund && npm run build"

sudo rsync -a --delete "$CLIENT_PANEL_DIR/dist/" "$WEB_ROOT/"

# ------------------------------------------------------------ nginx + TLS
ALL_DOMAINS="$VOICE_DOMAIN $DASHBOARD_DOMAIN${INBOUND_DOMAIN:+ $INBOUND_DOMAIN}"
export ALL_DOMAINS DASHBOARD_DOMAIN

install_site() {
  local file="$1"
  local backup=""
  if sudo test -f "$NGINX_SITE"; then
    backup="$(mktemp)"; sudo cp "$NGINX_SITE" "$backup"
  fi
  sudo install -m 644 "$file" "$NGINX_SITE"
  if ! sudo nginx -t; then
    if [[ -n "$backup" ]]; then sudo install -m 644 "$backup" "$NGINX_SITE"; else sudo rm -f "$NGINX_SITE"; fi
    die "nginx rejected the generated config; the previous config was restored"
  fi
  [[ -n "$backup" ]] && rm -f "$backup"
  sudo systemctl reload nginx
}

tmp_conf="$(mktemp)"
trap 'rm -f "$tmp_conf"' EXIT

missing=()
for d in $ALL_DOMAINS; do
  sudo test -f "/etc/letsencrypt/live/$d/fullchain.pem" || missing+=("$d")
done

if (( ${#missing[@]} )); then
  step "Requesting TLS certificates for: ${missing[*]}"
  if [[ -n "$LETSENCRYPT_EMAIL" ]]; then
    certbot_contact=(--email "$LETSENCRYPT_EMAIL")
  else
    echo "  (no LETSENCRYPT_EMAIL: registering without an email, so no expiry notices)"
    certbot_contact=(--register-unsafely-without-email)
  fi
  envsubst '${ALL_DOMAINS}' < "$DEPLOY_DIR/nginx/00-common.conf.template" > "$tmp_conf"
  install_site "$tmp_conf"
  for d in "${missing[@]}"; do
    sudo certbot certonly --webroot -w /var/www/certbot -d "$d" \
      "${certbot_contact[@]}" --agree-tos --non-interactive
  done
fi

step "Writing the nginx site"
{
  envsubst '${ALL_DOMAINS}' < "$DEPLOY_DIR/nginx/00-common.conf.template"
  echo
  AGENT_DOMAIN="$VOICE_DOMAIN" AGENT_PORT=7860 \
    envsubst '${AGENT_DOMAIN} ${AGENT_PORT}' < "$DEPLOY_DIR/nginx/agent.conf.template"
  if [[ -n "$INBOUND_DOMAIN" ]]; then
    echo
    AGENT_DOMAIN="$INBOUND_DOMAIN" AGENT_PORT=7862 \
      envsubst '${AGENT_DOMAIN} ${AGENT_PORT}' < "$DEPLOY_DIR/nginx/agent.conf.template"
  fi
  echo
  envsubst '${DASHBOARD_DOMAIN}' < "$DEPLOY_DIR/nginx/dashboard.conf.template"
} > "$tmp_conf"
install_site "$tmp_conf"

# ------------------------------------------------------------ smoke test
step "Checks"
failed=0
# expect <description> <accepted HTTP codes> <curl args...>
expect() {
  local what="$1" want="$2" code; shift 2
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@" || true)"
  if [[ " $want " == *" $code "* ]]; then echo "  ok    $what"
  else echo "  FAIL  $what (HTTP $code, expected $want)"; failed=1; fi
}
# The voice agents take a while to load their models. Any HTTP answer will do.
wait_port() {
  local _; for _ in $(seq 45); do
    [[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "http://127.0.0.1:$1/" || true)" == 000 ]] || return 0
    sleep 2
  done
}
wait_port 7860
expect "web app"                       "200" "https://$DASHBOARD_DOMAIN/"
expect "Java API asks for a login"     "401" "https://$DASHBOARD_DOMAIN/api/v1/auth/me"
# An empty sign-up is a 400. A 403 means Java saw it as cross-origin, which would
# block every request the web app makes. (Sign-in alone is no test of this: its
# origin is allowed separately.)
expect "Java accepts the web app"      "400" -X POST -H "Origin: https://$DASHBOARD_DOMAIN" \
  -H "Content-Type: application/json" -d '{}' "https://$DASHBOARD_DOMAIN/api/v1/auth/register"
expect "internal API is private"       "404" "https://$DASHBOARD_DOMAIN/api/v1/internal/calls"
expect "outbound rejects unsigned calls" "403" -X POST -d 'CallSid=test' \
  "https://$VOICE_DOMAIN/twilio/outbound/00000000-0000-0000-0000-000000000000/status"
if [[ -n "$INBOUND_DOMAIN" ]]; then
  wait_port 7862
  expect "inbound rejects unsigned calls" "403" -X POST -d 'CallSid=test' "https://$INBOUND_DOMAIN/twilio/inbound"
fi

echo
if (( failed )); then
  echo "Deployed, but some checks failed. Look at the logs:"
  echo "  docker logs --tail 100 \$(docker ps -qf name=agent-server)"
  echo "  docker compose --project-directory $SERVER_DIR logs --tail 100"
else
  echo "Deployed."
fi
echo "  Web app:          https://$DASHBOARD_DOMAIN"
echo "  Outbound agent:   https://$VOICE_DOMAIN"
if [[ -n "$INBOUND_DOMAIN" ]]; then echo "  Inbound webhook:  https://$INBOUND_DOMAIN/twilio/inbound  (set this in the Twilio number's Voice config)"; fi
if (( ! ${#out_routes[@]} )); then
  echo
  echo "No agent can place calls yet: OUTBOUND_ROUTES is empty in server/.env (see deploy/README.md, step 6)."
fi
exit "$failed"
