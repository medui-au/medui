"""The document store (ADR-193): what to queue, and how one queued document is read and stored.

Queueing (called by pages and commands; a no-op while DOCUMENT_STORE_ENABLED is off):
  enqueue_patient(patient_id, scope)   a patient's documents not yet stored ('12m' or 'all')
  enqueue_document(document_id, ...)   one document (opened in the viewer)

Reading (called by the worker, doc_store_worker):
  process(item)                        live BP check → fetch → size cap → text → store

Four sources: CORRESPONDENCEIN ('scan'), INVESTIGATIONS ('investigation'), INCOMINGREPORTS
('inbox') and the practice's outgoing letters, CORRESPONDENCEOUT ('letter'), after the filters
(doc_store_filters). No document text, subject or name is logged.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import dataclass
from datetime import date

from flask import current_app

from app.repositories import doc_store_repository as repo
from app.sql.query_loader import ReadOnlySession

SOURCE_SCAN = 'scan'
SOURCE_LETTER = 'letter'          # outgoing letters (CORRESPONDENCEOUT)

# Guards (plan §6). Constants for now; the admin settings card (step 6) may expose some.
MAX_ATTEMPTS = 3
BACKOFF_S = [5 * 60, 60 * 60]          # after the 1st and 2nd failed attempt
LEASE_S = 10 * 60
MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 30
OCR_TIMEOUT_S = 60
MIN_CHARS, MIN_WORDS = 40, 15          # stand-in for the summariser's quality gate (step 3)

_PDF_PAGE = re.compile(rb'/Type\s*/Page(?![a-zA-Z])')
_WORD = re.compile(r'[A-Za-z]{2,}')


def enabled() -> bool:
    return bool(current_app.config.get('DOCUMENT_STORE_ENABLED'))


_local = threading.local()


class _Kept:
    """A kept session used as a context manager that doesn't close it."""

    def __init__(self, session):
        self._s = session

    def __enter__(self):
        return self._s

    def __exit__(self, *_):
        return False


def _bp():
    """A BP session: the reader's kept one while a run is open in this thread, else a new one."""
    batch = getattr(_local, 'batch', None)
    if batch is not None:
        return _Kept(batch.main())
    return ReadOnlySession(current_app.config['BPSDB_URI'])


def begin_run() -> None:
    """Keep BP connections open in this thread until end_run (the reader only)."""
    if getattr(_local, 'batch', None) is None:
        _local.batch = repo.ReaderConnections(current_app.config['BPSDB_URI'])


def end_run() -> None:
    batch = getattr(_local, 'batch', None)
    _local.batch = None
    if batch is not None:
        batch.close()
    from app.services import doc_store_summariser_source as summ
    summ.close()


def _scan_binary(page_id, stored):
    batch = getattr(_local, 'batch', None)
    if batch is not None:
        return batch.scan_binary(page_id, stored)
    from app.services.viewer_service import ViewerService
    return ViewerService.get_scan_binary(page_id, stored)


def _letter_binary(record_id, stored):
    batch = getattr(_local, 'batch', None)
    if batch is not None:
        return batch.letter_binary(record_id, stored)
    from app.services.viewer_service import ViewerService
    return ViewerService.get_letter_binary(record_id, stored)


def _path_binary(page_id, stored):
    batch = getattr(_local, 'batch', None)
    if batch is not None:
        return batch.path_binary(page_id, stored)
    from app.services.viewer_service import ViewerService
    return ViewerService.get_path_binary(page_id, stored)


# ── Queueing ──────────────────────────────────────────────────────────────────

def _lab_names() -> frozenset[str]:
    from app.services import doc_store_filters as filters

    def fetch():
        with _bp() as s:
            return repo.BPDocuments(s).lab_testname_pairs()
    return filters.lab_testnames(fetch)


def eligible(patient_id: int, months: int | None, with_meta: bool = False) -> list[dict]:
    """A patient's documents the store would read, after the filters: [{source, bp_id,
    patient_id}], newest first. Excluded ones are left out; blocked ones stay (stored, never
    summarised). with_meta adds what BP lists for each (date, title, from) for bundles; those
    come from BP each time and are never stored."""
    from app.services import doc_store_filters as filters
    with _bp() as s:
        bp = repo.BPDocuments(s)
        scans = bp.patient_scans(patient_id, months)
        reports = bp.patient_reports(patient_id, months)
        letters = bp.patient_letters(patient_id, months)
    out = []
    for r in scans:
        if not (r.get('STORED') and r.get('DOCUMENTPAGEID')):
            continue
        action = filters.scan_action(r.get('Subject'), r.get('ContactName'), r.get('Detail'))
        if action == 'exclude':
            continue
        item = {'source': SOURCE_SCAN, 'bp_id': int(r['DOCUMENTID']), 'patient_id': patient_id}
        if with_meta:
            item.update(date=r.get('DocDate'), title=r.get('Subject') or r.get('Detail') or '',
                        sender=r.get('ContactName') or '', action=action)
        out.append(item)
    if reports:
        labs = _lab_names()
        for r in reports:
            action = filters.report_action(r.get('TestName'), labs)
            if action == 'exclude':
                continue
            item = {'source': r['Source'], 'bp_id': int(r['REPORTID']), 'patient_id': patient_id}
            if with_meta:
                item.update(date=r.get('DocDate'), title=r.get('TestName') or '', sender='', action=action)
            out.append(item)
    for r in letters:
        if not r.get('STORED'):
            continue
        action = filters.letter_action(r.get('Subject'))
        if action == 'exclude':
            continue
        item = {'source': SOURCE_LETTER, 'bp_id': int(r['RECORDID']), 'patient_id': patient_id}
        if with_meta:
            item.update(date=r.get('DocDate'), title=r.get('Subject') or '', sender=r.get('Sender') or '',
                        recipient=r.get('Recipient') or '', action=action)
        out.append(item)
    # BP lists a document once per page row (the listing joins DOCUMENTPAGES), and thousands of
    # older ones have more than one: keep each document once (ADR-206).
    seen = set()
    out = [i for i in out if (i['source'], i['bp_id']) not in seen
           and not seen.add((i['source'], i['bp_id']))]
    if with_meta:
        out.sort(key=lambda i: (i.get('date') or '', i['bp_id']), reverse=True)
    return out


def enqueue_patient(patient_id: int, scope: str = '12m', reason: str | None = None,
                    user_id: int | None = None) -> int:
    """Queue a patient's documents that aren't stored yet: scans and reports, after the filters.
    scope '12m' (opening the patient) or 'all' (the whole-history button). Returns how many."""
    if not enabled():
        return 0
    months = 12 if scope == '12m' else None
    reason = reason or ('open_patient' if scope == '12m' else 'whole_history')
    todo = []
    items = eligible(patient_id, months)
    for source in {i['source'] for i in items}:
        ids = [i['bp_id'] for i in items if i['source'] == source]
        have = repo.stored_ids(source, ids)
        todo += [i for i in items if i['source'] == source and i['bp_id'] not in have]
    return repo.enqueue(todo, reason, user_id)


def requeue_partial_scans() -> int:
    """Queue again the stored scans read before every page row was read (ADR-207): those BP keeps
    as more page rows than the store counted pages. Safe to repeat: once read whole, a document's
    page count matches. Returns how many were queued."""
    if not enabled():
        return 0
    with _bp() as s:
        rows = repo.BPDocuments(s).scan_page_rows()
    short = repo.scans_with_fewer_pages(rows)
    return repo.enqueue(short, 'whole_history') if short else 0


def enqueue_document(document_id: int, patient_id: int, user_id: int | None = None,
                     source: str = SOURCE_SCAN) -> int:
    """Queue one document at the top (it was just opened). 0 if it is already stored.
    The filters are applied when it is read."""
    if not enabled() or repo.stored_ids(source, [document_id]):
        return 0
    return repo.enqueue([{'source': source, 'bp_id': document_id, 'patient_id': patient_id}],
                        'open_document', user_id)


# ── Reading one document ──────────────────────────────────────────────────────

class OCRUnavailable(Exception):
    """The OCR service failed (not: the document has no text). Counts towards the circuit breaker."""


@dataclass
class Outcome:
    status: str                 # queue status: done | skipped | too_large | retry
    doc_status: str = ''        # doc_store_documents.status written, if any
    kind: str = ''              # format, for the format stop
    error: str = ''
    ocr: bool = False           # whether the OCR service was called
    source: str = ''            # 'summariser' when the summariser's text was used (ADR-198)


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _inner(data: bytes, doctype: str, compression: int) -> bytes:
    import io
    from zipfile import ZipFile, BadZipFile
    if compression == 1 or (not doctype and data[:2] == b'PK'):
        try:
            with ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                if names:
                    return z.read(names[0])
        except (BadZipFile, NotImplementedError, RuntimeError, EOFError):
            pass
    return data


def kind_of(data: bytes, doctype: str, compression: int) -> str:
    inner = _inner(data, doctype, compression)
    if inner[:4] == b'%PDF':
        return 'PDF'
    if inner[:4] in (b'II*\x00', b'MM\x00*'):
        return 'TIFF'
    if inner[:3] == b'\xff\xd8\xff':
        return 'JPEG'
    if inner[:5] == b'{\\rtf':
        return 'RTF'
    if inner.lstrip()[:5] == b'<?xml' or b'ClinicalDocument' in inner[:2000]:
        return 'CDA'
    head = inner[:512].lstrip().lower()
    if head.startswith((b'<!doctype html', b'<html')) or b'<body' in head:
        return 'HTML'
    if doctype:
        return doctype.upper()[:20]
    try:
        inner[:2000].decode('utf-8')
        return 'TEXT'
    except UnicodeDecodeError:
        return '?'


def pages_of(data: bytes, doctype: str, compression: int) -> int:
    from app.services import document_service
    inner = _inner(data, doctype, compression)
    if inner[:4] == b'%PDF':
        return max(1, len(_PDF_PAGE.findall(inner)))
    if inner[:4] in (b'II*\x00', b'MM\x00*'):
        return document_service._tif_pages(inner)
    return 1


_TOKEN = re.compile(r'\S+')
_WORDLIKE = re.compile(r"[(\"']*([A-Za-z][a-z]{1,19}|[A-Z]{2,12})(['’]s)?[)\"',.;:!?]*")
_VOWEL = re.compile(r'[aeiouyAEIOUY]')


def quality(text: str | None) -> str:
    """'ok', 'empty' (no text at all) or 'unreadable' (too little, or mostly not words).

    A stand-in for the summariser's gate (at least 40 characters and 15 recognised words, half the
    words recognised against its own 13,121-word vocabulary): without a vocabulary, a token counts
    as a word when it is letters in an ordinary shape (Capitalised, lower or an acronym) with a
    vowel. OCR noise ("l1I|", "~~~~", "rn,,") fails that; numbers and dates neither help nor hurt."""
    if not text or not text.strip():
        return 'empty'
    words = _WORD.findall(text)
    if len(text.strip()) < MIN_CHARS or len(words) < MIN_WORDS:
        return 'unreadable'
    tokens = [t for t in _TOKEN.findall(text) if not re.fullmatch(r'[\d\W_]+', t)]
    good = sum(1 for t in tokens if _WORDLIKE.fullmatch(t) and _VOWEL.search(t))
    if tokens and good / len(tokens) < 0.5:
        return 'unreadable'
    return 'ok'


def text_of(res) -> tuple[str | None, bool]:
    """The text of a rendered document (DocumentResult), and whether OCR was used. Raises
    OCRUnavailable when the OCR service fails, so an outage is never stored as an empty document."""
    import requests
    from app.services import document_service, ocr_service
    if res.render_type in ('pdf', 'image'):
        source = res.ocr_source or res.content
        mime = res.ocr_mime or res.mimetype.split(';')[0].strip()
        if not ocr_service.is_configured():
            raise OCRUnavailable('OCR service not configured')
        try:
            return ocr_service.extract_text(bytes(source), mimetype=mime, timeout=OCR_TIMEOUT_S,
                                            raise_errors=True), True
        except requests.RequestException as exc:
            raise OCRUnavailable(type(exc).__name__) from exc
    return document_service.extract_text(res), False


def read_text(content: bytes, doctype: str, compression: int) -> tuple[str | None, bool]:
    """A scan's text (see text_of)."""
    from app.services import document_service
    return text_of(document_service.render_scan(content, doctype, compression))


def _b(v) -> bytes:
    if v is None:
        return b''
    return bytes(v) if isinstance(v, (bytes, bytearray, memoryview)) else str(v).encode('utf-8', 'replace')


@dataclass
class _Fetched:
    patient_id: int
    doc_date: date | None
    filter_action: str | None
    content: bytes            # what the hash and size are taken from
    kind: str
    pages: int
    render: object            # () -> DocumentResult


def _fetch_scan(bp: dict) -> _Fetched | Outcome:
    from app.services import doc_store_filters as filters, document_service
    if bp.get('RECORDSTATUS') != 1 or bp.get('CLINICALIMAGE'):
        return Outcome('skipped', error='not a live document in BP')
    action = filters.scan_action(bp.get('Subject'), bp.get('ContactName'), bp.get('Detail'))
    if action == 'exclude':
        return Outcome('skipped', error='filtered')
    if not (bp.get('STORED') and bp.get('DOCUMENTPAGEID')):
        return Outcome('skipped', error='no stored content in BP')
    from app.services import scan_pages
    # Every page row, joined into one PDF when BP keeps the scan as more than one (ADR-207).
    raw = scan_pages.fetch(bp.get('page_ids') or [bp['DOCUMENTPAGEID']], bp['STORED'], _scan_binary)
    if not raw:
        return Outcome('retry', error='content not fetched')
    content, doctype, compression = raw
    return _Fetched(int(bp['INTERNALID']), _date(bp), action, content,
                    kind_of(content, doctype, compression), pages_of(content, doctype, compression),
                    lambda: document_service.render_scan(content, doctype, compression))


def _fetch_report(source: str, bp: dict) -> _Fetched | Outcome:
    from app.services import doc_store_filters as filters, document_service
    if not bp.get('RECORDSTATUS') or bp['RECORDSTATUS'] <= 0:
        return Outcome('skipped', error='not a live report in BP')
    action = filters.report_action(bp.get('TestName'), _lab_names())
    if action == 'exclude':
        return Outcome('skipped', error='filtered')
    binary = None
    if source == 'inbox':
        binary = _b(bp.get('CONTENT')) or None
    elif (bp.get('STORED') or 0) > 0 and bp.get('INVESTIGATIONPAGEID'):
        binary = _path_binary(bp['INVESTIGATIONPAGEID'], bp['STORED'])
    header, body = bp.get('REPORTHEADER'), bp.get('REPORTBODY')
    content = _b(header) + _b(body) + (binary or b'')
    if not content:
        return Outcome('skipped', error='no content in BP')
    kind = kind_of(binary, '', 0) if binary else 'RTF'
    pages = pages_of(binary, '', 0) if binary else 1
    return _Fetched(int(bp['INTERNALID']), _date(bp), action, content, kind, pages,
                    lambda: document_service.render_path_report(header, body, binary=binary))


def _fetch_letter(bp: dict) -> _Fetched | Outcome:
    from app.services import doc_store_filters as filters, document_service
    if bp.get('RECORDSTATUS') != 1 or bp.get('CONFIDENTIALFLAG'):
        return Outcome('skipped', error='not a live, non-confidential letter in BP')
    action = filters.letter_action(bp.get('Subject'))
    if action == 'exclude':
        return Outcome('skipped', error='filtered')
    if not bp.get('STORED'):
        return Outcome('skipped', error='no stored content in BP')
    binary = _letter_binary(int(bp['RECORDID']), bp['STORED'])
    if not binary:
        return Outcome('retry', error='content not fetched')
    return _Fetched(int(bp['INTERNALID']), _date(bp), action, binary, kind_of(binary, '', 0),
                    pages_of(binary, '', 0), lambda: document_service.render_letter(binary))


def _date(bp: dict) -> date | None:
    try:
        return date.fromisoformat(bp['DocDate']) if bp.get('DocDate') else None
    except ValueError:
        return None


def _bp_row(bp_doc, source: str, bp_id: int) -> dict | None:
    if source == SOURCE_SCAN:
        return bp_doc.scan(bp_id)
    if source == SOURCE_LETTER:
        return bp_doc.letter(bp_id)
    return bp_doc.report(source, bp_id)


def current_meta(source: str, bp_id: int, patient_id: int) -> dict | None:
    """What BP lists for one stored document now ({date, title, sender}), or None when it is no
    longer one the store would read: gone, not live, confidential, moved to another patient or
    excluded by the filters. Asked of BP each time, never stored (as the bundles do)."""
    from app.services import doc_store_filters as filters
    with _bp() as s:
        bp = _bp_row(repo.BPDocuments(s), source, bp_id)
    if not bp or int(bp.get('INTERNALID') or 0) != int(patient_id):
        return None
    if source == SOURCE_LETTER:
        if bp.get('RECORDSTATUS') != 1 or bp.get('CONFIDENTIALFLAG'):
            return None
        action, title, sender = filters.letter_action(bp.get('Subject')), bp.get('Subject'), ''
    elif source == SOURCE_SCAN:
        if bp.get('RECORDSTATUS') != 1 or bp.get('CLINICALIMAGE'):
            return None
        action = filters.scan_action(bp.get('Subject'), bp.get('ContactName'), bp.get('Detail'))
        title, sender = bp.get('Subject') or bp.get('Detail'), bp.get('ContactName')
    else:
        if not bp.get('RECORDSTATUS') or bp['RECORDSTATUS'] <= 0:
            return None
        action, title, sender = filters.report_action(bp.get('TestName'), _lab_names()), bp.get('TestName'), ''
    if action == 'exclude':
        return None
    return {'date': bp.get('DocDate') or '', 'title': title or '', 'sender': sender or ''}


def process(item, stopped_kinds: frozenset = frozenset()) -> Outcome:
    """Read one queued document into the store. The worker records the outcome on the queue.
    BP is read again first: its owner wins, a document no longer live is skipped, and the
    filters are applied again (they may have changed since it was queued). A format in
    stopped_kinds (the worker's format stop) is not sent for OCR today."""
    from app.services import doc_store_filters as filters
    if item.source not in (SOURCE_SCAN, 'investigation', 'inbox', SOURCE_LETTER):
        return Outcome('skipped', error=f'unknown source {item.source}')
    with _bp() as s:
        bp = _bp_row(repo.BPDocuments(s), item.source, item.bp_id)
    if not bp:
        return Outcome('skipped', error='not in BP')
    got = (_fetch_scan(bp) if item.source == SOURCE_SCAN else
           _fetch_letter(bp) if item.source == SOURCE_LETTER else _fetch_report(item.source, bp))
    if isinstance(got, Outcome):
        return got
    base = {'doc_date': got.doc_date, 'content_size': len(got.content),
            'content_hash': _sha256(got.content), 'format': got.kind, 'pages': got.pages,
            'filter_action': got.filter_action, 'filter_version': filters.version()}
    if got.kind in stopped_kinds:
        return Outcome('skipped', kind=got.kind, error=f'format {got.kind} stopped today')
    if len(got.content) > MAX_BYTES or got.pages > MAX_PAGES:
        repo.save_document(item.source, item.bp_id, got.patient_id, {**base, 'status': 'too_large'}, None)
        return Outcome('too_large', 'too_large', got.kind)
    t = time.perf_counter()
    res = got.render()
    if getattr(res, 'render_type', '') in ('pdf', 'image') and got.pages <= 1:
        # Would go to OCR: use the summariser's text for it when it has good text (ADR-198).
        # Single-page documents only: for a quarter of multi-page ones its text was missing pages.
        from app.services import doc_store_summariser_source as summ
        found = summ.text_for(item.source, item.bp_id, got.patient_id)
        if found is not None and quality(found.text) == 'ok':
            repo.save_document(item.source, item.bp_id, got.patient_id, {
                **base, 'status': 'ok', 'chars': len(found.text), 'extract_method': summ.METHOD,
                'ocr_version': summ.version_label(found), 'extracted_at': repo.utcnow(),
                'extract_ms': int((time.perf_counter() - t) * 1000), 'text_removed_at': None,
            }, found.text)
            return Outcome('done', 'ok', got.kind, source=summ.METHOD)
    try:
        text, used_ocr = text_of(res)
    except OCRUnavailable as exc:
        return Outcome('retry', kind=got.kind, error=f'OCR unavailable: {exc}', ocr=True)
    ms = int((time.perf_counter() - t) * 1000)
    q = quality(text)
    repo.save_document(item.source, item.bp_id, got.patient_id, {
        **base, 'status': q, 'chars': len(text or ''), 'extract_method': 'ocr' if used_ocr else 'local',
        'ocr_version': None,
        'extracted_at': repo.utcnow(), 'extract_ms': ms, 'text_removed_at': None,
    }, text if q != 'empty' else None)
    return Outcome('done', q, got.kind, ocr=used_ocr)


# ── Status ────────────────────────────────────────────────────────────────────

def patient_status(patient_id: int) -> dict:
    """Counts only (never text), for the CLI."""
    return {'queue': repo.queue_counts(patient_id), 'store': repo.store_counts(patient_id)}


def indicator(patient_id: int, paused: bool = False) -> dict:
    """What the patient column shows (plan §6), from the database, so it is right whichever
    instance read the documents. Counts only.

    state: 'off' | 'reading' | 'ready' | 'none' | 'unavailable'
    read / total: documents read so far / documents the store is reading or has read for this
    patient (filtered and no-longer-live documents don't count); gaps: read but unreadable or
    empty, too large, or failed after every attempt."""
    if not enabled():
        return {'state': 'off'}
    q = repo.queue_counts(patient_id)
    st = repo.store_counts(patient_id)
    pending = q.get('queued', 0) + q.get('working', 0)
    read = sum(st.get(k, 0) for k in ('ok', 'empty', 'unreadable', 'expired', 'too_large'))
    gaps = st.get('empty', 0) + st.get('unreadable', 0) + st.get('too_large', 0) + q.get('failed', 0)
    total = read + pending + q.get('failed', 0)
    if paused and pending:
        state = 'unavailable'
    elif pending:
        state = 'reading'
    elif total:
        state = 'ready'
    else:
        state = 'none'
    return {'state': state, 'read': read, 'total': total, 'gaps': gaps, 'pending': pending}


def worker_paused() -> bool:
    """True when a worker's last heartbeat says its circuit breaker is open."""
    from app.models.system_setting import SystemSetting
    for row in SystemSetting.query.filter(SystemSetting.key.like('doc_store.worker.%')).all():
        try:
            hb = row.value
        except (ValueError, TypeError):
            continue
        if isinstance(hb, dict) and str(hb.get('state', '')).startswith('paused'):
            return True
    return False


# ── The appointment-book prefill (plan §6) ────────────────────────────────────

def _local_now():
    from datetime import datetime
    from app.services import practice_time
    return datetime.now(practice_time.zone())


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(':')
    return int(h) * 60 + int(m)


def in_prefill_hours(now=None) -> bool:
    """Whether prefill documents may be read now: between the prefill time and the stop time
    (the window may cross midnight)."""
    from app.services import doc_store_settings as st
    now = now or _local_now()
    t, start, stop = now.hour * 60 + now.minute, _minutes(st.get('doc_store.prefill_time')), \
        _minutes(st.get('doc_store.prefill_stop_time'))
    return start <= t < stop if start < stop else (t >= start or t < stop)


def prefill_due(now=None) -> bool:
    """True once a day from the prefill time on, until it has run (so a computer that was off at
    the time catches up when the worker starts, the same day)."""
    from app.models.system_setting import SystemSetting
    from app.services import doc_store_settings as st
    if not (enabled() and current_app.config.get('DOCUMENT_PREFILL_ENABLED')
            and st.get('doc_store.prefill_enabled')):
        return False
    now = now or _local_now()
    if SystemSetting.get(st.LAST_PREFILL_KEY) == now.date().isoformat():
        return False
    return now.hour * 60 + now.minute >= _minutes(st.get('doc_store.prefill_time'))


def run_prefill(now=None) -> dict:
    """Queue the documents of the patients booked today (or tomorrow), at the lowest priority,
    up to the nightly cap. Only one worker does it (advisory lock); it is marked done for the day
    even if it stops at the cap. Counts only."""
    from datetime import timedelta
    from app.extensions import db
    from app.models.system_setting import SystemSetting
    from app.services import doc_store_settings as st
    now = now or _local_now()
    if not repo.try_prefill_lock():
        db.session.rollback()
        return {'skipped': 'another worker is queueing the prefill'}
    if SystemSetting.get(st.LAST_PREFILL_KEY) == now.date().isoformat():
        db.session.rollback()
        return {'skipped': 'already done today'}
    day = now.date() + (timedelta(days=1) if st.get('doc_store.prefill_day') == 'tomorrow' else timedelta())
    with _bp() as s:
        patients = repo.BPDocuments(s).appointment_patients(day.isoformat())
    scope, cap = st.get('doc_store.prefill_scope'), st.get('doc_store.prefill_max_docs')
    queued = done_patients = 0
    for pid in patients:
        if queued >= cap:
            break
        try:
            queued += enqueue_patient(pid, scope, reason='prefill')
            done_patients += 1
        except Exception as exc:   # noqa: BLE001 - one patient must not stop the night's prefill
            current_app.logger.warning('doc_store prefill: patient skipped: %s', type(exc).__name__)
            db.session.rollback()
    SystemSetting.set(st.LAST_PREFILL_KEY, now.date().isoformat(), 'Document store: last prefill (ADR-193)')
    out = {'day': day.isoformat(), 'patients': len(patients), 'patients_queued': done_patients,
           'documents_queued': queued, 'stopped_at_cap': queued >= cap}
    current_app.logger.info('doc_store prefill: %s', out)
    return out


# ── The viewer's [TXT] (doc_text): stored text first, and text it reads is kept ──

_PLACEHOLDER = 'configure OCR service'


def viewer_text(source: str, bp_id: int) -> str | None:
    """The stored text of a document, for the viewer's [TXT], or None (not stored, store off).
    The caller has already checked, live in BP, that the document belongs to the patient."""
    if not enabled():
        return None
    hit = repo.documents_with_text([(source, bp_id)]).get((source, bp_id))
    if not hit:
        return None
    doc, text = hit
    return text if doc.status in ('ok', 'unreadable') and text else None


def save_viewer_text(source: str, bp_id: int, text: str | None, content: bytes,
                     binary: bytes | None = None, doctype: str = '', compression: int = 0) -> bool:
    """Keep text the viewer just read, so the next [TXT] and the reader need no OCR. Only for a
    document the store would read: live in BP and not excluded by the filters (checked again
    here, from BP). Never stores the "configure OCR" placeholder. Returns whether it was kept."""
    from app.services import doc_store_filters as filters, doc_store_settings
    if not (enabled() and doc_store_settings.get('doc_store.fill_viewer')):
        return False
    if not text or (text.startswith('[') and _PLACEHOLDER in text[:200]) or not content:
        return False
    with _bp() as s:
        bp = _bp_row(repo.BPDocuments(s), source, bp_id)
    if not bp:
        return False
    if source == SOURCE_LETTER:
        if bp.get('RECORDSTATUS') != 1 or bp.get('CONFIDENTIALFLAG'):
            return False
        action = filters.letter_action(bp.get('Subject'))
        kind, pages = kind_of(content, '', 0), pages_of(content, '', 0)
    elif source == SOURCE_SCAN:
        if bp.get('RECORDSTATUS') != 1 or bp.get('CLINICALIMAGE'):
            return False
        action = filters.scan_action(bp.get('Subject'), bp.get('ContactName'), bp.get('Detail'))
        kind, pages = kind_of(content, doctype, compression), pages_of(content, doctype, compression)
    else:
        if not bp.get('RECORDSTATUS') or bp['RECORDSTATUS'] <= 0:
            return False
        action = filters.report_action(bp.get('TestName'), _lab_names())
        kind = kind_of(binary, '', 0) if binary else 'RTF'
        pages = pages_of(binary, '', 0) if binary else 1
    if action == 'exclude':
        return False
    q = quality(text)
    repo.save_document(source, bp_id, int(bp['INTERNALID']), {
        'doc_date': _date(bp), 'content_size': len(content), 'content_hash': _sha256(content),
        'format': kind, 'pages': pages, 'filter_action': action, 'filter_version': filters.version(),
        'status': q, 'chars': len(text), 'extract_method': 'ocr' if kind in ('PDF', 'TIFF', 'JPEG') else 'local',
        'extracted_at': repo.utcnow(), 'extract_ms': None, 'text_removed_at': None,
    }, text if q != 'empty' else None)
    repo.finish_if_queued(source, bp_id)
    return True


def report_content(header, body, binary: bytes | None) -> bytes:
    """What a report's hash and size are taken from (as the reader does)."""
    return _b(header) + _b(body) + (binary or b'')
