"""[SUM] from the document store (ADR-199): the stored summary instead of a second AI summary.
The database part runs only when MEDUI_TEST_DATABASE_URL names a throwaway *_test database. BP and
OCR are replaced by fakes (from the [TXT] tests); every value is invented.
"""
import json

from app.services import doc_store_summary_view as view
from tests.test_doc_store_txt import LETTER, ctx, fakes, needs_db  # noqa: F401 - fixtures

RESULT = {
    'no_clinical_content': False, 'document_type': 'Specialist letter', 'author_role': 'Cardiologist',
    'summary': 'Reviewed for exertional chest tightness; stress test negative.', 'clinical_score': 3,
    'administrative': False,
    'medication_changes': [{'drug': 'metoprolol', 'change': 'started', 'setting': 'on_discharge_or_ongoing',
                            'detail': '25 mg twice daily', 'evidence': 'start metoprolol 25 mg bd'},
                           {'drug': 'aspirin', 'change': 'stopped', 'setting': 'on_discharge_or_ongoing',
                            'evidence': 'cease aspirin'}],
    'diagnoses_stated': [{'term': 'stable angina', 'new': True, 'evidence': 'stable angina'}],
    'problems': [{'term': 'hypertension', 'status': 'ongoing', 'evidence': 'hypertension'},
                 {'term': 'reflux', 'status': 'as_stated', 'evidence': 'reflux'}],
    'procedures_stated': [{'term': 'stress echocardiogram', 'when': 'done', 'evidence': 'stress echo'}],
    'follow_up_stated': [{'what': 'cardiology review', 'when': 'in 3 months', 'evidence': 'review 3 months'}],
    'negatives_stated': [{'term': 'no inducible ischaemia', 'evidence': 'no inducible ischaemia'}],
}


def test_format_puts_the_summary_first_then_one_line_per_list():
    text = view.format_result(RESULT, 'ok')
    assert text == (
        'Reviewed for exertional chest tightness; stress test negative.\n\n'
        'Document type: Specialist letter\nAuthor: Cardiologist\n\n'
        'Medication changes: metoprolol started (25 mg twice daily); aspirin stopped\n'
        'Diagnoses: stable angina (new)\n'
        'Problems: hypertension (ongoing); reflux\n'
        'Procedures: stress echocardiogram (done)\n'
        'Follow-up: cardiology review (in 3 months)\n'
        'Stated as not present: no inducible ischaemia')


def test_withheld_summary_shows_the_items_with_a_note():
    text = view.format_result({**RESULT, 'summary': 'A figure of 999'}, 'withheld')
    assert 'A figure of 999' not in text and text.startswith('(The summary was held back')
    assert 'Medication changes: metoprolol started' in text


def _store(ctx, status='ok', text_hash='h1', result=RESULT):
    from app.models.doc_store import DocStoreDocument, DocStoreResult, DocStoreText
    d = DocStoreDocument.query.filter_by(source='scan', bp_id=1).first()
    if d is None:
        d = DocStoreDocument(source='scan', bp_id=1, patient_id=7, status='ok', content_hash='h1')
        ctx.db.session.add(d)
        ctx.db.session.flush()
        ctx.db.session.add(DocStoreText(document_id=d.id, text=LETTER))
    ctx.db.session.add(DocStoreResult(document_id=d.id, kind='enrichment', status=status, text_hash=text_hash,
                                      model='invented-local', result=json.dumps(result)))
    ctx.db.session.commit()


def _sum(ctx, patient_id=7, summary='1'):
    from flask import g
    g.pop('_login_user', None)
    c = ctx.app.test_client()
    with c.session_transaction() as s:
        s['_user_id'] = str(ctx.doc.id)
        s['_fresh'] = True
    return c.get(f'/clinical/viewer/content/text?doc_type=scan&doc_id=1&patient_id={patient_id}&summary={summary}')


@needs_db
def test_sum_gets_the_stored_summary_with_the_text(ctx, fakes):
    _store(ctx)
    d = _sum(ctx).get_json()
    assert d['text'] == LETTER and fakes.ocr_calls == 0
    s = d['stored_summary']
    assert s['text'].startswith('Reviewed for exertional') and s['status'] == 'ok' and s['made']
    assert 'stored_summary' not in _sum(ctx, summary='0').get_json()        # [TXT] doesn't ask


@needs_db
def test_another_patients_document_gets_nothing(ctx, fakes):
    _store(ctx)
    r = _sum(ctx, patient_id=8)
    assert r.status_code == 404 and 'stored_summary' not in r.get_json()


@needs_db
def test_no_usable_summary_means_none(ctx, fakes):
    _store(ctx, status='failed', result={})
    assert _sum(ctx).get_json()['stored_summary'] is None
    _store(ctx, status='ok', text_hash='older-version')                      # made from another version
    assert _sum(ctx).get_json()['stored_summary'] is None
    _store(ctx, status='no_content', result={**RESULT, 'no_clinical_content': True})
    assert _sum(ctx).get_json()['stored_summary'] is None


@needs_db
def test_store_off_means_none(ctx, fakes):
    _store(ctx)
    ctx.app.config['DOCUMENT_STORE_ENABLED'] = False
    assert _sum(ctx).get_json()['stored_summary'] is None


@needs_db
def test_tidy_endpoint(ctx):
    from flask import g
    g.pop('_login_user', None)
    c = ctx.app.test_client()
    with c.session_transaction() as s:
        s['_user_id'] = str(ctx.doc.id)
        s['_fresh'] = True
    r = c.post('/clinical/api/tidy', json={'text': 'Seen today and\n\nreviewed  .'})
    assert r.get_json() == {'text': 'Seen today and reviewed.'}
    assert c.post('/clinical/api/tidy', json={}).status_code == 400
