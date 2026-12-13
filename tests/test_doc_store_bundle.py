"""The document store's full-text blocks and budget (ADR-193, phase 1 step 5).

The first part needs no database. The second runs only when MEDUI_TEST_DATABASE_URL names a
throwaway *_test database (it drops every table). BP is replaced by a fake; values are invented.
"""
import json
import os
from types import SimpleNamespace

import pytest

from app.services import doc_store_bundle as bundle
from app.services import doc_store_service as svc


def test_budget_is_the_practice_cap_shrunk_only_for_a_small_model(monkeypatch):
    from app.models.system_setting import SystemSetting
    settings = {}
    monkeypatch.setattr(SystemSetting, 'get', classmethod(lambda cls, k, d=None: settings.get(k, d)))
    assert bundle.budget_tokens(None) == 20000 and bundle.budget_tokens(1_000_000) == 20000
    assert bundle.budget_tokens(16384) == 10240                     # too small for 20k + headroom
    settings['doc_store.budget_cap_tokens'] = '30000'
    assert bundle.budget_tokens(None) == 30000
    settings['doc_store.budget_cap_tokens'] = 'nonsense'
    assert bundle.budget_tokens(None) == 20000
    assert bundle.budget_tokens(None, summary=True) == 500000       # the whole-history summary's own
    assert bundle.needed_context(20000) == 32768 and bundle.needed_context(30000) == 65536


def test_engine_uses_the_smallest_context_of_the_runs_models(monkeypatch):
    from app.services.pipeline import engine
    monkeypatch.setattr(engine, '_inference_models', lambda steps, inp=None: [
        SimpleNamespace(context_length=128000), SimpleNamespace(context_length=None),
        SimpleNamespace(context_length=32000)])
    assert engine._context_tokens([]) == 32000
    monkeypatch.setattr(engine, '_inference_models', lambda steps, inp=None: [SimpleNamespace(context_length=None)])
    assert engine._context_tokens([]) is None


def test_blocks_are_registered():
    from app.services.patient_json_service import BLOCK_META, BLOCK_LABELS
    for b in ('documents_fulltext_12m', 'documents_fulltext_all'):
        assert b in BLOCK_META and b in BLOCK_LABELS and BLOCK_META[b]['deid'] is False


# ── Database ──────────────────────────────────────────────────────────────────

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.services import patient_json_service
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', DOCUMENT_STORE_ENABLED=True,
                      BPSDB_URI='DRIVER=fake;')
    monkeypatch.setattr(patient_json_service, '_exclusion_signatures', lambda: [])
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        yield SimpleNamespace(app=app, db=db)
        db.session.remove()
        db.drop_all()


def _listed(*items):
    return [{'source': s, 'bp_id': i, 'patient_id': 7, 'date': d, 'title': t, 'sender': '', 'action': a}
            for s, i, d, t, a in items]


def _store(source, bp_id, text, status='ok', h=None, action=None):
    from app.repositories import doc_store_repository as repo
    repo.save_document(source, bp_id, 7, {'status': status, 'content_hash': h or f'{source}{bp_id}',
                                          'filter_action': action}, text)


def _text(n_tokens):
    return 'word ' * int(n_tokens * bundle.CHARS_PER_TOKEN / 5)


@needs_db
def test_newest_first_full_text_until_the_budget_then_stubs(ctx, monkeypatch):
    listed = _listed(('scan', 3, '2026-11-01', 'Newest letter', None),
                     ('investigation', 2, '2026-10-01', 'CT Abdomen', None),
                     ('scan', 1, '2026-01-01', 'Old letter', None))
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    for s, i, *_ in [(x['source'], x['bp_id']) for x in listed]:
        _store(s, i, _text(400))
    rows = bundle.build('documents_fulltext_12m', 7, budget=900)
    forms = [(r['Title'], r['Form']) for r in rows[1:]]
    assert forms == [('Newest letter', 'full_text'), ('CT Abdomen', 'full_text'), ('Old letter', 'stub')]
    assert 'Text' not in rows[3] and 'over the full-text budget' in rows[0]['Document context']
    assert rows[0]['Document context'].startswith('2 document(s) from the last 12 months as full text')


@needs_db
def test_no_budget_given_uses_the_practice_cap(ctx, monkeypatch):
    listed = _listed(('scan', 1, '2026-11-01', 'Letter', None))
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    _store('scan', 1, _text(50))
    rows = bundle.build('documents_fulltext_all', 7)
    assert rows[1]['Form'] == 'full_text'


@needs_db
def test_unread_are_queued_and_counted_duplicates_sent_once(ctx, monkeypatch):
    from app.models.doc_store import DocStoreQueueItem
    listed = _listed(('inbox', 5, '2026-11-02', 'Histopathology', None),
                     ('investigation', 6, '2026-11-02', 'Histopathology', None),
                     ('scan', 7, '2026-11-01', 'Not read yet', None))
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    _store('inbox', 5, _text(20), h='same')
    _store('investigation', 6, _text(20), h='same')
    rows = bundle.build('documents_fulltext_12m', 7, budget=10000)
    kinds = [r['Kind'] for r in rows[1:]]
    assert kinds == ['Report']                                      # the filed copy, once
    head = rows[0]['Document context']
    assert '1 not read yet' in head and '1 duplicate' in head
    assert DocStoreQueueItem.query.filter_by(bp_id=7).one().reason == 'open_patient'


@needs_db
def test_unreadable_blocked_and_signature_documents(ctx, monkeypatch):
    from app.services import patient_json_service
    monkeypatch.setattr(patient_json_service, '_exclusion_signatures', lambda: [
        {'signature': 'invented practice footer', 'match_in': 'summary', 'label': 'Our own'}])
    listed = _listed(('scan', 1, '2026-11-03', 'Poor scan', None),
                     ('scan', 2, '2026-11-02', 'WorkCover certificate', 'block'),
                     ('scan', 3, '2026-11-01', 'Our care plan', None),
                     ('scan', 4, '2026-10-01', 'Letter', None))
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    _store('scan', 1, 'x', status='unreadable')
    _store('scan', 2, _text(30), action='block')
    _store('scan', 3, 'plan text ... Invented Practice Footer')
    _store('scan', 4, _text(30))
    rows = bundle.build('documents_fulltext_12m', 7, budget=10000)
    by = {r['Title']: r for r in rows[1:]}
    assert by['Poor scan']['Form'] == 'stub' and by['WorkCover certificate']['Form'] == 'stub'
    assert 'Our care plan' not in by and by['Letter']['Form'] == 'full_text'
    head = rows[0]['Document context']
    assert '1 with no readable text' in head and '1 not summarised' in head and '1 left out by a practice' in head


@needs_db
def test_block_says_so_when_the_store_is_off(ctx):
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    assert 'off' in bundle.build('documents_fulltext_12m', 7, 1000)[0]['Document context']


@needs_db
def test_data_assembly_passes_the_budget(ctx, monkeypatch):
    from app.services.pipeline.context import WorkflowContext
    from app.services.pipeline.nodes.data_assembly import DataAssemblyNode
    from app.services import patient_json_service
    seen = {}

    def fake_block(self, block, pid, deidentify=False, user_id=None, q=None, doc_budget=None, run_meta=None):
        seen[block] = doc_budget
        return []
    monkeypatch.setattr(patient_json_service.PatientJsonService, 'get_atomic_block', fake_block)
    ctx.app.config['BPSDB_URI'] = 'DRIVER=fake;'
    c = WorkflowContext(run_id='r', patient_id=7, redaction_policy='redact_none',
                        metadata={'context_tokens': 32000})
    DataAssemblyNode().execute(c, {'blocks': ['documents_fulltext_12m']})
    assert seen['documents_fulltext_12m'] == 20000


@needs_db
def test_after_a_restore_without_texts_documents_are_read_again(ctx, monkeypatch):
    """Backups leave out doc_store_texts (ADR-193). After a restore the document rows say 'ok'
    but have no text: they must count as unread, be queued again and not show as unreadable."""
    from app.models.doc_store import DocStoreQueueItem
    from app.repositories import doc_store_repository as repo
    listed = _listed(('scan', 1, '2026-11-01', 'Letter', None), ('scan', 2, '2026-10-01', 'Poor scan', None))
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    _store('scan', 1, _text(30))
    _store('scan', 2, 'x', status='unreadable')
    ctx.db.session.execute(ctx.db.text('DELETE FROM doc_store_texts'))   # what a restore leaves
    ctx.db.session.commit()
    assert repo.stored_ids('scan', [1, 2]) == {2}                        # unreadable needs no text
    assert repo.store_counts(7) == {'text_missing': 1, 'unreadable': 1}
    rows = bundle.build('documents_fulltext_12m', 7)
    assert '1 not read yet' in rows[0]['Document context']
    assert [r['Title'] for r in rows[1:]] == ['Poor scan']
    assert DocStoreQueueItem.query.filter_by(bp_id=1).one().status == 'queued'
    assert svc.indicator(7)['state'] == 'reading'


_REPORT = 'Addressee: Dr {who}\nInvented Clinic, Example Street\n' + (
    'Comprehensive clinical report. History reviewed, examination unremarkable, results within the '
    'reference range, plan to review in three months. ') * 6


def test_near_duplicate_catches_a_copy_for_another_addressee_only():
    a, b = _REPORT.format(who='Aaaaa'), _REPORT.format(who='Bbbb C')
    assert bundle.near_duplicate(a, b)
    assert not bundle.near_duplicate(a, a[: len(a) // 2])                        # very different length
    other = 'Consultation note: a different invented visit about the left shoulder, with exercises. ' * 8
    assert not bundle.near_duplicate(a, other)
    assert not bundle.near_duplicate('', a)


@needs_db
def test_copies_for_two_addressees_are_sent_once(ctx, monkeypatch):
    listed = _listed(('investigation', 1, '2026-03-19', 'COMPREHENSIVE CLINICAL REPORT', None),
                     ('investigation', 2, '2026-03-19', 'Comprehensive  Clinical Report', None),
                     ('investigation', 3, '2026-03-20', 'COMPREHENSIVE CLINICAL REPORT', None),
                     ('investigation', 4, '2026-03-19', 'Other title', None))
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    _store('investigation', 1, _REPORT.format(who='Aaaaa'))
    _store('investigation', 2, _REPORT.format(who='Bbbb C'))
    _store('investigation', 3, _REPORT.format(who='Bbbb C'))                     # another day: kept
    _store('investigation', 4, _REPORT.format(who='Bbbb C'))                     # another title: kept
    rows = bundle.build('documents_fulltext_12m', 7, budget=100000)
    assert [(r['Date'], r['Title']) for r in rows[1:]] == [
        ('2026-03-19', 'COMPREHENSIVE CLINICAL REPORT'), ('2026-03-20', 'COMPREHENSIVE CLINICAL REPORT'),
        ('2026-03-19', 'Other title')]
    assert '1 duplicate copies left out' in rows[0]['Document context']


@needs_db
def test_sent_letters_have_their_own_block_and_cap(ctx, monkeypatch):
    listed = _listed(('scan', 1, '2026-11-02', 'Letter from specialist', None),
                     ('letter', 2, '2026-11-01', 'BMC.Referral', None),
                     ('letter', 3, '2026-10-01', 'Referral to physio', None))
    listed[1]['recipient'] = 'Invented Specialist'
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    _store('scan', 1, _text(300))
    _store('letter', 2, _text(5000))
    _store('letter', 3, _text(5000))
    docs = bundle.build('documents_fulltext_12m', 7)
    assert [r['Title'] for r in docs[1:]] == ['Letter from specialist']            # no sent letters
    letters = bundle.build('letters_sent_fulltext_12m', 7)
    assert [(r['Title'], r['Form']) for r in letters[1:]] == [('BMC.Referral', 'full_text'),
                                                             ('Referral to physio', 'stub')]
    assert letters[1]['Kind'] == 'Letter (sent)' and letters[1]['To'] == 'Invented Specialist'
    head = letters[0]['Document context']
    assert head.startswith('1 letter(s) the practice sent') and 'about 8,000 tokens' in head
    # a small model shrinks the letters cap in the same proportion as the documents budget
    assert 'about 4,000 tokens' in bundle.build('letters_sent_fulltext_12m', 7, budget=10000)[0]['Document context']


def test_letters_blocks_are_registered():
    from app.services.patient_json_service import BLOCK_META, BLOCK_LABELS
    for b in ('letters_sent_fulltext_12m', 'letters_sent_fulltext_all'):
        assert b in BLOCK_META and b in BLOCK_LABELS and b in bundle.BLOCKS


@needs_db
def test_sent_letters_carry_the_doctors_part_and_the_author(ctx, monkeypatch):
    from tests.test_doc_store_letters import REFERRAL
    listed = _listed(('letter', 1, '2026-11-03', 'Referral', None),
                     ('letter', 2, '2026-11-02', 'Health summary', None),
                     ('letter', 3, '2026-11-01', 'Note', None))
    listed[0]['sender'] = 'Dr Invented Doctor'
    monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
    _store('letter', 1, REFERRAL)
    _store('letter', 2, 'Patient Health Summary\nInvented Person\nAllergies:\n')
    _store('letter', 3, 'To whom it may concern,\nAn invented note.')
    rows = bundle.build('letters_sent_fulltext_12m', 7)
    ref, hs, note = rows[1:]
    assert ref['From'] == 'Dr Invented Doctor' and ref['Form'] == 'full_text'
    assert ref['Text'].startswith('Dear Dr Specialist,') and 'Past History' not in ref['Text']
    assert 'Letter body only' in ref['Note']
    assert hs['Form'] == 'stub' and 'Patient Health Summary printout' in hs['Note'] and 'Text' not in hs
    assert note['Text'] == 'To whom it may concern,\nAn invented note.' and 'Note' not in note
    head = rows[0]['Document context']
    assert '2 letter(s) the practice sent' in head and '1 cut to the letter body' in head
    assert '1 Patient Health Summary printout(s) listed only' in head
    # received documents are never cut
    listed[:] = _listed(('scan', 4, '2026-11-04', 'Specialist letter', None))
    _store('scan', 4, REFERRAL)
    docs = bundle.build('documents_fulltext_12m', 7)
    assert docs[1]['Text'] == REFERRAL
