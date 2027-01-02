"""Patient targets (ADR-172). Invented data only.

The first part needs no database. The second runs only when MEDUI_TEST_DATABASE_URL names a
throwaway PostgreSQL database ending in _test (schema created with db.create_all()).
"""
import os
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.services import patient_target_service as svc

REAL_LATEST = svc.latest_values     # the fixture replaces it; one test needs the real one


# ── No database ───────────────────────────────────────────────────────────────

def test_why_text_names_the_coded_conditions():
    v = SimpleNamespace(version=3)
    o = SimpleNamespace(default_rule={'any': ['isIHD', 'isCVA', 'isDiabetes']})
    assert svc.why_text(o, {'isIHD': 1, 'isDiabetes': 1, 'isCVA': 0}, v) == 'Practice protocol v3: diabetes, IHD coded'
    assert svc.why_text(SimpleNamespace(default_rule={'always': True}), {}, v) == \
        'Practice protocol v3: everyone else'


def test_every_profile_flag_has_a_label():
    from app.services.condition_codes import FLAGS
    assert set(FLAGS) <= set(svc.FLAG_LABELS)


def test_token_check_rules():
    from app.services import protocol_service as ps
    tok = lambda key, codes, unit: SimpleNamespace(key=key, loinc_codes=codes, expected_unit=unit)
    ldl = SimpleNamespace(key='ldl', unit='mmol/L')
    assert ps.token_check(ldl, tok('ldl_c', ['22748-8', '39469-2'], 'mmol/L')) == ps.LINK_OK
    assert ps.token_check(ldl, tok('mix', ['22748-8', '14647-2'], 'mmol/L')) == ps.LINK_MISMATCH   # one code is TC
    assert ps.token_check(ldl, tok('ldl_mg', ['22748-8'], 'mg/dL')) == ps.LINK_MISMATCH
    assert ps.token_check(ldl, tok('bp', [], 'mmHg')) == ps.LINK_MISMATCH
    tc = SimpleNamespace(key='cholesterol_total', unit='mmol/L')                            # ADR-246
    assert ps.token_check(tc, tok('cholesterol_total', ['14647-2'], 'mmol/L')) == ps.LINK_OK
    assert ps.token_check(tc, tok('cholesterol_total', ['14647-2', '29765-5'], 'mmol/L')) == ps.LINK_MISMATCH  # body fluid
    assert ps.token_check(tc, tok('ldl_c', ['22748-8'], 'mmol/L')) == ps.LINK_MISMATCH
    bp = SimpleNamespace(key='bp', unit='mmHg')
    assert ps.token_check(bp, tok('bp', [], 'mmHg')) == ps.LINK_OK
    assert ps.token_check(bp, tok('ldl_c', ['22748-8'], 'mmol/L')) == ps.LINK_MISMATCH
    urate = SimpleNamespace(key='urate', unit='mmol/L')
    assert ps.token_check(urate, tok('urate_x', ['14933-6'], 'mmol/L')) == ps.LINK_OK
    assert ps.token_check(urate, tok('urate', ['14933-6', '32343-6'], 'mmol/L')) == ps.LINK_OK      # ADR-235
    assert ps.token_check(urate, tok('urate', ['14933-6', '32343-6'], 'mg/dL')) == ps.LINK_MISMATCH
    assert ps.token_check(urate, tok('chol', ['14647-2'], 'mmol/L')) == ps.LINK_MISMATCH    # same unit, wrong test
    assert ps.token_check(urate, tok('weight', [], 'kg')) == ps.LINK_MISMATCH
    glucose = SimpleNamespace(key='home_bgl', unit='mmol/L')                                # no codes defined
    assert ps.token_check(glucose, tok('chol', ['14647-2'], 'mmol/L')) == ps.LINK_MISMATCH
    hba1c = SimpleNamespace(key='hba1c', unit='%')
    assert ps.token_check(hba1c, tok('hba1c_ngsp', ['4548-4', '17856-6'], '%')) == ps.LINK_OK
    assert ps.token_check(hba1c, tok('hba1c_ifcc', ['59261-8'], 'mmol/mol')) == ps.LINK_MISMATCH


# ── Database ──────────────────────────────────────────────────────────────────

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')

PID = 4242
PATIENT = {'patient_id': PID, 'SURNAME': 'Example', 'FIRSTNAME': 'Ivy', 'AGE': 61}


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.user import User
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False)
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        users = dict(doc=User(username='dr_a', display_name='Dr A', security_level=5, password_hash='x'),
                     nurse=User(username='rn_a', display_name='Nurse A', security_level=3, password_hash='x'),
                     clerk=User(username='rc_a', display_name='Reception A', security_level=2, password_hash='x'),
                     admin=User(username='adm', display_name='Admin', security_level=9, password_hash='x'))
        db.session.add_all(users.values())
        db.session.commit()
        from app.commands.protocol import seed_v1
        from app.services import protocol_service
        seed_v1(users['admin'].id)
        protocol_service.approve(users['admin'], date.today() + timedelta(days=365))
        from app.services.clinical_service import ClinicalService
        monkeypatch.setattr(ClinicalService, 'get_patient_demographics', staticmethod(lambda pid: dict(PATIENT)))
        monkeypatch.setattr(ClinicalService, 'get_disease_profile',
                            staticmethod(lambda pid, **kw: {'isDiabetes': 1, 'isIHD': 1, 'isHT': 0}))
        monkeypatch.setattr(svc, 'latest_values', lambda pid, measures: {
            'ldl_c': {'key': 'ldl_c', 'value': '1.9', 'unit': 'mmol/L', 'date': '2026-10-03', 'status': 'found'}})
        yield SimpleNamespace(app=app, db=db, **users)
        db.session.remove()
        db.drop_all()


def _measure(key):
    from app.models.protocol import ProtocolMeasure
    return ProtocolMeasure.query.filter_by(key=key).first()


def _option(code):
    from app.services import protocol_service
    return next(o for o in protocol_service.live_version().options if o.code == code)


def _client(ctx, user):
    from flask import g
    g.pop('_login_user', None)
    client = ctx.app.test_client()
    with client.session_transaction() as s:
        s['_user_id'] = str(user.id)
        s['_fresh'] = True
    return client


FLAGS = {'isDiabetes': 1, 'isIHD': 1}


@needs_db
def test_rows_show_relevant_measures_with_the_matching_options(ctx):
    data = svc.build_rows(PID, FLAGS)
    rows = {r['measure'].key: r for r in data['rows']}
    codes = lambda k: {o.code for o in rows[k]['options'] if o.id in rows[k]['matched']}        # noqa: E731
    assert 'ldl_ascvd' in codes('ldl') and 'IHD' in rows['ldl']['matched'][_option('ldl_ascvd').id]
    assert codes('bp') == {'bp_high_risk'} and codes('hba1c') == {'hba1c_general'}
    assert {'uacr', 'urate', 'waist', 'weight', 'home_bgl'} <= {r['measure'].key for r in data['addable']}
    no_dm = {r['measure'].key for r in svc.build_rows(PID, {})['rows']}
    assert 'hba1c' not in no_dm and 'bp' in no_dm          # BP and LDL have an option for everyone else


@needs_db
def test_confirm_records_the_basis_and_keeps_history(ctx):
    bp, ldl, uacr = _measure('bp'), _measure('ldl'), _measure('uacr')
    saved = svc.confirm(PID, ctx.doc, [
        {'measure_id': ldl.id, 'option_id': _option('ldl_ascvd').id},           # one listed for this record
        {'measure_id': bp.id, 'option_id': _option('bp_general').id},           # another option
        {'measure_id': uacr.id, 'option_id': None, 'value_text': '< 3.0 mg/mmol', 'reason': 'invented reason'},
    ], FLAGS)
    by = {t.measure.key: t for t in saved}
    assert by['ldl'].basis.value == 'default' and by['ldl'].value_text == _option('ldl_ascvd').label
    assert by['bp'].basis.value == 'option'
    assert by['uacr'].basis.value == 'individual' and by['uacr'].reason == 'invented reason'
    assert all(t.protocol_version.version == 1 for t in saved)
    # The same choice again changes nothing.
    assert svc.confirm(PID, ctx.doc, [{'measure_id': ldl.id, 'option_id': _option('ldl_ascvd').id}], FLAGS) == []
    # A change closes the old row and keeps it.
    new = svc.confirm(PID, ctx.doc, [{'measure_id': ldl.id, 'option_id': None, 'value_text': '< 1.8 mmol/L'}], FLAGS)
    assert len(new) == 1
    hist = svc.history(PID)[ldl.id]
    assert len(hist) == 2 and hist[1].superseded_by_id == hist[0].id and hist[1].superseded_at is not None
    assert svc.current_targets(PID)[ldl.id].value_text == '< 1.8 mmol/L'


@needs_db
def test_confirm_refuses_bad_choices_and_stores_none(ctx):
    bp, hba1c = _measure('bp'), _measure('hba1c')
    with pytest.raises(svc.TargetError):          # a GP-sets option needs a value
        svc.confirm(PID, ctx.doc, [{'measure_id': bp.id, 'option_id': _option('bp_general').id},
                                   {'measure_id': hba1c.id, 'option_id': _option('hba1c_individual').id}], FLAGS)
    assert svc.current_targets(PID) == {}         # all or nothing
    with pytest.raises(svc.TargetError):          # an option from another measure
        svc.confirm(PID, ctx.doc, [{'measure_id': bp.id, 'option_id': _option('ldl_high').id}], FLAGS)
    with pytest.raises(svc.TargetError):
        svc.confirm(PID, ctx.nurse, [{'measure_id': bp.id, 'option_id': _option('bp_general').id}], FLAGS)


@needs_db
def test_screen_nurse_reads_doctor_sets(ctx):
    ctx.app.config['GRID_CARE_PLANS_ENABLED'] = False      # as where AI is on
    url = f'/gpccmp/patient/{PID}/targets'
    assert _client(ctx, ctx.clerk).get(url).status_code == 403
    nurse = _client(ctx, ctx.nurse)
    body = nurse.get(url).get_data(as_text=True)
    assert 'Only a doctor can change them' in body and 'Save targets' not in body
    assert nurse.post(url, data={}).status_code == 403
    doc = _client(ctx, ctx.doc)
    body = doc.get(url).get_data(as_text=True)
    assert 'Save targets' in body and 'Save and continue to plan decisions' not in body and 'For this record' in body and 'IHD' in body and 'Latest: 1.9' in body
    import re
    assert not re.search(r'name="choice_\d+" value="\d+"\s+checked', body)          # nothing is chosen for the doctor (ADR-284)
    ldl = _measure('ldl')
    r = doc.post(url, data={'measure': [str(ldl.id)], f'choice_{ldl.id}': str(_option('ldl_ascvd').id)})
    assert r.status_code == 302
    assert svc.current_targets(PID)[ldl.id].basis.value == 'default'
    body = nurse.get(url).get_data(as_text=True)
    from markupsafe import escape
    assert str(escape(_option('ldl_ascvd').label)) in body and 'practice target' in body


@needs_db
def test_admin_relinks_a_measure_token(ctx):
    from app.models.careplan import CareplanResultToken
    from app.services import protocol_service
    ctx.db.session.add_all([
        CareplanResultToken(key='uacr_x', label='Invented ACR', loinc_codes=['32294-1'], expected_unit='mg/mmol', active=True),
        CareplanResultToken(key='tc_x', label='Invented TC', loinc_codes=['14647-2'], expected_unit='mmol/L', active=True),
        CareplanResultToken(key='ldl_x', label='Invented LDL', loinc_codes=['22748-8 '], expected_unit='mmol/L', active=True),
        CareplanResultToken(key='bp', label='Blood pressure', loinc_codes=[], expected_unit='mmHg', active=True)])
    ctx.db.session.commit()
    m = _measure('uacr')
    protocol_service.update_measure(m, {'label': m.label, 'unit': 'mg/mmol', 'token_key': 'uacr_x'})
    assert m.token_key == 'uacr_x'
    for bad in ('not_a_token', 'tc_x'):                   # missing, or the wrong unit
        with pytest.raises(protocol_service.ProtocolError):
            protocol_service.update_measure(m, {'label': m.label, 'unit': 'mg/mmol', 'token_key': bad})
    ldl = _measure('ldl')
    with pytest.raises(protocol_service.ProtocolError):   # total cholesterol is not LDL
        protocol_service.update_measure(ldl, {'label': ldl.label, 'unit': 'mmol/L', 'token_key': 'tc_x'})
    protocol_service.update_measure(ldl, {'label': ldl.label, 'unit': 'mmol/L', 'token_key': 'ldl_x'})
    bp = _measure('bp')
    with pytest.raises(protocol_service.ProtocolError):   # BP takes only its own record value
        protocol_service.update_measure(bp, {'label': bp.label, 'unit': 'mmHg', 'token_key': 'ldl_x'})
    # The screen offers only what passes.
    body = _client(ctx, ctx.admin).get('/admin/protocols/?tab=measures').get_data(as_text=True)
    ldl_card = body.split(f'id="m-{ldl.id}"')[1].split('id="m-')[0]
    assert 'value="ldl_x"' in ldl_card and 'value="tc_x"' not in ldl_card and 'value="bp"' not in ldl_card


@needs_db
def test_a_bad_link_shows_no_latest_value(ctx, monkeypatch):
    from app.models.careplan import CareplanResultToken
    from app.services import careplan_service
    ctx.db.session.add(CareplanResultToken(key='ldl_c', label='Total chol by mistake', loinc_codes=['14647-2'],
                                           expected_unit='mmol/L', active=True))
    ctx.db.session.commit()
    asked = []
    monkeypatch.setattr(careplan_service, 'fetch_values', lambda pid, keys: asked.extend(keys) or [])
    from app.services import protocol_service
    REAL_LATEST(PID, protocol_service.measures())
    assert 'ldl_c' not in asked                         # its codes are total cholesterol's


def test_link_status_tells_missing_from_mismatch():
    from app.services import protocol_service as ps
    m = SimpleNamespace(key='urate', unit='mmol/L', token_key='urate')
    assert ps.link_status(m, {}) == ps.LINK_MISSING
    assert ps.link_status(SimpleNamespace(key='urate', unit='mmol/L', token_key=None), {}) == ps.LINK_NONE
    t = SimpleNamespace(key='urate', loinc_codes=['0000-0'], expected_unit='kg')
    assert ps.link_status(m, {'urate': t}) == ps.LINK_MISMATCH


# ── The 'patient_targets' data block (ADR-234) ────────────────────────────────

def test_targets_block_is_registered_and_read_fresh():
    from app.services import patient_json_service as pj
    assert 'patient_targets' in pj.BLOCK_META and 'patient_targets' in pj.BLOCK_LABELS
    assert 'patient_targets' in pj._FRESH_BLOCKS


@needs_db
def test_targets_block_is_blank_until_a_doctor_sets_one(ctx):
    out = svc.ai_block(PID)
    rows = {r['Measure']: r for r in out['Targets']}
    ldl, bp = _measure('ldl'), _measure('bp')
    assert out['Practice protocol'] == 'version 1'
    assert set(out['Coded conditions']) == {'diabetes', 'IHD'}
    assert 'blank Target' in out['Note']
    # Relevant measures are listed, but nothing is filled in before the doctor confirms it.
    assert {ldl.label, bp.label} <= set(rows)
    assert all(r['Target'] == '' and r['Status'] == 'not set yet' for r in rows.values())
    assert rows[ldl.label]['Latest result'] == '1.9 mmol/L on 2026-10-03'
    # The practice's own wording isn't in the block anywhere.
    assert _option('ldl_ascvd').label not in str(out)
    # Measures that don't apply (no rule fits, no target) aren't listed.
    assert _measure('waist').label not in rows

    svc.confirm(PID, ctx.doc, [
        {'measure_id': ldl.id, 'option_id': _option('ldl_ascvd').id},
        {'measure_id': _measure('waist').id, 'option_id': None, 'value_text': '< 94 cm', 'reason': 'invented reason'},
    ], FLAGS)
    rows = {r['Measure']: r for r in svc.ai_block(PID)['Targets']}
    assert rows[ldl.label]['Target'] == _option('ldl_ascvd').label
    assert rows[ldl.label]['Status'] == 'set by the doctor' and rows[ldl.label]['Set on']
    assert "the practice's target" in rows[ldl.label]['How it was set']
    assert rows[_measure('waist').label]['Target'] == '< 94 cm'
    assert 'individually' in rows[_measure('waist').label]['How it was set']
    assert rows[bp.label]['Target'] == ''                       # still not confirmed
    assert 'invented reason' not in str(svc.ai_block(PID))       # the free-text reason stays out
    assert 'Dr A' not in str(svc.ai_block(PID))                  # and so does the doctor's name


@needs_db
def test_targets_block_through_patient_json(ctx):
    from app.services.patient_json_service import PatientJsonService
    out = PatientJsonService().get_atomic_block('patient_targets', PID)
    assert out['Targets'] and out['Note'] == svc.AI_NOTE


# ── Weight at BMI 25: measured flags and filled-in labels (ADR-236) ───────────

def test_fill_shown_and_label_fits():
    from app.services import protocol_service as ps
    label = '{weight_bmi25} kg or less (the weight at a BMI of 25)'
    assert ps.placeholders(label) == ['weight_bmi25']
    assert ps.fill(label, {'weight_bmi25': '77'}) == '77 kg or less (the weight at a BMI of 25)'
    assert ps.fill(label, {}) is None
    assert ps.shown(label, {}) == '[not recorded] kg or less (the weight at a BMI of 25)'
    assert ps.label_fits(label, '77 kg or less (the weight at a BMI of 25)')
    assert not ps.label_fits(label, '77 kg or less')
    assert ps.label_fits('< 1.4 mmol/L', '< 1.4 mmol/L') and not ps.label_fits('< 1.4 mmol/L', '< 1.8 mmol/L')


def test_measured_flags_in_rules():
    from app.services import protocol_service as ps
    rule = ps.validate_rule({'all': ['isBMI25plus'], 'none': ['isAge70plus']})
    assert ps.rule_matches(rule, {'isBMI25plus': 1, 'isAge70plus': 0})
    assert not ps.rule_matches(rule, {'isBMI25plus': 1, 'isAge70plus': 1})
    assert not ps.rule_matches(rule, {'isBMI25plus': 0})
    assert not ps.rule_matches(rule, {})                    # no weight or height recorded: not listed
    assert ps.rule_text(rule) == 'all of BMI 25 or over; none of aged 70 or over'
    assert ps.flag_words(['isDiabetes', 'isBMI25plus'], svc.FLAG_LABELS) == 'diabetes coded, BMI 25 or over'
    with pytest.raises(ps.ProtocolError):
        ps.validate_rule({'all': ['isBMI30plus']})


def _fake_values(values):
    def fetch(pid, keys, today=None):
        return [{'key': k, 'value': values[k][0], 'unit': values[k][1], 'status': values[k][2]} if k in values
                else {'key': k, 'value': None, 'unit': None, 'status': 'not_found'} for k in keys]
    return fetch


BMI25_LABEL = '{weight_bmi25} kg or less (the weight at a BMI of 25)'


def _bmi25_protocol(ctx):
    """Weight in the protocol, with the BMI 25 option ruled for BMI 25 or over, under 70."""
    from app.services import protocol_service as ps
    weight = _measure('weight')
    ps.update_measure(weight, {'label': weight.label, 'unit': weight.unit, 'token_key': '',
                               'scope': 'protocol'})
    draft = ps.start_draft(ctx.admin)
    ps.add_option(draft, weight, {'code': 'weight_bmi25', 'label': BMI25_LABEL, 'priority': 5,
                                  'default_rule': {'all': ['isBMI25plus'], 'none': ['isAge70plus']}})
    ps.approve(ctx.admin, date.today() + timedelta(days=365))
    return weight


@needs_db
def test_the_weight_at_bmi25_is_information_and_never_a_target_to_choose(ctx, monkeypatch):
    from app.services import careplan_service
    weight = _bmi25_protocol(ctx)
    monkeypatch.setattr(careplan_service, 'fetch_values', _fake_values({
        'bmi': ('29.4', 'kg/m2', 'found'), 'age': ('58', 'years', 'found'), 'weight_bmi25': ('77', 'kg', 'found')}))
    flags = svc.coded_flags(PID)
    assert flags['isBMI25plus'] == 1 and flags['isAge70plus'] == 0
    assert 'BMI 25 or over' in svc.measured_labels(flags) and 'BMI 25 or over' not in svc.coded_labels(flags)
    from app.services import decision_page_service as pages
    from app.services import protocol_service as ps
    row = {r['measure'].key: r for r in svc.build_rows(PID, flags)['addable']}['weight']
    assert row['info'] == ['Weight at BMI 25: 77 kg'] and not row['matched'] and 'weight_bmi25' not in {o.code for o in row['options']}
    page = {r['id']: r for r in pages.target_rows(PID, ctx.doc, flags)}[weight.id]
    assert page['info'][0].startswith('Weight at BMI 25: 77 kg') and not page['shown'] and not any('77' in c['label'] for c in page['choices'])
    opt = next(o for o in ps.live_version().options if o.code == 'weight_bmi25')
    with pytest.raises(svc.TargetError, match='for information'):
        svc.confirm(PID, ctx.doc, [{'measure_id': weight.id, 'option_id': opt.id}], flags)
    # One set from it before ADR-284 stands, and saving the page again changes nothing.
    old = svc.PatientTarget(patient_id=PID, measure_id=weight.id, option_id=opt.id, value_text='76 kg or less (the weight at a BMI of 25)',
                            basis=svc.TargetBasis.default, set_by_id=ctx.doc.id, protocol_version_id=opt.version_id)
    ctx.db.session.add(old)
    ctx.db.session.commit()
    assert svc.confirm(PID, ctx.doc, [{'measure_id': weight.id, 'option_id': opt.id}], flags) == []
    assert svc.current_targets(PID)[weight.id].value_text.startswith('76 kg') and ps.targets_to_review() == []
    page = {r['id']: r for r in pages.target_rows(PID, ctx.doc, flags)}[weight.id]
    assert page['default'] == 'cur' and page['shown'] and page['flag'] == ''


@needs_db
def test_bmi25_is_not_shown_at_70_or_without_a_height(ctx, monkeypatch):
    from app.services import careplan_service
    _bmi25_protocol(ctx)
    monkeypatch.setattr(careplan_service, 'fetch_values', _fake_values({
        'bmi': ('29.4', 'kg/m2', 'found'), 'age': ('74', 'years', 'found'), 'weight_bmi25': ('77', 'kg', 'found')}))
    flags = svc.coded_flags(PID)
    assert flags['isAge70plus'] == 1
    assert {r['measure'].key: r for r in svc.build_rows(PID, flags)['addable']}['weight']['info'] == []
    monkeypatch.setattr(careplan_service, 'fetch_values', _fake_values({'age': ('58', 'years', 'found')}))
    flags = svc.coded_flags(PID)
    assert 'isBMI25plus' not in flags
    # A child's BMI isn't read against the adult cut-off.
    monkeypatch.setattr(careplan_service, 'fetch_values', _fake_values({
        'bmi': ('26.0', 'kg/m2', 'found'), 'age': ('12', 'years', 'found')}))
    assert 'isBMI25plus' not in svc.coded_flags(PID)
    # An old weight (past the token's age limit) doesn't count towards BMI 25 or over.
    monkeypatch.setattr(careplan_service, 'fetch_values', _fake_values({
        'bmi': ('29.4', 'kg/m2', 'stale'), 'age': ('58', 'years', 'found')}))
    assert 'isBMI25plus' not in svc.coded_flags(PID)


@needs_db
def test_label_tokens_must_be_known(ctx):
    from app.services import protocol_service as ps
    draft = ps.start_draft(ctx.admin)
    with pytest.raises(ps.ProtocolError, match='Unknown result token'):
        ps.add_option(draft, _measure('weight'), {'code': 'w_bad', 'label': '{weight_bmi27} kg or less'})
    ps.db.session.rollback()
    with pytest.raises(ps.ProtocolError):
        ps.update_measure(_measure('weight'), {'label': 'Weight', 'unit': 'kg', 'token_key': '', 'scope': 'sometimes'})


def test_non_drinker_flag(monkeypatch):
    """Only a recorded non-drinker: nothing recorded, or drinks entered, is not one (ADR-248)."""
    from app.services import careplan_service
    from app.services import protocol_service as ps
    read = lambda vals: monkeypatch.setattr(careplan_service, 'fetch_values', _fake_values(vals))
    monkeypatch.setattr(careplan_service, '_bp_section', lambda *a: [])
    age = {'age': ('58', 'years', 'found')}
    read({**age, 'alcohol': ('Non Drinker', None, 'found')})
    assert svc.measured_flags(PID) == {'isAge70plus': 0, 'isNonDrinker': 1}
    read({**age, 'alcohol': ('6 (over 3 days)', None, 'found')})
    assert svc.measured_flags(PID)['isNonDrinker'] == 0
    read(age)
    assert 'isNonDrinker' not in svc.measured_flags(PID)
    ps.validate_rule({'all': ['isNonDrinker']})
    assert ps.flag_words(['isNonDrinker'], svc.FLAG_LABELS) == 'recorded as a non-drinker'


def test_atsi_flag_is_only_what_is_recorded(monkeypatch):
    """Nothing recorded, or Best Practice unreadable, gives no flag; the AI isn't told it (ADR-252)."""
    from app.services import careplan_service
    from app.services import protocol_service as ps
    for rows, want in (([{'IsATSI': 1}], {'isATSI': 1}), ([{'IsATSI': 0}], {'isATSI': 0}), ([{'IsATSI': None}], {}), ([], {})):
        monkeypatch.setattr(careplan_service, '_bp_section', lambda pid, name, params=1, rows=rows: rows)
        assert svc._atsi_flag(PID) == want
    ps.validate_rule({'any': ['isATSI']})
    assert 'coded' not in ps.rule_text({'any': ['isATSI']})
    monkeypatch.setattr(svc, 'coded_flags', lambda pid: {'isATSI': 1, 'isAge70plus': 1})
    monkeypatch.setattr(svc, 'latest_values', lambda pid, m: {})
    monkeypatch.setattr(svc, 'build_rows', lambda *a: {'rows': [], 'version': None})
    monkeypatch.setattr(ps, 'measures', lambda: [])
    assert svc.ai_block(PID)['Measured'] == ['aged 70 or over']


@needs_db
def test_non_drinker_target_comes_before_the_general_one(ctx):
    from app.services import decision_page_service as pages
    from app.services import protocol_service as ps
    alcohol = _measure('alcohol')
    draft = ps.start_draft(ctx.admin)
    ps.add_option(draft, alcohol, {'code': 'alcohol_nil', 'label': 'Maintain non-drinking status', 'priority': 5,
                                   'default_rule': {'all': ['isNonDrinker']}})
    ps.approve(ctx.admin, date.today() + timedelta(days=365))
    for flags, code in (({'isNonDrinker': 1}, 'alcohol_nil'), ({'isNonDrinker': 0}, 'alcohol_nhmrc'), ({}, 'alcohol_nhmrc')):
        row = {r['measure'].key: r for r in svc.build_rows(PID, flags)['rows']}['alcohol']
        matched = [o for o in row['options'] if o.id in row['matched']]
        assert [o.code for o in matched] == [code]
        page = {r['id']: r for r in pages.target_rows(PID, ctx.doc, flags)}[alcohol.id]
        assert page['default'] == '' and not page['flag'] and [w['choice'] for w in page['whys'] if w['offered']] == [f'o{matched[0].id}']


@needs_db
def test_a_past_stroke_marked_inactive_brings_up_its_target_and_says_so(ctx, monkeypatch):
    """ADR-287."""
    from app.services import careplan_service, decision_page_service as pages, gpccmp_decision_service as dec, protocol_service as ps
    from app.services.clinical_service import ClinicalService
    monkeypatch.setattr(careplan_service, 'fetch_values', _fake_values({}))
    monkeypatch.setattr(ClinicalService, 'get_disease_profile', staticmethod(
        lambda pid, **k: {'isIHD': 0, 'isCVA': 0, 'isDiabetes': 1, 'only_inactive': ['isCVA']}))
    flags = svc.coded_flags(PID)
    assert flags['isCVA'] == 'inactive' and 'stroke/TIA (inactive)' in svc.coded_labels(flags) and 'diabetes' in svc.coded_labels(flags)
    ldl = next(r for r in svc.build_rows(PID, flags)['rows'] if r['measure'].key == 'ldl')
    by = {o.id: o.code for o in ldl['options']}
    why = {by[i]: w for i, w in ldl['matched'].items()}                        # the starter protocol offers both; diabetes alone, only the second
    assert set(why) == {'ldl_ascvd', 'ldl_high'} and why['ldl_ascvd'].endswith('stroke/TIA (recorded, inactive)')
    row = next(r for r in pages.target_rows(PID, ctx.doc, flags) if r['id'] == ldl['measure'].id)
    assert row['why'] == 'diabetes coded, stroke/TIA (recorded, inactive)' and any('found: stroke/TIA (recorded, inactive)' in (w.get('record') or '') for w in row['whys'])
    # It never ticks a condition, with its standard goals, in the older plans.
    on = {i['key'] for i in dec.issue_choices(ps.live_version(), flags) if i['coded']}
    assert 'chd_stroke' not in on and on == {i['key'] for i in dec.issue_choices(ps.live_version(), {'isDiabetes': 1}) if i['coded']}
