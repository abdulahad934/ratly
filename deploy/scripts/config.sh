#!/usr/bin/env bash
# shellcheck disable=SC2034  # these settings are used by the scripts that source this file
# Shared settings for the deployment scripts. Change DOMAIN here (or run: sudo DOMAIN=example.com ./script.sh).
DOMAIN="${DOMAIN:-avenzonet.com}"
APP_USER=shop
BASE=/srv/shop                # code: releases/<date>/, "app" points at the current one
RELEASES="$BASE/releases"
APP="$BASE/app"
VENV="$BASE/venv"
STATIC_DIR="$BASE/static"
DATA=/var/lib/shop            # uploaded photos, private exports, backups (kept between releases)
ENV_DIR=/etc/shop
ENV_FILE="$ENV_DIR/shop.env"
DB_NAME=shop
DB_USER=shop

set -euo pipefail

say()  { printf '\n\033[1;33m== %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32mOK\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mSTOPPED:\033[0m %s\n' "$*" >&2; exit 1; }

need_root() { [ "$(id -u)" -eq 0 ] || fail "run this with sudo (or as root)."; }

# Set KEY=value in the server .env file (values here are only letters, digits, "-" and "_").
set_env() {
    local key="$1" value="$2"
    if grep -q "^${key}=" "$ENV_FILE"; then
        sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
    else
        printf '%s=%s\n' "$key" "$value" >> "$ENV_FILE"
    fi
}

get_env() { grep "^$1=" "$ENV_FILE" 2>/dev/null | head -n1 | cut -d= -f2-; }

# Create /etc/shop/shop.env from the template once, with a new random SECRET_KEY. Never overwrites it.
ensure_env() {
    local template="$1"
    install -d -m 750 -o root -g "$APP_USER" "$ENV_DIR"
    if [ ! -f "$ENV_FILE" ]; then
        sed "s/__DOMAIN__/${DOMAIN}/g" "$template" > "$ENV_FILE"
        set_env SECRET_KEY "$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')"
        ok "created $ENV_FILE with a new secret key"
    fi
    chown root:"$APP_USER" "$ENV_FILE"
    chmod 640 "$ENV_FILE"
}

# Run "manage.py ..." as the shop user, in the current release.
manage() { (cd "$APP" && runuser -u "$APP_USER" -- "$VENV/bin/python" manage.py "$@"); }
