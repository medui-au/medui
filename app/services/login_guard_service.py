"""The login guard (ADR-257): slow down password guessing on the sign-in page.

Doctors sign in with their Best Practice password, checked live against BP, so without this the
sign-in page could be used to guess BP passwords. The guard is asked *before* any password is
checked, so a refused try never reaches BP.

Two rules, both counted from `login_attempts`:

- **By name** (what was chosen or typed): after NAME_FREE wrong tries since the last right one,
  within NAME_WINDOW, each further try waits a little longer (15 s, 30 s, 60 s … up to 5 minutes)
  after the last wrong one. A real person after a few typos waits seconds; a guesser gets a few
  tries an hour. It is never a hard lock, so a guesser can't shut a doctor out for long.
- **By address** (the computer the tries come from): ADDRESS_LIMIT wrong tries within an hour,
  whatever the names, and that address is refused until the oldest of them is an hour old.

The message on screen is the same for a name that exists and one that doesn't. Wrong codes at the
two-step screen (ADR-256) count here too. Rows are kept for a year.
"""
from __future__ import annotations

import hashlib
import hmac
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from flask import current_app, request

from app.extensions import db
from app.models.login_attempt import LoginAttempt

NAME_FREE = 5
NAME_WINDOW = timedelta(minutes=15)
NAME_FIRST_WAIT = 15            # seconds, doubled each wrong try after that
NAME_MAX_WAIT = 300
ADDRESS_LIMIT = 20
ADDRESS_WINDOW = timedelta(hours=1)
KEEP = timedelta(days=365)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def address() -> str:
    """The browser's address. Behind Caddy, wsgi.py's ProxyFix makes this the workstation's."""
    try:
        return (request.remote_addr or '')[:45]
    except RuntimeError:
        return ''


UNKNOWN = 'unknown:'


def _name(username: str) -> str:
    """The name as kept: a user's own name, or a fingerprint of anything else.

    A name that matches no user may be a password typed in the wrong box, so it is never kept as
    typed (ADR-258). The fingerprint still lets the guard count repeated tries of the same text.
    """
    typed = (username or '').strip()
    if not typed:
        return ''
    from app.models.user import User
    if User.query.filter_by(username=typed[:80]).first():
        return typed[:80]
    key = (current_app.config.get('SECRET_KEY') or '').encode()
    return UNKNOWN + hmac.new(key, typed.encode(), hashlib.sha256).hexdigest()[:32]


@dataclass
class Verdict:
    allowed: bool
    wait_seconds: int = 0
    why: str = ''               # 'name' or 'address' when refused

    def message(self) -> str:
        if self.allowed:
            return ''
        if self.why == 'address':
            return ('Too many wrong sign-ins from this computer. Try again later, or ask the practice '
                    'manager.')
        secs = self.wait_seconds
        when = f'{secs} seconds' if secs < 90 else f'{-(-secs // 60)} minutes'
        return f'Too many wrong tries. Wait {when}, then try again.'


def _failures_by_name(name: str, now: datetime) -> list[LoginAttempt]:
    """Wrong tries for this name since its last right one, within the window, newest first."""
    last_ok = (db.session.query(db.func.max(LoginAttempt.at))
               .filter(LoginAttempt.username == name, LoginAttempt.ok.is_(True)).scalar())
    since = now - NAME_WINDOW
    if last_ok and last_ok > since:
        since = last_ok
    return (LoginAttempt.query
            .filter(LoginAttempt.username == name, LoginAttempt.ok.is_(False),
                    LoginAttempt.step != 'refused', LoginAttempt.at > since)
            .order_by(LoginAttempt.at.desc()).all())


def _failures_by_address(addr: str, now: datetime) -> list[LoginAttempt]:
    return (LoginAttempt.query
            .filter(LoginAttempt.address == addr, LoginAttempt.ok.is_(False),
                    LoginAttempt.step != 'refused', LoginAttempt.at > now - ADDRESS_WINDOW)
            .order_by(LoginAttempt.at.asc()).all())


def name_wait(failures: int) -> int:
    """Seconds to wait after the last wrong try, once NAME_FREE are used up."""
    if failures < NAME_FREE:
        return 0
    return min(NAME_FIRST_WAIT * 2 ** (failures - NAME_FREE), NAME_MAX_WAIT)


def check(username: str, addr: str | None = None) -> Verdict:
    """May this name try a password from this address now? Asked before the password is checked."""
    now = _now()
    addr = address() if addr is None else addr
    if addr:
        by_addr = _failures_by_address(addr, now)
        if len(by_addr) >= ADDRESS_LIMIT:
            oldest = by_addr[-ADDRESS_LIMIT].at
            left = int((oldest + ADDRESS_WINDOW - now).total_seconds()) + 1
            return Verdict(False, max(left, 1), 'address')
    name = _name(username)
    if name:
        by_name = _failures_by_name(name, now)
        wait = name_wait(len(by_name))
        if wait:
            left = int((by_name[0].at + timedelta(seconds=wait) - now).total_seconds()) + 1
            if left > 0:
                return Verdict(False, left, 'name')
    return Verdict(True)


def record(username: str, ok: bool, user=None, step: str = 'password', addr: str | None = None) -> None:
    """Keep one attempt, and say in the log when a rule starts to bite."""
    now = _now()
    addr = address() if addr is None else addr
    name = _name(username)
    db.session.add(LoginAttempt(at=now, username=name, user_id=getattr(user, 'id', None),
                                address=addr, ok=ok, step=step))
    db.session.commit()
    if not ok and step != 'refused':
        n_name = len(_failures_by_name(name, now)) if name else 0
        n_addr = len(_failures_by_address(addr, now)) if addr else 0
        if n_name == NAME_FREE:
            current_app.logger.warning('Login guard: %d wrong tries for one name; slowing it down', n_name)
        if n_addr == ADDRESS_LIMIT:
            current_app.logger.warning('Login guard: %d wrong sign-ins from %s in an hour; refusing it',
                                       n_addr, addr)
    if random.random() < 0.01:
        LoginAttempt.query.filter(LoginAttempt.at < now - KEEP).delete(synchronize_session=False)
        db.session.commit()


def since(when: datetime | None) -> dict:
    """Wrong sign-ins since a time, for the notice an administrator sees when they sign in."""
    if not when:
        return {'wrong': 0, 'refused': 0, 'addresses': 0}
    if when.tzinfo:
        when = when.astimezone(timezone.utc).replace(tzinfo=None)
    rows = LoginAttempt.query.filter(LoginAttempt.at > when, LoginAttempt.ok.is_(False)).all()
    wrong = [r for r in rows if r.step != 'refused']
    return {'wrong': len(wrong), 'refused': len(rows) - len(wrong),
            'addresses': len({r.address for r in wrong})}


def notice_for_admin(previous_login: datetime | None) -> str:
    """One line for an administrator signing in, when guessing may have happened since last time."""
    s = since(previous_login)
    if s['wrong'] < NAME_FREE and not s['refused']:
        return ''
    line = (f"Since you last signed in: {s['wrong']} wrong sign-ins from {s['addresses']} "
            f"computer{'s' if s['addresses'] != 1 else ''}")
    if s['refused']:
        line += f", and {s['refused']} {'try' if s['refused'] == 1 else 'tries'} the login guard refused"
    return line + '. Admin → Sign-in Log has each one.'
