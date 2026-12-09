#!/usr/bin/env bash
# Put the previous release back live (for example after a bad update). Database changes are not undone: if the
# bad release changed the database, restore the backup made just before it (see DEPLOY.md, "Restore a backup").
source "$(dirname "$0")/config.sh"
need_root
CURRENT="$(readlink -f "$APP")"
PREVIOUS="$(ls -1dt "$RELEASES"/*/ | sed 's:/$::' | grep -vx "$CURRENT" | head -n1 || true)"
[ -n "$PREVIOUS" ] || fail "there is no earlier release to go back to."
echo "Live now:   $CURRENT"
echo "Go back to: $PREVIOUS"
read -r -p "Type yes to switch: " answer
[ "$answer" = yes ] || fail "nothing changed."
ln -sfn "$PREVIOUS" "$APP.tmp" && mv -T "$APP.tmp" "$APP"
systemctl restart shop-web shop-worker
ok "rolled back to $PREVIOUS"
