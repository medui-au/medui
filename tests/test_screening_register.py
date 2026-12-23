"""The cancer screening register's alerts (ADR-263). Invented rows only."""
from datetime import date, datetime
from pathlib import Path

import pyodbc
import pytest

from app.services import colonoscopy, screening_register as r

WHEN = datetime(2026, 12, 23, 14, 5)
FOBT, OVERDUE = 'Positive FOBT - GP Follow up required', 'Overdue for bowel cancer screening'


def row(category=None, text=None, status=1, when=WHEN, bowel=0, cervical=0, in_use=1):
    return {'InUse': in_use, 'NCSRStatus': status, 'NCSRBowelOptOut': bowel, 'NCSRCervicalOptOut': cervical,
            'NCSRLastSynchronised': when, 'CategoryText': category, 'DisplayText': text}


def program(due=date(2099, 3, 1)):
    return colonoscopy.assess([{'REASONTEXT': 'Colonoscopy', 'REMINDERDUE': due}], [], [], {}, date(2026, 12, 23))


NO_TABLE = pyodbc.ProgrammingError('42S02', "[42S02] [Microsoft][SQL Server]Invalid object name 'PatientNCSRStatus'. (208)")
NO_COLUMN = pyodbc.ProgrammingError('42S22', "[42S22] [Microsoft][SQL Server]Invalid column name 'Hidden'. (207)")
DENIED = pyodbc.ProgrammingError('42000', "[42000] [Microsoft][SQL Server]The SELECT permission was denied on the object 'PatientNCSRStatus'. (229)")
DOWN = pyodbc.OperationalError('08S01', '[08S01] [Microsoft]Communication link failure')
SYNTAX = pyodbc.ProgrammingError('42000', '[42000] [Microsoft][SQL Server]Incorrect syntax near x. (102)')


def failing(exc):
    def read(_q):
        raise exc
    return read


@pytest.mark.parametrize('exc', [NO_TABLE, NO_COLUMN, DENIED])
def test_a_best_practice_without_the_tables_shows_and_says_nothing(exc):
    s = r.for_patient(failing(exc))
    assert s == {'status': 'absent'}
    assert r.badges(s) == [] and r.flags(s) == {} and r.for_ai(s) is None and r.doctor_note(s) is None


def test_tables_nobody_uses_are_the_same_as_none():
    s = r.assess([row(status=None, when=None, in_use=0)])
    assert s == {'status': 'absent'} == r.assess([])


@pytest.mark.parametrize('exc', [DOWN, SYNTAX, RuntimeError('x')])
def test_a_failed_read_is_said_and_never_taken_as_no_alerts(exc):
    s = r.for_patient(failing(exc))
    assert s == {'status': 'unknown'} and r.badges(s) == [] and r.flags(s) == {}
    assert r.for_ai(s) == {'status': 'could not be read'} and 'could not be read' in r.doctor_note(s)['text']


def test_a_positive_fobt():
    s = r.assess([row('Bowel', FOBT)])
    assert s['status'] == 'checked' and s['checked_on'] == date(2026, 12, 23)
    [b] = r.badges(s)
    assert b['label'] == f'{FOBT} · NCSR 23 Dec 2026' and b['level'] == 'urgent'
    assert r.flags(s) == {'isNCSRBowelFollowUp': 1, 'isNCSRBowelOverdue': 0, 'isNCSRCervicalFollowUp': 0, 'isNCSRCervicalOverdue': 0}
    assert r.for_ai(s) == {'status': 'checked', 'last_checked': '12/2026', 'alerts': FOBT}
    n = r.doctor_note(s)
    assert n['flag'] and FOBT in n['text'] and 'home bowel test is not offered' in n['text']


@pytest.mark.parametrize('category,text,level', [
    ('Bowel', 'Positive FOBT - Colonoscopy outcome required', 'urgent'), ('Cervical', 'Follow up action required', 'urgent'),
    ('Bowel', OVERDUE, 'overdue'), ('Cervical', 'Overdue for cervical screening', 'overdue'), ('Lung', 'Something new', 'other')])
def test_levels(category, text, level):
    assert r.alert(category, text)['level'] == level


def test_the_category_is_named_where_the_wording_leaves_it_out():
    assert r.alert_words(r.alert('Cervical', 'Follow up action required')) == 'Cervical: Follow up action required'
    assert r.alert_words(r.alert('Bowel', OVERDUE)) == OVERDUE


def test_overdue_on_a_colonoscopy_program_is_outlined_and_explained():
    s = r.assess([row('Bowel', OVERDUE)])
    assert r.badges(s)[0]['level'] == 'overdue'
    [b] = r.badges(s, program())
    assert b['level'] == 'other' and 'may not know' in b['tip'] and 'may not know' in r.doctor_note(s, program())['text']
    assert r.badges(r.assess([row('Bowel', FOBT)]), program())[0]['level'] == 'urgent'          # never played down
    assert not r.doctor_note(s)['flag']


def test_no_alert_is_never_up_to_date():
    checked, not_checked = r.assess([row()]), r.assess([row(status=None, when=None)])
    assert r.for_ai(checked) == {'status': 'checked', 'last_checked': '12/2026', 'alerts': 'none when last checked'}
    assert r.for_ai(not_checked) == {'status': 'not checked'} and 'has not checked' in r.doctor_note(not_checked)['text']
    unmatched = r.assess([row(status=2)])
    assert r.for_ai(unmatched)['status'] == 'patient not matched to the register' and 'could not match' in r.doctor_note(unmatched)['text']


def test_a_check_that_failed_in_best_practice_is_not_an_alert_nor_an_all_clear():
    s = r.assess([row('Error', 'An error occurred performing the check.', status=None, when=None)])
    assert s['status'] == 'failed' and s['alerts'] == [] and r.badges(s) == []
    assert r.for_ai(s) == {'status': 'last check failed'} and 'NCSR Hub' in r.doctor_note(s)['text']


def test_an_alert_hidden_in_best_practice_is_counted_not_shown_nor_called_none():
    s = r.assess([dict(row('Bowel', FOBT), Hidden=1)])
    assert s['alerts'] == [] and r.badges(s) == [] and r.flags(s)['isNCSRBowelFollowUp'] == 0
    assert r.for_ai(s)['alerts'] == '1 hidden by the practice in Best Practice'
    assert '1 alert hidden' in r.doctor_note(s)['text'] and 'No alerts' not in r.doctor_note(s)['text']


def test_an_alert_with_no_check_date_is_still_shown():
    s = r.assess([row('Bowel', FOBT, status=None, when=None)])
    assert 'date not recorded' in r.badges(s)[0]['label'] and FOBT in r.doctor_note(s)['text'] and FOBT in r.for_ai(s)['alerts']


def test_only_the_registers_known_wording_goes_to_the_ai():
    s = r.assess([row('Bowel', 'Jo Example to ring 0400 000 000'), row('Cervical', 'Overdue for cervical screening')])
    assert r.for_ai(s)['alerts'] == 'Overdue for cervical screening; bowel: other alert'


def test_most_urgent_first_no_repeats_and_opting_out():
    s = r.assess([row('Cervical', 'Overdue for cervical screening', bowel=1), row('Bowel', FOBT, bowel=1), row('Bowel', FOBT, bowel=1)])
    assert [a['text'] for a in s['alerts']] == [FOBT, 'Overdue for cervical screening']
    assert r.for_ai(s)['opted_out_of'] == 'bowel' and "register's bowel program" in r.doctor_note(s)['text']


def test_the_home_test_is_kept_after_a_positive_fobt_but_not_when_overdue():
    from types import SimpleNamespace as NS
    from app.services.gpccmp_draft_service import prevention_lines
    from app.services.protocol_service import MEASURED_FLAGS, REGISTER_FLAGS, validate_rule
    v = NS(prevention=[NS(key='bowel', label='B', wording='w', rule={'age_min': 45, 'flags_none': ['isColonCaPolyps']}),
                       NS(key='other', label='O', wording='w', rule={'age_min': 40})])
    keys = lambda rows: [p['key'] for p in prevention_lines(v, 60, 'F', r.flags(r.assess(rows)))]         # noqa: E731
    assert keys([row('Bowel', FOBT)]) == ['other'] and keys([row('Bowel', OVERDUE)]) == ['bowel', 'other'] == keys([row()])
    assert set(r.flags(r.assess([row()]))) == REGISTER_FLAGS <= set(MEASURED_FLAGS)
    validate_rule({'any': sorted(REGISTER_FLAGS)})


def test_the_badges_are_drawn():
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / 'app' / 'templates'), autoescape=True)
    env.filters['clinical_date'] = lambda v: v
    draw = lambda s, c=None: str(env.get_template('clinical/macros/clinical_components.html').module.render_disease_badges(     # noqa: E731
        {'screening_badges': r.badges(s, c)}))
    assert 'var(--danger)' in draw(r.assess([row('Bowel', FOBT)])) and 'var(--warning)' in draw(r.assess([row('Bowel', OVERDUE)]))
    assert 'background:transparent' in draw(r.assess([row('Bowel', OVERDUE)]), program())
    assert 'data-screening-register' not in draw({'status': 'absent'})


def listed(category, text, name='Example, Jo'):
    return {'patient_id': 1, 'patient': name, 'age': 60, 'category': category, 'alert': text, 'last_sync': WHEN, 'last_visit': WHEN,
            'last_doctor_id': 1, 'last_doctor': 'Sam Example', 'next_appointment': None, 'colonoscopy_due': None}


def test_the_list_puts_action_first_and_loses_nothing():
    got = r.split([listed('Bowel', OVERDUE), listed('Cervical', 'Follow up action required'), listed('Bowel', FOBT), listed('Lung', 'Something new'),
                   listed('Error', 'An error occurred.')])
    assert [x['category'] for x in got['urgent']] == ['Bowel', 'Cervical', 'Lung'] and len(got['overdue']) == 1 and got['errors'] == 1


class Session:
    def __init__(self, answers):
        self.answers = answers

    def __call__(self, _uri):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def execute(self, sql, params=None):
        answer = self.answers['list' if 'AS colonoscopy_due' in sql else 'totals']
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.mark.parametrize('answers,state', [
    ({'totals': NO_TABLE}, 'absent'), ({'totals': DENIED}, 'absent'),
    ({'totals': [{'checked': 0, 'latest': None, 'never_checked': 9}]}, 'absent'),
    ({'totals': [{'checked': 5, 'latest': WHEN, 'never_checked': 9}], 'list': []}, 'ok')])
def test_loading_the_list(monkeypatch, answers, state):
    from flask import Flask
    from app.services import practitioner_names
    app = Flask(__name__)
    app.config['BPSDB_URI'] = 'x'
    monkeypatch.setattr('app.sql.query_loader.ReadOnlySession', Session(answers))
    monkeypatch.setattr(practitioner_names, 'swap', lambda rows, *_: rows)
    with app.app_context():
        assert r.load()['state'] == state


def test_a_failed_list_raises_for_the_page_to_say_so(monkeypatch):
    from flask import Flask
    app = Flask(__name__)
    app.config['BPSDB_URI'] = 'x'
    monkeypatch.setattr('app.sql.query_loader.ReadOnlySession', Session({'totals': DOWN}))
    with app.app_context(), pytest.raises(pyodbc.Error):
        r.load()


def test_the_queries_only_read():
    from app.sql.query_loader import load_query
    for q in (r.QUERY, 'practice_screening_register', 'practice_screening_register_checked'):
        body = '\n'.join(x for x in load_query(q).splitlines() if not x.lstrip().startswith('--')).upper()
        assert body.lstrip().startswith('SELECT') and not any(w in body for w in ('INSERT ', 'UPDATE ', 'DELETE ', 'NCSRID', 'FHIRID'))


# ── The Actions card, the actions block and the patient card's triangle ───────

def test_only_results_needing_action_become_actions():
    s = r.assess([row('Bowel', FOBT), row('Cervical', 'Follow up action required'), row('Cervical', 'Overdue for cervical screening')])
    rows = r.action_rows(s)
    assert [x['ACTIONTEXT'].split(' (')[0] for x in rows] == [FOBT, 'Cervical: Follow up action required']
    assert 'checked 23 Dec 2026' in rows[0]['ACTIONTEXT'] and rows[0]['PERFCODE'] == 'false' and rows[0]['DUEDATE'] is None
    assert r.actions_for_ai(s)[0] == {'DUEDATE': None, 'ACTIONTEXT': FOBT, 'PERFCODE': 'false',
                                      'SOURCE': 'National Cancer Screening Register, last checked 12/2026'}
    for quiet in ({'status': 'absent'}, {'status': 'unknown'}, r.assess([row('Bowel', OVERDUE)]), r.assess([row()])):
        assert r.action_rows(quiet) == [] == r.actions_for_ai(quiet)


def test_unknown_wording_in_an_action_does_not_reach_the_ai():
    [a] = r.actions_for_ai(r.assess([row('Bowel', 'Jo Example, action required')]))
    assert 'Example' not in str(a) and 'see Best Practice' in a['ACTIONTEXT']


class PatientSession(Session):
    def execute(self, sql, params=None):
        if 'PatientNCSRStatus' in sql:
            if isinstance(self.answers, Exception):
                raise self.answers
            return self.answers
        return []


@pytest.mark.parametrize('answer,shown', [
    ([row('Bowel', FOBT)], True), ([row('Cervical', 'Follow up action required')], True), ([row('Bowel', OVERDUE)], False),
    ([row()], False), (NO_TABLE, False), (DENIED, False), (DOWN, False)])
def test_the_triangle_shows_only_for_a_result_needing_action_and_never_breaks_the_card(monkeypatch, answer, shown):
    from flask import Flask
    from app.services.clinical_service import ClinicalService
    monkeypatch.setattr(ClinicalService, '_session', staticmethod(lambda: PatientSession(answer)))
    with Flask(__name__).app_context():
        words = r.card_alert(1)
    assert bool(words) == shown
    if shown:
        assert 'Last checked by Best Practice: 23 Dec 2026' in words and ('colonoscopy reminder' in words.lower()) == ('FOBT' in words)


def test_the_card_survives_best_practice_not_answering(monkeypatch):
    from flask import Flask
    from app.services.clinical_service import ClinicalService

    def down():
        raise DOWN
    monkeypatch.setattr(ClinicalService, '_session', staticmethod(down))
    with Flask(__name__).app_context():
        assert r.card_alert(1) == ''


def test_the_card_draws_the_triangle_with_or_without_a_mobile():
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / 'app' / 'templates'), autoescape=True)
    env.filters.update(clinical_date=lambda v: v, month_year=lambda v: v)
    env.globals.update(url_for=lambda *a, **k: '#')
    page = env.get_template('clinical/_demographics.html')
    for mobile in ('(M) 0400 000 000', '(M) ', ''):
        who = {'patient_id': 1, 'FIRSTNAME': 'Jo', 'SURNAME': 'Example', 'PHONE_MOBILE': mobile}
        assert 'data-screening-alert title="Positive FOBT' in page.render(patient=who, screening_card_alert=lambda _p: 'Positive FOBT')
        assert 'data-screening-alert' not in page.render(patient=who, screening_card_alert=lambda _p: '') + page.render(patient=who)
