"""The document store's queue and worker (ADR-193, phase 1 step 2).

The first part needs no database. The second runs only when MEDUI_TEST_DATABASE_URL names a
throwaway *_test database (it drops every table). All values are invented; BP and the OCR service
are replaced by fakes.
"""
import json
import os
import threading
from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import requests

from app.services import doc_store_service as svc
from app.services import doc_store_worker as wk


# ── No database ───────────────────────────────────────────────────────────────

def test_quality():
    assert svc.quality(None) == 'empty' and svc.quality('   ') == 'empty'
    assert svc.quality('Too short to send.') == 'unreadable'
    assert svc.quality(' '.join(['word'] * 20)) == 'ok'


def test_kind_and_pages():
    pdf = b'%PDF-1.4 /Type /Page x /Type /Pages y /Type /Page z'
    assert svc.kind_of(pdf, 'PDF', 0) == 'PDF' and svc.pages_of(pdf, 'PDF', 0) == 2
    assert svc.kind_of(b'{\\rtf1 hello}', 'RTF', 0) == 'RTF' and svc.pages_of(b'{\\rtf1}', 'RTF', 0) == 1
    assert svc.kind_of(b'<html><body>x</body></html>', '', 0) == 'HTML'
    assert svc.kind_of(b'Plain invented report text', '', 0) == 'TEXT'
    assert svc.kind_of(b'\xff\xfe\x00\x81', '', 0) == '?'


def test_breaker_pauses_after_five_ocr_failures_and_resets_on_success():
    now = [0.0]
    g = wk.Guards(clock=lambda: now[0])
    for _ in range(4):
        g.ocr_failed('PDF')
    g.ocr_ok()
    for _ in range(4):
        g.ocr_failed('PDF')
    assert not g.paused()
    g.ocr_failed('PDF')
    assert g.paused()
    now[0] += wk.BREAKER_PAUSE_S + 1
    assert not g.paused()


def test_format_stop_after_ten_failures_in_a_day():
    day = [date(2026, 11, 29)]
    g = wk.Guards(today=lambda: day[0])
    for _ in range(wk.FORMAT_STOP_FAILS - 1):
        g.ocr_failed('TIFF')
    assert g.stopped_kinds() == frozenset()
    g.ocr_failed('TIFF')
    assert g.stopped_kinds() == frozenset({'TIFF'})
    day[0] += timedelta(days=1)
    assert g.stopped_kinds() == frozenset()


def test_read_text_tells_an_outage_from_an_empty_document(monkeypatch):
    from app.services import document_service, ocr_service
    res = document_service.DocumentResult('pdf', b'%PDF-1.4', 'application/pdf')
    monkeypatch.setattr(document_service, 'render_scan', lambda *a: res)
    monkeypatch.setattr(ocr_service, 'is_configured', lambda: True)

    def down(*a, **k):
        raise requests.ConnectionError('refused')
    monkeypatch.setattr(ocr_service, 'extract_text', down)
    with pytest.raises(svc.OCRUnavailable):
        svc.read_text(b'%PDF-1.4', 'PDF', 0)
    monkeypatch.setattr(ocr_service, 'extract_text', lambda *a, **k: None)
    assert svc.read_text(b'%PDF-1.4', 'PDF', 0) == (None, True)


def test_ocr_client_passes_timeout_and_raises_when_asked(monkeypatch):
    """The OCR client's new arguments (timeout None: OCR_TIMEOUT); its default behaviour (None on
    failure) is unchanged."""
    import inspect
    from app.services import ocr_service
    sig = inspect.signature(ocr_service.extract_text)
    assert sig.parameters['timeout'].default is None and sig.parameters['raise_errors'].default is False


def test_entry_script_turns_pooling_off_before_importing_the_app():
    src = open(os.path.join(os.path.dirname(__file__), '..', 'doc_store_worker.py')).read()
    assert src.index('pyodbc.pooling = False') < src.index('from app import')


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
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False,
                      DOCUMENT_STORE_ENABLED=True, BPSDB_URI='DRIVER=fake;',
                      SUMMARISER_DOCS_DATABASE_URL='')       # never the real summariser (ADR-198)
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        yield SimpleNamespace(app=app, db=db)
        db.session.remove()
        db.drop_all()


class FakeBP:
    """BP with invented documents: {doc_id: row}, reports: {(source, id): row}."""
    docs = {}
    reports = {}
    pairs = []

    def __init__(self, _session):
        pass

    def patient_scans(self, patient_id, months):
        return [d for d in self.docs.values() if d['INTERNALID'] == patient_id]

    def scan(self, document_id):
        return self.docs.get(document_id)

    def patient_reports(self, patient_id, months):
        return [{**r, 'Source': k[0]} for k, r in self.reports.items() if r['INTERNALID'] == patient_id]

    def report(self, source, report_id):
        return self.reports.get((source, report_id))

    def lab_testname_pairs(self):
        return self.pairs

    page_rows = {}

    def scan_page_rows(self):
        return self.page_rows

    letters = {}

    def patient_letters(self, patient_id, months):
        return [r for r in self.letters.values() if r['INTERNALID'] == patient_id]

    def letter(self, record_id):
        return self.letters.get(record_id)


@contextmanager
def _no_session():
    yield None


def _bp_doc(doc_id, patient_id=7, **kw):
    return {'DOCUMENTID': doc_id, 'INTERNALID': patient_id, 'RECORDSTATUS': 1, 'CLINICALIMAGE': 0,
            'DocDate': '2026-10-01', 'STORED': 3, 'DOCUMENTPAGEID': doc_id * 10,
            'Subject': 'Letter re knee', 'Detail': '', 'ContactName': 'Invented Clinic', **kw}


@pytest.fixture
def fake_bp(monkeypatch):
    from app.repositories import doc_store_repository as repo
    from app.services.viewer_service import ViewerService
    from app.services import doc_store_filters, patient_json_service
    FakeBP.docs, FakeBP.reports, FakeBP.pairs, FakeBP.letters, FakeBP.page_rows = {}, {}, [], {}, {}
    doc_store_filters.clear_cache()
    monkeypatch.setattr(patient_json_service, '_exclusion_signatures', lambda: [])
    monkeypatch.setattr(repo, 'BPDocuments', FakeBP)
    monkeypatch.setattr(svc, '_bp', _no_session)
    content = {'rtf': b'{\\rtf1 ' + b'invented letter text ' * 10 + b'}'}
    monkeypatch.setattr(ViewerService, 'get_scan_binary',
                        staticmethod(lambda page_id, stored: (content['rtf'], 'RTF', 0)))
    return FakeBP


def _q(**filters):
    from app.models.doc_store import DocStoreQueueItem
    return DocStoreQueueItem.query.filter_by(**filters)


@needs_db
def test_enqueue_skips_stored_and_raises_priority(ctx, fake_bp):
    from app.repositories import doc_store_repository as repo
    fake_bp.docs = {1: _bp_doc(1), 2: _bp_doc(2), 3: _bp_doc(3, STORED=None)}
    assert svc.enqueue_patient(7, '12m') == 2                      # 3 has no stored content
    assert {r.reason for r in _q()} == {'open_patient'}
    svc.enqueue_document(2, 7)
    assert _q(bp_id=2).one().reason == 'open_document' and _q(bp_id=2).one().priority == 10
    svc.enqueue_patient(7, 'all')                                  # less urgent: no change
    assert _q(bp_id=2).one().reason == 'open_document' and _q(bp_id=1).one().reason == 'open_patient'
    repo.save_document('scan', 1, 7, {'status': 'ok'}, 'invented text')
    repo.finish(_q(bp_id=1).one().id, 'done')
    assert svc.enqueue_patient(7, '12m') == 1                      # 1 is stored now
    assert _q().count() == 2


def test_eligible_lists_a_document_once_whatever_its_page_rows(fake_bp, monkeypatch):
    # BP's listing joins DOCUMENTPAGES: a document with two page rows comes back twice (ADR-206).
    rows = [_bp_doc(1), _bp_doc(1, DOCUMENTPAGEID=11), _bp_doc(2)]
    monkeypatch.setattr(fake_bp, 'patient_scans', lambda self, pid, months: rows)
    assert [i['bp_id'] for i in svc.eligible(7, None)] == [1, 2]


@needs_db
def test_enqueue_queues_a_repeated_document_once(ctx, fake_bp):
    from app.repositories import doc_store_repository as repo
    twice = [{'source': 'scan', 'bp_id': 1, 'patient_id': 7}] * 2 + [
        {'source': 'scan', 'bp_id': 2, 'patient_id': 7}]
    assert repo.enqueue(twice, 'whole_history') == 2
    assert _q().count() == 2


def _bmp_page(mark: int) -> bytes:
    from PIL import Image, ImageDraw
    import io
    img = Image.new('1', (85, 117), 1)
    ImageDraw.Draw(img).rectangle([10, 10, 20 + mark, 30], fill=0)
    buf = io.BytesIO()
    img.save(buf, 'BMP', dpi=(100, 100))
    return buf.getvalue()


@needs_db
def test_worker_reads_every_page_row_of_a_scan(ctx, fake_bp, monkeypatch):
    # An older scan BP keeps as one BMP per page row (ADR-207): all pages, joined into one PDF.
    from app.models.doc_store import DocStoreDocument, DocStoreText
    from app.services import ocr_service
    from app.services.viewer_service import ViewerService
    fake_bp.docs = {1: _bp_doc(1, DOCUMENTPAGEID=10, page_ids=[10, 11, 12])}
    pages = {10: _bmp_page(0), 11: _bmp_page(5), 12: _bmp_page(10)}
    monkeypatch.setattr(ViewerService, 'get_scan_binary',
                        staticmethod(lambda page_id, stored: (pages[page_id], 'BMP', 0)))
    sent = []
    monkeypatch.setattr(ocr_service, 'is_configured', lambda: True)
    monkeypatch.setattr(ocr_service, 'extract_text', lambda data, **k: sent.append((data[:4], k.get('mimetype'))) or (
        'Invented referral letter about a sore knee, written over three separate pages. ' * 2))
    svc.enqueue_document(1, 7)
    assert wk.Worker(ctx.app).step()
    doc = DocStoreDocument.query.one()
    assert doc.format == 'PDF' and doc.pages == 3 and doc.status == 'ok'
    assert sent == [(b'%PDF', 'application/pdf')]
    assert 'three separate pages' in ctx.db.session.get(DocStoreText, doc.id).text


@needs_db
def test_scans_read_before_every_page_was_read_are_queued_again(ctx, fake_bp):
    from app.repositories import doc_store_repository as repo
    repo.save_document('scan', 1, 7, {'status': 'ok', 'pages': 1}, 'invented page one')
    repo.save_document('scan', 2, 7, {'status': 'ok', 'pages': 2}, 'invented, both pages')
    repo.save_document('scan', 3, 7, {'status': 'too_large', 'pages': 1}, None)
    fake_bp.page_rows = {1: 2, 2: 2, 3: 40}
    assert svc.requeue_partial_scans() == 1
    assert [(q.bp_id, q.status, q.reason) for q in _q()] == [(1, 'queued', 'whole_history')]
    repo.save_document('scan', 1, 7, {'status': 'ok', 'pages': 2}, 'invented, both pages now')
    repo.finish(_q(bp_id=1).one().id, 'done')
    assert svc.requeue_partial_scans() == 0                         # safe to repeat


@needs_db
def test_enqueue_does_nothing_while_switched_off(ctx, fake_bp):
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    fake_bp.docs = {1: _bp_doc(1)}
    assert svc.enqueue_patient(7) == 0 and _q().count() == 0


@needs_db
def test_worker_reads_a_document_into_the_store(ctx, fake_bp):
    from app.models.doc_store import DocStoreDocument, DocStoreText
    fake_bp.docs = {1: _bp_doc(1, INTERNALID=8)}                    # BP now says patient 8
    svc.enqueue_document(1, 7)
    w = wk.Worker(ctx.app)
    assert w.step() is True and w.step() is False
    d = DocStoreDocument.query.one()
    assert (d.patient_id, d.status, d.format, d.extract_method) == (8, 'ok', 'RTF', 'local')
    assert 'invented letter' in ctx.db.session.get(DocStoreText, d.id).text
    assert _q(bp_id=1).one().status == 'done' and w.outcomes['ok'] == 1


@needs_db
def test_document_no_longer_live_is_skipped(ctx, fake_bp):
    fake_bp.docs = {1: _bp_doc(1, RECORDSTATUS=0)}
    svc.enqueue_document(1, 7)
    wk.Worker(ctx.app).step()
    assert _q(bp_id=1).one().status == 'skipped'


@needs_db
def test_too_large_is_never_sent(ctx, fake_bp, monkeypatch):
    from app.models.doc_store import DocStoreDocument
    monkeypatch.setattr(svc, 'MAX_BYTES', 10)
    called = []
    monkeypatch.setattr(svc, 'text_of', lambda *a: called.append(1))
    fake_bp.docs = {1: _bp_doc(1)}
    svc.enqueue_document(1, 7)
    wk.Worker(ctx.app).step()
    assert _q(bp_id=1).one().status == 'too_large' and not called
    assert DocStoreDocument.query.one().status == 'too_large'


@needs_db
def test_ocr_outage_backs_off_then_fails_after_three_attempts(ctx, fake_bp, monkeypatch):
    from app.repositories import doc_store_repository as repo

    def down(*a):
        raise svc.OCRUnavailable('ConnectionError')
    monkeypatch.setattr(svc, 'text_of', down)
    fake_bp.docs = {1: _bp_doc(1)}
    svc.enqueue_document(1, 7)
    w = wk.Worker(ctx.app)
    w.step()
    item = _q(bp_id=1).one()
    assert item.status == 'queued' and item.attempts == 1 and item.next_attempt_at > repo.utcnow()
    assert w.step() is False                                       # backing off: not due yet
    for expected in ('queued', 'failed'):
        item.next_attempt_at = repo.utcnow() - timedelta(seconds=1)
        ctx.db.session.commit()
        w.step()
        assert _q(bp_id=1).one().status == expected
    assert _q(bp_id=1).one().attempts == 3


@needs_db
def test_expired_lease_comes_back_then_fails_on_the_last_attempt(ctx, fake_bp):
    from app.repositories import doc_store_repository as repo
    fake_bp.docs = {1: _bp_doc(1)}
    svc.enqueue_document(1, 7)
    item = repo.claim('dead-worker', 60, 3)                         # a worker that died on it
    item.lease_until = repo.utcnow() - timedelta(seconds=1)
    ctx.db.session.commit()
    again = repo.claim('live-worker', 60, 3)
    assert again.id == item.id and again.attempts == 2 and again.leased_by == 'live-worker'
    again.attempts, again.lease_until = 3, repo.utcnow() - timedelta(seconds=1)
    ctx.db.session.commit()
    assert repo.claim('w', 60, 3) is None
    assert repo.fail_expired_leases(3) == 1 and _q(bp_id=1).one().status == 'failed'


@needs_db
def test_two_workers_never_claim_the_same_document(ctx, fake_bp):
    from app.repositories import doc_store_repository as repo
    fake_bp.docs = {i: _bp_doc(i) for i in range(1, 9)}
    svc.enqueue_patient(7, 'all')
    got, lock = [], threading.Lock()

    def take():
        with ctx.app.app_context():
            while True:
                item = repo.claim(threading.current_thread().name, 60, 3)
                if item is None:
                    break
                with lock:
                    got.append(item.bp_id)
    ts = [threading.Thread(target=take, name=f't{i}') for i in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got) == list(range(1, 9))


@needs_db
def test_heartbeat_records_open_files_and_state(ctx):
    from app.models.system_setting import SystemSetting
    w = wk.Worker(ctx.app)
    hb = w.heartbeat()
    stored = SystemSetting.get(w.key)
    assert stored['state'] == 'running' and stored['open_files'] > 0 and hb['worker'] == w.id
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    assert w.state() == 'off'


@needs_db
def test_run_ends_for_a_planned_restart(ctx, monkeypatch):
    monkeypatch.setattr(wk, 'RESTART_AFTER_DOCS', 0)
    w = wk.Worker(ctx.app)
    assert w.run(threads=1).startswith('planned restart')


# ── Filters (step 3) ──────────────────────────────────────────────────────────

@pytest.fixture
def no_sigs(monkeypatch):
    from app.services import patient_json_service
    monkeypatch.setattr(patient_json_service, '_exclusion_signatures', lambda: [])


def test_rules_from_the_summariser(no_sigs):
    from app.services import doc_store_filters as f
    assert f.scan_action('ECG 12 lead', '') == 'exclude'
    assert f.scan_action('referral   request', '') == 'exclude'          # exact, any whitespace
    assert f.scan_action('Referral Request for knee', '') is None         # exact means the whole field
    assert f.scan_action('Workcover certificate', '') == 'block'
    assert f.scan_action('Letter re knee', 'Invented GPMP Team') == 'exclude'
    assert f.scan_action('Letter re knee', 'Invented Clinic') is None
    assert f.report_action('ECG', frozenset()) == 'exclude'
    assert f.report_action('Exercise ECG', frozenset()) is None
    assert f.report_action('GPMP review', frozenset()) == 'exclude'       # settled: excluded
    assert f.version()


def test_pathology_by_test_name_keeps_histology_cytology_and_fna_anywhere(no_sigs):
    from app.services import doc_store_filters as f
    pairs = [{'ProviderName': 'QML Pathology', 'TestName': 'Full Blood Count'},
             {'ProviderName': 'Sullivan Nicolaides Pathology', 'TestName': 'Histopathology'},
             {'ProviderName': 'QML Pathology', 'TestName': 'FNA thyroid'},       # '%FNA' dropped this
             {'ProviderName': 'QML Pathology', 'TestName': 'Cervical cytology'},
             {'ProviderName': 'Invented Radiology', 'TestName': 'CT Abdomen'}]
    labs = f.lab_testnames_from(pairs)
    assert labs == frozenset({'full blood count'})
    assert f.report_action('FULL  BLOOD COUNT', labs) == 'exclude'        # by name, any provider
    for kept in ('Histopathology', 'FNA thyroid', 'Cervical cytology', 'CT Abdomen'):
        assert f.report_action(kept, labs) is None


def test_practice_signatures_apply_to_scan_titles_and_report_names(monkeypatch):
    from app.services import doc_store_filters as f, patient_json_service
    monkeypatch.setattr(patient_json_service, '_exclusion_signatures', lambda: [
        {'signature': 'invented care plan', 'match_in': 'title', 'label': 'Our care plans'},
        {'signature': 'body only words', 'match_in': 'summary', 'label': 'x'}])
    assert f.scan_action('Invented Care Plan 2026', '') == 'exclude'
    assert f.scan_action('Letter', '', 'invented care plan attached') == 'exclude'
    assert f.report_action('Invented Care Plan - 2026-09-29', frozenset()) == 'exclude'
    assert f.scan_action('body only words', '') is None                   # summary signatures: at bundle time


def test_quality_rejects_ocr_noise():
    noise = ' '.join(['l1I|', 'rn,,', '~~~~', 'ii1l', 'Xq7', 'zzkx'] * 6) + ' the and of'
    assert svc.quality(noise) == 'unreadable'
    letter = ('Dear Doctor, thank you for referring this invented patient. Examination today was '
              'unremarkable and the plan is to review in six weeks with an ultrasound. Regards.')
    assert svc.quality(letter) == 'ok'


@needs_db
def test_eligible_leaves_out_excluded_documents(ctx, fake_bp):
    fake_bp.docs = {1: _bp_doc(1), 2: _bp_doc(2, Subject='ECG')}
    fake_bp.pairs = [{'ProviderName': 'QML Pathology', 'TestName': 'Full Blood Count'}]
    fake_bp.reports = {('investigation', 50): {'REPORTID': 50, 'INTERNALID': 7, 'TestName': 'Full Blood Count'},
                       ('investigation', 51): {'REPORTID': 51, 'INTERNALID': 7, 'TestName': 'CT Abdomen'},
                       ('inbox', 52): {'REPORTID': 52, 'INTERNALID': 7, 'TestName': 'Histopathology'}}
    got = {(i['source'], i['bp_id']) for i in svc.eligible(7, 12)}
    assert got == {('scan', 1), ('investigation', 51), ('inbox', 52)}
    assert svc.enqueue_patient(7, 'all') == 3


@needs_db
def test_reports_are_read_from_both_sources(ctx, fake_bp, monkeypatch):
    from app.models.doc_store import DocStoreDocument, DocStoreText
    from app.services.viewer_service import ViewerService
    rtf = b'{\\rtf1 ' + b'Invented radiology report: the scan shows normal appearances throughout. ' * 3 + b'}'
    fake_bp.reports = {
        ('investigation', 51): {'REPORTID': 51, 'INTERNALID': 7, 'RECORDSTATUS': 1, 'DocDate': '2026-09-01',
                                'TestName': 'CT Abdomen', 'REPORTHEADER': None, 'REPORTBODY': rtf,
                                'STORED': 0, 'INVESTIGATIONPAGEID': None},
        ('inbox', 52): {'REPORTID': 52, 'INTERNALID': 7, 'RECORDSTATUS': 1, 'DocDate': '2026-10-01',
                        'TestName': 'Histopathology', 'REPORTHEADER': None, 'REPORTBODY': None,
                        'CONTENT': b'%PDF-1.4 /Type /Page', 'DOCTYPE': 'PDF'}}
    monkeypatch.setattr(ViewerService, 'get_path_binary', staticmethod(lambda *a: None))
    from app.services import ocr_service
    monkeypatch.setattr(ocr_service, 'is_configured', lambda: True)
    monkeypatch.setattr(ocr_service, 'extract_text', lambda *a, **k: (
        'Invented histology report: the specimen shows benign tissue with no concerning features. ' * 2))
    svc.enqueue_document(51, 7, source='investigation')
    svc.enqueue_document(52, 7, source='inbox')
    w = wk.Worker(ctx.app)
    assert w.step() and w.step() and not w.step()
    docs = {d.source: d for d in DocStoreDocument.query.all()}
    assert docs['investigation'].extract_method == 'local' and docs['investigation'].status == 'ok'
    assert docs['inbox'].extract_method == 'ocr' and docs['inbox'].format == 'PDF'
    assert 'histology' in ctx.db.session.get(DocStoreText, docs['inbox'].id).text
    assert all(d.filter_version for d in docs.values())


@needs_db
def test_filters_are_checked_again_when_read_and_block_is_stored(ctx, fake_bp):
    from app.models.doc_store import DocStoreDocument
    fake_bp.docs = {1: _bp_doc(1, Subject='ECG'), 2: _bp_doc(2, Subject='WorkCover certificate')}
    svc.enqueue_document(1, 7)
    svc.enqueue_document(2, 7)
    w = wk.Worker(ctx.app)
    w.step(), w.step()
    assert _q(bp_id=1).one().status == 'skipped' and _q(bp_id=1).one().last_error == 'filtered'
    d = DocStoreDocument.query.one()
    assert d.bp_id == 2 and d.filter_action == 'block'


# ── Kept BP connections in the reader (loose end, 2026-11-29) ──────────────────

def test_reader_connections_are_reused_within_a_run_and_closed_after(monkeypatch):
    import pyodbc
    from app.repositories import doc_store_repository as repo
    opened, closed = [], []

    class FakeConn:
        def __init__(self, uri):
            opened.append(uri)

        def cursor(self):
            return SimpleNamespace(execute=lambda sql, p: SimpleNamespace(fetchone=lambda: (b'%PDF', 'PDF', 0)))

        def close(self):
            closed.append(1)

    class FakeSession:
        def __init__(self, uri):
            opened.append('main')

        def close(self):
            closed.append(1)
    monkeypatch.setattr(pyodbc, 'connect', lambda uri, autocommit=True: FakeConn(uri))
    monkeypatch.setattr(repo, 'ReadOnlySession', FakeSession)
    rc = repo.ReaderConnections('DRIVER=x;DATABASE=BPSPatients;')
    for _ in range(5):
        rc.main()
        rc.scan_binary(1, 3)
    rc.path_binary(2, 4)
    assert opened == ['main', 'DRIVER=x;DATABASE=BPSDocuments3;', 'DRIVER=x;DATABASE=BPSDocuments4;']
    assert rc.open_count == 3
    rc.close()
    assert len(closed) == 3 and rc.open_count == 0


def test_a_broken_documents_connection_is_dropped(monkeypatch):
    import pyodbc
    from app.repositories import doc_store_repository as repo

    class Broken:
        def cursor(self):
            raise pyodbc.Error('gone')

        def close(self):
            pass
    monkeypatch.setattr(pyodbc, 'connect', lambda uri, autocommit=True: Broken())
    rc = repo.ReaderConnections('DRIVER=x;DATABASE=BPSPatients;')
    with pytest.raises(pyodbc.Error):
        rc.scan_binary(1, 3)
    assert rc.open_count == 0


def test_outside_a_run_the_service_uses_fresh_connections(monkeypatch):
    from app.services.viewer_service import ViewerService
    calls = []
    monkeypatch.setattr(ViewerService, 'get_scan_binary', staticmethod(lambda p, s: calls.append((p, s)) or None))
    svc.end_run()
    svc._scan_binary(1, 3)
    assert calls == [(1, 3)]



# ── Outgoing letters (2026-11-29) ─────────────────────────────────────────────

def _letter(rid, patient_id=7, **kw):
    return {'RECORDID': rid, 'INTERNALID': patient_id, 'RECORDSTATUS': 1, 'CONFIDENTIALFLAG': 0,
            'DocDate': '2026-10-05', 'Subject': 'BMC.Referral', 'Recipient': 'Invented Specialist', 'STORED': 2, **kw}


def test_no_letter_is_left_out_by_subject(no_sigs):
    from app.services import doc_store_filters as f
    for subject in ('Medical certificate', 'WC Continuation', 'Reminder letter - Colonoscopy',
                    'Travel Letter', 'Test results', 'BMC.Referral', '', 'Summary'):
        assert f.letter_action(subject) is None, subject


@needs_db
def test_letters_are_listed_read_and_stored(ctx, fake_bp, monkeypatch):
    from app.models.doc_store import DocStoreDocument, DocStoreText
    from app.services.viewer_service import ViewerService
    rtf = b'{\\rtf1 Dear Doctor, thank you for seeing this invented patient about their knee pain and swelling. Regards.}'
    monkeypatch.setattr(ViewerService, 'get_letter_binary', staticmethod(lambda rid, stored: rtf))
    fake_bp.letters = {30: _letter(30), 31: _letter(31, Subject='Medical certificate')}
    got = {(i['source'], i['bp_id']) for i in svc.eligible(7, 12)}
    assert got == {('letter', 30), ('letter', 31)}                      # no letter left out by subject
    fake_bp.letters = {30: _letter(30)}
    svc.enqueue_patient(7, '12m')
    wk.Worker(ctx.app).step()
    d = DocStoreDocument.query.one()
    assert (d.source, d.status, d.extract_method) == ('letter', 'ok', 'local')
    assert 'knee pain' in ctx.db.session.get(DocStoreText, d.id).text


@needs_db
def test_confidential_letter_is_skipped_when_read(ctx, fake_bp):
    fake_bp.letters = {30: _letter(30, CONFIDENTIALFLAG=1)}
    svc.enqueue_document(30, 7, source='letter')
    wk.Worker(ctx.app).step()
    assert _q(bp_id=30).one().status == 'skipped'
