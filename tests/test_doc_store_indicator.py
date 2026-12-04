"""The document store's patient-column indicator and the viewer's queue hook (ADR-193, step 4).

Runs only when MEDUI_TEST_DATABASE_URL names a throwaway *_test database (it drops every table).
BP is replaced by fakes; all values are invented.
"""
import os
from types import SimpleNamespace

import pytest

from app.services import doc_store_service as svc

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.user import User
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False,
                      DOCUMENT_STORE_ENABLED=True, BPSDB_URI='DRIVER=fake;')
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        doc = User(username='dr_a', display_name='Dr A', security_level=5, password_hash='x')
        db.session.add(doc)
        db.session.commit()
        from app.blueprints.clinical import routes as clinical_routes
        clinical_routes._DOC_STORE_OPENED.clear()
        yield SimpleNamespace(app=app, db=db, doc=doc)
        db.session.remove()
        db.drop_all()


def _client(ctx):
    from flask import g
    g.pop('_login_user', None)
    c = ctx.app.test_client()
    with c.session_transaction() as s:
        s['_user_id'] = str(ctx.doc.id)
        s['_fresh'] = True
    return c


def _store(status, bp_id, patient_id=7):
    from app.repositories import doc_store_repository as repo
    repo.save_document('scan', bp_id, patient_id, {'status': status}, None if status == 'empty' else 'x')


@needs_db
def test_indicator_states(ctx):
    from app.repositories import doc_store_repository as repo
    assert svc.indicator(7)['state'] == 'none'
    repo.enqueue([{'source': 'scan', 'bp_id': i, 'patient_id': 7} for i in (1, 2, 3)], 'open_patient')
    _store('ok', 1)
    repo.finish(repo.claim('w', 60, 3).id, 'done')                 # 1 done
    i = svc.indicator(7)
    assert (i['state'], i['read'], i['total']) == ('reading', 1, 3)
    assert svc.indicator(7, paused=True)['state'] == 'unavailable'
    _store('unreadable', 2)
    _store('ok', 3)
    for _ in range(2):
        repo.finish(repo.claim('w', 60, 3).id, 'done')
    i = svc.indicator(7)
    assert (i['state'], i['read'], i['total'], i['gaps']) == ('ready', 3, 3, 1)
    assert svc.indicator(8)['state'] == 'none'                      # another patient's counts don't show
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    assert svc.indicator(7) == {'state': 'off'}


@needs_db
def test_open_queues_once_then_waits_and_status_queues_nothing(ctx, monkeypatch):
    calls = []
    monkeypatch.setattr(svc, 'enqueue_patient', lambda pid, scope, user_id=None: calls.append((pid, scope)) or 0)
    c = _client(ctx)
    assert c.post('/clinical/patient/7/document_store/open').get_json()['state'] == 'none'
    c.post('/clinical/patient/7/document_store/open')
    assert calls == [(7, '12m')]                                    # opened again within 5 minutes
    c.get('/clinical/patient/7/document_store/status')
    assert calls == [(7, '12m')]
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    assert c.post('/clinical/patient/9/document_store/open').get_json() == {'state': 'off'}
    assert calls == [(7, '12m')]


@needs_db
def test_open_with_whole_history_on_queues_12_months_then_the_rest(ctx, monkeypatch):
    from app.models.system_setting import SystemSetting
    calls = []
    monkeypatch.setattr(svc, 'enqueue_patient', lambda pid, scope, user_id=None: calls.append((pid, scope)) or 0)
    c = _client(ctx)
    assert SystemSetting.get('doc_store.fill_on_open_all', None) is None    # off unless set
    c.post('/clinical/patient/7/document_store/open')
    assert calls == [(7, '12m')]
    SystemSetting.set('doc_store.fill_on_open_all', True)
    c.post('/clinical/patient/8/document_store/open')
    assert calls == [(7, '12m'), (8, '12m'), (8, 'all')]                    # 12 months first
    SystemSetting.set('doc_store.fill_on_open', False)                      # needs the first switch
    c.post('/clinical/patient/9/document_store/open')
    assert calls[-1][0] == 8


@needs_db
def test_status_needs_a_login(ctx):
    r = ctx.app.test_client().get('/clinical/patient/7/document_store/status')
    assert r.status_code in (302, 401)


@needs_db
def test_status_shows_a_paused_worker(ctx):
    from app.models.system_setting import SystemSetting
    from app.repositories import doc_store_repository as repo
    repo.enqueue([{'source': 'scan', 'bp_id': 1, 'patient_id': 7}], 'open_patient')
    SystemSetting.set('doc_store.worker.testhost', {'state': 'paused: OCR unavailable'})
    assert _client(ctx).get('/clinical/patient/7/document_store/status').get_json()['state'] == 'unavailable'


@needs_db
def test_viewer_queues_an_opened_document_only_while_on(ctx, monkeypatch):
    from app.blueprints.viewer import routes as viewer
    calls = []
    monkeypatch.setattr(svc, 'enqueue_document',
                        lambda doc_id, pid, user_id=None, source='scan': calls.append((source, doc_id, pid)))
    viewer._queue_for_store('inbox', 52, 7)
    assert calls == [('inbox', 52, 7)]
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    viewer._queue_for_store('scan', 1, 7)
    assert calls == [('inbox', 52, 7)]


@needs_db
def test_viewer_hook_never_breaks_the_viewer(ctx, monkeypatch):
    from app.blueprints.viewer import routes as viewer

    def boom(*a, **k):
        raise RuntimeError('database gone')
    monkeypatch.setattr(svc, 'enqueue_document', boom)
    viewer._queue_for_store('scan', 1, 7)                          # logged, not raised


@needs_db
def test_indicator_renders_only_while_on(ctx):
    from flask import render_template
    patient = {'patient_id': 7}
    with ctx.app.test_request_context():
        from flask_login import login_user
        login_user(ctx.doc)
        html = render_template('clinical/_doc_store_indicator.html', patient=patient)
        assert 'id="ds-indicator"' in html and 'document_store/open' in html
        ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
        assert 'ds-indicator' not in render_template('clinical/_doc_store_indicator.html', patient=patient)


@needs_db
def test_inbox_card_leaves_the_indicator_out_patient_pages_keep_it(ctx):
    """The inbox's patient card is inserted with innerHTML, where the indicator's script never runs
    (it showed "Checking documents…" for ever), and an inbox glance shouldn't queue reading."""
    from flask import render_template
    from flask_login import login_user
    patient = {'patient_id': 7}
    with ctx.app.test_request_context():
        login_user(ctx.doc)
        assert 'id="ds-indicator"' in render_template('clinical/_patient_tools.html', patient=patient)
        inbox = render_template('inbox/partials/demographics_card.html', patient=patient)
        assert 'Patient Tools' in inbox and 'ds-indicator' not in inbox
