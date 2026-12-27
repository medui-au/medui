"""Why a target is offered or stands (ADR-283). Invented data only."""
from types import SimpleNamespace

import pytest

from app.services import decision_page_service as pages
from app.services import target_why as why
from tests.test_decisions_step import FLAGS, _form, first_choice, flow  # noqa: F401
from tests.test_patient_targets import PID, _client, _measure, ctx, needs_db  # noqa: F401

LDL = {'any': ['isDiabetes', 'isHT'], 'none': ['isIHD', 'isCVA']}


@pytest.mark.parametrize('rule, flags, text', [
    (LDL, {'isDiabetes': 1, 'isHT': 0, 'isIHD': 0, 'isCVA': 0}, 'found: diabetes coded; none of what it excludes found'),
    (LDL, {'isDiabetes': 1, 'isHT': 0, 'isIHD': 1, 'isCVA': 0},
     'found: diabetes coded; found, so the rule leaves this patient out: IHD coded'),
    (LDL, {'isDiabetes': 0, 'isHT': 0, 'isIHD': 0, 'isCVA': 0}, 'none of these found; none of what it excludes found'),
    (LDL, {}, 'not known: diabetes, hypertension, IHD, stroke/TIA coded'),                    # BP couldn't be read
    ({'all': ['isBMI25plus'], 'none': ['isAge70plus']}, {'isBMI25plus': 1},
     'found: BMI 25 or over; not known: aged 70 or over'),
    ({'always': True}, {'isIHD': 1}, ''), (None, {}, ''),
])
def test_the_record_is_told_as_found_not_found_or_not_known(rule, flags, text):
    assert why.record_text(rule, flags) == text


def test_the_working_behind_a_weight_can_be_checked():
    o = SimpleNamespace(label='{weight_bmi25} kg or less')
    ht = {'value': '1.74', 'date': '2026-06-19'}
    assert why.working(o, {'weight_bmi25': '76'}, ht) == '25 × 1.74 m × 1.74 m = 76 kg; height 1.74 m, recorded 2026-06-19'
    assert 'about 1.74 m' in why.working(o, {'weight_bmi25': '77'}, ht)          # the shown height is rounded: no false sum
    assert 'no record' in why.working(o, {}, {})
    assert why.working(SimpleNamespace(label='< 2.0 mmol/L'), {}, {}) == ''


def _row(user, flags, key='bp'):
    return next(r for r in pages.target_rows(PID, user, flags) if r['id'] == _measure(key).id)


def _why(row, choice):
    return next(w for w in row['whys'] if w['choice'] == choice)


@needs_db
def test_every_choice_has_its_reason_and_an_uncited_one_says_so(flow):
    from app.extensions import db
    from app.services import protocol_service as ps
    for r in pages.target_rows(PID, flow.doc, FLAGS):
        assert {w['choice'] for w in r['whys']} == {c['choice'] for c in r['choices']} - {'none'}, r['label']
    row = _row(flow.doc, FLAGS)
    w = _why(row, first_choice(row))
    assert row['default'] == '' and w['offered'] and w['rule'].startswith('any of') and 'diabetes coded' in w['record'] and w['sources'] and not w['uncited']
    opt = next(o for o in ps.live_version().options if f'o{o.id}' == first_choice(row))
    for c in list(opt.citations):
        db.session.delete(c)
    db.session.flush()
    db.session.expire(opt)
    w = _why(_row(flow.doc, FLAGS), first_choice(row))
    assert w['uncited'] and w['sources'] == []
    db.session.rollback()


@needs_db
def test_the_reason_stays_once_a_target_is_set(flow):
    rec, d = _form(flow, flow.doc)
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    row = _row(flow.doc, FLAGS)
    w = _why(row, 'cur')
    assert row['default'] == 'cur' and w['rule'].startswith('any of') and w['sources'] and w['from'].startswith('Practice protocol v')


@needs_db
def test_a_doctors_own_target_is_never_given_the_practices_authority(flow):
    from app.services import doctor_target_service as mine
    from app.services import patient_target_service as targets
    bp = _measure('bp').id
    own = mine.save(flow.doc, bp, 'bp_high_risk', '< 125/75 mmHg', 'My usual')
    w = _why(_row(flow.doc, FLAGS), f'd{own.id}')
    assert w['how'].startswith('Your own default') and w['reason'] == 'My usual'
    targets.confirm(PID, flow.doc, [{'measure_id': bp, 'option_id': None, 'value_text': '< 150/90 mmHg', 'reason': 'Falls'}], FLAGS)
    w = _why(_row(flow.doc, FLAGS), 'cur')
    assert 'not by a practice rule' in w['how'] and not w['from'] and not w.get('sources') and w['reason'] == 'Falls'


@needs_db
def test_the_page_shows_it_and_the_ai_is_not_sent_it(flow):
    page = _client(flow, flow.doc).get(flow.url).text
    assert page.count('<details class="dp-why"') == page.count('<tr data-target') > 0 and 'In this record now, found: diabetes coded' in page
    rec, d = _form(flow, flow.doc)
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    assert 'whys' not in str(pages.completed(rec)) and 'Practice protocol v' not in str(pages.completed(rec))      # what the run reads


@needs_db
def test_nothing_is_chosen_for_the_doctor_and_the_plan_waits(flow):
    """ADR-284: listed beside the coded condition, never chosen; an untouched page can't be affirmed."""
    rows = [r for r in pages.target_rows(PID, flow.doc, FLAGS) if r['shown']]
    assert rows and all(r['default'] == '' for r in rows)
    assert all(g[0] == 'For what is recorded' for r in rows for g in r['groups'][:1])
    rec, d = _form(flow, flow.doc, **{f"t_{rows[0]['id']}": ''})
    with pytest.raises(pages.DecisionError, match='choose a target'):
        pages.affirm(rec.id, flow.doc, FLAGS, d)
    page = _client(flow, flow.doc).get(flow.url).text
    assert 'You choose each one:' in page and '>Choose…</option>' in page


@needs_db
def test_the_chain_from_practice_to_doctor_to_patient_is_kept(flow):
    """ADR-285: the practice approves, the doctor affirms once, the doctor confirms for the patient; each on record."""
    from app.services import doctor_target_service as mine
    from app.services import patient_target_service as targets
    bp = _measure('bp').id
    assert _row(flow.doc, FLAGS)['default'] == ''                                        # no standing choice: nothing filled in
    held = mine.save(flow.doc, bp, 'bp_high_risk', next(r['option'].label for r in mine.rows(flow.doc) if r['option'].code == 'bp_high_risk'), '')
    row = _row(flow.doc, FLAGS)
    assert held.affirms and row['default'].startswith('o') and row['layer'].startswith('practice target, affirmed by you')
    assert _row(flow.admin, FLAGS)['default'] == ''                                      # one doctor's choice is not another's
    chain = _why(row, row['default'])['chain']
    assert chain[0].startswith('Practice: protocol v') and "affirmed the practice's target" in chain[1] and chain[2].startswith('This patient: yours to confirm')
    assert targets.current_targets(PID) == {}                                            # filled in is not set
    rec, d = _form(flow, flow.doc)
    pages.affirm(rec.id, flow.doc, FLAGS, d)
    cur = targets.current_targets(PID)
    assert cur[bp].doctor_target_id == held.id and cur[bp].protocol_version.approved_by_id and cur[bp].decision_record_id == rec.id
    assert cur[_measure('ldl').id].doctor_target_id is None                              # chosen on the day
    chain = _why(_row(flow.doc, FLAGS), 'cur')['chain']
    assert len(chain) == 3 and chain[2].startswith('This patient: affirmed by')


@needs_db
@pytest.mark.parametrize('change', ['label', 'rule', 'nothing'])
def test_a_standing_choice_lapses_when_the_practice_changes_what_was_chosen(flow, change):
    from datetime import date, timedelta
    from app.services import doctor_target_service as mine
    from app.services import protocol_service as ps
    assert mine.affirm_all(flow.doc, ps.live_version().id) > 3 and mine.affirm_all(flow.doc, None) == 0
    old = ps.live_version().id
    draft = ps.start_draft(flow.admin)
    o = next(o for o in draft.options if o.code == 'bp_high_risk')
    if change == 'label':
        o.label = '< 135/85 mmHg'
    elif change == 'rule':
        o.default_rule = {'any': ['isDiabetes', 'isAF']}
    flow.db.session.commit()
    ps.approve(flow.admin, date.today() + timedelta(days=365))
    row = _row(flow.doc, FLAGS)
    assert bool(row['default']) == (change == 'nothing') and ('has changed' in row['flag']) == (change != 'nothing')
    with pytest.raises(mine.DoctorTargetError, match='has changed'):
        mine.affirm_all(flow.doc, old)                                                   # read from the older version
    assert mine.affirm_all(flow.doc, ps.live_version().id) == (change != 'nothing') and _row(flow.doc, FLAGS)['default']


@needs_db
def test_affirming_all_never_replaces_the_doctors_own_and_two_that_fit_are_still_a_choice(flow):
    from app.services import doctor_target_service as mine
    own = mine.save(flow.doc, _measure('bp').id, 'bp_high_risk', '< 125/75 mmHg', 'My usual')
    c = _client(flow, flow.doc)
    page = c.get('/gpccmp/my-targets').text
    assert 'Not chosen: you choose for each patient' in page and 'Rule and source' in page and 'not chosen yet' in page
    assert c.post('/gpccmp/my-targets', data={'action': 'affirm_all'}).status_code == 302
    assert _row(flow.doc, FLAGS)['default'] == f'd{own.id}'
    assert 'Practice target affirmed' in c.get('/gpccmp/my-targets').text
    both = _row(flow.doc, {'isDiabetes': 1, 'isIHD': 1}, 'ldl')
    assert both['default'] == '' and 'choose one' in both['flag']
