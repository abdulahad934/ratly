#!/usr/bin/env bash
# Step 4: start the website (Gunicorn) and the background worker, and put Nginx in front (HTTP stage).
# Run after 03-app.sh: sudo bash 04-web.sh
source "$(dirname "$0")/config.sh"
need_root
HERE="$(cd "$(dirname "$0")/.." && pwd)"
[ -L "$APP" ] || fail "run 03-app.sh first."

say "systemd services"
install -m 644 "$HERE/systemd/shop-web.service" "$HERE/systemd/shop-worker.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now shop-web shop-worker
sleep 3
systemctl is-active -q shop-web || { journalctl -u shop-web -n 40 --no-pager; fail "the website did not start (see above)."; }
systemctl is-active -q shop-worker || { journalctl -u shop-worker -n 40 --no-pager; fail "the worker did not start."; }
ok "shop-web and shop-worker are running"

say "Website answers on its socket"
CODE="$(curl -s -o /dev/null -w '%{http_code}' --unix-socket /run/shop/gunicorn.sock \
    -H "Host: $DOMAIN" -H "X-Forwarded-Proto: https" "http://localhost/")"
[ "$CODE" = 200 ] || fail "home page answered $CODE instead of 200. See: journalctl -u shop-web -n 50"
ok "home page: 200"

say "Nginx"
install -m 644 "$HERE/nginx/shop-tls.conf" /etc/nginx/snippets/shop-tls.conf
install -m 644 "$HERE/nginx/shop-proxy.conf" /etc/nginx/snippets/shop-proxy.conf
if [ -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
    sed "s/__DOMAIN__/${DOMAIN}/g" "$HERE/nginx/shop.conf" > /etc/nginx/sites-available/shop.conf
    STAGE="HTTPS"
else
    sed "s/__DOMAIN__/${DOMAIN}/g" "$HERE/nginx/shop-http.conf" > /etc/nginx/sites-available/shop.conf
    STAGE="HTTP (certificate not issued yet)"
fi
ln -sfn /etc/nginx/sites-available/shop.conf /etc/nginx/sites-enabled/shop.conf
# Ubuntu's sample "Welcome to nginx" site would clash with ours; only its link is removed, the file stays.
[ -L /etc/nginx/sites-enabled/default ] && rm /etc/nginx/sites-enabled/default
nginx -t
systemctl enable nginx
systemctl reload nginx || systemctl restart nginx
ok "Nginx running: $STAGE. Next: point the domain at this server (DEPLOY.md), then sudo bash 05-https.sh"
