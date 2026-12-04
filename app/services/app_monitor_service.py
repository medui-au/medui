"""Setup → App Monitor (ADR-197): how MedUI's background work is going, worked out when the page
loads. Counts and times only: no patient, document or text ever appears here.

Sub-tabs (one function each):
  documents  the document store: the reader (worker), its queue, and documents read and
             summarised over the last day, week, month and year
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import current_app

from app.extensions import db

PERIODS = (('24 hours', timedelta(days=1)), ('7 days', timedelta(days=7)),
           ('30 days', timedelta(days=30)), ('1 year', timedelta(days=365)))
WORKER_STALE_S = 120               # a reader not seen for longer has stopped
QUEUE_OLD_S = 3600                 # a request waiting longer than an hour is stuck
FAILED_WARN_SHARE = 0.02           # more than 2% of the day's summaries failed
QUEUE_REASONS = {'open_document': 'opened document', 'open_patient': 'opened patient',
                 'whole_history': 'whole history', 'prefill': 'prefill'}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _age_s(then, now) -> int | None:
    if then is None:
        return None
    if isinstance(then, str):
        try:
            then = datetime.fromisoformat(then)
        except ValueError:
            return None
    if then.tzinfo is not None:
        then = then.astimezone(timezone.utc).replace(tzinfo=None)
    return max(0, int((now - then).total_seconds()))


def ago(seconds: int | None) -> str:
    """'12 s', '5 min', '3 h', '2 days'."""
    if seconds is None:
        return '—'
    if seconds < 120:
        return f'{seconds} s'
    if seconds < 7200:
        return f'{seconds // 60} min'
    if seconds < 172800:
        return f'{seconds // 3600} h'
    return f'{seconds // 86400} days'


def _workers(now) -> list[dict]:
    from app.models.system_setting import SystemSetting
    out = []
    for row in SystemSetting.query.filter(SystemSetting.key.like('doc_store.worker.%')).all():
        try:
            hb = row.value
        except (ValueError, TypeError):
            continue
        if not isinstance(hb, dict):
            continue
        age = _age_s(hb.get('last_seen'), now)
        running = hb.get('state') == 'running'
        out.append({'host': row.key.split('doc_store.worker.', 1)[1], 'state': hb.get('state') or '?',
                    'exit_reason': hb.get('exit_reason') or '', 'age_s': age, 'ago': ago(age),
                    'warn': (not running) or age is None or age > WORKER_STALE_S,
                    'enrich_state': hb.get('enrich_state') or '',
                    'summariser_state': hb.get('summariser_state') or ''})
    return sorted(out, key=lambda w: w['host'])


def _summaries() -> dict:
    """Whether summarising is on, in its hours, and how many documents wait for it."""
    from app.repositories import doc_store_repository as repo
    from app.services import doc_store_enrich_service as enr
    from app.services import doc_store_settings
    s = doc_store_settings.all_settings()
    out = {'on': enr.switched_on(), 'in_hours': False, 'hours': f"{s['enrich_start']}–{s['enrich_stop']}",
           'waiting': None, 'problem': ''}
    if not out['on']:
        return out
    out['in_hours'] = enr.in_hours()
    cfg = enr.load_config()
    if isinstance(cfg, enr.EnrichConfig):
        out['waiting'] = repo.enrichment_waiting(cfg.prompt_version)
    else:
        out['problem'] = cfg
    return out


def _row(stats: dict) -> dict:
    def secs(ms):
        return None if ms is None else round(ms / 1000, 1)
    return {**stats, 'ocr_median_s': secs(stats['ocr_median_ms']),
            'summary_median_s': secs(stats['summary_median_ms']),
            'model_h': round((stats['model_ms'] or 0) / 3_600_000, 1)}


def documents(now: datetime | None = None) -> dict:
    """The Documents sub-tab. `now` is naive UTC (tests pass one)."""
    from app.models.system_setting import SystemSetting
    from app.repositories import doc_store_repository as repo
    from app.services import doc_store_service as svc
    from app.services import doc_store_settings
    now = now or _utcnow()
    try:
        queue = repo.queue_waiting()
        periods = [{'label': label, **_row(repo.period_stats(now - span))} for label, span in PERIODS]
        store = repo.store_overview()
        summaries = _summaries()
    except Exception as exc:   # noqa: BLE001 - tables not there yet (migration not run)
        current_app.logger.warning('app monitor documents: %s', type(exc).__name__)
        db.session.rollback()
        return {'available': False, 'enabled': svc.enabled()}

    for q in queue:
        q['label'] = QUEUE_REASONS.get(q['reason'], q['reason'])
        q['age_s'] = _age_s(q['oldest'], now)
        q['ago'] = ago(q['age_s'])
        q['warn'] = q['age_s'] is not None and q['age_s'] > QUEUE_OLD_S
    queue.sort(key=lambda q: list(QUEUE_REASONS).index(q['reason']) if q['reason'] in QUEUE_REASONS else 99)
    day = periods[0]
    store_age = _age_s(store['first'], now)
    for p, (_, span) in zip(periods, PERIODS):
        p['partial'] = store_age is not None and store_age < span.total_seconds()
    return {
        'available': True,
        'enabled': svc.enabled(),
        # The summariser's text (ADR-198): its parts show only where it is set up.
        'summariser_configured': bool(current_app.config.get('SUMMARISER_DOCS_DATABASE_URL')),
        'workers': _workers(now),
        'queue': queue, 'queue_total': sum(q['count'] for q in queue),
        'summaries': summaries,
        'last_prefill': SystemSetting.get(doc_store_settings.LAST_PREFILL_KEY),
        'periods': periods,
        'failed_warn': bool(day['summarised']) and day['failed'] / day['summarised'] > FAILED_WARN_SHARE,
        'store': store,
        'store_first_local': (store['first'].replace(tzinfo=timezone.utc).astimezone(svc._local_now().tzinfo)
                              if store['first'] else None),
    }
