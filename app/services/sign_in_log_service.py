"""The sign-in log (ADR-258): who signed in, when, from which computer, and the wrong tries.

Read from `login_attempts`, which the login guard writes (ADR-257). For administrators (Admin →
Sign-in Log), and each user's own recent sign-ins in My settings.

- A name that matches no user is shown as "an unknown name", never as typed: it may be a password
  typed in the wrong box. The guard keeps only a fingerprint of it.
- **New computer:** a right sign-in from an address that user had never signed in from before.
- Times are shown in the practice's time zone.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from app.extensions import db
from app.models.login_attempt import LoginAttempt
from app.models.user import User
from app.services.login_guard_service import UNKNOWN

PERIODS = {'1': 'Today and yesterday', '7': 'Last 7 days', '30': 'Last 30 days', '365': 'Last year'}
RESULTS = {'': 'All', 'wrong': 'Wrong', 'refused': 'Refused', 'right': 'Right'}
LIMIT = 500
STEPS = {'password': 'Password', 'code': 'Two-step code', 'refused': 'Refused (wait)'}


@dataclass
class Filters:
    period: str = '7'
    result: str = ''
    user_id: int | None = None
    address: str = ''

    @classmethod
    def from_args(cls, args) -> 'Filters':
        period = args.get('period', '7')
        result = args.get('result', '')
        uid = args.get('user', '')
        return cls(period=period if period in PERIODS else '7',
                   result=result if result in RESULTS else '',
                   user_id=int(uid) if uid.isdigit() else None,
                   address=(args.get('address', '') or '').strip()[:45])


@dataclass
class Log:
    rows: list = field(default_factory=list)
    more: bool = False
    right: int = 0
    wrong: int = 0
    refused: int = 0
    unknown: int = 0
    top_addresses: list = field(default_factory=list)   # [(address, wrong tries)]
    users: list = field(default_factory=list)           # [(id, name)] for the filter


def _zone():
    try:
        from app.services import practice_time
        return practice_time.zone()
    except Exception:                                    # no app context in a plain unit test
        return timezone.utc


def local(at: datetime) -> datetime:
    return at.replace(tzinfo=timezone.utc).astimezone(_zone())


def _since(period: str) -> datetime:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    days = int(period)
    if days == 1:
        # Today and yesterday in the practice's time zone, from midnight.
        midnight = datetime.now(_zone()).replace(hour=0, minute=0, second=0, microsecond=0)
        return (midnight - timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)
    return now - timedelta(days=days)


def _first_seen() -> dict:
    """(user_id, address) → time of that user's first right sign-in from that address."""
    q = (db.session.query(LoginAttempt.user_id, LoginAttempt.address, func.min(LoginAttempt.at))
         .filter(LoginAttempt.ok.is_(True), LoginAttempt.user_id.isnot(None))
         .group_by(LoginAttempt.user_id, LoginAttempt.address))
    return {(uid, addr): at for uid, addr, at in q}


def name_of(row: LoginAttempt, users: dict) -> str:
    user = users.get(row.user_id) if row.user_id else None
    if not user and row.username and not row.username.startswith(UNKNOWN):
        user = users.get(('name', row.username))
    if user:
        return user.display_name or user.username
    return 'an unknown name' if row.username else '(no name)'


def load(filters: Filters) -> Log:
    since = _since(filters.period)
    base = LoginAttempt.query.filter(LoginAttempt.at >= since)
    if filters.address:
        base = base.filter(LoginAttempt.address == filters.address)
    all_users = User.query.all()
    users = {u.id: u for u in all_users}
    users.update({('name', u.username): u for u in all_users})
    if filters.user_id:
        chosen = users.get(filters.user_id)
        names = [chosen.username] if chosen else []
        base = base.filter(db.or_(LoginAttempt.user_id == filters.user_id,
                                  LoginAttempt.username.in_(names)))

    log = Log()
    log.right = base.filter(LoginAttempt.ok.is_(True)).count()
    log.refused = base.filter(LoginAttempt.step == 'refused').count()
    log.wrong = base.filter(LoginAttempt.ok.is_(False), LoginAttempt.step != 'refused').count()
    log.unknown = base.filter(LoginAttempt.username.startswith(UNKNOWN)).count()
    log.top_addresses = (base.filter(LoginAttempt.ok.is_(False), LoginAttempt.step != 'refused')
                         .with_entities(LoginAttempt.address, func.count().label('n'))
                         .group_by(LoginAttempt.address).order_by(func.count().desc()).limit(5).all())

    q = base
    if filters.result == 'right':
        q = q.filter(LoginAttempt.ok.is_(True))
    elif filters.result == 'wrong':
        q = q.filter(LoginAttempt.ok.is_(False), LoginAttempt.step != 'refused')
    elif filters.result == 'refused':
        q = q.filter(LoginAttempt.step == 'refused')
    found = q.order_by(LoginAttempt.at.desc(), LoginAttempt.id.desc()).limit(LIMIT + 1).all()
    log.more = len(found) > LIMIT
    first = _first_seen()
    for r in found[:LIMIT]:
        user = users.get(r.user_id) if r.user_id else None
        flags = []
        if r.ok and r.user_id and first.get((r.user_id, r.address)) == r.at:
            flags.append('New computer')
        if r.ok and user and user.is_local_admin:
            flags.append('Local administrator')
        log.rows.append({'at': local(r.at), 'name': name_of(r, users), 'address': r.address or '—',
                         'step': STEPS.get(r.step, r.step), 'ok': r.ok, 'refused': r.step == 'refused',
                         'flags': flags})

    log.users = sorted(((u.id, u.display_name or u.username) for u in all_users if u.last_login_at),
                       key=lambda p: p[1].lower())
    return log


def mine(user, limit: int = 10) -> list[dict]:
    """A user's own recent sign-ins and wrong tries, for My settings."""
    rows = (LoginAttempt.query
            .filter(db.or_(LoginAttempt.user_id == user.id, LoginAttempt.username == user.username))
            .order_by(LoginAttempt.at.desc(), LoginAttempt.id.desc()).limit(limit).all())
    return [{'at': local(r.at), 'address': r.address or '—', 'step': STEPS.get(r.step, r.step),
             'ok': r.ok, 'refused': r.step == 'refused'} for r in rows]
