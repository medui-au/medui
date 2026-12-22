"""Blocks added to a finished care plan (ADR-245). Invented records only."""
from datetime import date

import pytest

from app.services import plan_inserts as pi
from app.services.document_html import clean_html
from app.services.document_pdf import STYLES, _fonts, _story, make_pdf
from app.services.document_rtf import make_rtf, make_text
from tests.test_patient_targets import _client, ctx, needs_db  # noqa: F401


def _row(text, year=0, status=1, side=0, provisional=0, details=''):
    return {'Details': details, 'ItemText': text, 'ItemYear': year, 'StatusCode': status, 'LocationCode': side, 'Provisional': provisional}


def test_items_are_grouped_by_status_with_side_and_year():
    current, past = pi.history_items([
        _row('Hypertension', 2015), _row('Knee replacement', 2011, 2, 1), _row('Asthma'), _row('Appendicectomy', 1984, 2)])
    assert current == ['Hypertension (2015)', 'Asthma']
    assert past == ['Knee replacement, left (2011)', 'Appendicectomy (1984)']


def test_an_item_recorded_twice_is_one_item_and_sides_stay_apart():
    current, past = pi.history_items([
        _row('Gout', 2020, 2), _row('GOUT ', 2012), _row('Cataract', 2019, 2, 1), _row('Cataract', 2021, 2, 2), _row('  ')])
    assert current == ['Gout (2012, 2020)']
    assert past == ['Cataract, left (2019)', 'Cataract, right (2021)']


def test_a_provisional_item_says_so_unless_also_recorded_as_definite():
    assert pi.history_items([_row('Polymyalgia', 2024, provisional=1)])[0] == ['Polymyalgia (provisional, 2024)']
    assert pi.history_items([_row('Gout', 2020, provisional=1), _row('Gout', 2021)])[0] == ['Gout (2020, 2021)']


def test_the_notes_beside_an_item_follow_it():
    current, _ = pi.history_items([_row('Asthma', 2001, details='Worse in\r\n spring <2 puffs '), _row('Asthma', 2001, details=''),
                                   _row('Gout', details='Toe.'), _row('Gout', details='Knee')])
    assert current == ['Asthma (2001): <em>Worse in spring &lt;2 puffs</em>', 'Gout: <em>Toe / Knee</em>']


def test_social_history_leaves_out_what_is_not_recorded():
    assert pi.social_items({'SMOKING': 'Ex smoker (1999)', 'ALCOHOLPERWEEK': '6 (over 3 days)', 'ALCOHOLTEXT': 'wine', 'CHARTFLAG': 'staff note',
                            'MaritalStatus': 'Married', 'Occupation': 'Retired Farmer '}) == \
        ['Ex smoker (1999)', 'Alcohol: 6 standard drinks a week, over 3 days, wine', 'Married', 'Occupation: Retired Farmer']
    assert pi.social_items({'ALCOHOLPERWEEK': 'Non Drinker'}) == ['Alcohol: none']
    assert pi.social_items({'SMOKING': '', 'ALCOHOLPERWEEK': 'No Data'}) == pi.social_items(None) == []


def test_family_history_groups_each_relatives_conditions():
    rows = [{'Relation': 'Mother', 'Condition': 'Asthma', 'Comment': None}, {'Relation': 'Brother', 'Condition': 'Gout', 'Comment': 'at 40'},
            {'Relation': 'Mother', 'Condition': 'Stroke', 'Comment': ''}, {'Relation': 'Mother', 'Condition': 'Asthma', 'Comment': ''}]
    overview = {'ADOPTED': 0, 'MATALIVE': 2, 'MATAGEATDEATH': 81, 'MATCAUSEOFDEATH': 'Stroke  ', 'PATALIVE': 2, 'PATAGEATDEATH': 0, 'FHCOMMENT': 'Nil else'}
    assert pi.family_items(rows, overview) == ['Mother died aged 81 of Stroke', 'Father died', 'Mother: Asthma, Stroke', 'Brother: Gout (at 40)', 'Nil else']
    assert pi.family_items([], None) == []


def test_alerts_hold_coded_conditions_and_results_that_are_not_coded():
    day = date(2026, 10, 2)
    recorded, results = pi.alert_items({
        'isDiabetes': 1, 'isNIDDM': 1, 'hba1c_latest': {'date': day, 'pct': '7.0%'}, 'isAF': 1, 'isHypercholesterolaemia': 1,
        'egfr_badge': {'state': 'met', 'latest': {'date': day, 'value': '52'}}, 'BMI': '31.2'})
    assert recorded == ['Diabetes type 2, latest HbA1c 7.0% (Oct 2026)', 'Atrial fibrillation']
    assert results == ['eGFR 52 (Oct 2026), kidney disease not recorded', 'BMI 31.2']
    recorded, results = pi.alert_items({
        'isCKDRecorded': 1, 'CKDRecordedStage': 'CKD Stage 3b', 'egfr_latest': {'date': day, 'value': '38'}, 'BMI': None,
        'egfr_badge': {'state': 'not_met'}, 'hba1c_badge': {'state': 'met', 'results': [{'date': day, 'pct': '6.8%'}]}})
    assert recorded == ['Chronic kidney disease stage 3B, latest eGFR 38 (Oct 2026)']
    assert results == ['HbA1c 6.8% (Oct 2026), diabetes not recorded']


def test_vitals_are_one_line_of_what_is_recorded():
    assert pi.vitals_items({'WEIGHTVALUE': '92.50', 'WEIGHT_DATE': '2026-11-03', 'HEIGHTVALUE': '1.75', 'HEIGHT_DATE': '2019-01-01', 'BMI': '30.2',
                            'WEIGHT_EXCESS': '(+16kg)', 'SYSTOLICBP': '132', 'DIASTOLICBP': '78', 'SYSTOLICBP_DATE': '2026-10-14',
                            'LAST_eGFR': '>^90', 'LAST_eGFR_DATE': '2026-09-02'}) == [
        'weight 92.5 kg (Nov 2026)', 'height 1.75 m', 'BMI 30.2 (+16kg)', 'blood pressure 132/78 (Oct 2026)', 'eGFR &gt;90 (Sep 2026)']
    assert pi.vitals_items({'WEIGHTVALUE': '', 'HEIGHTVALUE': '1.6', 'HEIGHT_DATE': '2020-05-01', 'SYSTOLICBP': ''}) == ['height 1.6 m (May 2020)']
    assert pi.vitals_items({}) == pi.vitals_items(None) == []


def _record(monkeypatch, history, allergies, profile=None, demographics=None, **sections):
    from app.services import careplan_service as cps
    from app.services.clinical_service import ClinicalService
    sections |= {'patient_history_brief': history, 'patient_allergies': allergies}
    monkeypatch.setattr(cps, '_bp_section', lambda pid, name, params=1: sections.get(name, []))
    monkeypatch.setattr(ClinicalService, 'get_disease_profile', staticmethod(
        lambda pid, **k: {'BMI': None, 'egfr_badge': {'state': 'no_results'}} if profile is None else profile))
    monkeypatch.setattr(ClinicalService, 'get_patient_demographics', staticmethod(lambda pid: demographics))


def test_the_block_says_none_recorded_and_escapes_the_record(monkeypatch):
    _record(monkeypatch, [], [])
    html = pi.medical_history(1)
    assert html.count('none recorded') == 5 and 'Past' not in html and 'Chart alerts' not in html and 'Vitals' not in html
    contact = [{'TYPE': 1, 'FIRSTNAME': 'Ann', 'SURNAME': 'Example', 'RELATIONSHIP': 'Sister', 'PHONE1': '07 5550 0000'}]
    _record(monkeypatch, [_row('Ulcer <2 cm & healing', 2020)], [{'ItemName': 'Penicillin', 'Reaction': 'Rash'}, {'ItemName': 'Latex', 'Reaction': ' '}],
            demographics={'WEIGHTVALUE': '70', 'SYSTOLICBP': '120', 'DIASTOLICBP': '70'}, patient_careplan_contact=contact)
    html = pi.medical_history(1)
    assert '<p><small><strong>Vitals:</strong> weight 70 kg; blood pressure 120/70</small></p>' in html
    assert 'Ulcer &lt;2 cm &amp; healing (2020)' in html and 'Penicillin (Rash); Latex' in html
    assert '<strong>Next of kin:</strong> Ann Example (Sister), 07 5550 0000<' in html


def test_alerts_that_could_not_be_read_stop_the_block(monkeypatch):
    _record(monkeypatch, [], [], profile={'BMI': None})
    with pytest.raises(RuntimeError):
        pi.medical_history(1)


def test_small_print_reaches_every_format():
    html = clean_html('<div data-insert="history"><h3>Your medical history in brief</h3>'
                      '<p><small><strong>Current:</strong> Asthma (2001)</small></p></div><p>Usual <small>and small</small></p>')
    assert '<p><small><strong>Current:</strong> Asthma (2001)</small></p>' in html
    _fonts()
    small, mixed = [x for x in _story(html) if x.style.name in ('small', 'p')]
    assert small.style is STYLES['small'] and mixed.style is STYLES['p']
    assert make_pdf(html).startswith(b'%PDF')
    assert '{\\fs16 {\\b Current:} Asthma (2001)}' in make_rtf(html)
    assert 'Current: Asthma (2001)' in make_text(html)


@needs_db
def test_the_route_gives_the_block_or_the_reason(ctx, monkeypatch):  # noqa: F811
    ctx.app.config['AI_ENABLED'] = True          # off unless the practice switches it on
    client = _client(ctx, ctx.doc)
    _record(monkeypatch, [_row('Asthma', 2001)], [])
    assert 'Asthma (2001)' in client.get('/clinical/patient/7/ai/insert/history').json['html']
    assert client.get('/clinical/patient/7/ai/insert/other').status_code == 400
    from app.services import careplan_service as cps

    def down(*a, **k):
        raise RuntimeError('no server')
    monkeypatch.setattr(cps, '_bp_section', down)
    r = client.get('/clinical/patient/7/ai/insert/history')
    assert r.status_code == 400 and 'nothing was added' in r.json['error']
    from flask import g
    g.pop('_login_user', None)
    assert ctx.app.test_client().get('/clinical/patient/7/ai/insert/history').status_code in (302, 401)


def test_family_history_queries_leave_out_deleted_entries():
    from app.sql.query_loader import load_query
    for name in ('patient_family_history', 'patient_family_brief'):
        assert 'RECORDSTATUS = 1' in load_query(name), name


def test_family_history_block_holds_everything_the_page_shows(monkeypatch):
    """The AI was told "No family history recorded" for everyone: a wrong section name, its error hidden (ADR-247)."""
    from app.services.clinical_service import ClinicalService
    from app.services.patient_json_service import PatientJsonService
    svc = PatientJsonService(repo=object())
    data = {'detail': [{'RELATIONNAME': 'Mother', 'CONDITION': 'Type 2 diabetes', 'DISEASECOMMENT': None},
                       {'RELATIONNAME': 'Brother', 'CONDITION': 'Bowel cancer', 'DISEASECOMMENT': ' aged 52'}],
            'overview': {'ADOPTED': 0, 'MATALIVE': 2, 'MATAGEATDEATH': 0, 'MATCAUSEOFDEATH': '   ', 'PATALIVE': 2,
                         'PATAGEATDEATH': 71, 'PATCAUSEOFDEATH': 'stroke   ', 'FHCOMMENT': 'No breast cancer\r\n\r\nAunt had gout '}}
    monkeypatch.setattr(ClinicalService, 'get_family_history', staticmethod(lambda pid: data))
    assert svc._get_family_history(1) == ['Mother died', 'Father died aged 71 of stroke', 'Mother - Type 2 diabetes',
                                          'Brother - Bowel cancer aged 52', 'Comment: No breast cancer; Aunt had gout']
    data['detail'] = []                                  # a comment alone is still family history
    data['overview'] = {'ADOPTED': 1, 'MATALIVE': 1, 'PATALIVE': 0, 'FHCOMMENT': 'Unknown'}
    assert svc._get_family_history(1) == ['Adopted', 'Comment: Unknown']
    for nothing in ({'ADOPTED': 0, 'MATALIVE': 1, 'PATALIVE': 0, 'FHCOMMENT': ' '}, None):
        data['overview'] = nothing
        assert svc._get_family_history(1) == ['No family history recorded']

    def fail(pid):
        raise RuntimeError('invented failure')
    monkeypatch.setattr(ClinicalService, 'get_family_history', staticmethod(fail))
    with pytest.raises(RuntimeError):                    # never "none recorded"
        svc._get_family_history(1)


def test_the_family_history_card_leaves_out_what_is_not_recorded():
    from pathlib import Path

    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / 'app' / 'templates'), autoescape=True)
    env.filters['clinical_date'] = lambda v: v
    env.globals['url_for'] = lambda *a, **k: '#'
    card = env.get_template('clinical/macros/clinical_components.html').module.render_family_history
    body = ' '.join(str(card({'detail': [], 'overview': {'ADOPTED': 0, 'MATALIVE': 2, 'MATAGEATDEATH': 0, 'MATCAUSEOFDEATH': '  ',
                    'PATALIVE': 2, 'PATAGEATDEATH': 71, 'PATCAUSEOFDEATH': 'stroke  ', 'FHCOMMENT': 'No gout'}})).split())
    assert 'Mother deceased.' in body and 'Father deceased (age 71) of stroke.' in body
    assert '<strong>Comment:</strong> No gout' in body and 'Legacy' not in body


# ── The copy icon in the patient column (ADR-259) ──────────────────────────────

@needs_db
def test_the_copy_icon_gets_a_fresh_history_each_time(ctx, monkeypatch):  # noqa: F811
    client = _client(ctx, ctx.doc)
    _record(monkeypatch, [_row('Asthma', 2001)], [])
    first = client.get('/clinical/patient/7/ai/insert/history')
    assert first.headers['Cache-Control'] == 'no-store' and 'Asthma (2001)' in first.json['html']
    _record(monkeypatch, [_row('Asthma', 2001), _row('Gout', 2026)], [])      # recorded in BP since
    assert 'Gout (2026)' in client.get('/clinical/patient/7/ai/insert/history').json['html']
    from app.services import careplan_service as cps
    monkeypatch.setattr(cps, '_bp_section', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('down')))
    failed = client.get('/clinical/patient/7/ai/insert/history')
    assert failed.status_code == 400 and failed.headers['Cache-Control'] == 'no-store'


@needs_db
def test_the_patient_column_has_the_copy_icon_beside_the_badges(ctx):  # noqa: F811
    with ctx.app.test_request_context():
        from flask import render_template
        html = render_template('clinical/_demographics.html',
                               patient={'patient_id': 7, 'HA_Eligibility': '707', 'CCMP_Eligibility': '965'})
    badges = html[html.index('>707<'):html.index('<strong>NOK:')]
    assert 'data-copy-history' in badges and 'title="Copy History to Clipboard"' in badges
    assert 'data-url="/clinical/patient/7/ai/insert/history"' in badges
    assert badges.index('>965<') < badges.index('data-copy-history')



# ── The draft is Markdown (ADR-261) ───────────────────────────────────────────

def _panel():
    from pathlib import Path
    return (Path(__file__).parents[1] / 'app/templates/clinical/partials/ai_assist_panel.html').read_text()


def test_the_draft_is_one_markdown_box_and_every_way_out_reads_it():
    page = _panel()
    assert 'contenteditable' not in page and '_mdToHtml' not in page and '_gatherOutput' not in page
    assert "ta.id = 'aip-draft'" in page and "'/clinical/api/render-markdown'" in page
    for fn, uses in (('function printOutput(', '_renderDraft()'), ('function copyOutput(', '_renderDraft()'),
                     ('function exportDocument(', 'markdown: _draft()'), ('function exportPit(', '_renderDraft()'),
                     ('function sendSms(', '_renderDraft()'), ('function sendEmail(', '_draft()'),
                     ('function tidyOutput(', '_draft()')):
        body = page[page.index(fn):]
        body = body[:body.index('\n}\n')]
        assert uses in body, fn


def test_rich_text_pasted_into_the_draft_becomes_markdown_with_small_print():
    page = _panel()
    paste = page[page.index('function _pasteRich('):page.index('function _editAt(')]
    assert "getData('text/html')" in paste and '_shownMarkdown(box)' in paste and 'e.preventDefault()' in paste
    assert "if (n.nodeName === 'SMALL')" in page and '(STYLE|SCRIPT|META|TITLE|HEAD|LINK|TEMPLATE)' in page


def test_the_renderer_keeps_small_print_and_joins_table_rows_split_by_blank_lines():
    from app.services.document_html import markdown_to_html
    html = markdown_to_html('### History\n<small>**Alerts:** a; b</small>\n\n| A | B |\n|---|---|\n\n| 1 | 2 |\n\n| 3 | 4 |\n\n'
                            '```\n| x |\n\n| y |\n```\n\nKept <script>x</script>')
    assert '<p><small><strong>Alerts:</strong> a; b</small></p>' in html
    assert '<td>1</td><td>2</td></tr><tr><td>3</td><td>4</td>' in html
    assert '| x |\n\n| y |' in html and '&lt;script&gt;' in html


@needs_db
def test_the_render_route_lays_out_the_draft(ctx):  # noqa: F811
    client = _client(ctx, ctx.doc)
    r = client.post('/clinical/api/render-markdown', json={'markdown': '### Plan\n\n- one'})
    assert r.status_code == 200 and r.json['html'] == '<h3>Plan</h3><ul><li>one</li></ul>'
    assert r.headers['Cache-Control'] == 'no-store'
    assert client.post('/clinical/api/render-markdown', json={'markdown': 5}).status_code == 400


def test_the_insert_menu_is_on_every_draft_and_the_copy_icon_is_plain_text():
    """ADR-261 addendum: Insert… on every patient's draft; the copy icon copies plain lines only."""
    from pathlib import Path
    page = _panel()
    assert '<span id="aip-inserts">' in page and "getElementById('aip-inserts').style.display" not in page
    assert '<option value="">Insert…</option>' in page
    js = (Path(__file__).parents[1] / 'app/static/js/copy_history.js').read_text()
    assert "'text/plain'" in js and 'text/html' not in js


def test_the_draft_box_is_fitted_when_shown_and_can_scroll():
    """ADR-261: a draft made while the Output tab is hidden has no size; it is fitted again when shown."""
    page = _panel()
    assert 'new ResizeObserver(' in page and '!t.offsetParent' in page
    assert 'overflow-y:auto; background:transparent' in page and '.aip-out-display > .aip-draft { flex:1 0 auto; }' in page


def test_an_inserted_block_is_shown_in_preview():
    page = _panel()
    add = page[page.index('function addInsert('):page.index('function _scrollToInsert(')]
    assert '_setView(true);' in add and '_scrollToInsert(inner);' in add
    assert 'const block = `---\\n\\n${inner}\\n\\n---`;' in add


@needs_db
def test_the_copy_icon_works_with_ai_switched_off(ctx, monkeypatch):  # noqa: F811
    """This edition can run without AI; the history is made from the record alone, so the gate lets it through."""
    ctx.app.config['AI_ENABLED'] = False
    client = _client(ctx, ctx.doc)
    _record(monkeypatch, [_row('Asthma', 2001)], [])
    r = client.get('/clinical/patient/7/ai/insert/history')
    assert r.status_code == 200 and 'Asthma (2001)' in r.json['html']
    assert client.post('/clinical/patient/7/ai/export-pit', json={'content': 'x'}).status_code == 404      # AI still off
