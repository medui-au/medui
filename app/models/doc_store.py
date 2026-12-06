"""The document store (ADR-193): MedUI's encrypted copy of BP document text and what is derived from it.

Five tables, kept differently:

  doc_store_documents  one row per BP document read: which document, whose (as read; BP is asked
                       again every time), its date, size and hash. No text. Backed up.
  doc_store_texts      the document's full text, encrypted. A cache: never backed up, and removed
                       after the retention window once the document has an enrichment. A separate
                       table so removing (or not restoring) the text leaves the document row and
                       its results in place.
  doc_store_results    what a local model derived from the text (enrichment, classifier results),
                       encrypted JSON, one row per document x kind x prompt version. Backed up.
  doc_store_queue      the worker's queue: which documents to read, why, and how each attempt went.
  doc_store_labels     a doctor's review of one enrichment (phase 2 step 5): marks and counts only,
                       never text. Backed up.

Nothing here is read from or written to BP; the store is filled through ViewerService and
document_service like the viewer. Patient identifiers other than BP's INTERNALID are never stored
in plain columns.
"""
from datetime import datetime, timezone

from app.extensions import db
from app.utils.encrypted_type import EncryptedText


def _now():
    return datetime.now(timezone.utc)


# BP sources a document can come from (doc_store_documents.source / doc_store_queue.source).
SOURCES = ('scan', 'investigation', 'inbox', 'letter')   # CORRESPONDENCEIN, INVESTIGATIONS,
                                                         # INCOMINGREPORTS, CORRESPONDENCEOUT

# doc_store_documents.status
DOC_STATUSES = ('ok', 'empty', 'unreadable', 'failed', 'too_large', 'expired')

# doc_store_queue.status
QUEUE_STATUSES = ('queued', 'working', 'done', 'failed', 'too_large', 'skipped')

# doc_store_queue.reason, highest priority first (lower number = sooner)
QUEUE_PRIORITY = {'open_document': 10, 'open_patient': 20, 'whole_history': 30, 'prefill': 40}


class DocStoreDocument(db.Model):
    __tablename__ = 'doc_store_documents'
    __table_args__ = (db.UniqueConstraint('source', 'bp_id', name='uq_doc_store_document'),)

    id             = db.Column(db.Integer, primary_key=True)
    source         = db.Column(db.String(20), nullable=False)     # SOURCES
    bp_id          = db.Column(db.BigInteger, nullable=False)     # DOCUMENTID / REPORTID in BP
    patient_id     = db.Column(db.Integer, nullable=False, index=True)   # as read; a hint only
    doc_date       = db.Column(db.Date, index=True)               # drives retention
    content_size   = db.Column(db.Integer)                        # bytes of BP's content
    content_hash   = db.Column(db.String(64), index=True)         # sha256 of BP's content
    format         = db.Column(db.String(20))                     # PDF, RTF, CDA, TIFF, ...
    pages          = db.Column(db.Integer)
    extract_method = db.Column(db.String(20))                     # ocr | local
    ocr_version    = db.Column(db.String(40))                     # OCR service version, if known
    status         = db.Column(db.String(20), nullable=False, default='ok')   # DOC_STATUSES
    filter_action  = db.Column(db.String(10))                     # 'block': stored, never summarised
    filter_version = db.Column(db.String(20))                     # doc_store_filters.json version
    chars          = db.Column(db.Integer)                        # length of the text when read
    extracted_at   = db.Column(db.DateTime, index=True)          # App Monitor periods (ADR-197)
    extract_ms     = db.Column(db.Integer)
    text_removed_at = db.Column(db.DateTime)                      # set when the text expires
    # A doctor asked for this document to be summarised again (ADR-210): a result made after this
    # time replaces the one in use, whatever its prompt version, and the request goes first.
    redo_requested_at    = db.Column(db.DateTime)
    redo_requested_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    created_at     = db.Column(db.DateTime, nullable=False, default=_now)

    text    = db.relationship('DocStoreText', uselist=False, back_populates='document',
                              cascade='all, delete-orphan', passive_deletes=True)
    results = db.relationship('DocStoreResult', back_populates='document',
                              cascade='all, delete-orphan', passive_deletes=True)

    def __repr__(self) -> str:
        return f'<DocStoreDocument {self.source}:{self.id} {self.status}>'


class DocStoreText(db.Model):
    """The full text, one row per document. Excluded from backups (pg_dump --exclude-table-data)."""
    __tablename__ = 'doc_store_texts'

    document_id = db.Column(db.Integer, db.ForeignKey('doc_store_documents.id', ondelete='CASCADE'),
                            primary_key=True)
    text        = db.Column(EncryptedText(), nullable=False)
    created_at  = db.Column(db.DateTime, nullable=False, default=_now)

    document = db.relationship('DocStoreDocument', back_populates='text')


class DocStoreResult(db.Model):
    """What a local model derived from a document. Kept while BP keeps the document (ADR-193)."""
    __tablename__ = 'doc_store_results'
    __table_args__ = (db.Index('ix_doc_store_results_doc_kind', 'document_id', 'kind'),)

    id             = db.Column(db.Integer, primary_key=True)
    document_id    = db.Column(db.Integer, db.ForeignKey('doc_store_documents.id', ondelete='CASCADE'),
                               nullable=False)
    kind           = db.Column(db.String(30), nullable=False)     # enrichment | classification | doc_summary
    pipeline_id    = db.Column(db.Integer, db.ForeignKey('pipelines.id', ondelete='SET NULL'))
    prompt_version = db.Column(db.String(40))
    model          = db.Column(db.String(200))
    schema_version = db.Column(db.Integer)
    text_hash      = db.Column(db.String(64))                     # content_hash it was made from
    result         = db.Column(EncryptedText())                   # the model's JSON, as text
    clinical_score = db.Column(db.SmallInteger)                   # 1-5, promoted for screens/filters
    administrative = db.Column(db.Boolean)
    # ok | review | withheld | truncated | no_content | failed (doc_store_enrichment.STATUS_ORDER)
    status         = db.Column(db.String(20), nullable=False, default='ok')
    run_ms         = db.Column(db.Integer)
    checks         = db.Column(db.Text)                           # JSON counts from the checks; never text
    raw_reply      = db.Column(EncryptedText())                   # the model's reply, kept only when
                                                                  # failed or withheld (plan D5)
    created_at     = db.Column(db.DateTime, nullable=False, default=_now, index=True)   # App Monitor (ADR-197)
    # A summary a doctor edited by hand (ADR-210): a new row, copied from the result it was edited
    # from (kept), with the doctor's summary. A prompt or model change doesn't replace it; only
    # Resummarise does.
    edited_by_id   = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    edited_at      = db.Column(db.DateTime)
    edited_from_id = db.Column(db.Integer, db.ForeignKey('doc_store_results.id', ondelete='SET NULL'))

    document = db.relationship('DocStoreDocument', back_populates='results')
    edited_by = db.relationship('User', foreign_keys=[edited_by_id])


class DocStoreQueueItem(db.Model):
    """One document waiting for (or done by) the worker. One row per document: a new request for
    a document already queued raises its priority instead of adding a row."""
    __tablename__ = 'doc_store_queue'
    __table_args__ = (db.UniqueConstraint('source', 'bp_id', name='uq_doc_store_queue'),
                      db.Index('ix_doc_store_queue_next', 'status', 'priority', 'next_attempt_at'))

    id              = db.Column(db.Integer, primary_key=True)
    source          = db.Column(db.String(20), nullable=False)
    bp_id           = db.Column(db.BigInteger, nullable=False)
    patient_id      = db.Column(db.Integer, nullable=False, index=True)
    reason          = db.Column(db.String(20), nullable=False)    # QUEUE_PRIORITY keys
    priority        = db.Column(db.SmallInteger, nullable=False, default=40)
    status          = db.Column(db.String(20), nullable=False, default='queued')   # QUEUE_STATUSES
    attempts        = db.Column(db.SmallInteger, nullable=False, default=0)
    last_error      = db.Column(db.String(300))                   # an error class or short reason, never text
    next_attempt_at = db.Column(db.DateTime)
    lease_until     = db.Column(db.DateTime)
    leased_by       = db.Column(db.String(80))                    # host:pid of the worker
    requested_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    created_at      = db.Column(db.DateTime, nullable=False, default=_now)
    updated_at      = db.Column(db.DateTime, nullable=False, default=_now, onupdate=_now)


# doc_store_labels.summary_verdict
SUMMARY_VERDICTS = ('right', 'minor', 'wrong', 'invented')
# doc_store_labels item marks
ITEM_MARKS = ('right', 'wrong', 'invented')


class DocStoreLabel(db.Model):
    """A doctor's review of one enrichment, in a review sample (phase 2 plan §7). Marks and counts
    only: which item (list and position) was right, wrong or not in the document, and how many items
    were missed. Never any text."""
    __tablename__ = 'doc_store_labels'
    __table_args__ = (db.UniqueConstraint('sample', 'result_id', name='uq_doc_store_label'),)

    id              = db.Column(db.Integer, primary_key=True)
    sample          = db.Column(db.String(40), nullable=False, index=True)   # e.g. review-2026-12-02
    position        = db.Column(db.SmallInteger, nullable=False)              # 1..n within the sample
    result_id       = db.Column(db.Integer, db.ForeignKey('doc_store_results.id', ondelete='CASCADE'),
                                nullable=False)
    reviewer_id     = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    reviewed_at     = db.Column(db.DateTime)
    # right | minor | wrong | invented (SUMMARY_VERDICTS); for a no-content result: right | wrong
    summary_verdict = db.Column(db.String(20))
    item_marks      = db.Column(db.Text)            # JSON {"medication_changes:0": "right", ...}
    missed          = db.Column(db.SmallInteger)    # items the document states that the result left out
    skipped         = db.Column(db.String(30))      # why it couldn't be reviewed: 'not in BP', 'no text'
    created_at      = db.Column(db.DateTime, nullable=False, default=_now)

    result = db.relationship('DocStoreResult')
