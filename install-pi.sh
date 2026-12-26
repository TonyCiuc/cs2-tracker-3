#!/usr/bin/env bash
# Install (or update) CS2 Tracker, with its Portfolio, as a service on a
# Raspberry Pi / Debian.
#
#   sudo ./install-pi.sh                  # dedicated system user "cs2tracker" (recommended)
#   sudo ./install-pi.sh --current-user   # run as the user who called sudo
#
# Safe to run again (idempotent): it updates the code and keeps the data.
#   App + data: /opt/cs2tracker   (the app keeps its database and data/ beside
#               its code; an update never touches cs2tracker.db, data/portfolio/,
#               data/secrets/, data/request_speed.json or .env)
#   Keys:       /opt/cs2tracker/data/secrets  (owner-only, 0700; on Linux the
#               files are plain JSON, readable by the service user only:
#               DPAPI encryption exists on Windows alone)
#   Settings:   /etc/cs2tracker.env  (port, bind address, allowed names; no secrets)
# The app listens on 127.0.0.1:5000 by default. For LAN access see
# deploy/cs2tracker.service.
set -euo pipefail

APP_DIR=/opt/cs2tracker
ENV_FILE=/etc/cs2tracker.env
UNIT=/etc/systemd/system/cs2tracker.service
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_USER=cs2tracker

usage() { sed -n '2,19p' "$0"; }

case "${1:-}" in
  "") ;;
  --current-user)
    RUN_USER="${SUDO_USER:-}"
    if [ -z "$RUN_USER" ] || [ "$RUN_USER" = root ]; then
      echo "--current-user: run this with sudo from your normal account." >&2
      exit 1
    fi ;;
  -h|--help) usage; exit 0 ;;
  *) usage; exit 1 ;;
esac

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run with sudo: sudo $0 $*" >&2
  exit 1
fi

echo "== packages"
apt-get update -qq
# the app is standard-library Python; brotli lets Skinport answer, certifi
# fixes certificate errors on older builds
apt-get install -y -qq python3 python3-brotli python3-certifi rsync

if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "Python 3.11 or newer is needed (Raspberry Pi OS Bookworm or later)." >&2
  exit 1
fi

echo "== user: $RUN_USER"
if ! id -u "$RUN_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP_DIR" --no-create-home --shell /usr/sbin/nologin "$RUN_USER"
fi
RUN_GROUP="$(id -gn "$RUN_USER")"

if systemctl is-active --quiet cs2tracker 2>/dev/null; then
  echo "== stopping the running service for the update"
  systemctl stop cs2tracker
fi

echo "== app files -> $APP_DIR"
install -d -m 0750 -o "$RUN_USER" -g "$RUN_GROUP" "$APP_DIR"
# Excluded paths are neither copied NOR deleted by --delete: that is what
# keeps the data across updates. Anchored (/...) = only at the top level.
rsync -a --delete \
  --exclude '/cs2tracker.db*' --exclude '/data/portfolio/' --exclude '/data/secrets/' \
  --exclude '/data/request_speed.json' --exclude '/backups/' --exclude '.env' \
  --exclude '*.db-wal' --exclude '*.db-shm' --exclude '__pycache__/' --exclude '*.pyc' \
  --exclude '.git/' --exclude '.claude/' --exclude '.scratch/' --exclude '.venv/' \
  --exclude '.pytest_cache/' --exclude '/portfolio/data/' --exclude '*.xlsx' \
  --exclude '/portfolio/gc/node_modules/' \
  "$SRC_DIR/" "$APP_DIR/"
chown -R "$RUN_USER:$RUN_GROUP" "$APP_DIR"
chmod -R u=rwX,g=rX,o= "$APP_DIR"
install -d -m 0700 -o "$RUN_USER" -g "$RUN_GROUP" "$APP_DIR/data/secrets"

# The Storage Units reader (portfolio/gc, full build 19 Oct 2026): its two npm
# packages, exactly as package-lock.json pins them, installed by the service
# user with no install scripts. Without Node.js the app still runs; Settings
# then says Storage Units can't be read.
echo "== Storage Units reader"
if command -v npm >/dev/null 2>&1; then
  install -d -m 0700 -o "$RUN_USER" -g "$RUN_GROUP" "$APP_DIR/data/npm-cache"
  if runuser -u "$RUN_USER" -- env HOME="$APP_DIR" npm_config_cache="$APP_DIR/data/npm-cache" \
       bash -c "cd '$APP_DIR/portfolio/gc' && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error"; then
    echo "   installed (node $(node --version))"
  else
    echo "   npm ci failed: Storage Units can't be read until it works (the rest of the app is fine)"
  fi
else
  echo "   Node.js is not installed: sudo apt install -y nodejs npm, then run this again to read Storage Units"
fi

echo "== settings -> $ENV_FILE"
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<'ENV'
# CS2 Tracker settings (no secrets here). Restart after editing:
#   sudo systemctl restart cs2tracker
CS2T_PORT=5000
# 127.0.0.1 = this Pi only. 0.0.0.0 = any device on your network (trusted networks only:
# the app has no login of its own).
CS2T_HOST=127.0.0.1
# With CS2T_HOST=0.0.0.0, list the names you type in the browser to reach the Pi,
# comma-separated, no ports (e.g. raspberrypi.local,192.168.1.50). Requests
# addressed to any other name are refused (DNS-rebinding protection).
CS2T_ALLOWED_HOSTS=
ENV
  chmod 0644 "$ENV_FILE"
fi

echo "== service"
sed -e "s|@APP_DIR@|$APP_DIR|g" -e "s|@RUN_USER@|$RUN_USER|g" -e "s|@RUN_GROUP@|$RUN_GROUP|g" \
    "$APP_DIR/deploy/cs2tracker.service" > "$UNIT"
chmod 0644 "$UNIT"
systemctl daemon-reload
systemctl enable cs2tracker >/dev/null
systemctl restart cs2tracker

echo
echo "Done. Status:  systemctl status cs2tracker"
echo "      Logs:    journalctl -u cs2tracker -f"
echo "      Open:    http://127.0.0.1:5000/ on the Pi"
