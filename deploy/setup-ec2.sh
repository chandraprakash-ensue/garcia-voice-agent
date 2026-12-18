#!/usr/bin/env bash
# One-time preparation of a fresh Ubuntu 24.04 EC2 instance.
# Run as the default user (ubuntu):  sudo bash deploy/setup-ec2.sh
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

TARGET_USER="${SUDO_USER:-ubuntu}"

echo "==> System packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get upgrade -y
apt-get install -y ca-certificates curl git gnupg nginx certbot apache2-utils \
  gettext-base rsync unattended-upgrades

echo "==> Docker Engine and the Compose plugin (Docker's apt repository)"
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker
usermod -aG docker "$TARGET_USER"

echo "==> 2 GB swap (headroom for image builds on a 4 GB instance)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "==> nginx"
rm -f /etc/nginx/sites-enabled/default
mkdir -p /var/www/certbot /var/www/voice-dashboard
systemctl enable --now nginx

echo "==> Reload nginx when certificates renew"
install -d /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh <<'HOOK'
#!/bin/sh
systemctl reload nginx
HOOK
chmod +x /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh

echo "==> App folder"
install -d -o "$TARGET_USER" -g "$TARGET_USER" /opt/voice-agent

echo
echo "Done. Log out and back in so '$TARGET_USER' can run docker without sudo."
echo "Then clone both repos into /opt/voice-agent and follow deploy/README.md."
