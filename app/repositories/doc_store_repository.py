"""The document store's data access (ADR-193).

BP side: read-only, through ReadOnlySession and the .sql files (a patient's documents, one document
as BP holds it now). Store side: the doc_store_* tables through the ORM, including the worker's
queue claim (SELECT … FOR UPDATE SKIP LOCKED, so two workers never take the same document).

All times are naive UTC.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, func, or_
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from app.extensions import db
from app.models.doc_store import (DocStoreDocument, DocStoreLabel, DocStoreResult, DocStoreText,
                                  DocStoreQueueItem, QUEUE_PRIORITY)
from app.sql.query_loader import ReadOnlySession, load_query


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── BP (read-only) ────────────────────────────────────────────────────────────

class BPDocuments:
    def __init__(self, session: ReadOnlySession):
        self._s = session

    def patient_scans(self, patient_id: int, months: int | None) -> list[dict]:
        return self._s.execute(load_query('doc_store_patient_scans'), [patient_id, months, months])

    def scan(self, document_id: int) -> dict | None:
        rows = self._s.execute(load_query('doc_store_scan'), [document_id])
        if not rows:
            return None
        from app.services import scan_pages
        return {**rows[0], 'page_ids': scan_pages.page_ids(rows)}   # every page row (ADR-207)

    def scan_page_rows(self) -> dict[int, int]:
        """{DOCUMENTID: page rows} for scans kept as more than one page row (ADR-207)."""
        return {int(r['DOCUMENTID']): int(r['PageRows'])
                for r in self._s.execute(load_query('doc_store_scan_page_rows'))}

    def patient_reports(self, patient_id: int, months: int | None) -> list[dict]:
        return self._s.execute(load_query('doc_store_patient_reports'),
                               [patient_id, months, months, patient_id, months, months])

    def lab_testname_pairs(self) -> list[dict]:
        return self._s.execute(load_query('doc_store_lab_testnames'))

    def appointment_patients(self, day: str) -> list[int]:
        return [int(r['INTERNALID']) for r in
                self._s.execute(load_query('doc_store_appointment_patients'), [day])]

    def patient_letters(self, patient_id: int, months: int | None) -> list[dict]:
        return self._s.execute(load_query('doc_store_patient_letters'), [patient_id, months, months])

    def letter(self, record_id: int) -> dict | None:
        rows = self._s.execute(load_query('doc_store_letter'), [record_id])
        return rows[0] if rows else None

    def report(self, source: str, report_id: int) -> dict | None:
        name = 'doc_store_investigation' if source == 'investigation' else 'doc_store_inbox_report'
        rows = self._s.execute(load_query(name), [report_id])
        return rows[0] if rows else None


# ── Store ─────────────────────────────────────────────────────────────────────

# Statuses that need no text to count as read: there was none worth keeping, or it was removed
# on purpose. An 'ok' document counts as read only while its text is in doc_store_texts, so after
# a restore from a backup without the texts (ADR-193) documents are simply read again.
_READ_WITHOUT_TEXT = ('empty', 'unreadable', 'too_large', 'expired')


def _has_text():
    return db.session.query(DocStoreText.document_id).filter(
        DocStoreText.document_id == DocStoreDocument.id).exists()


def _read_clause():
    return or_(DocStoreDocument.status.in_(_READ_WITHOUT_TEXT),
               and_(DocStoreDocument.status == 'ok', _has_text()))


def stored_ids(source: str, bp_ids: list[int]) -> set[int]:
    """BP ids of these documents already read into the store (see _READ_WITHOUT_TEXT)."""
    if not bp_ids:
        return set()
    rows = (db.session.query(DocStoreDocument.bp_id)
            .filter(DocStoreDocument.source == source, DocStoreDocument.bp_id.in_(bp_ids),
                    _read_clause())
            .all())
    return {r[0] for r in rows}


def enqueue(items: list[dict], reason: str, user_id: int | None = None) -> int:
    """Queue documents ({source, bp_id, patient_id}). A document already queued keeps one row:
    its priority rises if this reason is more urgent, and a finished row comes back to the queue
    (its document isn't stored any more, or the caller wouldn't be asking). Failed, too-large and
    skipped rows stay as they are. Returns the number of rows written.

    A document listed twice is queued once: PostgreSQL refuses an ON CONFLICT insert that touches
    the same row twice, which undid a whole patient's history (ADR-206)."""
    items = list({(i['source'], i['bp_id']): i for i in items}.values())
    if not items:
        return 0
    prio = QUEUE_PRIORITY[reason]
    now = utcnow()
    t = DocStoreQueueItem.__table__
    stmt = pg_insert(t).values([
        {'source': i['source'], 'bp_id': i['bp_id'], 'patient_id': i['patient_id'], 'reason': reason,
         'priority': prio, 'status': 'queued', 'attempts': 0, 'requested_by_id': user_id,
         'created_at': now, 'updated_at': now} for i in items])
    ex = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        constraint='uq_doc_store_queue',
        set_={
            'priority': func.least(t.c.priority, ex.priority),
            'reason': case((ex.priority < t.c.priority, ex.reason), else_=t.c.reason),
            'patient_id': ex.patient_id,
            'status': case((t.c.status == 'done', 'queued'), else_=t.c.status),
            'attempts': case((t.c.status == 'done', 0), else_=t.c.attempts),
            'next_attempt_at': case((t.c.status == 'done', None), else_=t.c.next_attempt_at),
            'updated_at': now,
        })
    res = db.session.execute(stmt)
    db.session.commit()
    return res.rowcount or 0


def claim(worker_id: str, lease_s: int, max_attempts: int,
          prefill_ok: bool = True) -> DocStoreQueueItem | None:
    """Take the most urgent document that is due: queued and past its backoff, or left 'working'
    by a worker whose lease ran out. The claim counts as an attempt. prefill_ok False holds back
    the appointment-book prefill's rows (outside its hours)."""
    now = utcnow()
    q = (DocStoreQueueItem.query
         .filter(or_(and_(DocStoreQueueItem.status == 'queued',
                          or_(DocStoreQueueItem.next_attempt_at.is_(None),
                              DocStoreQueueItem.next_attempt_at <= now)),
                     and_(DocStoreQueueItem.status == 'working',
                          DocStoreQueueItem.lease_until < now)))
         .filter(DocStoreQueueItem.attempts < max_attempts))
    if not prefill_ok:
        q = q.filter(DocStoreQueueItem.reason != 'prefill')
    q = (q.order_by(DocStoreQueueItem.priority, DocStoreQueueItem.created_at, DocStoreQueueItem.id)
         .with_for_update(skip_locked=True)
         .limit(1))
    item = q.first()
    if item is None:
        db.session.rollback()
        return None
    item.status = 'working'
    item.attempts += 1
    item.leased_by = worker_id[:80]
    item.lease_until = now + timedelta(seconds=lease_s)
    db.session.commit()
    return item


def fail_expired_leases(max_attempts: int) -> int:
    """A document whose last allowed attempt never came back (the worker died on it) is failed,
    not tried again."""
    now = utcnow()
    n = (DocStoreQueueItem.query
         .filter(DocStoreQueueItem.status == 'working', DocStoreQueueItem.lease_until < now,
                 DocStoreQueueItem.attempts >= max_attempts)
         .update({'status': 'failed', 'last_error': 'lease expired', 'updated_at': now},
                 synchronize_session=False))
    db.session.commit()
    return n


def finish(item_id: int, status: str, error: str | None = None) -> None:
    item = db.session.get(DocStoreQueueItem, item_id)
    if item is None:
        return
    item.status = status
    item.last_error = (error or None) and error[:300]
    item.lease_until = None
    db.session.commit()


def retry_later(item_id: int, error: str, backoff_s: list[int], max_attempts: int) -> str:
    """After a failed attempt: back to the queue with a delay, or failed once the attempts are
    used up. Returns the new status."""
    item = db.session.get(DocStoreQueueItem, item_id)
    if item is None:
        return 'missing'
    item.last_error = error[:300]
    item.lease_until = None
    if item.attempts >= max_attempts:
        item.status = 'failed'
    else:
        delay = backoff_s[min(item.attempts, len(backoff_s)) - 1]
        item.status = 'queued'
        item.next_attempt_at = utcnow() + timedelta(seconds=delay)
    db.session.commit()
    return item.status


def save_document(source: str, bp_id: int, patient_id: int, fields: dict, text: str | None) -> int:
    """Insert or update the document row, and replace its text (None removes it)."""
    doc = DocStoreDocument.query.filter_by(source=source, bp_id=bp_id).first()
    if doc is None:
        doc = DocStoreDocument(source=source, bp_id=bp_id, patient_id=patient_id)
        db.session.add(doc)
    doc.patient_id = patient_id
    for k, v in fields.items():
        setattr(doc, k, v)
    db.session.flush()
    existing = db.session.get(DocStoreText, doc.id)
    if text is None:
        if existing is not None:
            db.session.delete(existing)
    elif existing is None:
        db.session.add(DocStoreText(document_id=doc.id, text=text))
    else:
        existing.text = text
    db.session.commit()
    return doc.id


def scans_with_fewer_pages(page_rows: dict[int, int]) -> list[dict]:
    """Stored scans whose page count is below BP's page rows ({bp_id: rows}), as queue items.
    A document left too_large stays as it is."""
    if not page_rows:
        return []
    docs = (DocStoreDocument.query
            .filter(DocStoreDocument.source == 'scan',
                    DocStoreDocument.bp_id.in_(list(page_rows)),
                    DocStoreDocument.status != 'too_large')
            .with_entities(DocStoreDocument.bp_id, DocStoreDocument.patient_id, DocStoreDocument.pages)
            .all())
    return [{'source': 'scan', 'bp_id': int(b), 'patient_id': p}
            for b, p, pages in docs if (pages or 0) < page_rows[int(b)]]


def queue_counts(patient_id: int | None = None) -> dict[str, int]:
    q = db.session.query(DocStoreQueueItem.status, func.count())
    if patient_id is not None:
        q = q.filter(DocStoreQueueItem.patient_id == patient_id)
    return {s: n for s, n in q.group_by(DocStoreQueueItem.status).all()}


def store_counts(patient_id: int | None = None) -> dict[str, int]:
    """Documents by status. An 'ok' document whose text is missing (a restore without the texts)
    is counted as 'text_missing', not as read."""
    status = case((and_(DocStoreDocument.status == 'ok', ~_has_text()), 'text_missing'),
                  else_=DocStoreDocument.status)
    q = db.session.query(status, func.count())
    if patient_id is not None:
        q = q.filter(DocStoreDocument.patient_id == patient_id)
    return {s: n for s, n in q.group_by(status).all()}


def documents_with_text(keys: list[tuple[str, int]]) -> dict[tuple[str, int], tuple]:
    """{(source, bp_id): (DocStoreDocument, text or None)} for these documents, text decrypted."""
    if not keys:
        return {}
    from sqlalchemy import tuple_
    rows = (db.session.query(DocStoreDocument, DocStoreText.text)
            .outerjoin(DocStoreText, DocStoreText.document_id == DocStoreDocument.id)
            .filter(tuple_(DocStoreDocument.source, DocStoreDocument.bp_id).in_(keys))
            .all())
    return {(d.source, d.bp_id): (d, t) for d, t in rows}


def latest_enrichments(document_ids: list[int], statuses: tuple[str, ...]) -> dict[int, DocStoreResult]:
    """{document id: its newest enrichment with one of these statuses}, result decrypted on read."""
    if not document_ids:
        return {}
    rows = (DocStoreResult.query
            .filter(DocStoreResult.document_id.in_(document_ids), DocStoreResult.kind == 'enrichment',
                    DocStoreResult.status.in_(statuses))
            .order_by(DocStoreResult.document_id, DocStoreResult.created_at.desc(), DocStoreResult.id.desc())
            .all())
    out: dict[int, DocStoreResult] = {}
    for r in rows:
        out.setdefault(r.document_id, r)
    return out


def try_prefill_lock() -> bool:
    """A transaction-level advisory lock, so only one worker on the database queues the
    prefill at a time. Released at the next commit or rollback."""
    return bool(db.session.execute(db.text('SELECT pg_try_advisory_xact_lock(193001)')).scalar())


def store_totals() -> dict:
    return {'documents': store_counts(), 'queue': queue_counts(),
            'texts': db.session.query(func.count(DocStoreText.document_id)).scalar() or 0}


def finish_if_queued(source: str, bp_id: int) -> None:
    """Mark a waiting queue row done (its text was read elsewhere, e.g. by the viewer)."""
    (DocStoreQueueItem.query
     .filter_by(source=source, bp_id=bp_id, status='queued')
     .update({'status': 'done', 'updated_at': utcnow()}, synchronize_session=False))
    db.session.commit()


# ── The reader's kept connections (one per thread, for a run of documents) ─────

class ReaderConnections:
    """BP connections the reader keeps open while it works through a run of documents, instead
    of logging in twice per document (pyodbc pooling is off in the reader): one
    to the main BP database, one per BPSDocuments{N}. Closed explicitly when the run ends (the
    queue is empty, a run cap is reached, or an error), so nothing is left to leak."""

    def __init__(self, uri: str):
        self._uri = uri
        self._main: ReadOnlySession | None = None
        self._docs: dict[int, object] = {}

    def main(self) -> ReadOnlySession:
        if self._main is None:
            self._main = ReadOnlySession(self._uri)
        return self._main

    def _documents(self, stored: int):
        import re
        import pyodbc
        conn = self._docs.get(stored)
        if conn is None:
            db_name = f'BPSDocuments{int(stored)}'
            uri = re.sub(r'(?i)DATABASE=[^;]+', f'DATABASE={db_name}', self._uri)
            if uri == self._uri:
                uri = self._uri.rstrip(';') + f';DATABASE={db_name}'
            conn = pyodbc.connect(uri, autocommit=True)
            self._docs[stored] = conn
        return conn

    def _one(self, stored: int, sql: str, param):
        import pyodbc
        try:
            return self._documents(stored).cursor().execute(sql, [param]).fetchone()
        except pyodbc.Error:
            self._drop(stored)
            raise

    def scan_binary(self, page_id: int, stored: int) -> tuple[bytes, str, int] | None:
        # The same read as ViewerRepository.get_scan_binary.
        row = self._one(stored, 'SELECT content, DocType, Compression FROM dbo.DOCUMENTS WHERE DocumentPageId = ?', page_id)
        return (bytes(row[0]), (row[1] or '').strip().upper(), row[2] or 0) if row else None

    def path_binary(self, page_id: int, stored: int) -> bytes | None:
        # The same read as ViewerRepository.get_path_binary.
        row = self._one(stored, 'SELECT CONTENT FROM dbo.INVESTIGATIONS WHERE INVESTIGATIONPAGEID = ?', page_id)
        return bytes(row[0]) if row else None

    def letter_binary(self, record_id: int, stored: int) -> bytes | None:
        # The same read as ViewerRepository.get_letter_binary.
        row = self._one(stored, 'SELECT CONTENT FROM dbo.LETTERS WHERE ITEMID = ?', record_id)
        return bytes(row[0]) if row else None

    def _drop(self, stored: int) -> None:
        conn = self._docs.pop(stored, None)
        if conn is not None:
            try:
                conn.close()
            except Exception:   # noqa: BLE001 - already broken
                pass

    def close(self) -> None:
        for stored in list(self._docs):
            self._drop(stored)
        if self._main is not None:
            try:
                self._main.close()
            except Exception:   # noqa: BLE001
                pass
            self._main = None

    @property
    def open_count(self) -> int:
        return len(self._docs) + (1 if self._main is not None else 0)


# ── Enrichment (phase 2) ──────────────────────────────────────────────────────

def _needs_enrichment(prompt_version: str, only_redo: bool = False):
    """An 'ok' document with its text, not blocked by a filter, with no enrichment row from this
    prompt version and this text (any status: a failed one waits for a new prompt or model).

    ADR-210: a summary a doctor edited counts as done whatever its prompt version, so a prompt or
    model change doesn't replace it; and a document with a Resummarise request counts as done only
    by a result made after the request. only_redo: just the documents with a request."""
    done = (db.session.query(DocStoreResult.id)
            .filter(DocStoreResult.document_id == DocStoreDocument.id,
                    DocStoreResult.kind == 'enrichment',
                    or_(DocStoreResult.prompt_version == prompt_version,
                        DocStoreResult.edited_at.isnot(None)),
                    DocStoreResult.text_hash.is_not_distinct_from(DocStoreDocument.content_hash),
                    or_(DocStoreDocument.redo_requested_at.is_(None),
                        DocStoreResult.created_at > DocStoreDocument.redo_requested_at))
            .exists())
    cond = and_(DocStoreDocument.status == 'ok',
                DocStoreDocument.text_removed_at.is_(None),
                DocStoreDocument.filter_action.is_distinct_from('block'),
                ~done)
    return and_(cond, DocStoreDocument.redo_requested_at.isnot(None)) if only_redo else cond


def next_to_enrich(prompt_version: str, only_redo: bool = False):
    """(document id, content hash, text, source) of the next document to enrich, or None. A
    document a doctor asked to have summarised again first (ADR-210), then the most recently read
    (the patients the prefill or a doctor brought in), then the newest document by date."""
    row = (db.session.query(DocStoreDocument.id, DocStoreDocument.content_hash, DocStoreText.text,
                            DocStoreDocument.source)
           .join(DocStoreText, DocStoreText.document_id == DocStoreDocument.id)
           .filter(_needs_enrichment(prompt_version, only_redo))
           .order_by(DocStoreDocument.redo_requested_at.asc().nullslast(),
                     func.date_trunc('hour', DocStoreDocument.created_at).desc(),
                     DocStoreDocument.doc_date.desc().nullslast(), DocStoreDocument.id.desc())
           .first())
    return tuple(row) if row else None


def enrichment_waiting(prompt_version: str) -> int:
    return (db.session.query(func.count(DocStoreDocument.id))
            .join(DocStoreText, DocStoreText.document_id == DocStoreDocument.id)
            .filter(_needs_enrichment(prompt_version)).scalar() or 0)


def redo_waiting(prompt_version: str) -> int:
    """Documents with a Resummarise request not yet done (ADR-210)."""
    return (db.session.query(func.count(DocStoreDocument.id))
            .join(DocStoreText, DocStoreText.document_id == DocStoreDocument.id)
            .filter(_needs_enrichment(prompt_version, only_redo=True)).scalar() or 0)


def request_redo(document_id: int, user_id: int | None) -> None:
    doc = db.session.get(DocStoreDocument, document_id)
    # Aware, like created_at's default, so the two compare the same way in the database.
    doc.redo_requested_at = datetime.now(timezone.utc)
    doc.redo_requested_by_id = user_id
    db.session.commit()


def enrichment_counts() -> dict[str, int]:
    """Enrichment results by status, all prompt versions."""
    q = (db.session.query(DocStoreResult.status, func.count())
         .filter(DocStoreResult.kind == 'enrichment').group_by(DocStoreResult.status))
    return {s: n for s, n in q.all()}


def save_enrichment(**fields) -> int:
    row = DocStoreResult(**fields)
    db.session.add(row)
    db.session.commit()
    return row.id


# ── Review labels (phase 2 step 5) ────────────────────────────────────────────

REVIEWABLE = ('ok', 'review', 'truncated', 'withheld', 'no_content')
FLAGGED = ('review', 'withheld')     # a figure (or several) in the summary not found in the document


def review_candidates(prompt_version: str, statuses: tuple[str, ...] = REVIEWABLE,
                      patient_id: int | None = None, latest_only: bool = False,
                      unlabelled: bool = False) -> list[tuple[int, str]]:
    """(result id, source) for enrichments a doctor can review: made by the model from this prompt
    version (not edited by hand), a status with a result, the document's text still stored. Newest
    document first. patient_id: that patient's documents only. latest_only: only a result still in
    use (no newer result for its document). unlabelled: not in any sample yet."""
    q = (db.session.query(DocStoreResult.id, DocStoreDocument.source)
         .join(DocStoreDocument, DocStoreDocument.id == DocStoreResult.document_id)
         .join(DocStoreText, DocStoreText.document_id == DocStoreDocument.id)
         .filter(DocStoreResult.kind == 'enrichment', DocStoreResult.prompt_version == prompt_version,
                 DocStoreResult.edited_at.is_(None),
                 DocStoreResult.status.in_(statuses), DocStoreDocument.status == 'ok'))
    if patient_id is not None:
        q = q.filter(DocStoreDocument.patient_id == patient_id)
    if latest_only:
        newer = aliased(DocStoreResult)
        q = q.filter(~db.session.query(newer.id).filter(
            newer.document_id == DocStoreResult.document_id, newer.kind == 'enrichment',
            newer.status != 'failed', newer.created_at > DocStoreResult.created_at).exists())
    if unlabelled:
        q = q.filter(~db.session.query(DocStoreLabel.id)
                     .filter(DocStoreLabel.result_id == DocStoreResult.id).exists())
    q = q.order_by(DocStoreDocument.doc_date.desc().nullslast(), DocStoreResult.id.desc())
    return [(i, src) for i, src in q.all()]


def save_edited_summary(source: DocStoreResult, data: dict, user_id: int | None) -> int:
    """A new result row: `source` with the doctor's summary in `data` (ADR-210). The source row
    is kept as it was."""
    import json as _json
    row = DocStoreResult(
        document_id=source.document_id, kind=source.kind, pipeline_id=source.pipeline_id,
        prompt_version=source.prompt_version, model=source.model, schema_version=source.schema_version,
        text_hash=source.text_hash, result=_json.dumps(data, ensure_ascii=False),
        clinical_score=data.get('clinical_score'), administrative=data.get('administrative'),
        status='ok', run_ms=0, checks=_json.dumps({'edited': True}),
        edited_by_id=user_id, edited_at=datetime.now(timezone.utc),
        edited_from_id=source.id)
    db.session.add(row)
    db.session.commit()
    return row.id


def latest_prompt_version() -> str | None:
    row = (db.session.query(DocStoreResult.prompt_version)
           .filter(DocStoreResult.kind == 'enrichment', DocStoreResult.prompt_version.isnot(None))
           .order_by(DocStoreResult.created_at.desc()).first())
    return row[0] if row else None


def add_labels(sample: str, result_ids: list[int]) -> int:
    for pos, rid in enumerate(result_ids, start=1):
        db.session.add(DocStoreLabel(sample=sample, position=pos, result_id=rid))
    db.session.commit()
    return len(result_ids)


def latest_sample() -> str | None:
    row = (db.session.query(DocStoreLabel.sample)
           .order_by(DocStoreLabel.created_at.desc(), DocStoreLabel.id.desc()).first())
    return row[0] if row else None


def sample_names() -> list[str]:
    return [s for (s,) in db.session.query(DocStoreLabel.sample).distinct().order_by(DocStoreLabel.sample)]


def sample_labels(sample: str) -> list[DocStoreLabel]:
    return (DocStoreLabel.query.filter_by(sample=sample).order_by(DocStoreLabel.position).all())


def label(label_id: int) -> DocStoreLabel | None:
    return db.session.get(DocStoreLabel, label_id)


def save_label(row: DocStoreLabel) -> None:
    db.session.add(row)
    db.session.commit()


# ── App Monitor (ADR-197): counts and times only, never text ───────────────────

_PERIOD_SQL = sa_text("""
SELECT
  (SELECT count(*) FROM doc_store_documents WHERE extracted_at >= :since) AS read,
  (SELECT count(*) FROM doc_store_documents WHERE extracted_at >= :since AND extract_method = 'ocr') AS ocr,
  (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY extract_ms)
     FROM doc_store_documents WHERE extracted_at >= :since AND extract_method = 'ocr') AS ocr_median_ms,
  (SELECT count(*) FROM doc_store_documents WHERE extracted_at >= :since AND extract_method = 'summariser') AS from_summariser,
  (SELECT count(*) FROM doc_store_documents WHERE extracted_at >= :since AND status <> 'ok') AS not_read,
  (SELECT count(DISTINCT patient_id) FROM doc_store_documents WHERE extracted_at >= :since) AS patients,
  (SELECT count(*) FROM doc_store_results WHERE created_at >= :since AND kind = 'enrichment') AS summarised,
  (SELECT count(*) FROM doc_store_results
     WHERE created_at >= :since AND kind = 'enrichment' AND status = 'failed') AS failed,
  (SELECT count(*) FROM doc_store_results
     WHERE created_at >= :since AND kind = 'enrichment' AND status IN ('review', 'withheld')) AS review,
  (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY run_ms) FROM doc_store_results
     WHERE created_at >= :since AND kind = 'enrichment' AND run_ms > 0) AS summary_median_ms,
  (SELECT coalesce(sum(run_ms), 0) FROM doc_store_results
     WHERE created_at >= :since AND kind = 'enrichment') AS model_ms
""")


def period_stats(since) -> dict:
    """Documents read and summarised since `since` (naive UTC)."""
    row = db.session.execute(_PERIOD_SQL, {'since': since}).mappings().one()
    return {k: (float(v) if k.endswith('_ms') and v is not None else v) for k, v in row.items()}


def queue_waiting() -> list[dict]:
    """What the reader has still to do, by why it was asked for: count and the oldest request."""
    rows = (db.session.query(DocStoreQueueItem.reason, func.count(), func.min(DocStoreQueueItem.created_at))
            .filter(DocStoreQueueItem.status.in_(('queued', 'working')))
            .group_by(DocStoreQueueItem.reason).all())
    return [{'reason': r, 'count': n, 'oldest': oldest} for r, n, oldest in rows]


def store_overview() -> dict:
    """The whole store: documents, patients and when the first document was read."""
    docs, patients, first = (db.session.query(func.count(DocStoreDocument.id),
                                              func.count(func.distinct(DocStoreDocument.patient_id)),
                                              func.min(DocStoreDocument.created_at)).one())
    return {'documents': docs or 0, 'patients': patients or 0, 'first': first}
