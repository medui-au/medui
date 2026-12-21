"""Two-step sign-in for the local administrator (ADR-256).

A password, then a 6-digit code from an authenticator app on a phone. The codes follow the
standard (TOTP, RFC 6238: 30-second steps, 6 digits, SHA-1), so any authenticator app works and
nothing outside MedUI is involved. The phone and MedUI share a secret, made here and shown once as
a QR code; each works out the code from the secret and the time.

- The secret is stored encrypted with the app's key (app/utils/crypto.py).
- A code is accepted from one step before to one step after now (allowing 30 s of clock drift),
  and never twice.
- Ten wrong codes in a row lock the code screen for 15 minutes.
- Ten recovery codes are shown once when it is turned on; each works once. Only a keyed hash is
  stored.
- Only the local administrator can turn it on. BP users sign in with their BP password.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from flask import current_app

from app.extensions import db
from app.models.user import RecoveryCode, User
from app.utils.crypto import decrypt_secret, encrypt_secret

STEP = 30            # seconds in each code
DIGITS = 6
DRIFT = 1            # steps either side of now that are accepted
MAX_FAILS = 10       # wrong codes in a row before the lock
LOCK_MINUTES = 15
RECOVERY_COUNT = 10
ISSUER = 'MedUI'
# No 0/O, 1/I/L: recovery codes are read off paper.
_RECOVERY_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'


def _now() -> datetime:
    """Naive UTC, as the columns store it."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── TOTP ─────────────────────────────────────────────────────────────────────

def new_secret() -> str:
    """160 random bits, base32 without padding (what authenticator apps take)."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def _key(secret: str) -> bytes:
    return base64.b32decode(secret + '=' * (-len(secret) % 8), casefold=True)


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(_key(secret), struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def current_step(at: float | None = None) -> int:
    return int((time.time() if at is None else at) // STEP)


def matching_step(secret: str, code: str, at: float | None = None) -> int | None:
    """The step the code belongs to, within the drift allowed, or None."""
    code = ''.join(ch for ch in (code or '') if ch.isdigit())
    if len(code) != DIGITS:
        return None
    now = current_step(at)
    for step in range(now - DRIFT, now + DRIFT + 1):
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str) -> str:
    label = quote(f'{ISSUER}:{account}')
    return (f'otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}'
            f'&algorithm=SHA1&digits={DIGITS}&period={STEP}')


def qr_svg(uri: str) -> str:
    """The QR code as inline SVG (segno: pure Python, no images written anywhere)."""
    import segno
    return segno.make(uri, error='m').svg_inline(scale=5, dark='#000', light='#fff', border=2)


def grouped(secret: str) -> str:
    """The secret in groups of four, for typing into an app by hand."""
    return ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))


# ── Recovery codes ───────────────────────────────────────────────────────────

def _recovery_hash(code: str) -> str:
    norm = ''.join(ch for ch in (code or '').upper() if ch.isalnum())
    key = (current_app.config.get('SECRET_KEY') or '').encode()
    return hmac.new(key, norm.encode(), hashlib.sha256).hexdigest()


def _new_recovery_codes(user: User) -> list[str]:
    RecoveryCode.query.filter_by(user_id=user.id).delete()
    codes = []
    for _ in range(RECOVERY_COUNT):
        raw = ''.join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        code = f'{raw[:5]}-{raw[5:]}'
        codes.append(code)
        db.session.add(RecoveryCode(user_id=user.id, code_hash=_recovery_hash(code)))
    return codes


def recovery_left(user: User) -> int:
    return RecoveryCode.query.filter_by(user_id=user.id, used_at=None).count()


def _use_recovery(user: User, code: str) -> bool:
    wanted = _recovery_hash(code)
    for row in RecoveryCode.query.filter_by(user_id=user.id, used_at=None).all():
        if hmac.compare_digest(row.code_hash, wanted):
            row.used_at = _now()
            return True
    return False


def looks_like_recovery(code: str) -> bool:
    return sum(ch.isalpha() for ch in (code or '')) > 0


# ── Turning it on and off ────────────────────────────────────────────────────

def can_use(user) -> bool:
    return bool(getattr(user, 'is_local_admin', False))


def start(user: User) -> str:
    """A new secret, kept (encrypted) but not yet switched on. Returns the plain secret."""
    if not can_use(user):
        raise PermissionError('Two-step sign-in is for the local administrator only.')
    if user.two_step_on:
        raise ValueError('Two-step sign-in is already on.')
    secret = new_secret()
    user.two_step_secret = encrypt_secret(secret)
    user.two_step_on_at = None
    user.two_step_last_step = None
    db.session.commit()
    return secret


def pending_secret(user: User) -> str | None:
    """The secret of a set-up not yet finished."""
    if user.two_step_on or not user.two_step_secret:
        return None
    return decrypt_secret(user.two_step_secret)


def confirm(user: User, code: str) -> list[str] | None:
    """Switch it on once the first code from the app matches. Returns the recovery codes, or None."""
    secret = pending_secret(user)
    if not secret:
        return None
    step = matching_step(secret, code)
    if step is None:
        return None
    user.two_step_on_at = _now()
    user.two_step_last_step = step
    user.two_step_fails = 0
    user.two_step_locked_to = None
    codes = _new_recovery_codes(user)
    db.session.commit()
    current_app.logger.warning('Two-step sign-in turned on: %s', user.username)
    return codes


def turn_off(user: User, by: str = 'the user') -> None:
    user.two_step_secret = None
    user.two_step_on_at = None
    user.two_step_last_step = None
    user.two_step_fails = 0
    user.two_step_locked_to = None
    RecoveryCode.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    current_app.logger.warning('Two-step sign-in turned off: %s (by %s)', user.username, by)


def new_recovery_codes(user: User) -> list[str]:
    codes = _new_recovery_codes(user)
    db.session.commit()
    current_app.logger.warning('Two-step recovery codes replaced: %s', user.username)
    return codes


# ── Checking a code at sign-in ───────────────────────────────────────────────

def locked_minutes(user: User) -> int:
    """Minutes left on the lock, or 0."""
    if not user.two_step_locked_to:
        return 0
    left = (user.two_step_locked_to - _now()).total_seconds()
    return max(0, int(-(-left // 60)))


def check(user: User, code: str) -> tuple[bool, str]:
    """Check a code (or a recovery code) for a sign-in, and count failures.

    Returns (ok, how): how is 'code', 'recovery', 'wrong' or 'locked'.
    """
    if not user.two_step_on:
        return False, 'wrong'
    if locked_minutes(user):
        return False, 'locked'
    ok, how = False, 'wrong'
    if looks_like_recovery(code):
        if _use_recovery(user, code):
            ok, how = True, 'recovery'
    else:
        secret = decrypt_secret(user.two_step_secret)
        step = matching_step(secret, code) if secret else None
        if step is not None and step > (user.two_step_last_step or -1):
            user.two_step_last_step = step
            ok, how = True, 'code'
    if ok:
        user.two_step_fails = 0
        user.two_step_locked_to = None
    else:
        user.two_step_fails = (user.two_step_fails or 0) + 1
        if user.two_step_fails >= MAX_FAILS:
            user.two_step_locked_to = _now() + timedelta(minutes=LOCK_MINUTES)
            user.two_step_fails = 0
            current_app.logger.warning('Two-step sign-in locked for %d minutes after %d wrong codes: %s',
                                       LOCK_MINUTES, MAX_FAILS, user.username)
            how = 'locked'
    db.session.commit()
    if how == 'recovery':
        current_app.logger.warning('Two-step sign-in with a recovery code: %s (%d left)',
                                   user.username, recovery_left(user))
    elif not ok:
        current_app.logger.info('Two-step sign-in: wrong code for %s', user.username)
    return ok, how
