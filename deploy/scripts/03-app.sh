#!/usr/bin/env bash
# Step 3 (and every later update): install a release file made by deploy/make_release.py.
#   sudo bash 03-app.sh /root/shop-release-YYYYMMDD-HHMM.tar.gz
# Unpacks into a new folder (older releases stay for rollback), installs Python packages, links the server .env,
# backs up the database (when it already has data), runs migrations and collectstatic, checks the settings, then
# switches the site to the new release and restarts it. Nothing is deleted except releases older than the last 5.
source "$(dirname "$0")/config.sh"
need_root
TARBALL="${1:-}"
[ -f "$TARBALL" ] || fail "give the release file, for example: sudo bash 03-app.sh /root/shop-release-20261209-1200.tar.gz"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
ensure_env "$HERE/shop.env.example"
[ -n "$(get_env POSTGRES_PASSWORD)" ] || fail "run 02-database.sh first."

STAMP="$(date +%Y%m%d-%H%M%S)"
NEW="$RELEASES/$STAMP"
say "Unpacking release into $NEW"
install -d -m 755 "$NEW"
tar -xzf "$TARBALL" -C "$NEW" --no-same-owner
[ -f "$NEW/manage.py" ] || fail "this file is not a shop release (manage.py missing)."
[ ! -e "$NEW/.env" ] || fail "the release contains a .env file; it must not. Make it again with make_release.py."
ln -s "$ENV_FILE" "$NEW/.env"
chown -R root:"$APP_USER" "$NEW"
find "$NEW" -type d -exec chmod 750 {} +
find "$NEW" -type f -exec chmod 640 {} +   # the shop user can read the code but not change it

say "Python packages"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$NEW/requirements-server.txt"
"$VENV/bin/python" -m compileall -q "$NEW" >/dev/null || true   # the code folder is read-only for the shop user
ok "packages installed"

PREVIOUS="$(readlink -f "$APP" 2>/dev/null || true)"
run_new() { (cd "$NEW" && runuser -u "$APP_USER" -- "$VENV/bin/python" manage.py "$@"); }

say "Checking production settings"
run_new check --deploy --fail-level ERROR

if [ -n "$PREVIOUS" ]; then
    say "Backing up the database before changing it"
    run_new backup_db
fi

say "Database migrations"
run_new migrate --noinput

say "Static files"
run_new collectstatic --noinput -v 0
chmod -R g+rX,o-rwx "$STATIC_DIR"
ok "static files collected in $STATIC_DIR"

say "Switching the site to this release"
ln -sfn "$NEW" "$APP.tmp" && mv -T "$APP.tmp" "$APP"
install -m 755 "$HERE/scripts/shop-manage" /usr/local/bin/shop-manage
if systemctl list-unit-files shop-web.service >/dev/null 2>&1 && systemctl is-enabled -q shop-web 2>/dev/null; then
    systemctl restart shop-web shop-worker
    sleep 2
    systemctl is-active -q shop-web || { journalctl -u shop-web -n 40 --no-pager; fail "the website did not start (see above). Roll back with: sudo bash rollback.sh"; }
    ok "website restarted"
fi

say "Removing releases older than the last 5"
ls -1dt "$RELEASES"/*/ | tail -n +6 | while read -r old; do
    [ "$(readlink -f "$old")" = "$(readlink -f "$APP")" ] || rm -rf -- "$old"
done
ok "release $STAMP is live. Previous: ${PREVIOUS:-none}"
