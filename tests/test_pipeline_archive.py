"""Archived pipelines (ADR-130): hidden from the designer list and never run. No database."""
import pytest

from app.models.pipeline import Pipeline, PipelineStatus


@pytest.mark.parametrize('status,archived', [
    (PipelineStatus.draft, False), (PipelineStatus.active, False), (PipelineStatus.archived, True)])
def test_is_archived(status, archived):
    assert Pipeline(name='Invented', status=status).is_archived is archived


def test_engine_refuses_an_archived_pipeline(monkeypatch):
    from app.extensions import db
    from app.services.pipeline.engine import PipelineEngine
    monkeypatch.setattr(db.session, 'get', lambda model, pid: Pipeline(name='Invented', status=PipelineStatus.archived))
    with pytest.raises(ValueError, match='archived'):
        PipelineEngine._execute('run-x', 1, None, 1, {}, False, None)


# ── Pipeline Designer: the Data Assembly hint lists every block (2026-11-29) ───

import os as _os

_DB_URL = _os.environ.get('MEDUI_TEST_DATABASE_URL', '')


@pytest.mark.skipif(not _DB_URL.rstrip('/').endswith('_test'),
                    reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')
def test_designer_hint_lists_every_block(monkeypatch):
    from flask import g
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.pipeline import Pipeline
    from app.models.user import User
    from app.services.patient_json_service import BLOCK_LABELS
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', _DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False, AI_ENABLED=True)
    with app.app_context():
        assert db.engine.url.database.endswith('_test')
        db.drop_all()
        db.create_all()
        try:
            admin = User(username='lead', display_name='Lead', security_level=9, password_hash='x')
            db.session.add(admin)
            db.session.add(Pipeline(name='Invented'))
            db.session.commit()
            pid = Pipeline.query.one().id
            g.pop('_login_user', None)
            c = app.test_client()
            with c.session_transaction() as s:
                s['_user_id'] = str(admin.id)
                s['_fresh'] = True
            html = c.get(f'/pipeline/designer/{pid}').get_data(as_text=True)
            hint = html.split('Available: ', 1)[1].split('</div>', 1)[0]
            for block in BLOCK_LABELS:
                assert block in hint, block
            assert 'letters_sent_fulltext_12m' in hint and 'documents_fulltext_all' in hint
        finally:
            db.session.remove()
            db.drop_all()
