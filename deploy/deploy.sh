#!/usr/bin/env bash
# Build and (re)deploy the voice agents, the dashboard, nginx and TLS.
# Run on the EC2 instance from the server checkout, as the ubuntu user:
#   bash deploy/deploy.sh
# Safe to re-run after every git pull.
set -euo pipefail

SERVER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY_DIR="$SERVER_DIR/deploy"
NGINX_SITE=/etc/nginx/conf.d/voice-agent.conf
HTPASSWD=/etc/nginx/voice-dashboard.htpasswd
WEB_ROOT=/var/www/voice-dashboard

die() { echo "ERROR: $*" >&2; exit 1; }
step() { echo; echo "==> $*"; }

# Reads KEY from a dotenv file without executing it. Last definition wins.
env_get() {
  local key="$1" file="$2" line
  line="$(grep -E "^[[:space:]]*(export[[:space:]]+)?${key}=" "$file" | tail -n1 || true)"
  [[ -z "$line" ]] && return 0
  line="${line#*=}"
  line="${line%$'\r'}"
  if [[ "$line" =~ ^\"(.*)\"$ || "$line" =~ ^\'(.*)\'$ ]]; then
    line="${BASH_REMATCH[1]}"
  fi
  printf '%s' "$line"
}

basic_b64() { printf '%s:%s' "$1" "$2" | base64 -w0; }

# ---------------------------------------------------------------- settings
[[ -f "$DEPLOY_DIR/deploy.env" ]] || die "Create deploy/deploy.env from deploy/deploy.env.example"
[[ -f "$SERVER_DIR/.env" ]] || die "Create server/.env with the production values (see deploy/README.md)"

DE="$DEPLOY_DIR/deploy.env"
SE="$SERVER_DIR/.env"
VOICE_DOMAIN="$(env_get VOICE_DOMAIN "$DE")"
INBOUND_DOMAIN="$(env_get INBOUND_DOMAIN "$DE")"
DASHBOARD_DOMAIN="$(env_get DASHBOARD_DOMAIN "$DE")"
LETSENCRYPT_EMAIL="$(env_get LETSENCRYPT_EMAIL "$DE")"
CLIENT_PANEL_DIR="$(env_get CLIENT_PANEL_DIR "$DE")"
VITE_SUPABASE_URL="$(env_get VITE_SUPABASE_URL "$DE")"
VITE_SUPABASE_ANON_KEY="$(env_get VITE_SUPABASE_ANON_KEY "$DE")"

for v in VOICE_DOMAIN DASHBOARD_DOMAIN LETSENCRYPT_EMAIL CLIENT_PANEL_DIR VITE_SUPABASE_URL VITE_SUPABASE_ANON_KEY; do
  [[ -n "${!v}" ]] || die "$v is empty in deploy/deploy.env"
done
[[ -f "$CLIENT_PANEL_DIR/package.json" ]] || die "No client-panel checkout at $CLIENT_PANEL_DIR"

# ------------------------------------------------- check server/.env values
step "Checking server/.env against deploy.env"
problems=()
[[ "$(env_get APP_ENV "$SE")" == "production" ]] || problems+=("APP_ENV=production")
[[ "$(env_get TWILIO_PUBLIC_URL "$SE")" == "https://$VOICE_DOMAIN" ]] \
  || problems+=("TWILIO_PUBLIC_URL=https://$VOICE_DOMAIN")
[[ "$(env_get DASHBOARD_CORS_ORIGINS "$SE")" == *"https://$DASHBOARD_DOMAIN"* ]] \
  || problems+=("DASHBOARD_CORS_ORIGINS=https://$DASHBOARD_DOMAIN")

OUT_USER="$(env_get ADMIN_USERNAME "$SE")"
OUT_PASS="$(env_get ADMIN_PASSWORD "$SE")"
[[ -n "$OUT_USER" && -n "$OUT_PASS" ]] || problems+=("ADMIN_USERNAME and ADMIN_PASSWORD (long random values)")

if [[ -n "$INBOUND_DOMAIN" ]]; then
  [[ "$(env_get INBOUND_TWILIO_PUBLIC_URL "$SE")" == "https://$INBOUND_DOMAIN" ]] \
    || problems+=("INBOUND_TWILIO_PUBLIC_URL=https://$INBOUND_DOMAIN")
  [[ "$(env_get DASHBOARD_SERVERS "$SE")" == *"https://$DASHBOARD_DOMAIN/voice/inbound"* ]] \
    || problems+=("DASHBOARD_SERVERS=[{\"id\":\"inbound-server\",\"label\":\"Inbound\",\"agent_slug\":\"inbound-server\",\"api_url\":\"https://$DASHBOARD_DOMAIN/voice/inbound\",\"direction\":\"inbound\"}]")
  IN_USER="$(env_get INBOUND_ADMIN_USERNAME "$SE")"; IN_USER="${IN_USER:-$OUT_USER}"
  IN_PASS="$(env_get INBOUND_ADMIN_PASSWORD "$SE")"; IN_PASS="${IN_PASS:-$OUT_PASS}"
fi

if (( ${#problems[@]} )); then
  echo "server/.env needs these values:" >&2
  printf '  %s\n' "${problems[@]}" >&2
  exit 1
fi

# The admin password must never be baked into the public dashboard bundle.
for f in "$CLIENT_PANEL_DIR"/.env "$CLIENT_PANEL_DIR"/.env.*; do
  [[ -f "$f" && "$f" != *.example ]] || continue
  if grep -qE '^[[:space:]]*VITE_ADMIN_(USERNAME|PASSWORD)=' "$f"; then
    die "$f sets VITE_ADMIN_*. Remove it: nginx adds the admin login on the server side."
  fi
done

# ------------------------------------------------------- voice containers
step "Building and starting the voice agents"
compose=(docker compose --project-directory "$SERVER_DIR" -f "$SERVER_DIR/docker-compose.yml")
if [[ -n "$INBOUND_DOMAIN" ]]; then compose+=(--profile inbound); fi
mkdir -p "$SERVER_DIR/recordings" "$SERVER_DIR/tts_cache"
"${compose[@]}" up -d --build --remove-orphans

# --------------------------------------------------------------- dashboard
step "Building the dashboard"
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e npm_config_cache=/tmp/.npm \
  -e VITE_SUPABASE_URL="$VITE_SUPABASE_URL" \
  -e VITE_SUPABASE_ANON_KEY="$VITE_SUPABASE_ANON_KEY" \
  -e VITE_VOICE_API_URL="https://$DASHBOARD_DOMAIN/voice/outbound" \
  -v "$CLIENT_PANEL_DIR":/app -w /app \
  node:22-alpine sh -c "npm ci --no-audit --no-fund && npm run build"

sudo rsync -a --delete "$CLIENT_PANEL_DIR/dist/" "$WEB_ROOT/"

# ------------------------------------------------------- dashboard login
if ! sudo test -s "$HTPASSWD"; then
  step "Creating the dashboard login (nginx)"
  read -rp "Dashboard username: " dash_user
  sudo htpasswd -c -B "$HTPASSWD" "$dash_user"
  sudo chown root:www-data "$HTPASSWD"
  sudo chmod 640 "$HTPASSWD"
fi

# ------------------------------------------------------------ nginx + TLS
ALL_DOMAINS="$VOICE_DOMAIN $DASHBOARD_DOMAIN${INBOUND_DOMAIN:+ $INBOUND_DOMAIN}"
export ALL_DOMAINS DASHBOARD_DOMAIN

install_site() {
  local file="$1"
  local backup=""
  if sudo test -f "$NGINX_SITE"; then
    backup="$(mktemp)"; sudo cp "$NGINX_SITE" "$backup"
  fi
  # Root-only: the rendered site holds the admin login (base64).
  sudo install -m 600 "$file" "$NGINX_SITE"
  if ! sudo nginx -t; then
    if [[ -n "$backup" ]]; then sudo install -m 600 "$backup" "$NGINX_SITE"; else sudo rm -f "$NGINX_SITE"; fi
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
  envsubst '${ALL_DOMAINS}' < "$DEPLOY_DIR/nginx/00-common.conf.template" > "$tmp_conf"
  install_site "$tmp_conf"
  for d in "${missing[@]}"; do
    sudo certbot certonly --webroot -w /var/www/certbot -d "$d" \
      --email "$LETSENCRYPT_EMAIL" --agree-tos --non-interactive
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
    INBOUND_DASHBOARD_BLOCK="$(INBOUND_ADMIN_B64="$(basic_b64 "$IN_USER" "$IN_PASS")" \
      envsubst '${DASHBOARD_DOMAIN} ${INBOUND_ADMIN_B64}' < "$DEPLOY_DIR/nginx/dashboard-inbound.block.template")"
  else
    INBOUND_DASHBOARD_BLOCK=""
  fi
  echo
  INBOUND_DASHBOARD_BLOCK="$INBOUND_DASHBOARD_BLOCK" \
  OUTBOUND_ADMIN_B64="$(basic_b64 "$OUT_USER" "$OUT_PASS")" \
    envsubst '${DASHBOARD_DOMAIN} ${OUTBOUND_ADMIN_B64} ${INBOUND_DASHBOARD_BLOCK}' \
    < "$DEPLOY_DIR/nginx/dashboard.conf.template"
} > "$tmp_conf"
install_site "$tmp_conf"

# ------------------------------------------------------------ smoke test
step "Health checks"
sleep 5
for d in "$VOICE_DOMAIN" ${INBOUND_DOMAIN:+"$INBOUND_DOMAIN"}; do
  if curl -fsS --max-time 10 "https://$d/health" >/dev/null; then
    echo "  ok    https://$d/health"
  else
    echo "  FAIL  https://$d/health  (check: docker compose logs)"
  fi
done

echo
echo "Deployed."
echo "  Dashboard:        https://$DASHBOARD_DOMAIN"
echo "  Outbound agent:   https://$VOICE_DOMAIN"
if [[ -n "$INBOUND_DOMAIN" ]]; then echo "  Inbound webhook:  https://$INBOUND_DOMAIN/twilio/inbound  (set this in the Twilio number's Voice config)"; fi
