"""The nightly encrypted backup to a network share (medui_os 0.67.0): what App Monitor shows.

`./medui.sh backup-setup` sets it up and calls configure(); each night `./medui.sh backup --nightly`
calls record() with the result. Nothing here runs a backup. Kept in SystemSetting:

  backup.offhost          {enabled, mode, time, share}
  backup.offhost.last     the last run: {time, ok, file, size, error, mode, verified}
  backup.offhost.last_ok  the last run that reached the share: {time, file, size, verified}

verified: the copy was read back from the share and matched its checksum (the login can read);
otherwise it was checked before sending only (a login that can only write).

File names, sizes, times and reasons only: no patient data and no secrets.
"""
from __future__ import annotations

from datetime import datetime, timezone

KEY_CONFIG = 'backup.offhost'
KEY_LAST = 'backup.offhost.last'
KEY_LAST_OK = 'backup.offhost.last_ok'
OVERDUE_S = 36 * 3600          # a nightly backup missed more than once
MODE_LABELS = {'versions': 'the share keeps older copies',
               'set': 'MedUI keeps 7 daily, 4 weekly, 12 monthly'}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def configure(enabled: bool, mode: str = 'versions', time: str = '', share: str = '') -> None:
    from app.models.system_setting import SystemSetting
    SystemSetting.set(KEY_CONFIG, {'enabled': bool(enabled), 'mode': mode, 'time': time,
                                   'share': share, 'since': _iso(_now())},
                      'Nightly encrypted backup to a network share (./medui.sh backup-setup)')


def record(result: dict, now: datetime | None = None) -> None:
    """One nightly run: result has file, size, error ('' when it reached the share) and mode."""
    from app.models.system_setting import SystemSetting
    when = _iso(now or _now())
    error = (result.get('error') or '')[:300]
    last = {'time': when, 'ok': not error, 'file': result.get('file', ''),
            'size': int(result.get('size') or 0), 'error': error, 'mode': result.get('mode', ''),
            'verified': bool(result.get('verified')) and not error}
    SystemSetting.set(KEY_LAST, last, 'Last nightly backup to the share')
    if not error:
        SystemSetting.set(KEY_LAST_OK, {k: last[k] for k in ('time', 'file', 'size', 'verified')},
                          'Last nightly backup that reached the share')


def _size(n: int) -> str:
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024
    return ''


def status(now: datetime | None = None) -> dict | None:
    """For App Monitor; None where the nightly backup has never been set up or is off."""
    from app.models.system_setting import SystemSetting
    from app.services.app_monitor_service import _age_s, ago
    try:
        config = SystemSetting.get(KEY_CONFIG)
    except Exception:                       # no table yet (before db upgrade)
        return None
    if not isinstance(config, dict) or not config.get('enabled'):
        return None
    now = now or _now()
    last = SystemSetting.get(KEY_LAST) or None
    last_ok = SystemSetting.get(KEY_LAST_OK) or None
    ok_age = _age_s(last_ok.get('time'), now) if last_ok else None
    since_age = _age_s(config.get('since'), now)
    if ok_age is not None:
        overdue = ok_age > OVERDUE_S
    else:                                   # nothing has reached the share since setup
        overdue = since_age is None or since_age > OVERDUE_S or bool(last and not last.get('ok'))
    return {
        'mode': MODE_LABELS.get(config.get('mode'), config.get('mode') or ''),
        'time': config.get('time') or '',
        'share': config.get('share') or '',
        'last_ok': last_ok and {'file': last_ok.get('file', ''), 'size': _size(int(last_ok.get('size') or 0)),
                                'ago': ago(ok_age), 'verified': bool(last_ok.get('verified'))},
        'failed': bool(last and not last.get('ok')),
        'error': (last or {}).get('error', '') if last and not last.get('ok') else '',
        'failed_ago': ago(_age_s(last.get('time'), now)) if last and not last.get('ok') else '',
        'overdue': overdue,
    }
