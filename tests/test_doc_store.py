"""The document store's tables and switches (ADR-193, step 1).

The first part needs no database. The second runs only when MEDUI_TEST_DATABASE_URL names a
throwaway *_test database (it drops every table). All values are invented.
"""
import os
from types import SimpleNamespace

import pytest

from app.models import doc_store as ds


# ── No database ───────────────────────────────────────────────────────────────

def test_four_tables_and_their_keys():
    t = {m.__tablename__: m.__table__ for m in
         (ds.DocStoreDocument, ds.DocStoreText, ds.DocStoreResult, ds.DocStoreQueueItem)}
    assert set(t) == {'doc_store_documents', 'doc_store_texts', 'doc_store_results', 'doc_store_queue'}
    uniques = {c.name for c in t['doc_store_documents'].constraints if c.__class__.__name__ == 'UniqueConstraint'}
    assert 'uq_doc_store_document' in uniques
    assert [c.name for c in t['doc_store_texts'].primary_key.columns] == ['document_id']


def test_text_and_results_are_encrypted_columns():
    from app.utils.encrypted_type import EncryptedText
    assert isinstance(ds.DocStoreText.__table__.c.text.type, EncryptedText)
    assert isinstance(ds.DocStoreResult.__table__.c.result.type, EncryptedText)
    # No plain column anywhere holds document text or a patient name.
    plain = {c.name for m in (ds.DocStoreDocument, ds.DocStoreQueueItem) for c in m.__table__.c}
    assert not plain & {'text', 'subject', 'detail', 'category', 'contact', 'sender', 'name'}


def test_results_hang_off_the_document_not_the_text():
    """Removing the text (expiry, or a restore without it) must leave the results."""
    fks = {fk.column.table.name for fk in ds.DocStoreResult.__table__.foreign_keys}
    assert 'doc_store_texts' not in fks and 'doc_store_documents' in fks
    for m in (ds.DocStoreText, ds.DocStoreResult):
        fk = next(fk for fk in m.__table__.foreign_keys if fk.column.table.name == 'doc_store_documents')
        assert fk.ondelete == 'CASCADE'


def test_queue_priorities_put_an_opened_document_first():
    p = ds.QUEUE_PRIORITY
    assert p['open_document'] < p['open_patient'] < p['whole_history'] < p['prefill']


def test_switches_are_off_unless_set(monkeypatch):
    import importlib
    from app import config
    before = dict(vars(config))
    for k in ('DOCUMENT_STORE_ENABLED', 'DOCUMENT_PREFILL_ENABLED', 'DOCUMENT_OCR_MAX_PARALLEL'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr('dotenv.load_dotenv', lambda *a, **k: False)
    c = importlib.reload(config)
    # The store is off; the prefill is on here (one installation per database; Setup decides).
    assert c.Config.DOCUMENT_STORE_ENABLED is False and c.Config.DOCUMENT_PREFILL_ENABLED is True
    assert c.Config.DOCUMENT_OCR_MAX_PARALLEL == 1
    monkeypatch.setenv('DOCUMENT_STORE_ENABLED', 'true')
    monkeypatch.setenv('DOCUMENT_OCR_MAX_PARALLEL', '9')
    c = importlib.reload(config)
    assert c.Config.DOCUMENT_STORE_ENABLED is True and c.Config.DOCUMENT_OCR_MAX_PARALLEL == 2
    monkeypatch.undo()
    # Put back the same classes: after a reload create_app still holds the old ones, so later tests
    # would patch the new ones in vain and connect to the app's own database.
    vars(config).update(before)


# ── Database ──────────────────────────────────────────────────────────────────

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False)
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        yield SimpleNamespace(app=app, db=db)
        db.session.remove()
        db.drop_all()


def _doc(db, bp_id=1001, patient_id=7):
    d = ds.DocStoreDocument(source='scan', bp_id=bp_id, patient_id=patient_id, status='ok', chars=24)
    d.text = ds.DocStoreText(text='Letter states: invented.')
    d.results.append(ds.DocStoreResult(kind='enrichment', result='{"summary": "invented"}',
                                       clinical_score=3, administrative=False))
    db.session.add(d)
    db.session.commit()
    return d


@needs_db
def test_text_is_ciphertext_in_the_database(ctx):
    db = ctx.db
    d = _doc(db)
    raw_text = db.session.execute(db.text('SELECT text FROM doc_store_texts WHERE document_id = :i'),
                                  {'i': d.id}).scalar()
    raw_result = db.session.execute(db.text('SELECT result FROM doc_store_results WHERE document_id = :i'),
                                    {'i': d.id}).scalar()
    assert 'invented' not in raw_text and 'invented' not in raw_result
    db.session.expire_all()
    assert db.session.get(ds.DocStoreText, d.id).text == 'Letter states: invented.'


@needs_db
def test_removing_the_text_keeps_the_document_and_its_results(ctx):
    db = ctx.db
    d = _doc(db)
    db.session.execute(db.text('DELETE FROM doc_store_texts WHERE document_id = :i'), {'i': d.id})
    db.session.commit()
    db.session.expire_all()
    d = db.session.get(ds.DocStoreDocument, d.id)
    assert d.text is None and len(d.results) == 1 and d.results[0].clinical_score == 3


@needs_db
def test_deleting_the_document_removes_text_and_results(ctx):
    db = ctx.db
    d = _doc(db)
    db.session.execute(db.text('DELETE FROM doc_store_documents WHERE id = :i'), {'i': d.id})
    db.session.commit()
    assert db.session.query(ds.DocStoreText).count() == 0
    assert db.session.query(ds.DocStoreResult).count() == 0


@needs_db
def test_one_row_per_document_in_the_store_and_the_queue(ctx):
    from sqlalchemy.exc import IntegrityError
    db = ctx.db
    _doc(db, bp_id=5)
    db.session.add(ds.DocStoreDocument(source='scan', bp_id=5, patient_id=7))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
    db.session.add(ds.DocStoreDocument(source='inbox', bp_id=5, patient_id=7))   # other source: fine
    db.session.add(ds.DocStoreQueueItem(source='scan', bp_id=9, patient_id=7, reason='prefill'))
    db.session.commit()
    db.session.add(ds.DocStoreQueueItem(source='scan', bp_id=9, patient_id=7, reason='open_document'))
    with pytest.raises(IntegrityError):
        db.session.commit()
