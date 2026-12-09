#!/usr/bin/env bash
# Step 5: free HTTPS certificate from Let's Encrypt for the domain and www, renewed automatically.
# The domain's DNS must already point at this server. Run: sudo bash 05-https.sh you@example.com
source "$(dirname "$0")/config.sh"
need_root
HERE="$(cd "$(dirname "$0")/.." && pwd)"
EMAIL="${1:-}"
[ -n "$EMAIL" ] || fail "give an email for certificate expiry notices: sudo bash 05-https.sh you@example.com"

say "Checking that $DOMAIN and www.$DOMAIN point at this server"
MY_IPS="$(hostname -I)"
for name in "$DOMAIN" "www.$DOMAIN"; do
    FOUND="$(getent ahostsv4 "$name" | awk '{print $1}' | sort -u | tr '\n' ' ')"
    match=no
    for ip in $FOUND; do case " $MY_IPS " in *" $ip "*) match=yes;; esac; done
    [ "$match" = yes ] || fail "$name points to '${FOUND:-nothing}', not this server ($MY_IPS). Fix DNS in hPanel and wait."
    ok "$name -> $FOUND"
done

say "Getting the certificate"
certbot certonly --webroot -w /var/www/certbot -d "$DOMAIN" -d "www.$DOMAIN" \
    --email "$EMAIL" --agree-tos --no-eff-email --non-interactive --keep-until-expiring

say "Switching Nginx to HTTPS"
sed "s/__DOMAIN__/${DOMAIN}/g" "$HERE/nginx/shop.conf" > /etc/nginx/sites-available/shop.conf
nginx -t
systemctl reload nginx
install -d /etc/letsencrypt/renewal-hooks/deploy
printf '#!/bin/sh\nsystemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx
systemctl enable --now certbot.timer
certbot renew --dry-run -q && ok "automatic renewal works"

say "Testing"
curl -sS -o /dev/null -w "https://$DOMAIN/ -> %{http_code}\n" "https://$DOMAIN/"
curl -sS -o /dev/null -w "http://$DOMAIN/ -> %{http_code} %{redirect_url}\n" "http://$DOMAIN/"
curl -sS -o /dev/null -w "https://www.$DOMAIN/ -> %{http_code} %{redirect_url}\n" "https://www.$DOMAIN/"
ok "step 5 finished. Next: sudo bash 06-backups.sh"
