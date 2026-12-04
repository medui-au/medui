"""The document store's admin settings (ADR-193, plan §8): one set for the practice, kept in
SystemSetting and so shared by every instance on the database. No per-user or per-run settings.

The .env switches (DOCUMENT_STORE_ENABLED, DOCUMENT_PREFILL_ENABLED, DOCUMENT_OCR_MAX_PARALLEL)
are per instance and shown read-only beside these.
"""
from __future__ import annotations

import re

from app.models.system_setting import SystemSetting

DEFAULTS = {
    'doc_store.fill_on_open': True,          # opening a patient queues their last 12 months
    'doc_store.fill_on_open_all': False,     # ...and then the rest of their whole history
    'doc_store.fill_viewer': True,           # opening a document in the viewer puts it first
    'doc_store.summariser_source': False,    # use the summariser's text before OCR (ADR-198; not in this edition)
    'doc_store.prefill_enabled': False,      # read the appointment book in advance
    'doc_store.prefill_time': '01:00',
    'doc_store.prefill_stop_time': '05:00',  # prefill documents wait for the next night after this
    'doc_store.prefill_day': 'today',        # today | tomorrow
    'doc_store.prefill_scope': '12m',        # 12m | all
    'doc_store.prefill_max_docs': 1500,
    'doc_store.budget_cap_tokens': 20_000,
    'doc_store.summary_cap_tokens': 500_000,
    'doc_store.letters_cap_tokens': 8_000,    # the letters-sent blocks' own cap
    # Enrichment (phase 2, plan §3): off by default; the [CLS] pipeline whose prompt and local model
    # are used (0 = none chosen); the hours it may run in (local time, may cross midnight).
    'doc_store.enrich_enabled': False,
    'doc_store.enrich_pipeline_id': 0,
    'doc_store.enrich_start': '01:00',
    'doc_store.enrich_stop': '07:00',
}
_TIME = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')
LAST_PREFILL_KEY = 'doc_store.prefill_last_run'


def get(key: str):
    v = SystemSetting.get(key, DEFAULTS[key])
    d = DEFAULTS[key]
    if isinstance(d, bool):
        return v if isinstance(v, bool) else str(v).lower() in ('1', 'true', 'on', 'yes')
    if isinstance(d, int):
        try:
            return int(v)
        except (TypeError, ValueError):
            return d
    return v if isinstance(v, str) and v else d


def all_settings() -> dict:
    return {k.split('.', 1)[1]: get(k) for k in DEFAULTS}


def save(form) -> list[str]:
    """Save from a posted form. Returns the problems (nothing saved for a field with a problem)."""
    problems = []
    for key, default in DEFAULTS.items():
        name = key.split('.', 1)[1]
        if isinstance(default, bool):
            SystemSetting.set(key, name in form)
            continue
        raw = (form.get(name) or '').strip()
        if not raw:
            continue                  # left blank (or not on the form): keep what is saved
        if isinstance(default, int):
            if name == 'enrich_pipeline_id':
                SystemSetting.set(key, int(raw) if raw.isdigit() else 0)
                continue
            lo, hi = {'prefill_max_docs': (10, 50_000), 'budget_cap_tokens': (2_000, 200_000),
                      'summary_cap_tokens': (20_000, 900_000), 'letters_cap_tokens': (1_000, 100_000)}[name]
            try:
                v = int(raw.replace(',', ''))
            except ValueError:
                problems.append(f'{name.replace("_", " ")}: a whole number, please')
                continue
            SystemSetting.set(key, min(max(v, lo), hi))
        elif name in ('prefill_time', 'prefill_stop_time', 'enrich_start', 'enrich_stop'):
            if not _TIME.match(raw):
                problems.append(f'{name.replace("_", " ")}: a time such as 01:00')
                continue
            SystemSetting.set(key, raw)
        elif name == 'prefill_day':
            SystemSetting.set(key, raw if raw in ('today', 'tomorrow') else 'today')
        elif name == 'prefill_scope':
            SystemSetting.set(key, raw if raw in ('12m', 'all') else '12m')
    return problems
