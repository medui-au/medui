"""Context blocks made from the documents' enrichments (document store phase 2, plan §6 as revised
on 2026-12-02). Whole history, documents received only (not letters the practice sent).

  documents_summaries              a short summary for every summarised document, newest first
  documents_fulltext_unsummarised  full text of the documents without a summary, and of every
                                   document in the recent window (3 months); with
                                   documents_summaries, every document is covered, and a recent
                                   one appears both as a summary and in full (2026-12-02)
  documents_medication_changes     medication changes the documents state, grouped by medicine
  documents_procedures             procedures stated as done, at any age, grouped by procedure;
                                   booked or recommended ones only when recent and not yet done

Each starts from the same live BP listing and walk as the full-text blocks (doc_store_bundle), so
filters, duplicates and practice rules apply the same way. Everything here reports what the
documents state, as a local model noted it and code checked it against the text; Best Practice
stays the record. The header row says how many documents each block covers.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from app.repositories import doc_store_repository as repo
from app.services import doc_store_bundle as bundle

RECENT_MONTHS = 3                      # documents this recent go in full text even when summarised
INTENT_MONTHS = 12                     # booked / recommended procedures older than this are left out
SUMMARY_STATUSES = ('ok', 'review', 'truncated')          # results with a summary that may be used
ITEM_STATUSES = SUMMARY_STATUSES + ('withheld',)          # items stay when only the summary is withheld
LOOKUP_STATUSES = ITEM_STATUSES + ('no_content',)

_RECORD_NOTE = ('What the documents state, as noted by a local model and checked against each '
                "document's text; Best Practice stays the record.")


def _cutoff(months: int, today: date | None = None) -> str:
    return ((today or date.today()) - timedelta(days=round(months * 30.44))).isoformat()


def _data(res) -> dict:
    try:
        d = json.loads(res.result) if res and res.result else {}
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _summary_of(res, data: dict) -> str:
    if res is None or res.status not in SUMMARY_STATUSES or data.get('no_clinical_content'):
        return ''
    return (data.get('summary') or '').strip()


def _nothing_clinical(res, data: dict) -> bool:
    return res is not None and (res.status == 'no_content' or bool(data.get('no_clinical_content'))
                                or bool(data.get('administrative')))


def _source_line(entry: dict, data: dict) -> str:
    """'Letter (scan) "Title" from Sender (Consultant Cardiologist), 2026-03-01' in plain words."""
    kind = data.get('document_type') or entry.get('Kind') or 'Document'
    parts = [str(kind)]
    if entry.get('Title'):
        parts.append(f'"{entry["Title"]}"')
    who = entry.get('From') or ''
    role = data.get('author_role') or ''
    if who and role:
        parts.append(f'from {who} ({role})')
    elif who or role:
        parts.append(f'from {who or role}')
    return ' '.join(parts) + (f', {entry["Date"]}' if entry.get('Date') else '')


def _key(text: str, first_word: bool = False) -> str:
    t = re.sub(r'[^a-z0-9 ]+', ' ', (text or '').casefold())
    t = ' '.join(t.split())
    return t.split(' ', 1)[0] if (first_word and t) else t


def build(block: str, patient_id: int, budget: int | None, queue_missing: bool) -> list[dict]:
    budget = budget or bundle.cap_tokens()
    listed, stored, missing = bundle._listing(block, patient_id, None, False, queue_missing)
    counts = bundle._new_counts(len(missing))
    stubs, docs = [], []
    for kind, *rest in bundle._walk(listed, stored, counts,
                                    need_text=block == 'documents_fulltext_unsummarised'):
        if kind == 'stub':
            stubs.append(rest[0])
        else:
            docs.append(tuple(rest))
    results = repo.latest_enrichments([d.id for _, d, _ in docs], LOOKUP_STATUSES)
    if block == 'documents_summaries':
        return _summaries(docs, results, counts, budget)
    if block == 'documents_fulltext_unsummarised':
        return _unsummarised(docs, stubs, results, counts, budget)
    if block == 'documents_medication_changes':
        return _medication_changes(docs, results, counts, budget)
    return _procedures(docs, results, counts, budget)


# ── Summaries / full text of the rest ─────────────────────────────────────────

def _summaries(docs, results, counts, budget) -> list[dict]:
    rows, used = [], 0
    c = {'summary': 0, 'over': 0, 'not_summarised': counts['unread'], 'nothing': 0}
    for entry, doc, _text in docs:
        res = results.get(doc.id)
        data = _data(res)
        if _nothing_clinical(res, data):
            c['nothing'] += 1
            continue
        summary = _summary_of(res, data)
        if not summary:
            c['not_summarised'] += 1
            continue
        row = {**entry, 'Form': 'summary', 'Document type': data.get('document_type') or '',
               'Author role': data.get('author_role') or '', 'Summary': summary}
        cost = bundle.est_tokens(summary) + 30
        if used + cost <= budget:
            used += cost
            c['summary'] += 1
            rows.append(row)
        else:
            c['over'] += 1
            rows.append({**entry, 'Form': 'stub', 'Note': 'Listed only: over the budget'})
    parts = [f"{c['summary']} document(s) as summaries written by a local model from each document, "
             f"newest first"]
    if c['over']:
        parts.append(f"{c['over']} listed only (date and title), over the budget of about {budget:,} tokens")
    if c['not_summarised']:
        parts.append(f"{c['not_summarised']} not summarised yet, not included here")
    if c['nothing']:
        parts.append(f"{c['nothing']} administrative or with no clinical content, left out")
    parts += _common_parts(counts)
    header = '; '.join(parts) + '. ' + _RECORD_NOTE
    return [{'Document context': header}] + rows


def _unsummarised(docs, stubs, results, counts, budget) -> list[dict]:
    recent = _cutoff(RECENT_MONTHS)
    rows, used = list(stubs), 0
    c = {'full': 0, 'stub': 0, 'summarised': 0, 'nothing': 0}
    for entry, doc, text in docs:
        res = results.get(doc.id)
        data = _data(res)
        if (entry.get('Date') or '') < recent:
            if _nothing_clinical(res, data):
                c['nothing'] += 1
                continue
            if _summary_of(res, data):
                c['summarised'] += 1
                continue
        cost = bundle.est_tokens(text) + 20
        if used + cost <= budget:
            used += cost
            c['full'] += 1
            rows.append({**entry, 'Form': 'full_text', 'Text': text})
        else:
            c['stub'] += 1
            rows.append({**entry, 'Form': 'stub', 'Note': 'Listed only: over the full-text budget'})
    rows.sort(key=lambda r: r.get('Date') or '', reverse=True)
    parts = [f"{c['full']} document(s) as full text: those from the last {RECENT_MONTHS} months and "
             f"older ones not summarised yet, newest first"]
    if c['stub']:
        parts.append(f"{c['stub']} listed only (date and title), over the full-text budget of about "
                     f"{budget:,} tokens")
    if c['summarised']:
        parts.append(f"{c['summarised']} older document(s) not included here because they are summarised "
                     f"(the document summaries block carries them)")
    if c['nothing']:
        parts.append(f"{c['nothing']} older administrative or with no clinical content, left out")
    if counts['unread']:
        parts.append(f"{counts['unread']} not read yet, not included")
    if counts['unreadable']:
        parts.append(f"{counts['unreadable']} with no readable text")
    parts += _common_parts(counts)
    return [{'Document context': '; '.join(parts) + '.'}] + rows


def _common_parts(counts) -> list[str]:
    parts = []
    if counts['blocked']:
        parts.append(f"{counts['blocked']} not summarised by a practice rule")
    if counts['filtered']:
        parts.append(f"{counts['filtered']} left out by a practice document filter")
    if counts['duplicate']:
        parts.append(f"{counts['duplicate']} duplicate copies left out")
    return parts


# ── Medication changes / procedures ───────────────────────────────────────────

def _coverage(docs, results, counts) -> tuple[int, int]:
    """(documents with results, documents not summarised yet) among the ones this block covers."""
    done = sum(1 for _, d, _ in docs if d.id in results)
    return done, len(docs) - done + counts['unread']


def _medication_changes(docs, results, counts, budget) -> list[dict]:
    groups: dict[str, dict] = {}
    for entry, doc, _text in docs:
        res = results.get(doc.id)
        if res is None or res.status not in ITEM_STATUSES:
            continue
        data = _data(res)
        for it in data.get('medication_changes') or []:
            if not isinstance(it, dict) or not it.get('drug'):
                continue
            key = _key(it['drug'], first_word=True)
            if not key:
                continue
            g = groups.setdefault(key, {'Medicine': str(it['drug']), 'latest': '', 'changes': {}})
            stated = (it.get('date_stated') or '').strip()
            line = {'Date': stated or f"{entry.get('Date') or 'undated'} (document date)",
                    'Change': (it.get('change') or '').replace('_', ' '),
                    'Detail': it.get('detail') or '',
                    'Words': it.get('evidence') or '',
                    'Source': _source_line(entry, data)}
            # The same change restated by a later document (same change, detail and stated date)
            # is listed once, with how many documents state it.
            if (entry.get('Date') or '') > g['latest']:
                g['latest'], g['Medicine'] = entry.get('Date') or '', str(it['drug'])
            dkey = (line['Change'], _key(line['Detail']), _key(stated)) if stated else (doc.id, len(g['changes']))
            if dkey in g['changes']:
                g['changes'][dkey]['Stated in'] = g['changes'][dkey].get('Stated in', 1) + 1
                continue
            g['changes'][dkey] = {**line, '_doc_date': entry.get('Date') or ''}
    rows, used, over = [], 0, 0
    for key in sorted(groups):
        g = groups[key]
        changes = sorted(g['changes'].values(), key=lambda x: x['_doc_date'], reverse=True)
        changes = [{k: v for k, v in ch.items() if k != '_doc_date' and v not in ('', None)} for ch in changes]
        row = {'Medicine': g['Medicine'], 'Changes': changes}
        cost = bundle.est_tokens(json.dumps(row, ensure_ascii=False))
        if used + cost <= budget:
            used += cost
            rows.append(row)
        else:
            over += 1
    done, waiting = _coverage(docs, results, counts)
    parts = [f"Medication changes stated in the patient's documents: {len(rows)} medicine(s), grouped by "
             f"medicine, newest first within each; from {done} document(s) with results"]
    if waiting:
        parts.append(f"{waiting} not summarised yet, so not covered")
    if over:
        parts.append(f"{over} more medicine(s) left out, over the budget of about {budget:,} tokens")
    parts += _common_parts(counts)
    header = ('; '.join(parts) + '. Only changes on discharge or ongoing are listed, not medicines given '
              'during a hospital stay. ' + _RECORD_NOTE + ' Prescribing in Best Practice shows what was '
              'actually prescribed.')
    return [{'Document context': header}] + rows


def _is_report(entry: dict, data: dict) -> bool:
    return entry.get('Kind', '').startswith('Report') or 'report' in str(data.get('document_type') or '').casefold()


def _procedures(docs, results, counts, budget) -> list[dict]:
    intent_cutoff = _cutoff(INTENT_MONTHS)
    groups: dict[str, dict] = {}
    for entry, doc, _text in docs:
        res = results.get(doc.id)
        if res is None or res.status not in ITEM_STATUSES:
            continue
        data = _data(res)
        for it in data.get('procedures_stated') or []:
            if not isinstance(it, dict) or not it.get('term'):
                continue
            key = _key(it['term'])
            if not key:
                continue
            g = groups.setdefault(key, {'Procedure': str(it['term']), 'done': {}, 'intent': []})
            when = (it.get('when') or '').strip()
            doc_date = entry.get('Date') or ''
            item = {'Basis': 'report of the procedure' if _is_report(entry, data) else 'mentioned in a document',
                    'Words': it.get('evidence') or '', 'Source': _source_line(entry, data),
                    '_doc_date': doc_date}
            if when == 'done':
                # One entry per document; the same procedure in several documents on one date is
                # listed once, a report preferred over a mention.
                k = (doc_date, item['Basis'])
                if k not in g['done']:
                    g['done'][k] = {'Status': 'done', 'Date': doc_date or 'undated', **item}
            elif when in ('booked', 'recommended') and doc_date >= intent_cutoff:
                g['intent'].append({'Status': f'{when} ({doc_date}), not confirmed done', **item})
    rows, used, over = [], 0, 0
    ordered = sorted(groups.values(),
                     key=lambda g: max([k[0] for k in g['done']] + [i['_doc_date'] for i in g['intent']] + ['']),
                     reverse=True)
    for g in ordered:
        done = sorted(g['done'].values(), key=lambda x: (x['_doc_date'], x['Basis'].startswith('report')),
                      reverse=True)
        last_done = done[0]['_doc_date'] if done else ''
        intent = [i for i in g['intent'] if i['_doc_date'] > last_done]
        entries = [{k: v for k, v in e.items() if not k.startswith('_') and v not in ('', None)}
                   for e in sorted(intent, key=lambda x: x['_doc_date'], reverse=True)[:1] + done]
        if not entries:
            continue
        row = {'Procedure': g['Procedure'], 'Entries': entries}
        cost = bundle.est_tokens(json.dumps(row, ensure_ascii=False))
        if used + cost <= budget:
            used += cost
            rows.append(row)
        else:
            over += 1
    done_n, waiting = _coverage(docs, results, counts)
    parts = [f"Procedures stated in the patient's documents: {len(rows)} procedure(s), most recent first; "
             f"from {done_n} document(s) with results"]
    if waiting:
        parts.append(f"{waiting} not summarised yet, so not covered")
    if over:
        parts.append(f"{over} more procedure(s) left out, over the budget of about {budget:,} tokens")
    parts += _common_parts(counts)
    header = ('; '.join(parts) + '. "done" entries are listed at any age, each saying whether it comes from '
              f'a report of the procedure or a mention in another document. Booked or recommended ones are '
              f'listed only from the last {INTENT_MONTHS} months and only when no later document states it '
              'done. ' + _RECORD_NOTE)
    return [{'Document context': header}] + rows
