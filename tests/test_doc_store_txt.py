"""The viewer's [TXT] (doc_text) and the document store (ADR-193): stored text first, and text it
reads is kept. Runs only when MEDUI_TEST_DATABASE_URL names a throwaway *_test database (it drops
every table). BP and OCR are replaced by fakes; all values are invented.
"""
import os
from types import SimpleNamespace

import pytest

from app.services import doc_store_service as svc

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')
LETTER = 'Invented letter: the examination was unremarkable and review is planned in six weeks. ' * 2


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.user import User
    from app.services import patient_json_service, doc_store_filters
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False,
                      DOCUMENT_STORE_ENABLED=True, BPSDB_URI='DRIVER=fake;')
    monkeypatch.setattr(patient_json_service, '_exclusion_signatures', lambda: [])
    doc_store_filters.clear_cache()
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        doc = User(username='dr_a', display_name='Dr A', security_level=5, password_hash='x')
        db.session.add(doc)
        db.session.commit()
        yield SimpleNamespace(app=app, db=db, doc=doc)
        db.session.remove()
        db.drop_all()


@pytest.fixture
def fakes(monkeypatch):
    """BP holds one scan (id 1, patient 7) whose subject is set per test; OCR is counted."""
    from app.repositories import doc_store_repository as repo
    from app.services import document_service
    from app.services.viewer_service import ViewerService
    state = SimpleNamespace(subject='Letter re knee', ocr_calls=0, ocr_text=LETTER)

    class FakeBP:
        def __init__(self, _s):
            pass

        def scan(self, document_id):
            return {'DOCUMENTID': 1, 'INTERNALID': 7, 'RECORDSTATUS': 1, 'CLINICALIMAGE': 0,
                    'DocDate': '2026-10-01', 'Subject': state.subject, 'Detail': '', 'ContactName': 'Invented Clinic',
                    'STORED': 3, 'DOCUMENTPAGEID': 10} if document_id == 1 else None

        def lab_testname_pairs(self):
            return []
    monkeypatch.setattr(repo, 'BPDocuments', FakeBP)
    monkeypatch.setattr(svc, '_bp', lambda: __import__('contextlib').nullcontext())
    monkeypatch.setattr(ViewerService, 'get_scan_meta', staticmethod(lambda i: {
        'DOCUMENTID': 1, 'INTERNALID': 7, 'STORED': 3, 'DOCUMENTPAGEID': 10, 'Detail': state.subject}))
    monkeypatch.setattr(ViewerService, 'get_scan_binary', staticmethod(lambda p, s: (b'%PDF-1.4 /Type /Page', 'PDF', 0)))

    def fake_extract(result):
        state.ocr_calls += 1
        return state.ocr_text
    monkeypatch.setattr(document_service, 'extract_text', fake_extract)
    return state


def _txt(ctx, patient_id=7):
    from flask import g
    g.pop('_login_user', None)
    c = ctx.app.test_client()
    with c.session_transaction() as s:
        s['_user_id'] = str(ctx.doc.id)
        s['_fresh'] = True
    return c.get(f'/clinical/viewer/content/text?doc_type=scan&doc_id=1&patient_id={patient_id}')


@needs_db
def test_first_txt_reads_and_keeps_second_comes_from_the_store(ctx, fakes):
    from app.models.doc_store import DocStoreDocument, DocStoreQueueItem
    from app.repositories import doc_store_repository as repo
    repo.enqueue([{'source': 'scan', 'bp_id': 1, 'patient_id': 7}], 'open_patient')
    assert _txt(ctx).get_json()['text'] == LETTER and fakes.ocr_calls == 1
    d = DocStoreDocument.query.one()
    assert (d.status, d.format, d.extract_method) == ('ok', 'PDF', 'ocr')
    assert DocStoreQueueItem.query.one().status == 'done'              # the reader won't read it again
    assert _txt(ctx).get_json()['text'] == LETTER and fakes.ocr_calls == 1   # no second OCR


@needs_db
def test_ownership_is_still_checked_live_before_the_store(ctx, fakes):
    _txt(ctx)
    r = _txt(ctx, patient_id=8)
    assert r.status_code == 404 and 'text' not in r.get_json()


@needs_db
def test_excluded_documents_and_the_ocr_placeholder_are_not_kept(ctx, fakes):
    from app.models.doc_store import DocStoreDocument
    fakes.subject = 'ECG'
    assert _txt(ctx).get_json()['text'] == LETTER
    assert DocStoreDocument.query.count() == 0
    fakes.subject = 'Letter re knee'
    fakes.ocr_text = '[PDF document — configure OCR service for text extraction]'
    _txt(ctx)
    assert DocStoreDocument.query.count() == 0


@needs_db
def test_store_off_means_txt_works_as_before(ctx, fakes):
    from app.models.doc_store import DocStoreDocument
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    _txt(ctx)
    _txt(ctx)
    assert fakes.ocr_calls == 2 and DocStoreDocument.query.count() == 0


@needs_db
def test_viewer_switch_off_reads_stored_text_but_keeps_nothing_new(ctx, fakes):
    from app.models.doc_store import DocStoreDocument
    from app.services import doc_store_settings as st
    st.save({'prefill_time': '01:00', 'prefill_stop_time': '05:00', 'prefill_day': 'today',
             'prefill_scope': '12m', 'prefill_max_docs': '100', 'budget_cap_tokens': '20000',
             'summary_cap_tokens': '500000'})                          # fill switches off
    _txt(ctx)
    assert DocStoreDocument.query.count() == 0 and fakes.ocr_calls == 1
