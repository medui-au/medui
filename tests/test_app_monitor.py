"""Setup → App Monitor, Documents sub-tab (ADR-197). The database part runs only when
MEDUI_TEST_DATABASE_URL names a throwaway *_test database (it drops every table). Values invented.
"""
import json
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services import app_monitor_service as mon

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')
NOW = datetime(2026, 12, 20, 3, 0)          # naive UTC


def test_ago():
    assert mon.ago(None) == '—' and mon.ago(12) == '12 s' and mon.ago(300) == '5 min'
    assert mon.ago(3 * 3600) == '3 h' and mon.ago(3 * 86400) == '3 days'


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


def _doc(db, bp_id, read_at, method='local', ms=1000, status='ok', patient=7):
    from app.models.doc_store import DocStoreDocument
    d = DocStoreDocument(source='scan', bp_id=bp_id, patient_id=patient, status=status,
                         extract_method=method, extract_ms=ms, extracted_at=read_at, created_at=read_at)
    db.session.add(d)
    db.session.flush()
    return d.id


def _result(db, doc_id, at, status='ok', ms=4000):
    from app.models.doc_store import DocStoreResult
    db.session.add(DocStoreResult(document_id=doc_id, kind='enrichment', status=status, run_ms=ms,
                                  created_at=at))


def _fill(db):
    from app.models.doc_store import DocStoreQueueItem
    from app.models.system_setting import SystemSetting
    hour, day = timedelta(hours=1), timedelta(days=1)
    a = _doc(db, 1, NOW - hour, method='ocr', ms=3000)
    b = _doc(db, 2, NOW - 2 * hour, patient=8)
    c = _doc(db, 3, NOW - 3 * day, status='too_large')
    d = _doc(db, 4, NOW - 20 * day, method='ocr', ms=5000)
    _doc(db, 5, NOW - 200 * day)
    _result(db, a, NOW - hour)
    _result(db, b, NOW - hour, status='failed', ms=40000)
    _result(db, d, NOW - 20 * day, status='review')
    db.session.add_all([
        DocStoreQueueItem(source='scan', bp_id=10, patient_id=9, reason='prefill', priority=40,
                          status='queued', created_at=NOW - 2 * hour),
        DocStoreQueueItem(source='scan', bp_id=11, patient_id=9, reason='open_patient', priority=20,
                          status='queued', created_at=NOW - timedelta(minutes=5)),
        DocStoreQueueItem(source='scan', bp_id=12, patient_id=9, reason='open_patient', priority=20,
                          status='done', created_at=NOW - 3 * hour),
    ])
    SystemSetting.set('doc_store.worker.hostA', {'state': 'running', 'last_seen': (NOW - timedelta(seconds=30)).isoformat()})
    SystemSetting.set('doc_store.worker.hostB', {'state': 'stopped', 'exit_reason': 'planned restart',
                                                 'last_seen': (NOW - 2 * day).isoformat()})
    db.session.commit()
    assert c


@needs_db
def test_documents_counts_each_period(ctx):
    _fill(ctx.db)
    m = mon.documents(now=NOW)
    assert m['available'] and m['enabled']
    day, week, month, year = m['periods']
    assert [p['read'] for p in m['periods']] == [2, 3, 4, 5]
    assert day['ocr'] == 1 and day['ocr_median_s'] == 3.0 and day['patients'] == 2
    assert week['not_read'] == 1 and month['ocr'] == 2
    assert day['summarised'] == 2 and day['failed'] == 1 and day['summary_median_s'] == 22.0
    assert month['review'] == 1 and month['summarised'] == 3
    assert day['model_h'] == round(44000 / 3_600_000, 1)
    assert m['failed_warn'] is True                                    # 1 of 2 failed
    assert year['partial'] and not month['partial']                    # first read 200 days ago
    assert [(q['label'], q['count'], q['warn']) for q in m['queue']] == [
        ('opened patient', 1, False), ('prefill', 1, True)]            # done rows don't count
    assert m['queue_total'] == 2
    workers = {w['host']: w for w in m['workers']}
    assert workers['hostA']['warn'] is False and workers['hostA']['ago'] == '30 s'
    assert workers['hostB']['warn'] is True
    assert m['store']['documents'] == 5 and m['store']['patients'] == 2


@needs_db
def test_a_young_store_marks_the_longer_periods(ctx):
    _doc(ctx.db, 1, NOW - timedelta(days=2))
    ctx.db.session.commit()
    m = mon.documents(now=NOW)
    assert [p['partial'] for p in m['periods']] == [False, True, True, True]
    assert m['failed_warn'] is False and m['queue'] == [] and m['workers'] == []


@needs_db
def test_tab_is_for_admins_and_shows_no_text(ctx):
    _fill(ctx.db)
    r = _client(ctx, ctx.admin).get('/setup/tab/app-monitor')
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert 'App Monitor' in page and 'Documents' in page and 'Documents read' in page
    assert 'hostA' in page and 'waiting' in page
    r = _client(ctx, ctx.admin).get('/setup/monitor/documents')
    assert r.status_code == 200 and 'Documents read' in r.get_data(as_text=True)
    assert _client(ctx, ctx.doc).get('/setup/tab/app-monitor').status_code in (302, 403)
    setup = _client(ctx, ctx.admin).get('/setup/').get_data(as_text=True)
    assert 'App Monitor' in setup and '/setup/tab/app-monitor' in setup
    json.dumps(mon.documents(now=NOW), default=str)                     # plain data only


@needs_db
def test_summariser_parts_show_only_where_it_is_set_up(ctx):
    _fill(ctx.db)
    from app.models.system_setting import SystemSetting
    SystemSetting.set('doc_store.worker.hostA', {'state': 'running', 'summariser_state': 'off',
                                                 'last_seen': (NOW - timedelta(seconds=30)).isoformat()})
    ctx.db.session.commit()
    ctx.app.config['SUMMARISER_DOCS_DATABASE_URL'] = ''
    page = _client(ctx, ctx.admin).get('/setup/monitor/documents').get_data(as_text=True)
    assert 'summariser' not in page.lower() and 'Documents read' in page
    ctx.app.config['SUMMARISER_DOCS_DATABASE_URL'] = 'postgresql://invented'
    page = _client(ctx, ctx.admin).get('/setup/monitor/documents').get_data(as_text=True)
    assert 'text from the summariser (no OCR)' in page and 'Summariser text:' in page
