"""The document store's context blocks (ADR-193, plan §8): a patient's documents as full text,
within a token budget.

  documents_fulltext_12m     documents and reports received in the last 12 months
  documents_fulltext_all     the whole history of them
  letters_sent_fulltext_12m  the practice's own letters sent in the last 12 months (own cap)
  letters_sent_fulltext_all  the whole history of them

Each block starts with a live BP listing (owner, status, filters), so a deleted document drops
out and a re-assigned one follows its new owner; only the text comes from the store. Documents
are taken newest first at full text (cascade level A) until the full-text budget is used; the
rest are listed with their date and title only (level D, a stub). Nothing is shortened silently:
the first row says what was left out and why.

Four more blocks are made from the documents' enrichments (doc_store_enriched_blocks): summaries,
full text of what isn't summarised, medication changes and procedures.

The budget is one conservative practice-wide cap (SystemSetting doc_store.budget_cap_tokens,
default 20,000 tokens) for every model, local or cloud (2026-11-29). Local models must run
with a context of at least cap x 1.6 (Setup says so); the cascade fits the documents inside the cap.
If a run's model has a context length stored and it is too small for the cap plus headroom, the
budget shrinks to fit. The whole-history summary pipeline (phase 3) alone uses its own, larger
cap (doc_store.summary_cap_tokens, default 500,000).
"""
from __future__ import annotations

from flask import current_app

from app.repositories import doc_store_repository as repo
from app.services.doc_store_letters import NOTE_CUT as LETTER_NOTE_CUT
from app.services.doc_store_letters import NOTE_HEALTH_SUMMARY as LETTER_NOTE_HEALTH_SUMMARY
from app.services.doc_store_letters import body as letter_body
from app.services import doc_store_service as svc

BLOCKS = {'documents_fulltext_12m': 12, 'documents_fulltext_all': None,
          'letters_sent_fulltext_12m': 12, 'letters_sent_fulltext_all': None}
# The documents blocks carry what the practice received; the letters blocks only what it sent
# (CORRESPONDENCEOUT), each within its own cap (2026-11-29).
LETTER_BLOCKS = frozenset({'letters_sent_fulltext_12m', 'letters_sent_fulltext_all'})
# Blocks made from the documents' enrichments (phase 2 plan §6, revised 2026-12-02), built in
# doc_store_enriched_blocks over the same walk. All whole history, documents received only.
ENRICHED_BLOCKS = ('documents_summaries', 'documents_fulltext_unsummarised',
                   'documents_medication_changes', 'documents_procedures')
BLOCKS.update({b: None for b in ENRICHED_BLOCKS})
CHARS_PER_TOKEN = 3.5           # cautious: real text is nearer 4 characters a token
_SOURCE_LABEL = {'scan': 'Document', 'investigation': 'Report', 'inbox': 'Report (inbox)',
                 'letter': 'Letter (sent)'}
_SOURCE_PREF = {'investigation': 0, 'scan': 1, 'inbox': 2, 'letter': 3}   # which copy of a duplicate is kept


def est_tokens(text: str) -> int:
    return int(len(text or '') / CHARS_PER_TOKEN) + 1


DEFAULT_CAP = 20_000
DEFAULT_SUMMARY_CAP = 500_000
DEFAULT_LETTERS_CAP = 8_000
HEADROOM = 1.6                  # context needed = cap x 1.6: the other blocks, the prompt, the reply
_STANDARD_CTX = (8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576)


def _setting_int(key: str, default: int) -> int:
    from app.models.system_setting import SystemSetting
    try:
        v = int(SystemSetting.get(key, default) or default)
    except (TypeError, ValueError):
        v = default
    return max(1000, v)


def cap_tokens(summary: bool = False, letters: bool = False) -> int:
    """The practice's cap on document text per request: the whole-history summary's own if
    summary, the letters-sent blocks' own if letters."""
    if summary:
        return _setting_int('doc_store.summary_cap_tokens', DEFAULT_SUMMARY_CAP)
    if letters:
        return _setting_int('doc_store.letters_cap_tokens', DEFAULT_LETTERS_CAP)
    return _setting_int('doc_store.budget_cap_tokens', DEFAULT_CAP)


def needed_context(cap: int) -> int:
    """The context a local model should run with for this cap: cap x 1.6, up to a standard size."""
    want = int(cap * HEADROOM)
    return next((c for c in _STANDARD_CTX if c >= want), want)


def budget_tokens(context_tokens: int | None, summary: bool = False) -> int:
    """Tokens of document text a run may carry: the cap, shrunk only when the run's model has a
    stored context length too small for it."""
    cap = cap_tokens(summary)
    if context_tokens and context_tokens < cap * HEADROOM:
        return max(1000, int(context_tokens / HEADROOM))
    return cap


NEAR_DUP_RATIO = 0.98


def near_duplicate(a: str, b: str) -> bool:
    """Two texts that are the same document apart from a few characters: a report filed once for
    each doctor it was addressed to differs only in the addressee's name. Cheap tests first."""
    import difflib
    if not a or not b:
        return False
    la, lb = len(a), len(b)
    if min(la, lb) / max(la, lb) < NEAR_DUP_RATIO:
        return False
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sm.real_quick_ratio() >= NEAR_DUP_RATIO and sm.quick_ratio() >= NEAR_DUP_RATIO \
        and sm.ratio() >= NEAR_DUP_RATIO


def _signature_hit(text: str) -> str | None:
    """The practice's exclusion signatures that match on a document's text (ADR-029)."""
    from app.services import patient_json_service
    t = (text or '').lower()
    for s in patient_json_service._exclusion_signatures():
        if s['match_in'] in ('summary', 'any') and s['signature'] in t:
            return s['label']
    return None


def _walk(listed: list[dict], stored: dict, counts: dict, *, need_text: bool = True):
    """The shared walk over a patient's listed documents, newest first: duplicates, filters and
    practice rules applied once, the same way for every block. Yields ('stub', row) for a document
    listed without its text and ('doc', entry, doc, text) for one a block may use. need_text False
    (the enriched blocks) also yields a document whose text has gone but whose results remain."""
    candidates = []
    for i in listed:
        hit = stored.get((i['source'], i['bp_id']))
        if not hit:
            continue
        doc, text = hit
        candidates.append((i, doc, text))
    # Duplicates: the same content from two sources (an inbox report and its filed copy) is
    # sent once, the preferred source's copy; near-duplicates are caught further down.
    best, seen_hash, kept_text = {}, {}, {}
    for i, doc, _ in candidates:
        if doc.content_hash:
            cur = best.get(doc.content_hash)
            if cur is None or _SOURCE_PREF[i['source']] < _SOURCE_PREF[cur]:
                best[doc.content_hash] = i['source']

    for i, doc, text in candidates:
        if doc.content_hash and best.get(doc.content_hash) != i['source']:
            counts['duplicate'] += 1
            continue
        if doc.content_hash:
            if doc.content_hash in seen_hash:
                counts['duplicate'] += 1
                continue
            seen_hash[doc.content_hash] = True
        # Near-duplicates: the same report filed more than once (one copy per addressee) differs
        # by a name, so its hash differs. Compared only with documents of the same date and title.
        if doc.status == 'ok' and text:
            key = (i.get('date') or '', ' '.join((i.get('title') or '').split()).casefold())
            if any(near_duplicate(text, t) for t in kept_text.get(key, ())):
                counts['duplicate'] += 1
                continue
            kept_text.setdefault(key, []).append(text)
        entry = {'Date': i.get('date') or '', 'Kind': _SOURCE_LABEL.get(i['source'], 'Document'),
                 'Title': i.get('title') or ''}
        if i.get('sender'):
            entry['From'] = i['sender']
        if i.get('recipient'):
            entry['To'] = i['recipient']
        usable_without_text = not need_text and doc.status == 'expired'
        if not usable_without_text and (doc.status not in ('ok',) or not text):
            counts['unreadable'] += 1
            yield 'stub', {**entry, 'Form': 'stub', 'Note': 'No readable text'}
            continue
        if text and _signature_hit(text):
            counts['filtered'] += 1
            continue
        if doc.filter_action == 'block':
            counts['blocked'] += 1
            yield 'stub', {**entry, 'Form': 'stub', 'Note': 'Not summarised by practice rule'}
            continue
        yield 'doc', entry, doc, text


def _listing(block: str, patient_id: int, months: int | None, letters: bool, queue_missing: bool):
    listed = [i for i in svc.eligible(patient_id, months, with_meta=True)
              if (i['source'] == 'letter') == letters]
    stored = repo.documents_with_text([(i['source'], i['bp_id']) for i in listed])
    # An 'ok' document with no text (restored from a backup without the texts) is read again.
    stored = {k: v for k, v in stored.items() if not (v[0].status == 'ok' and not v[1])}

    missing = [i for i in listed if (i['source'], i['bp_id']) not in stored]
    if missing and queue_missing:
        try:
            repo.enqueue([{k: i[k] for k in ('source', 'bp_id', 'patient_id')} for i in missing],
                         'open_patient' if months else 'whole_history')
        except Exception as exc:   # noqa: BLE001 - a bundle never fails for the queue's sake
            current_app.logger.warning('doc_store bundle: queueing missing: %s', type(exc).__name__)
            from app.extensions import db
            db.session.rollback()
    return listed, stored, missing


def _new_counts(unread: int) -> dict:
    return {'full': 0, 'stub': 0, 'unread': unread, 'unreadable': 0, 'filtered': 0,
            'duplicate': 0, 'blocked': 0, 'letter_cut': 0, 'health_summary': 0}


def build(block: str, patient_id: int, budget: int | None = None, queue_missing: bool = True) -> list[dict]:
    """The block's rows: a header row, then one row per document (or per medicine or procedure
    for those blocks), newest first. budget None: the practice cap."""
    if not svc.enabled():
        return [{'Document context': 'Not available: the document store is off on this MedUI.'}]
    if block in ENRICHED_BLOCKS:
        from app.services import doc_store_enriched_blocks as eb
        return eb.build(block, patient_id, budget, queue_missing)
    months = BLOCKS[block]
    letters = block in LETTER_BLOCKS
    if letters:
        # The letters cap, shrunk in the same proportion as the documents budget when the run's
        # model has a small context.
        main = cap_tokens()
        factor = min(1.0, budget / main) if budget else 1.0
        budget = max(500, int(cap_tokens(letters=True) * factor))
    elif budget is None:
        budget = cap_tokens()
    listed, stored, missing = _listing(block, patient_id, months, letters, queue_missing)

    rows = []
    counts = _new_counts(len(missing))
    used = 0
    for kind, *rest in _walk(listed, stored, counts):
        if kind == 'stub':
            rows.append(rest[0])
            continue
        entry, doc, text = rest
        if letters:
            # A sent letter: the doctor's part only (ADR-196); the store keeps the whole letter.
            part = letter_body(text)
            if part.kind == 'health_summary':
                counts['health_summary'] += 1
                rows.append({**entry, 'Form': 'stub', 'Note': LETTER_NOTE_HEALTH_SUMMARY})
                continue
            text = part.text
            if part.cut:
                counts['letter_cut'] += 1
                entry = {**entry, 'Note': LETTER_NOTE_CUT}
        cost = est_tokens(text) + 20
        if used + cost <= budget:
            used += cost
            counts['full'] += 1
            rows.append({**entry, 'Form': 'full_text', 'Text': text})
        else:
            counts['stub'] += 1
            rows.append({**entry, 'Form': 'stub', 'Note': 'Listed only: over the full-text budget'})

    return [{'Document context': _header(counts, budget, used, months, letters)}] + rows


def _header(c: dict, budget: int | None, used: int, months: int | None, letters: bool = False) -> str:
    scope = 'from the last 12 months' if months else 'from the whole history'
    noun = 'letter(s) the practice sent' if letters else 'document(s)'
    parts = [f"{c['full']} {noun} {scope} as full text"]
    if c['stub']:
        parts.append(f"{c['stub']} listed only (date and title), over the full-text budget of about "
                     f"{budget:,} tokens")
    if c['unread']:
        parts.append(f"{c['unread']} not read yet, not included")
    if c['unreadable']:
        parts.append(f"{c['unreadable']} with no readable text")
    if c['blocked']:
        parts.append(f"{c['blocked']} not summarised by a practice rule")
    if c['filtered']:
        parts.append(f"{c['filtered']} left out by a practice document filter")
    if c['duplicate']:
        parts.append(f"{c['duplicate']} duplicate copies left out")
    if c.get('letter_cut'):
        parts.append(f"{c['letter_cut']} cut to the letter body (letterhead, the template's health "
                     f"summary and anything after the signature left out)")
    if c.get('health_summary'):
        parts.append(f"{c['health_summary']} Patient Health Summary printout(s) listed only")
    return '; '.join(parts) + '. Newest first.'
