#!/usr/bin/env bash
# Step 6: daily backups of the database and uploaded photos. Run: sudo bash 06-backups.sh
source "$(dirname "$0")/config.sh"
need_root
HERE="$(cd "$(dirname "$0")/.." && pwd)"
install -m 750 "$HERE/scripts/shop-backup" /usr/local/sbin/shop-backup
install -m 644 "$HERE/systemd/shop-backup.service" "$HERE/systemd/shop-backup.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now shop-backup.timer
say "Making the first backup now"
/usr/local/sbin/shop-backup
systemctl list-timers shop-backup.timer --no-pager | head -n 3
ok "daily backups at 03:30. Download copies off the server regularly (DEPLOY.md)."
