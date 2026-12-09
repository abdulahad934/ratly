#!/usr/bin/env bash
# Step 2: the PostgreSQL database and its user, with a random password stored only in /etc/shop/shop.env.
# Never deletes or replaces an existing database. Run: sudo bash 02-database.sh
source "$(dirname "$0")/config.sh"
need_root
HERE="$(cd "$(dirname "$0")/.." && pwd)"
ensure_env "$HERE/shop.env.example"

say "Database user"
if runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='${DB_USER}'" | grep -q 1; then
    ok "user ${DB_USER} already exists (password unchanged)"
    [ -n "$(get_env POSTGRES_PASSWORD)" ] || fail "POSTGRES_PASSWORD is empty in $ENV_FILE but the user exists. Set it there."
else
    PASS="$(openssl rand -hex 24)"
    # Sent on standard input, so the password never appears in the process list or shell history.
    runuser -u postgres -- psql -v ON_ERROR_STOP=1 -q <<SQL
CREATE ROLE ${DB_USER} LOGIN PASSWORD '${PASS}';
SQL
    set_env POSTGRES_PASSWORD "$PASS"
    unset PASS
    ok "user ${DB_USER} created; password saved in $ENV_FILE"
fi

say "Database"
if runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'" | grep -q 1; then
    ok "database ${DB_NAME} already exists (left as it is)"
else
    runuser -u postgres -- createdb --owner="$DB_USER" --encoding=UTF8 --template=template0 "$DB_NAME"
    ok "database ${DB_NAME} created"
fi
runuser -u postgres -- psql -q -d "$DB_NAME" -c "REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT ALL ON SCHEMA public TO ${DB_USER};"
# PostgreSQL listens only on this server (Ubuntu's default); the firewall does not open port 5432.
ok "step 2 finished. Next: upload the release file, then sudo bash 03-app.sh /root/shop-release-....tar.gz"
