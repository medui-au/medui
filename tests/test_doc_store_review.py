"""Document store phase 2 step 5: reviewing enrichments (doc_store_review, the review pages).

Database tests run only when MEDUI_TEST_DATABASE_URL names a throwaway *_test database (it drops
every table). BP is faked; every document and value is invented.
"""
import json
import os
import random
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from app.services import doc_store_review as review

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')
PV = '34:0123456789abcdef'
TEXT = ('Dear Doctor, I reviewed Mr Example today. I have started invented-pril 5 mg daily. '
        'Impression: invented syndrome. No chest pain. Review in 3 months.')
RESULT = {
    'no_clinical_content': False, 'document_type': 'letter', 'author_role': 'Consultant',
    'summary': 'Started invented-pril 5 mg daily.', 'clinical_score': 4, 'administrative': False,
    'medication_changes': [{'drug': 'invented-pril', 'change': 'started', 'setting': 'on_discharge_or_ongoing',
                            'date_stated': '', 'detail': '5 mg daily',
                            'evidence': 'I have started invented-pril 5 mg daily'}],
    'diagnoses_stated': [{'term': 'invented syndrome', 'new': None, 'date_stated': '',
                          'evidence': 'Impression: invented syndrome'}],
    'problems': [], 'procedures_stated': [],
    'follow_up_stated': [{'what': 'Review', 'when': 'booked', 'evidence': 'Review in 3 months'}],
    'negatives_stated': [{'term': 'chest pain', 'evidence': 'No chest pain'}],
}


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
        # BP is faked: every document is live, unless a test says otherwise.
        bp = {'gone': set()}
        from app.services import doc_store_service
        monkeypatch.setattr(doc_store_service, 'current_meta',
                            lambda s, b, p: None if b in bp['gone'] else
                            {'date': '2026-11-01', 'title': 'Invented letter', 'sender': ''})
        monkeypatch.setattr(review, '_current_prompt_version', lambda: PV)
        yield SimpleNamespace(app=app, db=db, bp=bp)
        db.session.remove()
        db.drop_all()


def _enriched(db, bp_id, source='scan', status='ok', result=RESULT, pv=PV, text=TEXT):
    from app.models.doc_store import DocStoreDocument, DocStoreResult, DocStoreText
    d = DocStoreDocument(source=source, bp_id=bp_id, patient_id=7, status='ok', content_hash=f'h{bp_id}',
                         doc_date=date(2026, 11, 1), chars=len(text or ''))
    db.session.add(d)
    db.session.flush()
    if text is not None:
        db.session.add(DocStoreText(document_id=d.id, text=text))
    r = DocStoreResult(document_id=d.id, kind='enrichment', prompt_version=pv, status=status,
                       result=json.dumps(result) if result is not None else None,
                       checks=json.dumps({'dropped_quote': 1}))
    db.session.add(r)
    db.session.commit()
    return r.id


def _admin(db):
    from app.models.user import User
    u = User(username='invented_admin', security_level=9, is_local_admin=True, password_hash='x')
    u.set_password('invented-password-1')
    db.session.add(u)
    db.session.commit()
    return u


def _all_marks(mark='right'):
    form = {'summary_verdict': 'right', 'missed': '0'}
    for k in review.item_keys(RESULT):
        form[f'mark:{k}'] = mark
    return form


# ── Pure ──────────────────────────────────────────────────────────────────────

def test_item_keys_cover_every_item_in_list_order():
    assert review.item_keys(RESULT) == ['medication_changes:0', 'diagnoses_stated:0',
                                        'follow_up_stated:0', 'negatives_stated:0']
    assert review.item_keys({}) == []


# ── Sample ────────────────────────────────────────────────────────────────────

@needs_db
def test_sample_spreads_across_sources_and_skips_what_cant_be_reviewed(ctx):
    for i in range(30):
        _enriched(ctx.db, 100 + i, source='scan')
    for i in range(3):
        _enriched(ctx.db, 200 + i, source='inbox')
    for i in range(10):
        _enriched(ctx.db, 300 + i, source='letter', status='no_content')
    _enriched(ctx.db, 400, source='letter', status='failed', result=None)      # nothing to review
    _enriched(ctx.db, 401, source='letter', pv='34:oldversion000000')            # older prompt
    _enriched(ctx.db, 402, source='letter', text=None)                           # text gone
    name, msg = review.pick_sample(n=12, rng=random.Random(1))
    assert name and 'Picked 12' in msg
    from app.repositories import doc_store_repository as repo
    rows = repo.sample_labels(name)
    assert [r.position for r in rows] == list(range(1, 13))
    sources = [r.result.document.source for r in rows]
    assert sources.count('inbox') == 3 and sources.count('letter') >= 4 and sources.count('scan') >= 4
    assert not {r.result.document.bp_id for r in rows} & {400, 401, 402}


@needs_db
def test_a_new_sample_waits_until_the_current_one_is_finished(ctx):
    rid = _enriched(ctx.db, 1)
    _enriched(ctx.db, 2)
    name, _ = review.pick_sample(n=1, rng=random.Random(0))
    again, msg = review.pick_sample(n=1)
    assert again is None and 'Finish the current sample' in msg
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    review.save(lab.id, _all_marks(), user_id=None)
    second, _ = review.pick_sample(n=1)
    assert second and second != name and second.startswith(name)
    assert rid


@needs_db
def test_no_enrichments_no_sample(ctx):
    name, msg = review.pick_sample()
    assert name is None and 'No enrichments' in msg


# ── One document ──────────────────────────────────────────────────────────────

@needs_db
def test_view_shows_text_items_and_marks(ctx):
    _enriched(ctx.db, 1)
    name, _ = review.pick_sample(n=1)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    v = review.view(lab.id)
    assert v['text'] == TEXT and v['meta']['title'] == 'Invented letter'
    names = [l['name'] for l in v['lists']]
    assert names == ['medication_changes', 'diagnoses_stated', 'follow_up_stated', 'negatives_stated']
    med = v['lists'][0]['items'][0]
    assert med['title'] == 'invented-pril' and med['evidence'].startswith('I have started')
    assert ('change', 'started') in med['fields'] and all(k != 'drug' for k, _ in med['fields'])
    assert v['size'] == 1


@needs_db
def test_a_document_bp_no_longer_offers_is_skipped_and_not_shown(ctx):
    _enriched(ctx.db, 5)
    name, _ = review.pick_sample(n=1)
    ctx.bp['gone'].add(5)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    v = review.view(lab.id)
    assert v['text'] == '' and v['lists'] == []
    assert repo.label(lab.id).skipped == 'not in BP'
    s = review.summary(name)
    assert s['skipped'] == 1 and s['open'] == 0
    assert review.save(lab.id, _all_marks(), user_id=None) == (False, ['This document was skipped.'])


@needs_db
def test_bp_unreachable_shows_nothing_and_skips_nothing(ctx, monkeypatch):
    _enriched(ctx.db, 6)
    name, _ = review.pick_sample(n=1)
    from app.services import doc_store_service

    def down(*a):
        raise ConnectionError('invented')
    monkeypatch.setattr(doc_store_service, 'current_meta', down)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    v = review.view(lab.id)
    assert v['bp_error'] and v['text'] == '' and repo.label(lab.id).skipped is None


# ── Saving and counting ───────────────────────────────────────────────────────

@needs_db
def test_partial_marks_are_kept_but_not_reviewed(ctx):
    _enriched(ctx.db, 1)
    name, _ = review.pick_sample(n=1)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    done, problems = review.save(lab.id, {'summary_verdict': 'right', 'mark:medication_changes:0': 'right'}, None)
    assert (done, problems) == (False, [])
    row = repo.label(lab.id)
    assert row.reviewed_at is None and json.loads(row.item_marks) == {'medication_changes:0': 'right'}
    assert review.next_open(name) == lab.id


@needs_db
def test_bad_values_are_refused(ctx):
    _enriched(ctx.db, 1)
    name, _ = review.pick_sample(n=1)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    form = _all_marks()
    form.update({'summary_verdict': 'maybe', 'missed': '-1', 'mark:negatives_stated:0': 'perhaps'})
    done, problems = review.save(lab.id, form, None)
    assert not done and len(problems) == 3


@needs_db
def test_no_content_results_take_right_or_wrong_only(ctx):
    _enriched(ctx.db, 1, status='no_content', result={**RESULT, 'no_clinical_content': True,
               **{k: [] for k in review.checks.LISTS}})
    name, _ = review.pick_sample(n=1)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    assert review.save(lab.id, {'summary_verdict': 'minor', 'missed': '0'}, None)[0] is False
    assert review.save(lab.id, {'summary_verdict': 'wrong', 'missed': '2'}, None) == (True, [])
    s = review.summary(name)
    assert s['no_content'] == {'wrong': 1} and s['verdicts'] == {} and s['missed'] == 2


@needs_db
def test_summary_counts_and_the_pass_mark(ctx):
    for i in range(3):
        _enriched(ctx.db, 10 + i)
    name, _ = review.pick_sample(n=3, rng=random.Random(2))
    from app.repositories import doc_store_repository as repo
    a, b, c = repo.sample_labels(name)
    user = _admin(ctx.db)
    assert review.save(a.id, _all_marks('right'), user.id) == (True, [])
    form = _all_marks('right')
    form.update({'mark:diagnoses_stated:0': 'invented', 'mark:follow_up_stated:0': 'wrong', 'missed': '2'})
    assert review.save(b.id, form, user.id)[0]
    s = review.summary(name)
    assert (s['size'], s['reviewed'], s['open']) == (3, 2, 1)
    assert s['invented_gated'] == 1 and s['invented_summaries'] == 0
    assert s['items'] == {'right': 6, 'wrong': 1, 'invented': 1}
    assert s['missed'] == 2 and s['missed_rate'] == round(100 * 2 / 9)
    assert s['by_list']['diagnoses_stated'] == {'right': 1, 'invented': 1}
    assert repo.label(a.id).reviewer_id == user.id
    assert review.next_open(name, b.position) == c.id


@needs_db
def test_labels_hold_no_text(ctx):
    _enriched(ctx.db, 1)
    name, _ = review.pick_sample(n=1)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    review.save(lab.id, _all_marks(), None)
    from sqlalchemy import text
    row = ctx.db.session.execute(text('select * from doc_store_labels')).mappings().one()
    dumped = json.dumps({k: str(v) for k, v in row.items()})
    for words in ('invented-pril', 'Impression', 'chest pain', 'Review in'):
        assert words not in dumped


# ── Pages ─────────────────────────────────────────────────────────────────────

def _client(ctx, username, password):
    from flask import g
    g.pop('_login_user', None)
    client = ctx.app.test_client()
    client.post('/auth/login', data={'username': username, 'password': password})
    g.pop('_login_user', None)
    return client


@needs_db
def test_pages_are_admin_only_and_render(ctx):
    _enriched(ctx.db, 1)
    from app.models.user import User
    staff = User(username='invented_staff', security_level=5, password_hash='x')
    staff.set_password('invented-password-2')
    ctx.db.session.add(staff)
    ctx.db.session.commit()
    admin = _admin(ctx.db)
    client = _client(ctx, 'invented_staff', 'invented-password-2')
    assert client.get('/setup/document-store/review').status_code in (302, 403)   # not shown
    from flask import g
    g.pop('_login_user', None)
    client = _client(ctx, 'invented_admin', 'invented-password-1')
    assert admin.id
    page = client.get('/setup/document-store/review')
    assert page.status_code == 200 and b'A random sample of 50' in page.data
    r = client.post('/setup/document-store/review/pick')
    assert r.status_code == 302
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(repo.latest_sample())[0]
    page = client.get(f'/setup/document-store/review/{lab.id}')
    assert page.status_code == 200
    assert b'invented-pril' in page.data and b'Not in the document' in page.data
    r = client.post(f'/setup/document-store/review/{lab.id}', data=_all_marks())
    assert r.status_code == 302 and '/setup/document-store/review' in r.headers['Location']
    assert repo.label(lab.id).reviewed_at is not None
    page = client.get('/setup/document-store/review')
    assert b'Reviewed 1 of 1' in page.data
    assert client.get('/setup/document-store/review/99999').status_code == 404


@needs_db
def test_missing_names_what_is_left_and_the_page_says_so(ctx):
    _enriched(ctx.db, 1)
    _enriched(ctx.db, 2)
    name, _ = review.pick_sample(n=2)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    form = _all_marks()
    del form['summary_verdict']
    del form['mark:negatives_stated:0']
    review.save(lab.id, form, None)
    assert review.missing(lab.id) == ['the summary', '1 item in Negatives stated']
    _admin(ctx.db)
    client = _client(ctx, 'invented_admin', 'invented-password-1')
    r = client.post(f'/setup/document-store/review/{lab.id}', data=form, follow_redirects=True)
    assert b'Still to mark: the summary, 1 item in Negatives stated.' in r.data
    assert b'stayed here' in r.data
    review.save(lab.id, _all_marks(), None)
    assert review.missing(lab.id) == []


@needs_db
def test_all_good_marks_the_rest_right_and_keeps_given_marks(ctx):
    _enriched(ctx.db, 1)
    _enriched(ctx.db, 2, status='no_content', result={**RESULT, 'no_clinical_content': True,
               **{k: [] for k in review.checks.LISTS}})
    name, _ = review.pick_sample(n=2, rng=random.Random(3))
    from app.repositories import doc_store_repository as repo
    labs = {r.result.status: r for r in repo.sample_labels(name)}
    ok = labs['ok']
    form = {'all_good': '1', 'mark:diagnoses_stated:0': 'invented', 'missed': '1'}
    assert review.save(ok.id, form, None) == (True, [])
    row = repo.label(ok.id)
    assert row.summary_verdict == 'right' and row.missed == 1
    assert json.loads(row.item_marks) == {'medication_changes:0': 'right', 'diagnoses_stated:0': 'invented',
                                          'follow_up_stated:0': 'right', 'negatives_stated:0': 'right'}
    assert review.save(labs['no_content'].id, {'all_good': '1'}, None) == (True, [])
    nc = repo.label(labs['no_content'].id)
    assert nc.summary_verdict == 'right' and nc.missed == 0
    s = review.summary(name)
    assert s['invented_gated'] == 1 and s['reviewed'] == 2


@needs_db
def test_all_good_with_a_bad_value_saves_nothing_as_done(ctx):
    _enriched(ctx.db, 1)
    name, _ = review.pick_sample(n=1)
    from app.repositories import doc_store_repository as repo
    lab = repo.sample_labels(name)[0]
    done, problems = review.save(lab.id, {'all_good': '1', 'summary_verdict': 'maybe'}, None)
    assert not done and problems


@needs_db
def test_all_good_button_moves_to_the_next_document(ctx):
    _enriched(ctx.db, 1)
    _enriched(ctx.db, 2)
    name, _ = review.pick_sample(n=2)
    from app.repositories import doc_store_repository as repo
    a, b = repo.sample_labels(name)
    _admin(ctx.db)
    client = _client(ctx, 'invented_admin', 'invented-password-1')
    page = client.get(f'/setup/document-store/review/{a.id}')
    assert b'All good' in page.data
    r = client.post(f'/setup/document-store/review/{a.id}', data={'all_good': '1'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/setup/document-store/review/{b.id}')


# ── upstream ADR-210: choosing what to review, viewer link, Next, edit, Resummarise ────

def _doc_of(db, rid):
    from app.models.doc_store import DocStoreResult
    return db.session.get(DocStoreResult, rid).document


@needs_db
def test_flagged_batch_takes_only_review_and_withheld_newest_first_once(ctx):
    from app.repositories import doc_store_repository as repo
    ok = _enriched(ctx.db, 1)
    older = _enriched(ctx.db, 2, status='review')
    newer = _enriched(ctx.db, 3, status='withheld')
    _doc_of(ctx.db, older).doc_date = date(2026, 1, 1)
    ctx.db.session.commit()
    name, msg = review.pick_batch('flagged')
    assert name.startswith('flagged-') and not review.is_random(name)
    assert [l.result_id for l in repo.sample_labels(name)] == [newer, older]
    assert ok not in [l.result_id for l in repo.sample_labels(name)]
    assert review.pick_batch('flagged') == (None, 'No flagged summaries left to review.')


@needs_db
def test_a_flagged_summary_already_replaced_is_not_picked(ctx):
    from app.repositories import doc_store_repository as repo
    rid = _enriched(ctx.db, 1, status='review')
    res = ctx.db.session.get(__import__('app.models.doc_store', fromlist=['x']).DocStoreResult, rid)
    repo.save_edited_summary(res, dict(RESULT, summary='Invented corrected summary.'), None)
    assert review.pick_batch('flagged')[0] is None


@needs_db
def test_patient_batch_takes_every_summary_of_one_patient(ctx):
    from app.repositories import doc_store_repository as repo
    mine = [_enriched(ctx.db, 1), _enriched(ctx.db, 2, status='review')]
    other = _enriched(ctx.db, 3)
    _doc_of(ctx.db, other).patient_id = 8
    ctx.db.session.commit()
    assert review.pick_batch('patient', None)[0] is None
    name, _ = review.pick_batch('patient', 7)
    assert name.startswith('patient-')
    assert sorted(l.result_id for l in repo.sample_labels(name)) == sorted(mine)


@needs_db
def test_an_open_chosen_batch_doesnt_block_a_random_sample(ctx):
    _enriched(ctx.db, 1, status='review')
    _enriched(ctx.db, 2)
    assert review.pick_batch('flagged')[0]
    assert review.pick_batch('random')[0].startswith('review-')
    assert review.pick_batch('random')[0] is None                # the random one is still open


@needs_db
def test_view_links_the_viewer_and_a_skipped_page_has_next(ctx):
    from app.repositories import doc_store_repository as repo
    _enriched(ctx.db, 11, source='letter')
    _enriched(ctx.db, 12, source='inbox')
    name, _ = review.pick_sample(n=2)
    labs = repo.sample_labels(name)
    with ctx.app.test_request_context():
        urls = {review.view(l.id)['doc'].source: review.view(l.id)['viewer_url'] for l in labs}
    assert urls['letter'] .endswith('/viewer/letters/7?record_id=11')
    assert '/viewer/pathology/7?' in urls['inbox'] and 'report_id=12' in urls['inbox'] and 'inbox=1' in urls['inbox']
    ctx.bp['gone'].add(labs[0].result.document.bp_id)
    with ctx.app.test_request_context():
        v = review.view(labs[0].id)
    assert v['label'].skipped and v['next_id'] == labs[1].id


@needs_db
def test_editing_a_summary_makes_a_new_result_the_blocks_use(ctx):
    from app.repositories import doc_store_repository as repo
    from app.services.doc_store_enriched_blocks import LOOKUP_STATUSES
    rid = _enriched(ctx.db, 1, status='withheld', result=dict(RESULT, summary=''))
    name, _ = review.pick_sample(n=1)
    lab = repo.sample_labels(name)[0]
    with pytest.raises(review.EditRefused):
        review.edit_summary(lab.id, '   ', None)
    assert review.edit_summary(lab.id, 'Invented summary by the doctor.', None)
    doc = _doc_of(ctx.db, rid)
    cur = repo.latest_enrichments([doc.id], LOOKUP_STATUSES)[doc.id]
    assert cur.id != rid and cur.status == 'ok' and cur.edited_at and cur.edited_from_id == rid
    assert json.loads(cur.result)['summary'] == 'Invented summary by the doctor.'
    assert json.loads(cur.result)['medication_changes'] == RESULT['medication_changes']
    assert not review.edit_summary(lab.id, 'Invented summary by the doctor.', None)   # unchanged
    assert repo.label(lab.id).result_id == rid            # the marks stay on the model's result
    with ctx.app.test_request_context():
        v = review.view(lab.id)
    assert not v['in_use_same'] and v['in_use_summary'] == 'Invented summary by the doctor.'


@needs_db
def test_pages_edit_resummarise_and_pick_a_patient(ctx):
    from app.repositories import doc_store_repository as repo
    _enriched(ctx.db, 1)
    _enriched(ctx.db, 2)
    _admin(ctx.db)
    client = _client(ctx, 'invented_admin', 'invented-password-1')
    r = client.post('/setup/document-store/review/pick', data={'mode': 'patient', 'patient_id': '7'})
    assert r.status_code == 302
    name = repo.latest_sample()
    assert name.startswith('patient-')
    page = client.get(f'/setup/document-store/review?sample={name}')
    assert b'chosen, not picked at random' in page.data
    lab = repo.sample_labels(name)[0]
    page = client.get(f'/setup/document-store/review/{lab.id}')
    assert b'Open in viewer' in page.data and b'id="ri-edit"' in page.data and b'Next' in page.data
    r = client.post(f'/setup/document-store/review/{lab.id}',
                    data={'save_edit': '1', 'edit_only': '1', 'summary_text': 'Invented edited summary.'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/review/{lab.id}')
    assert repo.label(lab.id).reviewed_at is None          # an edit alone marks nothing
    page = client.get(f'/setup/document-store/review/{lab.id}')
    assert b'Summary in use now' in page.data and b'Invented edited summary.' in page.data
    r = client.post(f'/setup/document-store/review/{lab.id}/resummarise')
    assert r.status_code == 302
    assert lab.result.document.redo_requested_at is not None
    page = client.get(f'/setup/document-store/review/{lab.id}')
    assert b'Resummarise asked for' in page.data
