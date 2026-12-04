"""Blocks made from the documents' enrichments (doc_store_enriched_blocks; phase 2 plan §6 as revised
2026-12-02): summaries, full text of what isn't summarised, medication changes, procedures.

Database tests run only when MEDUI_TEST_DATABASE_URL names a throwaway *_test database (it drops
every table). BP is a fake; every document and value is invented.
"""
import json
import os
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.services import doc_store_bundle as bundle
from app.services import doc_store_enriched_blocks as eb
from app.services import doc_store_service as svc

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')


def _ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


RECENT, OLD, OLDER, ANCIENT = _ago(20), _ago(200), _ago(400), _ago(3000)


def test_blocks_are_registered_and_routed():
    from app.services.patient_json_service import BLOCK_META, BLOCK_LABELS
    for b in bundle.ENRICHED_BLOCKS:
        assert b in bundle.BLOCKS and b in BLOCK_META and b in BLOCK_LABELS
        assert BLOCK_META[b]['deid'] is False


def test_keys_group_medicines_by_first_word_and_procedures_by_term():
    assert eb._key('Amlodipine besylate', first_word=True) == 'amlodipine'
    assert eb._key('  AMLODIPINE ', first_word=True) == 'amlodipine'
    assert eb._key('Colonoscopy  with  polypectomy') == 'colonoscopy with polypectomy'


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
        listed = []
        monkeypatch.setattr(svc, 'eligible', lambda pid, months, with_meta=False: listed)
        yield SimpleNamespace(app=app, db=db, listed=listed)
        db.session.remove()
        db.drop_all()


def _doc(ctx, source, bp_id, doc_date, title, text='Invented text of the document. ' * 5,
         result=None, status='ok', sender='', doc_status='ok'):
    """List a document in the fake BP, store it, and (optionally) its enrichment."""
    from app.extensions import db
    from app.models.doc_store import DocStoreDocument, DocStoreResult
    from app.repositories import doc_store_repository as repo
    ctx.listed.append({'source': source, 'bp_id': bp_id, 'patient_id': 7, 'date': doc_date,
                       'title': title, 'sender': sender, 'action': None})
    repo.save_document(source, bp_id, 7, {'status': doc_status, 'content_hash': f'{source}{bp_id}'},
                       text if doc_status == 'ok' else None)
    if result is not None or status == 'no_content':
        d = DocStoreDocument.query.filter_by(source=source, bp_id=bp_id).one()
        db.session.add(DocStoreResult(document_id=d.id, kind='enrichment', status=status,
                                      result=json.dumps(result) if result is not None else None))
        db.session.commit()


def _res(summary='Invented summary line.', **lists):
    base = {'no_clinical_content': False, 'document_type': 'specialist letter', 'author_role': 'Cardiologist',
            'summary': summary, 'clinical_score': 3, 'administrative': False}
    for k in ('medication_changes', 'diagnoses_stated', 'problems', 'procedures_stated',
              'follow_up_stated', 'negatives_stated'):
        base[k] = lists.get(k, [])
    return base


def _titles(rows, form=None):
    return [r.get('Title') for r in rows[1:] if form is None or r.get('Form') == form]


# ── Summaries and the full text of the rest ───────────────────────────────────

@needs_db
def test_summaries_and_unsummarised_together_cover_every_document(ctx):
    _doc(ctx, 'scan', 1, RECENT, 'Recent summarised', result=_res())
    _doc(ctx, 'scan', 2, OLD, 'Old summarised', result=_res('Old one, summarised.'))
    _doc(ctx, 'scan', 3, OLD, 'Old not summarised yet')
    _doc(ctx, 'scan', 4, OLDER, 'Old withheld', result=_res(''), status='withheld')
    _doc(ctx, 'scan', 5, OLDER, 'Old admin', result={**_res(), 'administrative': True})
    _doc(ctx, 'scan', 6, OLDER, 'Old no content', status='no_content')
    _doc(ctx, 'investigation', 7, ANCIENT, 'Ancient report', result=_res('A report.'), status='review')
    summ = bundle.build('documents_summaries', 7, queue_missing=False)
    full = bundle.build('documents_fulltext_unsummarised', 7, queue_missing=False)
    assert _titles(summ, 'summary') == ['Recent summarised', 'Old summarised', 'Ancient report']
    assert summ[2]['Summary'] == 'Old one, summarised.' and summ[2]['Author role'] == 'Cardiologist'
    assert _titles(full, 'full_text') == ['Recent summarised', 'Old not summarised yet', 'Old withheld']
    in_both = set(_titles(summ, 'summary')) & set(_titles(full, 'full_text'))
    assert in_both == {'Recent summarised'}                     # the last 3 months: both forms
    h = summ[0]['Document context']
    assert 'as summaries written by a local model' in h and 'last 3 months' not in h
    assert '2 not summarised yet' in h and '2 administrative or with no clinical content' in h
    assert 'Best Practice stays the record' in h
    hf = full[0]['Document context']
    assert '2 older document(s) not included here because they are summarised' in hf
    assert '2 older administrative or with no clinical content' in hf


@needs_db
def test_with_no_enrichments_the_unsummarised_block_is_the_whole_history(ctx):
    _doc(ctx, 'scan', 1, RECENT, 'A')
    _doc(ctx, 'scan', 2, ANCIENT, 'B')
    full = bundle.build('documents_fulltext_unsummarised', 7, queue_missing=False)
    assert _titles(full, 'full_text') == ['A', 'B']
    summ = bundle.build('documents_summaries', 7, queue_missing=False)
    assert summ[0]['Document context'].startswith('0 document(s)') and len(summ) == 1


@needs_db
def test_summaries_over_the_budget_are_listed_only(ctx):
    long = 'Invented summary sentence. ' * 60
    _doc(ctx, 'scan', 1, OLD, 'First', result=_res(long))
    _doc(ctx, 'scan', 2, OLDER, 'Second', result=_res(long))
    rows = bundle.build('documents_summaries', 7, budget=600, queue_missing=False)
    assert [r['Form'] for r in rows[1:]] == ['summary', 'stub']
    assert 'over the budget' in rows[0]['Document context']


@needs_db
def test_an_expired_document_keeps_its_summary(ctx):
    _doc(ctx, 'scan', 1, ANCIENT, 'Text removed', result=_res('Still summarised.'), doc_status='expired')
    rows = bundle.build('documents_summaries', 7, queue_missing=False)
    assert _titles(rows, 'summary') == ['Text removed']


# ── Medication changes ────────────────────────────────────────────────────────

def _med(drug, change, detail='', stated='', words='invented words'):
    return {'drug': drug, 'change': change, 'setting': 'on_discharge_or_ongoing', 'date_stated': stated,
            'detail': detail, 'evidence': words}


@needs_db
def test_medication_changes_grouped_by_medicine_newest_first(ctx):
    _doc(ctx, 'scan', 1, OLDER, 'Cardiology letter', sender='Invented Heart Clinic',
         result=_res(medication_changes=[_med('Amlodipine', 'started', '5 mg daily', 'March 2024')]))
    _doc(ctx, 'scan', 2, OLD, 'Discharge summary',
         result=_res(medication_changes=[_med('amlodipine besylate', 'stopped', '', 'June 2025',
                                              'amlodipine ceased due to ankle swelling'),
                                         _med('Inventolol', 'dose_changed', '25 to 50 mg')]))
    _doc(ctx, 'scan', 3, RECENT, 'GP follow-up letter', status='withheld',
         result=_res('', medication_changes=[_med('Amlodipine', 'stopped', '', 'June 2025')]))
    _doc(ctx, 'scan', 4, RECENT, 'Not summarised yet')
    rows = bundle.build('documents_medication_changes', 7, queue_missing=False)
    meds = {r['Medicine']: r['Changes'] for r in rows[1:]}
    assert list(meds) == ['Amlodipine', 'Inventolol']          # sorted; display name from the newest
    aml = meds['Amlodipine']
    assert [c['Change'] for c in aml] == ['stopped', 'started']
    assert aml[0]['Stated in'] == 2 and aml[0]['Date'] == 'June 2025'
    assert aml[1]['Source'].startswith('specialist letter "Cardiology letter" from Invented Heart Clinic (Cardiologist)')
    assert meds['Inventolol'][0]['Date'].endswith('(document date)')
    h = rows[0]['Document context']
    assert '2 medicine(s)' in h and 'from 3 document(s) with results' in h and '1 not summarised yet' in h
    assert 'Prescribing in Best Practice' in h


# ── Procedures ────────────────────────────────────────────────────────────────

def _proc(term, when, words='invented words'):
    return {'term': term, 'when': when, 'evidence': words}


@needs_db
def test_procedures_done_at_any_age_and_intent_only_when_recent_and_not_done(ctx):
    _doc(ctx, 'investigation', 1, ANCIENT, 'Colonoscopy report',
         result={**_res(procedures_stated=[_proc('Colonoscopy', 'done')]), 'document_type': 'colonoscopy report'})
    _doc(ctx, 'scan', 2, OLDER, 'Gastro letter',
         result=_res(procedures_stated=[_proc('colonoscopy', 'done'), _proc('Echocardiogram', 'recommended')]))
    _doc(ctx, 'scan', 3, OLD, 'Cardiology letter',
         result=_res(procedures_stated=[_proc('Echocardiogram', 'booked'), _proc('Stress test', 'recommended')]))
    _doc(ctx, 'scan', 4, RECENT, 'Echo report',
         result={**_res(procedures_stated=[_proc('Echocardiogram', 'done')]), 'document_type': 'echo report'})
    _doc(ctx, 'scan', 5, ANCIENT, 'Very old letter',
         result=_res(procedures_stated=[_proc('Bone densitometry', 'recommended')]))
    rows = bundle.build('documents_procedures', 7, queue_missing=False)
    procs = {r['Procedure']: r['Entries'] for r in rows[1:]}
    assert list(procs) == ['Echocardiogram', 'Stress test', 'Colonoscopy']   # most recent first
    echo = procs['Echocardiogram']
    assert [e['Status'] for e in echo] == ['done']                           # booked before it: dropped
    assert echo[0]['Basis'] == 'report of the procedure'
    assert procs['Stress test'][0]['Status'].startswith('recommended') and 'not confirmed done' in procs['Stress test'][0]['Status']
    colo = procs['Colonoscopy']
    assert [e['Basis'] for e in colo] == ['mentioned in a document', 'report of the procedure']
    assert 'Bone densitometry' not in procs                                  # old intent left out
    assert 'listed at any age' in rows[0]['Document context']


@needs_db
def test_blocks_go_through_the_patient_bundle(ctx):
    from app.services.patient_json_service import PatientJsonService
    _doc(ctx, 'scan', 1, OLD, 'Letter', result=_res(medication_changes=[_med('Inventopril', 'started')]))
    data = PatientJsonService().get_atomic_block('documents_medication_changes', 7, deidentify=False)
    assert data[1]['Medicine'] == 'Inventopril'

