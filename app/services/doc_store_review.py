"""Reviewing enrichments on real documents before they reach a bundle (phase 2 plan §7, step 5).

A sample of enrichments (50 by default, decision D6) is picked once, spread across the document
sources. A doctor opens each in turn: the stored text beside the summary and the items, and marks

  the summary   right | minor (small errors) | wrong | invented (states something the document
                doesn't); for a no-content result: right | wrong (the document had clinical content)
  each item     right | wrong (in the document, but a detail is wrong) | invented (not in it)
  missed        how many items the document states that the result left out

Only the marks are stored (doc_store_labels), never text. The pass mark (plan §7): no invented
medicine change or diagnosis, and a missed-item rate the doctor finds acceptable.

BP is asked again before a document is shown, as the bundles do: one no longer live, moved to
another patient or now excluded by the filters is skipped, not shown.
"""
from __future__ import annotations

import json
import random
from collections import Counter
from datetime import date

from flask import current_app

from app.models.doc_store import ITEM_MARKS, SUMMARY_VERDICTS
from app.repositories import doc_store_repository as repo
from app.services import doc_store_enrichment as checks

SAMPLE_SIZE = 50
NO_CONTENT_VERDICTS = ('right', 'wrong')
GATED_LISTS = ('medication_changes', 'diagnoses_stated')   # an invented one fails the review
MISSED_MAX = 99

LIST_LABELS = {
    'medication_changes': 'Medication changes',
    'diagnoses_stated': 'Diagnoses stated',
    'problems': 'Problems',
    'procedures_stated': 'Procedures',
    'follow_up_stated': 'Follow-up',
    'negatives_stated': 'Negatives stated',
}
_ITEM_NAME = ('drug', 'term', 'procedure', 'action', 'what', 'name')


def _rows(result_json: str | None) -> dict:
    try:
        return json.loads(result_json) if result_json else {}
    except ValueError:
        return {}


def item_keys(result: dict) -> list[str]:
    """'list:position' for every item in a stored result, in display order."""
    out = []
    for name in checks.LISTS:
        items = result.get(name)
        if isinstance(items, list):
            out += [f'{name}:{i}' for i in range(len(items))]
    return out


def _marks(row) -> dict[str, str]:
    try:
        m = json.loads(row.item_marks) if row.item_marks else {}
    except ValueError:
        return {}
    return m if isinstance(m, dict) else {}


# ── The sample ────────────────────────────────────────────────────────────────

def _current_prompt_version() -> str | None:
    from app.services import doc_store_enrich_service as enr
    try:
        cfg = enr.load_config()
    except Exception as exc:   # noqa: BLE001 - settings unreadable; fall back to the newest results
        current_app.logger.warning('doc_store review: config %s', type(exc).__name__)
        cfg = None
    if isinstance(cfg, enr.EnrichConfig):
        return cfg.prompt_version
    return repo.latest_prompt_version()


def open_count(sample: str) -> int:
    return sum(1 for r in repo.sample_labels(sample) if not r.reviewed_at and not r.skipped)


def pick_sample(n: int = SAMPLE_SIZE, rng: random.Random | None = None) -> tuple[str | None, str]:
    """Pick a new sample: n enrichments of the current prompt version, taken in turn from each
    source (scan, letter, investigation, inbox) so every type is represented. Refused while the
    latest sample still has documents to review. Returns (sample name, message)."""
    latest = repo.latest_sample()
    if latest and open_count(latest):
        return None, f'Finish the current sample first ({open_count(latest)} still to review).'
    pv = _current_prompt_version()
    if not pv:
        return None, 'No enrichments to review yet.'
    rng = rng or random.Random()
    by_source: dict[str, list[int]] = {}
    for rid, source in repo.review_candidates(pv):
        by_source.setdefault(source, []).append(rid)
    if not by_source:
        return None, 'No enrichments with their text still stored to review.'
    for ids in by_source.values():
        rng.shuffle(ids)
    picked: list[int] = []
    sources = sorted(by_source)
    while len(picked) < n and any(by_source.values()):
        for s in sources:
            if by_source[s] and len(picked) < n:
                picked.append(by_source[s].pop())
    rng.shuffle(picked)
    name, k = f'review-{date.today().isoformat()}', 2
    taken = set(repo.sample_names())
    while name in taken:
        name, k = f'review-{date.today().isoformat()}-{k}', k + 1
    repo.add_labels(name, picked)
    return name, f'Picked {len(picked)} documents to review.'


# ── One document ──────────────────────────────────────────────────────────────

def view(label_id: int) -> dict | None:
    """What the review page shows for one label: the stored text, what BP lists for the document
    now, the result and the marks so far. None if there is no such label. A document BP no
    longer offers (or with no text left) is marked skipped and returned without its text."""
    from app.services import doc_store_service
    row = repo.label(label_id)
    if row is None:
        return None
    res = row.result
    doc = res.document
    out = {'label': row, 'result': res, 'doc': doc, 'meta': None, 'text': '', 'bp_error': False,
           'size': len(repo.sample_labels(row.sample)), 'lists': [], 'data': {}, 'checks': {}}
    if row.skipped:
        return out
    try:
        meta = doc_store_service.current_meta(doc.source, doc.bp_id, doc.patient_id)
    except Exception as exc:   # noqa: BLE001 - BP unreachable: show nothing, skip nothing
        current_app.logger.warning('doc_store review: BP %s', type(exc).__name__)
        out['bp_error'] = True
        return out
    if meta is None or not (doc.text and doc.text.text):
        row.skipped = 'not in BP' if meta is None else 'no text'
        repo.save_label(row)
        return out
    out['meta'] = meta
    out['text'] = doc.text.text
    data = _rows(res.result)
    marks = _marks(row)
    out['data'] = data
    out['lists'] = []
    for name in checks.LISTS:
        items = data.get(name)
        if not isinstance(items, list) or not items:
            continue
        shown = []
        for i, it in enumerate(items):
            it = it if isinstance(it, dict) else {'value': it}
            title_key = next((k for k in _ITEM_NAME if it.get(k)), None)
            title = str(it[title_key]) if title_key else ''
            fields = [(k.replace('_', ' '), v) for k, v in it.items()
                      if k not in ('evidence', title_key) and v not in (None, '', [])]
            shown.append({'key': f'{name}:{i}', 'title': title, 'fields': fields,
                          'evidence': it.get('evidence') or '', 'mark': marks.get(f'{name}:{i}', '')})
        out['lists'].append({'name': name, 'label': LIST_LABELS.get(name, name), 'items': shown})
    try:
        out['checks'] = json.loads(res.checks) if res.checks else {}
    except ValueError:
        out['checks'] = {}
    return out


def save(label_id: int, form, user_id: int) -> tuple[bool, list[str]]:
    """Store the doctor's marks. The label counts as reviewed once the summary and every item are
    marked. With all_good in the form, whatever is left unmarked is marked right and a blank
    missed count is 0; marks given on the page are kept. Returns (reviewed, problems)."""
    row = repo.label(label_id)
    if row is None:
        return False, ['No such review item.']
    if row.skipped:
        return False, ['This document was skipped.']
    res = row.result
    data = _rows(res.result)
    problems = []
    allowed = NO_CONTENT_VERDICTS if res.status == 'no_content' else SUMMARY_VERDICTS
    verdict = (form.get('summary_verdict') or '').strip()
    if verdict and verdict not in allowed:
        problems.append('Unknown summary mark.')
        verdict = ''
    marks = {}
    for key in item_keys(data):
        m = (form.get(f'mark:{key}') or '').strip()
        if m in ITEM_MARKS:
            marks[key] = m
        elif m:
            problems.append('Unknown item mark.')
    all_good = bool(form.get('all_good'))
    if all_good and not problems:
        verdict = verdict or 'right'
        for key in item_keys(data):
            marks.setdefault(key, 'right')
    raw = (form.get('missed') or '').strip() or ('0' if all_good else '')
    missed = None
    if raw:
        try:
            missed = int(raw)
            if not 0 <= missed <= MISSED_MAX:
                raise ValueError
        except ValueError:
            problems.append(f'Missed items: a whole number from 0 to {MISSED_MAX}.')
            missed = None
    row.summary_verdict = verdict or None
    row.item_marks = json.dumps(marks) if marks else None
    row.missed = missed
    complete = bool(verdict) and len(marks) == len(item_keys(data)) and missed is not None
    row.reviewed_at = repo.utcnow() if complete else None
    row.reviewer_id = user_id if complete else None
    repo.save_label(row)
    return complete, problems


def missing(label_id: int) -> list[str]:
    """What still needs a mark before a label counts as reviewed, in words for the page."""
    row = repo.label(label_id)
    if row is None or row.skipped or row.reviewed_at:
        return []
    out = []
    if not row.summary_verdict:
        out.append('the summary')
    marks = _marks(row)
    unmarked = Counter(k.split(':', 1)[0] for k in item_keys(_rows(row.result.result)) if k not in marks)
    for name in checks.LISTS:
        if unmarked[name]:
            n = unmarked[name]
            out.append(f"{n} item{'s' if n != 1 else ''} in {LIST_LABELS.get(name, name)}")
    if row.missed is None:
        out.append('the missed count')
    return out


def next_open(sample: str, after_position: int = 0) -> int | None:
    rows = [r for r in repo.sample_labels(sample) if not r.reviewed_at and not r.skipped]
    later = [r for r in rows if r.position > after_position]
    pick = later[0] if later else (rows[0] if rows else None)
    return pick.id if pick else None


# ── Counts ────────────────────────────────────────────────────────────────────

def summary(sample: str) -> dict:
    """Counts for a sample: progress, summary marks, item marks by list, missed, and the pass
    mark (no invented medicine change, diagnosis or summary content)."""
    rows = repo.sample_labels(sample)
    done = [r for r in rows if r.reviewed_at]
    verdicts = Counter()
    no_content = Counter()
    by_list = {name: Counter() for name in checks.LISTS}
    sources = Counter()
    missed = 0
    for r in done:
        sources[r.result.document.source] += 1
        if r.result.status == 'no_content':
            no_content[r.summary_verdict] += 1
        else:
            verdicts[r.summary_verdict] += 1
        for key, m in _marks(r).items():
            by_list.setdefault(key.split(':', 1)[0], Counter())[m] += 1
        missed += r.missed or 0
    totals = Counter()
    for c in by_list.values():
        totals.update(c)
    found = totals['right'] + totals['wrong']
    invented_gated = sum(by_list[n]['invented'] for n in GATED_LISTS)
    return {
        'sample': sample, 'size': len(rows), 'reviewed': len(done),
        'skipped': sum(1 for r in rows if r.skipped),
        'open': sum(1 for r in rows if not r.reviewed_at and not r.skipped),
        'verdicts': dict(verdicts), 'no_content': dict(no_content),
        'by_list': {n: dict(c) for n, c in by_list.items() if c},
        'items': dict(totals), 'missed': missed,
        'missed_rate': round(100 * missed / (found + missed)) if (found + missed) else None,
        'invented_gated': invented_gated,
        'invented_summaries': verdicts['invented'],
        'sources': dict(sources),
        'rows': rows,
    }
