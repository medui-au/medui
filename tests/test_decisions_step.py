"""The Decisions step, doctor's default targets and the one-page plan (ADR-224). Invented data only.

The first part needs no database. The second runs only with MEDUI_TEST_DATABASE_URL (see
test_patient_targets.py, whose fixture it uses).
"""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import decision_layouts as layouts
from app.services import decision_page_seed as seed
from app.services import decision_page_service as pages
from tests.test_patient_targets import PID, _client, _measure, _option, ctx, needs_db  # noqa: F401

CONDS = [{'key': 'ht', 'label': 'Hypertension'}]


def _reply(**kw):
    base = {'other_agreed': [], 'gp_to_check': [],
            'conditions': [{'key': 'ht', 'goal': 'You want to walk the dog daily.', 'you': ['Bring your book.'], 'team': []}]}
    return layouts.parse_plan('```json\n' + json.dumps({**base, **kw}) + '\n```')


def _bad(plan, given='[AGREED]\nWalk the dog daily. Bring the book.\n[/AGREED]', services=('Podiatrist',), medicines=()):
    return {c['key'] for c in layouts.plan_checks(plan, CONDS, list(services), given, list(medicines)) if not c['ok']}


# ── No database ───────────────────────────────────────────────────────────────

def test_the_seeded_page_design_is_sound():
    assert pages.check_definition(seed.PAGE) == []
    assert pages.check_definition({'parts': [{'id': 'x', 'type': 'text', 'label': 'X'}]}) == ['A page has exactly one affirmation.']
    assert pages.check_definition({}) and pages.check_definition(None)


def test_only_the_conditions_and_the_doctors_own_words_go_to_the_ai():
    tags = {p['id']: p.get('ai_tag') for p in seed.PAGE['parts']}
    assert {k for k, v in tags.items() if v} == {'conditions', 'concerns'}


def test_a_clean_reply_passes_every_check():
    assert _bad(_reply()) == set()


@pytest.mark.parametrize('key, change', [
    ('used', {'conditions': []}),
    ('conditions', {'conditions': [{'key': 'ht', 'goal': 'Walk.'}, {'key': 'gout'}]}),
    ('referrals', {'other_agreed': ['See the podiatrist.']}),
    ('numbers', {'other_agreed': ['Walk for 45 minutes.']}),
    ('judgement', {'other_agreed': ['Your blood pressure is stable.']}),
    ('consent', {'other_agreed': ['You consent to this plan.']}),
    ('consent', {'other_agreed': ['You agreed to walk.']}),
])
def test_checks_find_what_the_ai_added(key, change):
    assert key in _bad(_reply(**change))


def test_a_medicine_the_ai_was_not_given_is_found():
    plan = _reply(other_agreed=['Keep taking your atorvastatin.'])
    assert 'medicines' in _bad(plan, medicines=['Atorvastatin 20 mg tablet'])
    assert 'medicines' not in _bad(plan, given='takes atorvastatin', medicines=['Atorvastatin 20 mg tablet'])


def test_a_dropped_sentence_is_found():
    typed = '[AGREED]\nWalk the dog daily. Bring the book. Worried about needing insulin.\n[/AGREED]'
    bad = [c for c in layouts.plan_checks(_reply(), CONDS, [], typed, []) if not c['ok']]
    assert [c['key'] for c in bad] == ['used'] and 'insulin' in bad[0]['details'][0] and len(bad[0]['details']) == 1
    assert 'used' not in _bad(_reply(gp_to_check=['Worried about needing insulin?']), given=typed)


def test_recorded_alcohol_reads_plainly():
    assert layouts._drinks('6 (over 3 days)') == '6 standard drinks a week, over 3 days'
    assert layouts._drinks('2 (over 1 days)') == '2 standard drinks a week, over 1 day'
    assert layouts._drinks('Non Drinker') == 'Non Drinker'


def test_an_unreadable_reply_is_refused():
    assert layouts.parse_plan('Sorry, I cannot do that.') is None
    assert layouts.parse_plan('{"conditions": "none"}') is None


def test_weekends_are_not_counted_in_the_48_hours():
    at = lambda d, h: datetime(2026, 12, d, h, tzinfo=timezone.utc)                 # noqa: E731
    assert pages._back_weekdays(at(10, 9), 48) == at(8, 9)                          # Thursday → Tuesday
    assert pages._back_weekdays(at(14, 9), 48) == at(10, 9)                         # Monday → Thursday
    assert pages._back_weekdays(at(13, 9), 48) == at(10, 0)                         # Sunday: all of Thursday and Friday


def test_the_step_must_come_first():
    step = lambda n: SimpleNamespace(node_type=n, config_json='{"page_key": "k"}')   # noqa: E731
    assert pages.step_page_key(SimpleNamespace(steps=[step('decisions'), step('inference')])) == 'k'
    assert pages.step_page_key(SimpleNamespace(steps=[step('inference')])) is None
    with pytest.raises(pages.DecisionError):
        pages.step_page_key(SimpleNamespace(steps=[step('data_assembly'), step('decisions')]))


# ── Database ──────────────────────────────────────────────────────────────────

FLAGS = {'isDiabetes': 1, 'isCKDRecorded': 0}


@pytest.fixture
def flow(ctx, monkeypatch):  # noqa: F811
    from app.commands.decisions import seed_gpccmp
    from app.models.pipeline import Pipeline, PipelineStatus
    from app.services.clinical_service import ClinicalService
    monkeypatch.setattr(ClinicalService, 'get_disease_profile', staticmethod(lambda pid, **kw: dict(FLAGS)))
    monkeypatch.setattr(pages, '_facts', lambda pid: {'age': 61, 'sex': 'F'})
    ctx.app.config['AI_ENABLED'] = True      # off by default in this edition
    pl = ctx.db.session.get(Pipeline, seed_gpccmp()['pipeline_id'])
    pl.status = PipelineStatus.active
    ctx.db.session.commit()
    assert seed_gpccmp()['made'] == []                                              # new rows only, once
    ctx.pl, ctx.url = pl, f'/decisions/patient/{PID}/workflow/{pl.id}'
    return ctx


def first_choice(r):
    """What a doctor who agrees would choose: the first target listed for this record (nothing is chosen for them)."""
    return r['default'] or next(w['choice'] for w in r['whys'] if w['offered'])


def _form(flow, user, **over):
    """The page as first offered, with a target chosen in each row, posted back."""
    from werkzeug.datastructures import MultiDict
    rec = pages.open_record(flow.pl, PID, user)
    page = pages.build(rec, user, FLAGS)
    d = MultiDict({'record': rec.id, 'affirmed': '1', 'affirmation_basis': 'patient', 'concerns': 'Wants to keep gardening.'})
    for p in page['parts']:
        if p['type'] == 'ticks':
            d.setlist(p['id'], [i['key'] for i in p['items'] if i['ticked']])
        elif p['type'] == 'choice':
            d[p['id']] = p['value']
        elif p['type'] == 'targets':
            for r in p['rows']:
                d[f"t_{r['id']}"], d[f"ts_{r['id']}"] = first_choice(r), 'discuss'
                d[f"tc_{r['id']}"] = str(r['current'].id) if r['current'] else ''
    for k, v in over.items():
        d[k] = v
    return rec, d


@needs_db
def test_nothing_runs_until_the_page_is_affirmed(flow, monkeypatch):
    from app.models.decisions import DecisionRecord
    from app.services.pipeline.engine import PipelineEngine
    started = []
    monkeypatch.setattr(PipelineEngine, 'run', staticmethod(lambda **kw: started.append(kw) or 'run-1'))
    c = _client(flow, flow.doc)
    body = {'pipeline_id': flow.pl.id, 'patient_id': PID, 'input': {'user_prompt': 'x', 'search': {}}}
    r = c.post('/pipeline/run/start', json=body)
    assert r.json == {'decisions_url': flow.url} and not started
    assert c.get(flow.url).status_code == 200 and not started
    rec, d = _form(flow, flow.doc)
    r = c.post(flow.url, data=d | {'action': 'affirm'})
    assert f'decision={rec.id}' in r.headers['Location']
    assert flow.db.session.get(DecisionRecord, rec.id).status == 'affirmed'
    r = c.post('/pipeline/run/start', json={**body, 'decision_record_id': rec.id})
    assert r.json['run_id'] == 'run-1'
    assert started[0]['decision_record_id'] == rec.id and started[0]['input_data'] == {}  # nothing typed elsewhere goes in
    assert c.post('/pipeline/run/start', json={**body, 'patient_id': PID + 1, 'decision_record_id': rec.id}).status_code == 409


@needs_db
def test_only_a_doctor_can_open_or_affirm(flow):
    assert _client(flow, flow.nurse).get(flow.url).status_code == 403
    rec, d = _form(flow, flow.doc)
    r = _client(flow, flow.admin).post(flow.url, data=d | {'action': 'affirm'})      # another user's page
    flow.db.session.refresh(rec)
    assert 'decision=' not in r.headers['Location'] and rec.status == 'open'


@needs_db
def test_affirming_stores_the_targets_the_sentence_and_the_date_together(flow):
    from app.services import patient_target_service as targets
    rec, d = _form(flow, flow.doc, affirmation_basis='both')
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    cur = targets.current_targets(PID)
    assert cur and all(t.decision_record_id == rec.id for t in cur.values())
    assert rec.statement.startswith("I affirm these as this patient's mutually agreed targets") and 'their carer' in rec.statement
    assert 'Not yet agreed, to be discussed at this visit:' in rec.statement and rec.affirmed_at and rec.affirmed_by_id == flow.doc.id
    with pytest.raises(pages.DecisionError):                                        # locked
        pages.affirm(rec.id, flow.doc, FLAGS, d)
    # The next page shows them standing; affirming again stores no new targets.
    ids = {t.id for t in cur.values()}
    rec2, d2 = _form(flow, flow.doc)
    pages.affirm(rec2.id, flow.doc, FLAGS, d2)
    assert {t.id for t in targets.current_targets(PID).values()} == ids
    assert all(t['status'] == 'standing' for t in pages.part_value(rec2, 'targets'))


@needs_db
def test_one_bad_line_stores_nothing_and_keeps_what_was_typed(flow):
    from app.services import patient_target_service as targets
    bp = _measure('bp').id
    rec, d = _form(flow, flow.doc, **{f't_{bp}': 'ind', f'tv_{bp}': ''})
    with pytest.raises(pages.DecisionError, match='type the target'):
        pages.affirm(rec.id, flow.doc, FLAGS, d)
    flow.db.session.refresh(rec)
    assert rec.status == 'open' and not targets.current_targets(PID)
    assert pages.completed(rec)['answers']['concerns'] == 'Wants to keep gardening.'


@needs_db
def test_a_target_changed_since_the_page_opened_stops_the_affirmation(flow):
    from app.services import patient_target_service as targets
    rec, d = _form(flow, flow.doc)
    targets.confirm(PID, flow.admin, [{'measure_id': _measure('bp').id, 'value_text': '< 120/80 mmHg'}], FLAGS)
    with pytest.raises(pages.DecisionError, match='changed elsewhere'):
        pages.affirm(rec.id, flow.doc, FLAGS, d)


@needs_db
def test_two_practice_targets_leave_the_choice_to_the_doctor(flow):
    both = {'isDiabetes': 1, 'isIHD': 1}
    row = next(r for r in pages.target_rows(PID, flow.doc, both) if r['id'] == _measure('ldl').id)
    assert row['default'] == '' and 'choose' in row['flag']


@needs_db
def test_the_cascade_practice_then_doctor_then_patient(flow):
    from app.services import doctor_target_service as mine
    from app.services import patient_target_service as targets
    bp, code = _measure('bp').id, 'bp_high_risk'
    row = lambda user: next(r for r in pages.target_rows(PID, user, FLAGS) if r['id'] == bp)   # noqa: E731
    assert row(flow.doc)['layer'] == 'practice target'
    with pytest.raises(mine.DoctorTargetError):
        mine.save(flow.doc, bp, code, '< 125/75 mmHg', '')                          # needs a reason
    own = mine.save(flow.doc, bp, code, '< 125/75 mmHg', 'My usual')
    assert row(flow.doc)['default'] == f'd{own.id}' and row(flow.doc)['layer'].startswith('your default, set by you')
    assert row(flow.admin)['layer'] == 'practice target'                            # nobody else's
    rec, d = _form(flow, flow.doc)
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    cur = targets.current_targets(PID)[bp]
    assert cur.value_text == '< 125/75 mmHg' and cur.basis.value == 'doctor_default'
    # A new default only flags this doctor's line; the patient's target stands, and others see no flag.
    mine.save(flow.doc, bp, code, '< 120/70 mmHg', 'Changed')
    assert 'default is now' in row(flow.doc)['flag'] and row(flow.doc)['default'] == 'cur'
    assert row(flow.admin)['flag'] == ''
    assert targets.current_targets(PID)[bp].value_text == '< 125/75 mmHg'
    c = _client(flow, flow.doc)
    assert '&lt; 120/70 mmHg' in c.get('/gpccmp/my-targets').text
    c.post('/gpccmp/my-targets', data={'measure': bp, 'option': code, 'action': 'clear'})
    assert mine.current(flow.doc.id) == {}
    assert _client(flow, flow.nurse).get('/gpccmp/my-targets').status_code == 403


@needs_db
def test_the_ai_text_carries_no_target_reason_or_affirmation(flow):
    bp = _measure('bp').id
    rec, d = _form(flow, flow.doc, **{f't_{bp}': 'ind', f'tv_{bp}': '< 127/77 mmHg', f'tr_{bp}': 'frailty concerns',
                                      'concerns': 'Wants {{data.blocks}} left alone.'})
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    text = pages.ai_text(rec)
    assert '[CONDITIONS]' in text and 'Wants' in text and '{{' not in text
    for hidden in ('127/77', 'frailty', 'affirm', 'Dr A', 'Vaccin', 'HbA1c', 'Optometrist'):
        assert hidden not in text


@needs_db
def test_actions_of_a_condition_left_out_are_not_kept(flow):
    rec, d = _form(flow, flow.doc)
    keep = d.getlist('conditions')[0]
    d.setlist('conditions', [keep])
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    assert {a['group'] for a in pages.part_value(rec, 'actions')} <= {keep}
    # It is coded but was left out, so the next plan offers it unticked.
    rec2, _ = _form(flow, flow.doc)
    chips = next(p for p in pages.build(rec2, flow.doc, FLAGS)['parts'] if p['id'] == 'conditions')['items']
    assert [i['key'] for i in chips if i['ticked']] == [keep]
    assert any(i['note'] == 'left out of the last plan' for i in chips)


@needs_db
def test_a_run_refuses_a_record_that_is_old_or_another_doctors(flow):
    rec, d = _form(flow, flow.doc)
    with pytest.raises(pages.DecisionError, match='not been affirmed'):
        pages.check_for_run(rec.id, flow.pl, PID, flow.doc.id)
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    assert pages.check_for_run(rec.id, flow.pl, PID, flow.doc.id).id == rec.id
    with pytest.raises(pages.DecisionError, match='another doctor'):
        pages.check_for_run(rec.id, flow.pl, PID, flow.admin.id)
    rec.affirmed_at = pages._now() - timedelta(hours=25)
    flow.db.session.commit()
    with pytest.raises(pages.DecisionError, match='more than a day'):
        pages.check_for_run(rec.id, flow.pl, PID, flow.doc.id)


@needs_db
def test_the_layout_prints_the_targets_exactly_as_affirmed(flow, monkeypatch):
    monkeypatch.setattr(layouts, '_medicines', lambda pid: [{'name': 'Exampline 10 mg', 'dose': '1 daily'}])
    result = lambda k, n, v: {'key': k, 'name': n, 'value': v, 'date': '03/10/2026', 'range': '1-2', 'flag': 'H'}   # noqa: E731
    monkeypatch.setattr(layouts, '_results', lambda pid: [result('ldl_c', 'LDL', '1.9 mmol/L'), result('tc', 'Total', '4.1 mmol/L')])
    bp = _measure('bp').id
    rec, d = _form(flow, flow.doc, **{f't_{bp}': 'ind', f'tv_{bp}': '< 127/77 mmHg', f'ts_{bp}': 'discussed'})
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    conds = pages.part_value(rec, 'conditions')
    reply = {'other_agreed': [], 'gp_to_check': [],
             'conditions': [{'key': conds[0]['key'], 'goal': 'You want to keep gardening.', 'you': [], 'team': []},
                            {'key': 'invented', 'goal': 'Something else.', 'you': [], 'team': []}]}
    text, checks = layouts.gpccmp_plan(rec, json.dumps(reply))
    assert 'You want to keep gardening.' in text and 'AI was used' in text
    # The practice's lines are printed word for word, whatever the AI returned.
    flat = ' '.join(text.replace('- ', ' ').split())
    std = [a['label'] for a in pages.part_value(rec, 'actions') if a['kind'] != 'service']
    assert std and all(' '.join(a.split()) in flat for a in std)
    # One table for targets and their latest result, without range or flag; the rest keep theirs.
    assert '| < 2.0 mmol/L (to discuss at this visit) | 1.9 mmol/L | 03/10/2026 |' in text
    assert '| Total | 4.1 mmol/L | 03/10/2026 | 1-2 | H |' in text and '| LDL |' not in text
    assert '| < 127/77 mmHg |' in text and '(to discuss at this visit)' in text and 'Exampline' in text
    assert 'Something else' not in text
    assert layouts.CLOSING in text and '____' not in text and 'yes / no' not in text      # nothing to sign on the plan
    assert not next(c for c in checks if c['key'] == 'conditions')['ok']
    assert 'The other targets are mutually agreed, and were affirmed by Dr A on' in text
    rec.statement = "I affirm these as this patient's targets."            # an earlier sentence
    assert 'mutually agreed' not in layouts.gpccmp_plan(rec, json.dumps(reply))[0]
    with pytest.raises(ValueError):
        layouts.gpccmp_plan(rec, 'not a plan')


def test_a_practice_line_repeated_word_for_word_is_printed_once():
    printed = {}
    assert layouts._once(['Check A.', 'Check B.'], 'First', printed) == ['Check A.', 'Check B.']
    assert layouts._once(['Check  A.', 'Check A. Then C.'], 'Second', printed) == \
        ['Check A. Then C.', 'Some checks listed under "First" also apply here.']
    assert layouts._once(['Check B.', 'Check A. Then C.'], 'Third', printed) == \
        ['Some checks listed under "First" and "Second" also apply here.']


@needs_db
def test_with_nothing_typed_no_ai_wording_is_printed(flow, monkeypatch):
    monkeypatch.setattr(layouts, '_medicines', lambda pid: [])
    monkeypatch.setattr(layouts, '_results', lambda pid: [])
    rec, d = _form(flow, flow.doc, concerns='')
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    text, checks = layouts.gpccmp_plan(rec, '{"conditions": [], "other_agreed": ["Invented advice."]}')
    assert 'Invented advice' not in text and 'AI was used' not in text and checks == []
    assert layouts.gpccmp_plan(rec, 'unreadable')[0] == text


@needs_db
def test_the_scribe_hears_a_plan_was_prepared_but_no_target(flow):
    assert pages.prepared_for_visit(PID, flow.doc.id) is None
    rec, d = _form(flow, flow.doc)
    assert pages.prepared_for_visit(PID, flow.doc.id) is None                        # opened isn't prepared
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    out = pages.prepared_for_visit(PID, flow.doc.id)
    assert out['Plans'][0]['Affirmed by'] == 'the doctor in this consultation'
    assert 'Blood pressure' in out['Plans'][0]['Targets marked to discuss at this visit']
    assert '130/80' not in json.dumps(out) and 'Dr A' not in json.dumps(out)
    assert 'at this practice' in pages.prepared_for_visit(PID, flow.admin.id)['Plans'][0]['Affirmed by']
    assert pages.prepared_for_visit(PID + 1, flow.doc.id) is None
    rec.affirmed_at = pages._now() - timedelta(days=5)
    flow.db.session.commit()
    assert pages.prepared_for_visit(PID, flow.doc.id) is None


@needs_db
def test_every_other_way_of_starting_the_workflow_fails_before_the_ai(flow):
    """The engine itself refuses: the step runs first and needs the affirmed record."""
    from app.services.pipeline.context import WorkflowContext
    from app.services.pipeline.nodes.decisions import DecisionsNode
    ctx_ = WorkflowContext(run_id='t', patient_id=PID, input={'user_prompt': 'x'})
    ctx_.metadata.update(pipeline_id=flow.pl.id, user_id=flow.doc.id, decision_record_id=None)
    with pytest.raises(pages.DecisionError):
        DecisionsNode().execute(ctx_, {})


# ── Vaccines (ADR-231) ────────────────────────────────────────────────────────

def _eligibility(age, doses=None, codes=(), atsi=False, lists=(frozenset(), frozenset())):
    """The real rules, on invented doses: {vaccine: [(days ago, brand)]}."""
    from datetime import date, timedelta
    from app.services import vaccine_eligibility_service as nip
    today = date.today()
    d = {v: [{'date': today - timedelta(days=n), 'sequence': 1, 'brand_name': b, 'generic_name': ''} for n, b in x]
         for v, x in (doses or {}).items()}
    text = {c: f'Invented condition {c}' for c in codes}
    e, p = lists
    return [nip._eval_influenza(age, atsi, today, d.get('flu', [])),
            nip._eval_covid(age, atsi, set(codes), text, e, p, today, d.get('covid', [])),
            nip._eval_pneumococcal(age, atsi, set(codes), text, e, p, today, d.get('pneumo', [])),
            nip._eval_zoster(age, atsi, set(codes), text, e, p, today, d.get('zoster', [])),
            nip._eval_rsv(age, atsi, set(codes), e | p, today, d.get('rsv', []))]


def test_vaccine_lines_follow_the_eligibility_results():
    from app.services.vaccine_plan_lines import lines
    offer, recorded = lines(_eligibility(76))
    assert [i['key'] for i in offer] == ['nip.influenza', 'nip.covid_19', 'nip.pneumococcal', 'nip.varicella_zoster', 'nip.rsv']
    assert not recorded and not any(i['ticked'] for i in offer) and all('None in our records.' in i['label'] for i in offer)
    assert 'every 6 months' in offer[1]['label'] and 'one dose a year' in lines(_eligibility(66))[0][1]['label']
    assert lines(_eligibility(40)) == ([], [])
    second = next(i for i in lines(_eligibility(66, {'zoster': [(90, 'Shingrix')]}))[0] if 'Shingles' in i['label'])
    assert 'the second of two doses' in second['label'] and 'Last dose in our records: ' in second['label']


def test_a_single_dose_vaccine_is_not_offered_again():
    """RSV and Capvaxive are one dose so far, however long ago; an older pneumococcal vaccine is not Capvaxive."""
    from app.services.vaccine_plan_lines import lines
    keys = lambda **d: [i['key'] for i in lines(_eligibility(80, d))[0]]      # noqa: E731
    assert 'nip.rsv' not in keys(rsv=[(900, 'Arexvy')]) and 'nip.pneumococcal' not in keys(pneumo=[(500, 'Capvaxive')])
    assert 'nip.pneumococcal' in keys(pneumo=[(500, 'Prevenar 13')])
    assert 'nip.pneumococcal' not in keys(pneumo=[(400, 'Prevenar 13'), (900, 'Capvaxive')])      # any Capvaxive, not only the last dose
    rows = {r['vaccine']: r for r in _eligibility(80, {'rsv': [(900, 'Arexvy')], 'pneumo': [(500, 'Capvaxive')]})}
    assert not rows['RSV']['dose_due_now'] and not rows['Pneumococcal']['dose_due_now']      # the patient page's line too
    assert 'of the newer vaccine' in str(lines(_eligibility(80, {'pneumo': [(500, 'Prevenar 13')]}))[0])
    assert any('RSV' in r for r in lines(_eligibility(80, {'rsv': [(900, 'Arexvy')]}))[1])


def test_possible_eligibility_is_never_stated_as_funded():
    from app.services.vaccine_plan_lines import lines
    offer, _ = lines(_eligibility(40, codes=[1], lists=(frozenset(), frozenset({1}))))
    assert offer and all('May be government-funded' in i['label'] and 'Government-funded for you' not in i['label'] for i in offer)
    assert all('Invented condition' not in i['label'] and 'Invented condition' in i['note'] for i in offer)      # reason for the doctor only


@needs_db
def test_ticked_vaccines_are_printed_and_not_sent_to_the_ai(flow, monkeypatch):
    from app.services.patient_json_service import PatientJsonService
    monkeypatch.setattr(PatientJsonService, 'get_atomic_block', lambda self, k, pid, *a, **kw: _eligibility(76))
    monkeypatch.setattr(layouts, '_medicines', lambda pid: [])
    monkeypatch.setattr(layouts, '_results', lambda pid: [])
    html = _client(flow, flow.doc).get(flow.url).get_data(as_text=True)
    assert 'value="nip.rsv"' in html and 'Immunisation Register' in html and 'could not be read from the record' not in html
    rec, d = _form(flow, flow.doc)
    assert not [k for k in d.getlist('prevention') if k.startswith('nip.')]
    d.setlist('prevention', ['nip.influenza'])
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    plan, _ = layouts.gpccmp_plan(rec, json.dumps({'conditions': []}))
    assert 'Flu (influenza) vaccine: one dose each year' in plan and 'RSV' not in plan
    assert 'Vaccines: National Immunisation Program schedule' in plan
    assert 'vaccine' not in pages.ai_text(rec).lower()


@needs_db
def test_an_unreadable_record_is_said_and_never_drops_a_ticked_vaccine(flow, monkeypatch):
    from app.services.patient_json_service import PatientJsonService

    def down(self, *a, **kw):
        raise ConnectionError('invented')
    monkeypatch.setattr(PatientJsonService, 'get_atomic_block', down)
    html = _client(flow, flow.doc).get(flow.url).get_data(as_text=True)
    assert 'Vaccine eligibility could not be read' in html and 'None to offer' not in html
    rec, d = _form(flow, flow.doc)
    d.setlist('prevention', ['nip.influenza'])
    with pytest.raises(pages.DecisionError, match='Vaccine eligibility could not be read'):
        pages.affirm(rec.id, flow.doc, FLAGS, d)
    flow.db.session.refresh(rec)
    assert rec.status == 'open' and 'keep gardening' in rec.completed_json      # nothing typed is lost
    d.setlist('prevention', [])
    assert pages.affirm(rec.id, flow.doc, FLAGS, d).status == 'affirmed'
