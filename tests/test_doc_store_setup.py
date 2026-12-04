"""The document store's settings, the overnight prefill and Setup → Document store (ADR-193, step 6).

Runs only when MEDUI_TEST_DATABASE_URL names a throwaway *_test database (it drops every table).
BP is replaced by fakes; all values are invented.
"""
import os
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.services import doc_store_service as svc
from app.services import doc_store_settings as st

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')
BNE = ZoneInfo('Australia/Brisbane')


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
                      DOCUMENT_STORE_ENABLED=True, DOCUMENT_PREFILL_ENABLED=True, BPSDB_URI='DRIVER=fake;')
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        admin = User(username='lead', display_name='Lead', security_level=9, password_hash='x')
        doc = User(username='dr_a', display_name='Dr A', security_level=5, password_hash='x')
        db.session.add_all([admin, doc])
        db.session.commit()
        yield SimpleNamespace(app=app, db=db, admin=admin, doc=doc)
        db.session.remove()
        db.drop_all()


def _client(ctx, user):
    from flask import g
    g.pop('_login_user', None)
    c = ctx.app.test_client()
    with c.session_transaction() as s:
        s['_user_id'] = str(user.id)
        s['_fresh'] = True
    return c


@needs_db
def test_settings_defaults_save_and_limits(ctx):
    assert st.get('doc_store.budget_cap_tokens') == 20000 and st.get('doc_store.fill_on_open') is True
    assert st.get('doc_store.fill_on_open_all') is False
    problems = st.save({'fill_viewer': 'true', 'prefill_enabled': 'true', 'prefill_time': '02:30',
                        'prefill_stop_time': '25:00', 'prefill_day': 'tomorrow', 'prefill_scope': 'all',
                        'prefill_max_docs': '999999', 'budget_cap_tokens': '30,000',
                        'summary_cap_tokens': 'lots'})
    assert any('stop time' in p for p in problems) and any('summary cap' in p for p in problems)
    assert st.get('doc_store.fill_on_open') is False                # unticked
    assert st.get('doc_store.prefill_time') == '02:30' and st.get('doc_store.prefill_stop_time') == '05:00'
    assert st.get('doc_store.prefill_max_docs') == 50000 and st.get('doc_store.budget_cap_tokens') == 30000
    assert st.get('doc_store.summary_cap_tokens') == 500000


@needs_db
def test_prefill_hours_cross_midnight(ctx):
    st.save({'prefill_time': '22:00', 'prefill_stop_time': '05:00', 'prefill_day': 'today',
             'prefill_scope': '12m', 'prefill_max_docs': '100', 'budget_cap_tokens': '20000',
             'summary_cap_tokens': '500000'})
    assert svc.in_prefill_hours(datetime(2026, 11, 29, 23, 0, tzinfo=BNE))
    assert svc.in_prefill_hours(datetime(2026, 11, 30, 4, 59, tzinfo=BNE))
    assert not svc.in_prefill_hours(datetime(2026, 11, 30, 9, 0, tzinfo=BNE))


@needs_db
def test_prefill_due_once_a_day_with_catch_up(ctx):
    from app.models.system_setting import SystemSetting
    st.save({'prefill_enabled': 'true', 'prefill_time': '01:00', 'prefill_stop_time': '05:00',
             'prefill_day': 'today', 'prefill_scope': '12m', 'prefill_max_docs': '100',
             'budget_cap_tokens': '20000', 'summary_cap_tokens': '500000'})
    assert not svc.prefill_due(datetime(2026, 11, 30, 0, 30, tzinfo=BNE))   # before the time
    assert svc.prefill_due(datetime(2026, 11, 30, 9, 0, tzinfo=BNE))        # computer was off: catch up
    SystemSetting.set(st.LAST_PREFILL_KEY, '2026-11-30')
    assert not svc.prefill_due(datetime(2026, 11, 30, 9, 0, tzinfo=BNE))
    assert svc.prefill_due(datetime(2026, 12, 1, 1, 0, tzinfo=BNE))
    ctx.app.config['DOCUMENT_PREFILL_ENABLED'] = False                     # not this instance
    assert not svc.prefill_due(datetime(2026, 12, 1, 1, 0, tzinfo=BNE))


@needs_db
def test_run_prefill_queues_booked_patients_up_to_the_cap(ctx, monkeypatch):
    from app.models.system_setting import SystemSetting
    from app.repositories import doc_store_repository as repo
    st.save({'prefill_enabled': 'true', 'prefill_time': '01:00', 'prefill_stop_time': '05:00',
             'prefill_day': 'tomorrow', 'prefill_scope': 'all', 'prefill_max_docs': '10',
             'budget_cap_tokens': '20000', 'summary_cap_tokens': '500000'})
    days, calls = [], []

    class FakeBP:
        def __init__(self, _s):
            pass

        def appointment_patients(self, day):
            days.append(day)
            return [11, 12, 13]
    monkeypatch.setattr(repo, 'BPDocuments', FakeBP)
    monkeypatch.setattr(svc, '_bp', lambda: __import__('contextlib').nullcontext())
    monkeypatch.setattr(svc, 'enqueue_patient',
                        lambda pid, scope, reason=None, user_id=None: calls.append((pid, scope, reason)) or 6)
    out = svc.run_prefill(datetime(2026, 11, 30, 1, 0, tzinfo=BNE))
    assert days == ['2026-12-01'] and calls == [(11, 'all', 'prefill'), (12, 'all', 'prefill')]
    assert out['stopped_at_cap'] and SystemSetting.get(st.LAST_PREFILL_KEY) == '2026-11-30'
    assert svc.run_prefill(datetime(2026, 11, 30, 2, 0, tzinfo=BNE)) == {'skipped': 'already done today'}


@needs_db
def test_prefill_rows_wait_outside_their_hours(ctx):
    from app.repositories import doc_store_repository as repo
    repo.enqueue([{'source': 'scan', 'bp_id': 1, 'patient_id': 7}], 'prefill')
    assert repo.claim('w', 60, 3, prefill_ok=False) is None
    repo.enqueue([{'source': 'scan', 'bp_id': 2, 'patient_id': 7}], 'open_document')
    assert repo.claim('w', 60, 3, prefill_ok=False).bp_id == 2
    assert repo.claim('w', 60, 3, prefill_ok=True).bp_id == 1


@needs_db
def test_fill_switches_are_obeyed(ctx, monkeypatch):
    from app.blueprints.clinical import routes as clinical_routes
    from app.blueprints.viewer import routes as viewer
    clinical_routes._DOC_STORE_OPENED.clear()
    calls = []
    monkeypatch.setattr(svc, 'enqueue_patient', lambda *a, **k: calls.append('patient') or 0)
    monkeypatch.setattr(svc, 'enqueue_document', lambda *a, **k: calls.append('doc') or 0)
    st.save({'prefill_time': '01:00', 'prefill_stop_time': '05:00', 'prefill_day': 'today',
             'prefill_scope': '12m', 'prefill_max_docs': '100', 'budget_cap_tokens': '20000',
             'summary_cap_tokens': '500000'})                            # both fill switches off
    _client(ctx, ctx.doc).post('/clinical/patient/7/document_store/open')
    viewer._queue_for_store('scan', 1, 7)
    assert calls == []


@needs_db
def test_setup_tab_is_for_administrators_and_saves(ctx):
    assert _client(ctx, ctx.doc).get('/setup/tab/document-store').status_code == 403
    c = _client(ctx, ctx.admin)
    page = c.get('/setup/tab/document-store').get_data(as_text=True)
    assert 'Document store' in page and '32,768 tokens' in page and 'No reader has reported yet' in page
    r = c.post('/setup/document-store/save', data={'fill_on_open': 'true', 'prefill_time': '01:00',
               'prefill_stop_time': '05:00', 'prefill_day': 'today', 'prefill_scope': '12m',
               'prefill_max_docs': '1500', 'budget_cap_tokens': '40000', 'summary_cap_tokens': '500000'})
    assert 'Document store settings saved.' in r.get_data(as_text=True) and '65,536 tokens' in r.get_data(as_text=True)


@needs_db
def test_preview_shows_forms_and_sizes_never_text(ctx, monkeypatch):
    from app.services import doc_store_bundle
    monkeypatch.setattr(doc_store_bundle, 'build', lambda block, pid, budget=None, queue_missing=True: [
        {'Document context': '1 document(s) from the last 12 months as full text. Newest first.'},
        {'Date': '2026-11-01', 'Kind': 'Document', 'Title': 'Invented letter', 'Form': 'full_text',
         'Text': 'SECRET-INVENTED-TEXT ' * 40},
        {'Date': '2025-01-01', 'Kind': 'Report', 'Title': 'Old report', 'Form': 'stub', 'Note': 'Listed only'}])
    html = _client(ctx, ctx.admin).post('/setup/document-store/preview',
                                        data={'patient_id': '7', 'block': 'documents_fulltext_12m'}).get_data(as_text=True)
    assert 'Invented letter' in html and 'full text' in html and 'listed only' in html
    assert 'SECRET-INVENTED-TEXT' not in html


@needs_db
def test_tab_status(ctx):
    from app.blueprints.setup import routes as setup_routes
    from app.models.system_setting import SystemSetting
    from app.repositories import doc_store_repository as repo
    assert setup_routes._document_store_status() == 'warning'        # on, no reader yet
    SystemSetting.set('doc_store.worker.host', {'last_seen': repo.utcnow().isoformat(timespec='seconds'),
                                                'state': 'running', 'open_files': 6, 'open_files_warn': 200})
    assert setup_routes._document_store_status() == 'complete'
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    assert setup_routes._document_store_status() == 'complete'       # off is fine
