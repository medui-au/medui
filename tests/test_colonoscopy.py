"""The colonoscopy program (ADR-262). Invented wordings only."""
from datetime import date, datetime

import pytest

from app.services import colonoscopy as c
from app.services.condition_codes import _defaults
from tests.test_patient_targets import ctx, needs_db  # noqa: F401

T, TODAY = _defaults(), date(2026, 12, 23)


def rem(due, text='Colonoscopy'):
    return {'REASONTEXT': text, 'REMINDERDUE': due}


def item(text, code=0, year=None, provisional=0):
    return {'ITEMTEXT': text, 'ITEMCODE': code, 'YEAR': year, 'PROVISIONAL': provisional}


def assess(reminders=(), history=(), family=()):
    return c.assess(list(reminders), list(history), list(family), T, TODAY)


@pytest.mark.parametrize('due,status,overdue', [
    (date(2030, 1, 1), 'program', False), (TODAY, 'program', False), (date(2026, 12, 22), 'program', True),
    (date(2025, 12, 23), 'program', True), (date(2025, 12, 22), 'lapsed', False)])
def test_the_window_is_one_year_back_and_any_time_ahead(due, status, overdue):
    got = assess([rem(datetime(due.year, due.month, due.day))])
    assert (got['status'], got['overdue'], got['due']) == (status, overdue, due)


def test_the_next_reminder_ahead_wins_over_old_ones():
    got = assess([rem(date(2020, 1, 1)), rem(date(2031, 5, 1)), rem(date(2028, 3, 1))])
    assert (got['status'], got['due']) == ('program', date(2028, 3, 1))


def test_only_colonoscopy_reminders_count():
    for text in ('Gastroscopy', 'FOBT', 'Colposcopy', 'Bowel screening kit', 'Colonoscopy declined', 'Colonoscopy not required'):
        assert assess([rem(date(2027, 1, 1), text)])['status'] == 'none', text
    for text in ('COLONOSCOPY', 'Gastroscopy + colonoscopy', 'Colonscopy due', 'repeat colonoscopy 5 years'):
        assert assess([rem(date(2027, 1, 1), text)])['status'] == 'program', text


@pytest.mark.parametrize('text,want', [
    ('Bowel cancer', 'cancer'), ('Bowel ca', 'cancer'), ('Adenocarcinoma of the sigmoid colon', 'cancer'),
    ('Hemicolectomy for ca caecum', 'cancer'), ('Colonic polyp(s)', 'polyps'), ('Gastric and colonic polyps', 'polyps'),
    ('Tubular adenoma, rectum', 'polyps'), ('Lynch syndrome', 'genetic'), ('Familial adenomatous polyposis', 'genetic'),
    ("Crohn's disease", 'ibd'), ('Mother - bowel cancer', 'family'), ('Brother had colon ca', 'family')])
def test_uncoded_wording(text, want):
    assert c.history_reasons([item(text)], T) == {want}


@pytest.mark.parametrize('text', [
    'Family history colon cancer', 'FH colon cancer', 'Family history colonic polyps', 'Mother - colonic polyps', 'Aunt bowel cancer',
    'Maternal grandmother colon ca', 'Stepbrother bowel cancer', 'Half-sister bowel cancer', 'Bowel cancer screening negative', '? colon cancer', 'No colonic polyps',
    'Nasal polyps', 'Gallbladder polyp', 'Small bowel polyp', 'Diverticular disease of colon', 'Colon calcification', 'Normal colonoscopy',
    'Breast cancer', 'Irritable bowel syndrome'])
def test_wording_that_is_no_reason(text):
    assert c.history_reasons([item(text)], T) == set()


def test_codes_decide_first_and_a_family_wording_overrides_them():
    assert c.history_reasons([item('Anything', 453)], T) == {'cancer'}
    assert c.history_reasons([item('Colonic polyp, removal', 7579)], T) == {'polyps'}
    assert c.history_reasons([item('Anything', 6542)], T) == {'genetic'}
    assert c.history_reasons([item('Family history of colonic cancer', 453)], T) == set()
    assert c.history_reasons([item('Bowel cancer', 453, provisional=1)], T) == set()


def test_family_history_is_a_parent_sibling_or_child_with_cancer():
    fam = lambda who, what='Colonic cancer': [{'Relation': who, 'Condition': what}]      # noqa: E731
    for who in ('Father', 'Mother ', 'Twin sister', 'Son', 'Daughter', 'Brother'):
        assert c.family_reason(fam(who)), who
    for who in ('Uncle', 'Maternal Grandmother', 'Stepbrother', 'Cousin', 'Other', ''):
        assert not c.family_reason(fam(who)), who
    assert not c.family_reason(fam('Father', 'Colonic polyps')) and not c.family_reason(fam('Mother', 'Breast cancer'))


def test_the_first_reason_is_the_indication_and_all_are_kept():
    got = assess([rem(date(2027, 3, 1))], [item('Colonic polyps', 2429), item('Bowel cancer', 453), item('Colonoscopy', 817, 2019), item('Normal colonoscopy', 0, 2023)],
                 [{'Relation': 'Father', 'Condition': 'Bowel cancer'}])
    assert got['reasons'] == ['cancer', 'polyps', 'family'] and got['indication'] == 'cancer' and got['last_year'] == 2023
    assert c.for_ai(got) == {'status': 'on program', 'next_due': '03/2027', 'last_recorded': '2023',
                             'indication': 'past bowel cancer; past colonic polyps; bowel cancer in a parent, sibling or child'}


def test_what_the_doctor_is_asked_to_review():
    assert assess([rem(date(2023, 1, 1))])['review']                                        # lapsed
    assert assess(history=[item('Colonic polyp', 2429)])['review']                          # own polyps, no reminder
    assert not assess(family=[{'Relation': 'Father', 'Condition': 'Bowel cancer'}])['review']
    assert not assess(history=[item("Crohn's disease", 664)])['review'] and not assess()['review']
    assert not assess([rem(date(2027, 1, 1))], [item('Colonic polyp', 2429)])['review']


def test_words_for_the_ai_never_say_not_on_a_program():
    assert c.for_ai(assess()) == {'status': 'no reminder found'}
    assert c.for_ai({'status': 'unknown'}) == {'status': 'could not be read'}
    assert c.for_ai(assess([rem(date(2026, 6, 1))])) == {'status': 'on program, due date passed', 'was_due': '06/2026', 'indication': 'not recorded'}
    assert c.for_ai(assess([rem(date(2021, 6, 1))]))['was_due'] == '06/2021'


def test_the_plan_line_and_the_doctors_note():
    on, late, lapsed = (assess([rem(d)]) for d in (date(2027, 3, 1), date(2026, 6, 1), date(2021, 6, 1)))
    assert c.plan_line(on)['label'] == 'Bowel cancer screening: Your next colonoscopy is due in March 2027.' and not c.plan_line(on)['ticked']
    assert 'was due in June 2026' in c.plan_line(late)['label'] and c.plan_line(lapsed) is None and c.plan_line(assess()) is None
    assert c.doctor_note(on) == c.doctor_note(late) == c.doctor_note(assess()) == ''
    assert 'June 2021' in c.doctor_note(lapsed) and 'decide with the patient' in c.doctor_note(lapsed)
    assert 'no open colonoscopy reminder' in c.doctor_note(assess(history=[item('Colonic polyp', 2429)]))
    assert 'could not be read' in c.doctor_note({'status': 'unknown'}) and c.plan_line({'status': 'unknown'}) is None


def test_the_home_bowel_test_is_kept_from_a_program_whatever_the_protocol_version():
    from types import SimpleNamespace as NS
    from app.services.gpccmp_draft_service import prevention_lines
    from app.services.protocol_service import prevention_rule_text, validate_rule
    rule = {'age_min': 45, 'age_max': 74, 'flags_none': ['isColonCaPolyps']}
    v = NS(prevention=[NS(key='bowel', label='Bowel', wording='w', rule=rule), NS(key='other', label='O', wording='w', rule={'age_min': 40})])
    keys = lambda flags: [p['key'] for p in prevention_lines(v, 60, 'F', flags)]         # noqa: E731
    assert keys({}) == ['bowel', 'other'] == keys(c.flags(assess())) == keys(c.flags({'status': 'unknown'}))
    assert keys(c.flags(assess([rem(date(2027, 1, 1))]))) == ['other'] == keys(c.flags(assess([rem(date(2020, 1, 1))])))
    assert 'colonoscopy program' in prevention_rule_text(rule) and 'colonoscopy' not in prevention_rule_text({'flags_none': ['isDiabetes']})
    validate_rule({'any': ['isColonoscopyProgram']})


def test_the_badge_is_solid_on_a_program_and_outlined_when_lapsed():
    from pathlib import Path
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / 'app' / 'templates'), autoescape=True)
    env.filters['clinical_date'] = lambda v: v
    draw = lambda got: str(env.get_template('clinical/macros/clinical_components.html').module.render_disease_badges(     # noqa: E731
        {'colonoscopy_badge': c.badge(got)}))
    on, lapsed = draw(assess([rem(date(2027, 3, 1))])), draw(assess([rem(date(2021, 6, 1))]))
    assert 'Colonoscopy due Mar 2027' in on and 'var(--info)' in on
    assert 'Colonoscopy reminder lapsed, Jun 2021' in lapsed and 'background:transparent' in lapsed
    assert 'data-colonoscopy' not in draw(assess()) and 'data-colonoscopy' not in draw({'status': 'unknown'})


def test_a_failed_read_is_unknown(monkeypatch):
    from flask import Flask

    def down(q):
        raise RuntimeError('no server')
    with Flask(__name__).app_context():
        assert c.for_patient(down) == {'status': 'unknown'} and c.flags({'status': 'unknown'}) == {}


def test_the_queries_are_registered_and_read_open_reminders_and_any_status_of_history():
    from app.sql.query_loader import load_query
    r, h = load_query('patient_colonoscopy_reminders'), load_query('patient_colonoscopy_history')
    assert 'RECORDSTATUS = 1 AND REMINDERSTATUS = 1' in r and 'RECORDSTATUS = 1' in h and 'AND STATUSCODE' not in h


@needs_db
def test_an_existing_code_table_gets_the_new_codes_once(ctx):  # noqa: F811
    from app.models.system_setting import SystemSetting
    from sqlalchemy import text
    from app.extensions import db
    from app.services import condition_codes as cc, mapping_service as ms
    db.session.execute(text('DROP TABLE IF EXISTS mapdata_condition_codes'))      # drop_all doesn't know it; another test may have left it
    db.session.commit()
    cc.ensure_table()
    held = lambda: {(r['condition'], int(r['item_code'])): r['id'] for r in ms.get_rows(cc.TABLE, page=1, per_page=10000)[0]}   # noqa: E731
    assert ('colon_ca_polyps', 7579) in held() and ('colon_cancer', 453) in held()
    ms.row_delete(cc.TABLE, held()[('colon_ca_polyps', 7579)])
    assert cc.ensure_added_codes() == [] and ('colon_ca_polyps', 7579) not in held()          # an administrator's deletion stays
    SystemSetting.set(cc._CODES_KEY, [])
    assert cc.ensure_added_codes() == ['colon_ca_polyps 7579'] and ('colon_ca_polyps', 7579) in held()
