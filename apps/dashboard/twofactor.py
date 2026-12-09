"""Optional two-step sign-in for staff with an authenticator app (Google Authenticator, Microsoft Authenticator,
Authy...). Codes follow RFC 6238. The shared key is stored encrypted with a key derived from SECRET_KEY."""
import base64
import hashlib
import hmac
import secrets
import struct
import time

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction

from .models import TwoFactor

STEP = 30


def _fernet():
    key = hashlib.sha256(("2fa:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(value):
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return ""


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret, step):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def provisioning_uri(secret, email, issuer):
    from urllib.parse import quote
    return (f"otpauth://totp/{quote(issuer)}:{quote(email)}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits=6&period={STEP}")


def qr_svg(uri):
    import segno
    return segno.make(uri, error="m").svg_inline(scale=5, dark="#111", light="#fff")


def is_enabled(user):
    return TwoFactor.objects.filter(user=user, confirmed=True).exists()


@transaction.atomic
def verify(user, code):
    """Check a 6-digit code (or a backup code). Each code works only once."""
    device = TwoFactor.objects.select_for_update().filter(user=user).first()
    if device is None:
        return False
    code = "".join(ch for ch in str(code) if ch.isalnum())[:12]
    secret = decrypt(device.secret)
    if len(code) == 6 and code.isdigit() and secret:
        now = int(time.time()) // STEP
        for step in (now - 1, now, now + 1):  # allow a little clock drift
            if step > device.last_step and hmac.compare_digest(code_at(secret, step), code):
                device.last_step = step
                device.save(update_fields=["last_step"])
                return True
        return False
    for stored in device.backup_codes:
        if check_password(code.lower(), stored):
            device.backup_codes = [c for c in device.backup_codes if c != stored]
            device.save(update_fields=["backup_codes"])
            return True
    return False


def start_setup(user):
    secret = new_secret()
    TwoFactor.objects.update_or_create(user=user, defaults={"secret": encrypt(secret), "confirmed": False,
                                                            "backup_codes": [], "last_step": 0})
    return secret


def confirm_setup(user, code):
    """Returns the backup codes (shown once) or None if the code was wrong."""
    if not verify(user, code):
        return None
    codes = [secrets.token_hex(4) for _ in range(8)]
    TwoFactor.objects.filter(user=user).update(confirmed=True, backup_codes=[make_password(c) for c in codes])
    return codes


def disable(user):
    TwoFactor.objects.filter(user=user).delete()
