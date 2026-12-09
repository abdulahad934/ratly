#!/usr/bin/env bash
# One time only: bring the shop's existing data (accounts, orders, products, settings) and photos from your
# computer into the new, empty server database.
#   sudo bash import-data.sh /root/shop-data.json /root/shop-media.tar.gz
# Refuses to run if the server database already has accounts or orders. Deletes the uploaded files afterwards,
# because they contain customer data and password hashes.
source "$(dirname "$0")/config.sh"
need_root
DATA_FILE="${1:-}"; MEDIA_FILE="${2:-}"
[ -f "$DATA_FILE" ] || fail "give the data file made by export_shop_data, for example /root/shop-data.json"

say "Importing data"
TMP="$DATA/private/import-$$.json"
install -m 600 -o "$APP_USER" -g "$APP_USER" "$DATA_FILE" "$TMP"
manage import_shop_data "$TMP" || { rm -f "$TMP"; fail "import stopped; nothing was changed."; }
rm -f "$TMP"
manage check_stock

if [ -n "$MEDIA_FILE" ]; then
    [ -f "$MEDIA_FILE" ] || fail "$MEDIA_FILE not found"
    say "Copying photos"
    runuser -u "$APP_USER" -- tar -xzf "$MEDIA_FILE" -C "$DATA/media" --no-same-owner --no-same-permissions
    chmod -R u=rwX,g=rwX,o= "$DATA/media"
    ok "photos copied to $DATA/media"
fi

say "Deleting the uploaded copies (they contain customer data)"
shred -u "$DATA_FILE" 2>/dev/null || rm -f "$DATA_FILE"
[ -n "$MEDIA_FILE" ] && rm -f "$MEDIA_FILE"
systemctl restart shop-web shop-worker 2>/dev/null || true
ok "import finished"
