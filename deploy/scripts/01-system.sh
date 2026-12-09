#!/usr/bin/env bash
# Step 1: system packages, the "shop" user, folders, firewall and automatic security updates.
# Safe to run again. Run on the server: sudo bash 01-system.sh
source "$(dirname "$0")/config.sh"
need_root
. /etc/os-release
[ "${ID:-}" = ubuntu ] || fail "this script is written for Ubuntu (found ${PRETTY_NAME:-unknown})."

say "Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-dev build-essential libpq-dev libjpeg-dev zlib1g-dev \
    postgresql postgresql-contrib redis-server nginx certbot ufw fail2ban unattended-upgrades \
    curl rsync ca-certificates tzdata
ok "packages installed (Python $(python3 -V | cut -d' ' -f2), $(psql -V | cut -d' ' -f3- ), $(nginx -v 2>&1 | cut -d/ -f2))"

say "Time zone: Asia/Dhaka"
timedatectl set-timezone Asia/Dhaka || true

say "Creating the shop user and folders"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$BASE" --shell /usr/sbin/nologin "$APP_USER"
usermod -aG "$APP_USER" www-data   # lets Nginx read photos and reach the website's socket
install -d -m 755 -o root -g root "$BASE" "$RELEASES"
install -d -m 750 -o "$APP_USER" -g "$APP_USER" "$STATIC_DIR"
install -d -m 750 -o "$APP_USER" -g "$APP_USER" "$DATA"
install -d -m 770 -o "$APP_USER" -g "$APP_USER" "$DATA/media"
install -d -m 700 -o "$APP_USER" -g "$APP_USER" "$DATA/private" "$DATA/backups"
install -d -m 755 /var/www/certbot

say "Redis (shared memory for sign-in limits) on this server only"
systemctl enable --now redis-server
redis-cli ping | grep -q PONG && ok "redis is running"

say "Firewall: allow SSH, HTTP and HTTPS only"
ufw allow OpenSSH >/dev/null
ufw allow 'Nginx Full' >/dev/null
ufw --force enable >/dev/null
ufw status | sed -n '1,12p'

say "Automatic security updates and SSH brute-force protection"
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true
systemctl enable --now fail2ban
ok "step 1 finished. Next: sudo bash 02-database.sh"
