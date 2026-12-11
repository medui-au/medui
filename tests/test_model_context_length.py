"""Setup → Models: an existing model's context length can be set and cleared (enrichment and the
document store size document text by it). Runs only when MEDUI_TEST_DATABASE_URL names a throwaway
*_test database (it drops every table). All values are invented.
"""
import os
from types import SimpleNamespace

import pytest

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.ai_provider import AIModel, AIProviderConfig
    from app.models.user import User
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
        admin = User(username='lead', display_name='Lead', security_level=9, password_hash='x')
        doc = User(username='dr_a', display_name='Dr A', security_level=5, password_hash='x')
        prov = AIProviderConfig(name='Invented Ollama', provider_key='inv_ollama',
                                base_url='http://127.0.0.1:9/v1', is_local=True)
        db.session.add_all([admin, doc, prov])
        db.session.flush()
        model = AIModel(provider_id=prov.id, model_id='invented-model:1b')
        db.session.add(model)
        db.session.commit()
        yield SimpleNamespace(app=app, db=db, admin=admin, doc=doc, model=model, prov=prov)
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


def _url(ctx):
    return f'/setup/models/{ctx.model.id}/context-length'


@needs_db
@pytest.mark.parametrize('typed,stored', [('262144', 262_144), ('262,144', 262_144), (' 65536 ', 65_536),
                                          ('', None)])
def test_admin_sets_and_clears_it(ctx, typed, stored):
    r = _client(ctx, ctx.admin).post(_url(ctx), data={'context_length': typed})
    assert r.status_code == 200 and r.get_json() == {'context_length': stored}
    ctx.db.session.expire_all()
    assert ctx.model.context_length == stored


@needs_db
@pytest.mark.parametrize('typed', ['lots', '512', '99999999', '-1'])
def test_bad_values_are_refused_and_nothing_changes(ctx, typed):
    ctx.model.context_length = 32_768
    ctx.db.session.commit()
    r = _client(ctx, ctx.admin).post(_url(ctx), data={'context_length': typed})
    assert r.status_code == 400 and 'Context length' in r.get_json()['error']
    ctx.db.session.expire_all()
    assert ctx.model.context_length == 32_768


@needs_db
def test_only_admins(ctx):
    assert _client(ctx, ctx.doc).post(_url(ctx), data={'context_length': '4096'}).status_code == 403


@needs_db
def test_unknown_model(ctx):
    r = _client(ctx, ctx.admin).post('/setup/models/999999/context-length', data={'context_length': '4096'})
    assert r.status_code == 400


@needs_db
def test_model_list_shows_the_field(ctx):
    from app.services import ai_provider_service as svc
    svc.set_model_context_length(ctx.model.id, '262144')
    page = _client(ctx, ctx.admin).get('/setup/tab/models')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert f'id="ctx-{ctx.model.id}"' in html and 'value="262144"' in html


@needs_db
def test_enrichment_accepts_the_model_once_set(ctx):
    """The reason it exists: enrichment refuses a model with no context length."""
    import json
    from app.models.pipeline import Pipeline, PipelineStatus, PipelineStep, RedactionPolicy
    from app.models.prompt import UserPrompt
    from app.services import ai_provider_service as svc
    from app.services import doc_store_enrich_service as enr
    up = UserPrompt(name='Invented', prompt_text='DOCUMENT:\n{{input.user_prompt}}', classifier='[CLS]')
    ctx.db.session.add(up)
    ctx.db.session.flush()
    p = Pipeline(name='[CLS] Invented', status=PipelineStatus.active, classifier='[CLS]',
                 redaction_policy=RedactionPolicy.redact_none)
    ctx.db.session.add(p)
    ctx.db.session.flush()
    ctx.db.session.add_all([
        PipelineStep(pipeline_id=p.id, step_order=0, node_type='prompt_assembly',
                     config_json=json.dumps({'user_prompt_id': up.id})),
        PipelineStep(pipeline_id=p.id, step_order=1, node_type='inference',
                     config_json=json.dumps({'model_id': ctx.model.id}))])
    ctx.db.session.commit()
    assert 'no context length' in enr.load_config(p.id)
    svc.set_model_context_length(ctx.model.id, '262144')
    assert isinstance(enr.load_config(p.id), enr.EnrichConfig)


# ── Fetch Models fills in context sizes (ADR-216) ────────────────────────────

def test_smaller_context_keeps_the_smallest_usable_size():
    from app.services.ai_provider_service import _smaller_context
    assert _smaller_context(None, 400_000) == 400_000
    assert _smaller_context(400_000, 262_144) == 262_144
    assert _smaller_context(262_144, 1_048_576) == 262_144
    for junk in (None, 0, -5, 'big', ''):
        assert _smaller_context(131_072, junk) == 131_072
    assert _smaller_context(None, '65536') == 65_536


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@needs_db
def test_fetch_models_fills_empty_sizes_and_keeps_entered_ones(ctx, monkeypatch):
    import requests
    from app.models.ai_provider import AIModel
    from app.services import ai_provider_service as svc
    prov = ctx.prov
    prov.models_endpoint = 'http://127.0.0.1:9/endpoints/zdr'
    prov.supports_model_fetching = True
    typed = AIModel(provider_id=prov.id, model_id='invented/typed', context_length=32_000)
    empty = AIModel(provider_id=prov.id, model_id='invented/empty')
    ctx.db.session.add_all([typed, empty])
    ctx.db.session.commit()
    payload = {'data': [
        # Two providers serve one model with different sizes: the smaller is kept.
        {'model_id': 'invented/new', 'name': 'One | invented/new', 'context_length': 1_048_576},
        {'model_id': 'invented/new', 'name': 'Two | invented/new', 'context_length': 262_144},
        {'model_id': 'invented/empty', 'name': 'One | invented/empty', 'context_length': 400_000},
        {'model_id': 'invented/typed', 'name': 'One | invented/typed', 'context_length': 400_000},
        {'model_id': 'invented/asr', 'name': 'One | invented/asr', 'context_length': None},
    ]}
    monkeypatch.setattr(requests, 'get', lambda *a, **k: _Resp(payload))
    result = svc.fetch_models(prov.id)
    assert result['error'] is None
    assert (result['added'], result['updated'], result['sized']) == (2, 2, 2)
    ctx.db.session.expire_all()
    sizes = {m.model_id: m.context_length for m in AIModel.query.filter_by(provider_id=prov.id)}
    assert sizes['invented/new'] == 262_144
    assert sizes['invented/empty'] == 400_000
    assert sizes['invented/typed'] == 32_000      # entered by an admin: never replaced
    assert sizes['invented/asr'] is None
