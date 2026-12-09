#!/usr/bin/env bash
# Optional, recommended: allow SSH sign-in with your key only (no passwords), so password guessing is pointless.
# Before running: you must already be signed in WITH YOUR SSH KEY. Keep this window open, and after the script
# finishes, test a NEW sign-in from a second window before closing this one.
source "$(dirname "$0")/config.sh"
need_root
KEYS=/root/.ssh/authorized_keys
[ -s "$KEYS" ] || fail "no SSH key found in $KEYS. Add your public key first (DEPLOY.md, 'SSH key'), or you would be locked out."
echo "Keys that will still be able to sign in:"
awk '{print "  " $1 " ... " $NF}' "$KEYS"
read -r -p "Turn off password sign-in for SSH? Type yes: " answer
[ "$answer" = yes ] || fail "nothing changed."
cat > /etc/ssh/sshd_config.d/60-shop-hardening.conf <<'CONF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
MaxAuthTries 4
CONF
sshd -t || { rm -f /etc/ssh/sshd_config.d/60-shop-hardening.conf; fail "SSH settings test failed; change undone."; }
systemctl reload ssh
ok "done. Now open a SECOND window and sign in again to check, before closing this one."
echo "To undo: sudo rm /etc/ssh/sshd_config.d/60-shop-hardening.conf && sudo systemctl reload ssh"
