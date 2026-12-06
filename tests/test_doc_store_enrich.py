"""Document store phase 2 step 2: the worker's enrichment stage (doc_store_enrich_service).

Database tests run only when MEDUI_TEST_DATABASE_URL names a throwaway *_test database (it drops
every table). The model is a fake; every document and value is invented.
"""
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import doc_store_enrich_service as enr
from app.services import doc_store_worker as wk

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')
FIX = Path(__file__).parent / 'fixtures' / 'enrichment'
DOC08 = (FIX / 'docs' / '08_negatives_and_unchanged.txt').read_text(encoding='utf-8')
REPLY08 = (FIX / 'replies' / '08_negatives_and_unchanged_r1.json.txt').read_text(encoding='utf-8')
TEMPLATE = 'Report what this document states, as the JSON object described.\n\nDOCUMENT:\n{{input.user_prompt}}'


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
                      DOCUMENT_STORE_ENABLED=True, BPSDB_URI='DRIVER=fake;')
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        yield SimpleNamespace(app=app, db=db)
        db.session.remove()
        db.drop_all()


def _setup_pipeline(db, *, local=True, context_length=65_536, template=TEMPLATE, classifier='[CLS]'):
    from app.models.ai_provider import AIModel, AIProviderConfig
    from app.models.pipeline import Pipeline, PipelineStatus, PipelineStep, RedactionPolicy
    from app.models.prompt import SystemPrompt, UserPrompt
    from app.models.system_setting import SystemSetting
    prov = AIProviderConfig(name='Invented Ollama', provider_key=f'inv_{local}_{context_length}',
                            base_url='http://127.0.0.1:9/v1', is_local=local)
    db.session.add(prov)
    db.session.flush()
    model = AIModel(provider_id=prov.id, model_id='invented-model:1b', context_length=context_length)
    sp = SystemPrompt(name='Invented Enrichment', prompt_text='Output only JSON.', scope_key='none')
    db.session.add_all([model, sp])
    db.session.flush()
    up = UserPrompt(name='Invented Enrichment', prompt_text=template, system_prompt_name=sp.name,
                    classifier=classifier, temperature=0.2, max_tokens=3000)
    db.session.add(up)
    db.session.flush()
    p = Pipeline(name='[CLS] Invented', status=PipelineStatus.active, classifier=classifier,
                 redaction_policy=RedactionPolicy.redact_none)
    db.session.add(p)
    db.session.flush()
    db.session.add_all([
        PipelineStep(pipeline_id=p.id, step_order=0, node_type='data_assembly', config_json='{}'),
        PipelineStep(pipeline_id=p.id, step_order=1, node_type='prompt_assembly',
                     config_json=json.dumps({'user_prompt_id': up.id})),
        PipelineStep(pipeline_id=p.id, step_order=2, node_type='inference',
                     config_json=json.dumps({'model_id': model.id, 'request_params': {'reasoning_effort': 'none'}})),
    ])
    db.session.commit()
    SystemSetting.set('doc_store.enrich_pipeline_id', p.id)
    SystemSetting.set('doc_store.enrich_enabled', True)
    return SimpleNamespace(pipeline=p, model=model, up=up, sp=sp)


def _doc(db, bp_id, text=DOC08, status='ok', filter_action=None, created=None, doc_date=None, source='scan'):
    from app.models.doc_store import DocStoreDocument, DocStoreText
    d = DocStoreDocument(source=source, bp_id=bp_id, patient_id=7, status=status, filter_action=filter_action,
                         content_hash=f'h{bp_id}', doc_date=doc_date or date(2026, 11, 1),
                         created_at=created or datetime(2026, 11, 30, 15, 0))
    db.session.add(d)
    db.session.flush()
    if text is not None:
        db.session.add(DocStoreText(document_id=d.id, text=text))
    db.session.commit()
    return d.id


def _results():
    from app.models.doc_store import DocStoreResult
    return DocStoreResult.query.order_by(DocStoreResult.id).all()


def fake(replies):
    """A model call returning the given replies in turn; records what it was sent."""
    sent = []

    def call(cfg, user_text):
        sent.append(user_text)
        r = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(r, Exception):
            raise r
        return r if isinstance(r, tuple) else (r, 'stop')
    call.sent = sent
    return call


# ── configuration ────────────────────────────────────────────────────────────

@needs_db
def test_config_reads_the_pipeline_and_versions_it(ctx):
    s = _setup_pipeline(ctx.db)
    cfg = enr.load_config()
    assert isinstance(cfg, enr.EnrichConfig)
    assert cfg.template == TEMPLATE and cfg.system_prompt == 'Output only JSON.'
    assert cfg.temperature == 0.2 and cfg.max_tokens == 3000
    assert cfg.request_params == {'reasoning_effort': 'none'} and cfg.context_length == 65_536
    assert cfg.prompt_version.startswith(f'{s.pipeline.id}:') and len(cfg.prompt_version) <= 40
    s.up.temperature = 0.3
    ctx.db.session.commit()
    assert enr.load_config().prompt_version != cfg.prompt_version     # a changed prompt is a new version


@needs_db
@pytest.mark.parametrize('kw,reason', [
    ({'local': False}, 'not local'),
    ({'context_length': None}, 'no context length'),
    ({'template': 'No place for the document.'}, 'no {{input.user_prompt}}'),
])
def test_config_refuses_with_a_reason(ctx, kw, reason):
    _setup_pipeline(ctx.db, **kw)
    out = enr.load_config()
    assert isinstance(out, str) and reason in out


@needs_db
def test_no_pipeline_chosen(ctx):
    assert enr.load_config() == 'no enrichment pipeline chosen'


@needs_db
def test_candidate_pipelines_lists_cls_only(ctx):
    s = _setup_pipeline(ctx.db)
    _setup_pipeline(ctx.db, local=False, context_length=1000, classifier='[EXP]')
    names = [(p['id'], p['ok']) for p in enr.candidate_pipelines()]
    assert names == [(s.pipeline.id, True)]


# ── one document ─────────────────────────────────────────────────────────────

@needs_db
def test_enriches_a_document_and_stores_the_checked_result(ctx):
    _setup_pipeline(ctx.db)
    doc_id = _doc(ctx.db, 1)
    call = fake([REPLY08])
    done = enr.enrich_next(enr.load_config(), call=call)
    assert done.status == 'ok' and done.document_id == doc_id
    assert DOC08 in call.sent[0] and '{{input.user_prompt}}' not in call.sent[0]
    [r] = _results()
    assert r.kind == 'enrichment' and r.status == 'ok' and r.text_hash == 'h1'
    assert r.clinical_score in range(1, 6) and r.administrative is False
    body = json.loads(r.result)
    assert body['medication_changes'] and isinstance(body['summary'], str)
    counts = json.loads(r.checks)
    assert counts['dropped_quote'] == 0 and r.raw_reply is None          # kept only when failed/withheld
    assert enr.enrich_next(enr.load_config(), call=call).status == 'none'   # done once per prompt version


@needs_db
def test_raw_text_column_is_encrypted_at_rest(ctx):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    enr.enrich_next(enr.load_config(), call=fake([REPLY08]))
    raw = ctx.db.session.execute(ctx.db.text('SELECT result FROM doc_store_results')).scalar()
    assert 'medication_changes' not in raw


@needs_db
def test_document_text_is_not_templated_twice(ctx):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1, text=DOC08 + '\nInvented line with {{data.anything}} braces.')
    call = fake([REPLY08])
    enr.enrich_next(enr.load_config(), call=call)
    assert '{{data.anything}}' in call.sent[0]


@needs_db
def test_bad_reply_retries_once_then_fails_and_keeps_the_reply(ctx):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    call = fake(['not json', 'still not json'])
    done = enr.enrich_next(enr.load_config(), call=call)
    assert done.status == 'failed' and len(call.sent) == 2
    [r] = _results()
    assert r.result is None and r.raw_reply == 'still not json'
    assert json.loads(r.checks)['reason'] == 'not_json'
    assert enr.enrich_next(enr.load_config(), call=call).status == 'none'   # not retried until the prompt changes


@needs_db
def test_a_good_second_attempt_is_stored_as_ok(ctx):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    done = enr.enrich_next(enr.load_config(), call=fake([(REPLY08, 'length'), REPLY08]))
    assert done.status == 'ok' and _results()[0].raw_reply is None


@needs_db
def test_model_error_twice_is_a_failed_result(ctx):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    done = enr.enrich_next(enr.load_config(), call=fake([TimeoutError('slow')]))
    assert done.status == 'failed'
    assert json.loads(_results()[0].checks)['reason'] == 'error: TimeoutError'


@needs_db
def test_unreachable_host_writes_nothing(ctx):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    with pytest.raises(enr.HostUnavailable):
        enr.enrich_next(enr.load_config(), call=fake([enr.HostUnavailable('ConnectionError')]))
    assert _results() == []


@needs_db
def test_skips_blocked_expired_textless_and_unreadable_documents(ctx):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1, filter_action='block')
    _doc(ctx.db, 2, text=None)
    _doc(ctx.db, 3, status='unreadable')
    from app.models.doc_store import DocStoreDocument
    gone = _doc(ctx.db, 4)
    ctx.db.session.get(DocStoreDocument, gone).text_removed_at = datetime(2026, 11, 30)
    ctx.db.session.commit()
    assert enr.enrich_next(enr.load_config(), call=fake([REPLY08])).status == 'none'


@needs_db
def test_order_most_recently_read_then_newest_document(ctx):
    _setup_pipeline(ctx.db)
    old_read = _doc(ctx.db, 1, created=datetime(2026, 11, 29, 15, 0))
    new_old_doc = _doc(ctx.db, 2, doc_date=date(2025, 1, 1))
    new_new_doc = _doc(ctx.db, 3, doc_date=date(2026, 11, 20))
    call = fake([REPLY08])
    order = [enr.enrich_next(enr.load_config(), call=call).document_id for _ in range(3)]
    assert order == [new_new_doc, new_old_doc, old_read]


@needs_db
def test_changed_prompt_makes_documents_eligible_again(ctx):
    s = _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    enr.enrich_next(enr.load_config(), call=fake([REPLY08]))
    s.sp.prompt_text = 'Output only JSON, please.'
    ctx.db.session.commit()
    assert enr.enrich_next(enr.load_config(), call=fake([REPLY08])).status == 'ok'
    assert len(_results()) == 2


@needs_db
def test_long_document_is_capped_and_marked_truncated(ctx):
    _setup_pipeline(ctx.db, context_length=8_000)
    long_text = DOC08 + '\n' + ('Invented filler line for length. ' * 2000)
    _doc(ctx.db, 1, text=long_text)
    call = fake([REPLY08])
    done = enr.enrich_next(enr.load_config(), call=call)
    assert done.status == 'truncated' and len(call.sent[0]) < len(long_text)
    assert 'Only the first' in json.loads(_results()[0].result)['summary']


# ── the worker ───────────────────────────────────────────────────────────────

@needs_db
def test_worker_enriches_only_when_on_and_in_hours(ctx, monkeypatch):
    from app.models.system_setting import SystemSetting
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    w = wk.Worker(ctx.app)
    monkeypatch.setattr(enr, 'in_hours', lambda now=None: False)
    assert not w.enrich_step(call=fake([REPLY08])) and w.enrich_state == 'outside its hours'
    monkeypatch.setattr(enr, 'in_hours', lambda now=None: True)
    SystemSetting.set('doc_store.enrich_enabled', False)
    assert not w.enrich_step(call=fake([REPLY08])) and w.enrich_state == 'off'
    SystemSetting.set('doc_store.enrich_enabled', True)
    assert w.enrich_step(call=fake([REPLY08])) and w.enriched['ok'] == 1
    assert not w.enrich_step(call=fake([REPLY08])) and w.enrich_state == 'up to date'
    assert w.heartbeat()['enriched'] == {'ok': 1}


@needs_db
def test_worker_pauses_after_three_unreachable_attempts(ctx, monkeypatch):
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    monkeypatch.setattr(enr, 'in_hours', lambda now=None: True)
    w = wk.Worker(ctx.app)
    down = fake([enr.HostUnavailable('ConnectionError')])
    for _ in range(wk.ENRICH_BREAKER_FAILS):
        assert not w.enrich_step(call=down)
    assert w.enrich_state == 'paused: model unavailable'
    assert not w.enrich_step(call=fake([REPLY08])) and _results() == []


@needs_db
def test_worker_reports_a_config_problem(ctx, monkeypatch):
    from app.models.system_setting import SystemSetting
    SystemSetting.set('doc_store.enrich_enabled', True)
    monkeypatch.setattr(enr, 'in_hours', lambda now=None: True)
    w = wk.Worker(ctx.app)
    assert not w.enrich_step(call=fake([REPLY08]))
    assert w.enrich_state == 'not running: no enrichment pipeline chosen'


@needs_db
def test_hours_window_may_cross_midnight(ctx):
    from app.models.system_setting import SystemSetting
    SystemSetting.set('doc_store.enrich_start', '22:00')
    SystemSetting.set('doc_store.enrich_stop', '06:00')
    at = lambda h: datetime(2026, 12, 1, h, 0)
    assert enr.in_hours(at(23)) and enr.in_hours(at(2)) and not enr.in_hours(at(12))


# ── Setup ────────────────────────────────────────────────────────────────────

@needs_db
def test_setup_saves_the_switches(ctx):
    from app.services import doc_store_settings as st
    s = _setup_pipeline(ctx.db)
    problems = st.save({'enrich_enabled': 'true', 'enrich_pipeline_id': str(s.pipeline.id),
                        'enrich_start': '02:00', 'enrich_stop': 'late'})
    assert st.get('doc_store.enrich_enabled') is True and st.get('doc_store.enrich_pipeline_id') == s.pipeline.id
    assert st.get('doc_store.enrich_start') == '02:00' and st.get('doc_store.enrich_stop') == '07:00'
    assert problems == ['enrich stop: a time such as 01:00']
    st.save({})                                    # a form without the switch turns it off
    assert st.get('doc_store.enrich_enabled') is False


@needs_db
def test_setup_tab_shows_the_enrichment_section(ctx):
    from app.blueprints.setup import routes
    s = _setup_pipeline(ctx.db)
    _doc(ctx.db, 1)
    data = routes._enrichment_tab_data()
    assert data['en_problem'] == '' and data['en_waiting'] == 1
    assert [p['id'] for p in data['en_pipelines']] == [s.pipeline.id]


# ── sent letters (ADR-196) ───────────────────────────────────────────────────

@needs_db
def test_a_sent_letter_is_summarised_from_the_doctors_part(ctx):
    from tests.test_doc_store_letters import REFERRAL
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1, text=REFERRAL, source='letter')
    call = fake([('{"summary": "x"}', 'length')])
    enr.enrich_next(enr.load_config(), call=call)
    assert 'exertional chest tightness' in call.sent[0] and 'Dr Invented Doctor' in call.sent[0]
    assert 'Past History' not in call.sent[0] and 'Result line' not in call.sent[0]
    [r] = _results()
    assert json.loads(r.checks)['letter_body_only'] is True


@needs_db
def test_a_health_summary_printout_is_not_sent_to_the_model(ctx):
    _setup_pipeline(ctx.db)
    doc_id = _doc(ctx.db, 1, text='Patient Health Summary\nInvented\n', source='letter')
    call = fake([REPLY08])
    done = enr.enrich_next(enr.load_config(), call=call)
    assert done.status == 'no_content' and done.document_id == doc_id and call.sent == []
    [r] = _results()
    assert r.status == 'no_content' and r.result is None
    assert json.loads(r.checks) == {'reason': 'health_summary_printout'}
    assert enr.enrich_next(enr.load_config(), call=call).status == 'none'


@needs_db
def test_a_received_document_is_sent_whole(ctx):
    from tests.test_doc_store_letters import REFERRAL
    _setup_pipeline(ctx.db)
    _doc(ctx.db, 1, text=REFERRAL)
    call = fake([REPLY08])
    enr.enrich_next(enr.load_config(), call=call)
    assert 'Past History' in call.sent[0] and 'Result line' in call.sent[0]


# ── Resummarise and hand-edited summaries (upstream ADR-210) ──────────────────────────

@needs_db
def test_resummarise_goes_first_and_is_done_once(ctx):
    from app.repositories import doc_store_repository as repo
    _setup_pipeline(ctx.db)
    first = _doc(ctx.db, 1)
    cfg = enr.load_config()
    assert enr.enrich_next(cfg, call=fake([REPLY08])).document_id == first
    other = _doc(ctx.db, 2, doc_date=date(2026, 11, 25))
    repo.request_redo(first, None)
    assert repo.redo_waiting(cfg.prompt_version) == 1
    assert enr.enrich_next(cfg, call=fake([REPLY08])).document_id == first     # ahead of the new one
    assert repo.redo_waiting(cfg.prompt_version) == 0
    assert enr.enrich_next(cfg, call=fake([REPLY08])).document_id == other
    assert enr.enrich_next(cfg, call=fake([REPLY08])).status == 'none'


@needs_db
def test_an_edited_summary_survives_a_prompt_change_until_resummarised(ctx):
    from app.repositories import doc_store_repository as repo
    s = _setup_pipeline(ctx.db)
    doc = _doc(ctx.db, 1)
    enr.enrich_next(enr.load_config(), call=fake([REPLY08]))
    made = _results()[0]
    data = json.loads(made.result)
    data['summary'] = 'Invented summary written by the doctor.'
    repo.save_edited_summary(made, data, None)
    s.sp.prompt_text = 'Output only JSON, please.'
    ctx.db.session.commit()
    cfg = enr.load_config()
    assert enr.enrich_next(cfg, call=fake([REPLY08])).status == 'none'    # the edit stands
    repo.request_redo(doc, None)
    assert enr.enrich_next(cfg, call=fake([REPLY08])).document_id == doc
    from app.services.doc_store_enriched_blocks import LOOKUP_STATUSES
    in_use = repo.latest_enrichments([doc], LOOKUP_STATUSES)[doc]
    assert in_use.edited_at is None and in_use.prompt_version == cfg.prompt_version


@needs_db
def test_worker_does_a_resummarise_outside_the_hours_and_nothing_else(ctx, monkeypatch):
    from app.repositories import doc_store_repository as repo
    _setup_pipeline(ctx.db)
    asked = _doc(ctx.db, 1)
    w = wk.Worker(ctx.app)
    monkeypatch.setattr(enr, 'in_hours', lambda now=None: True)
    assert w.enrich_step(call=fake([REPLY08]))
    _doc(ctx.db, 2)                                     # waits for the hours
    monkeypatch.setattr(enr, 'in_hours', lambda now=None: False)
    assert not w.enrich_step(call=fake([REPLY08])) and w.enrich_state == 'outside its hours'
    repo.request_redo(asked, None)
    assert w.enrich_step(call=fake([REPLY08]))
    assert [r.document_id for r in _results()] == [asked, asked]
    assert not w.enrich_step(call=fake([REPLY08])) and w.enrich_state == 'outside its hours'
