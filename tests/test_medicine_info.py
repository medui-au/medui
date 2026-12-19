"""Medicine information for care plans (ADR-241). Invented patients only."""
from app.services import medicine_info as mi
from tests.test_gpccmp_decisions import ctx, needs_db  # noqa: F401


def _info():
    return {mi._norm(n): {'generic': mi._norm(g), 'does': d, 'know': k}
            for g, o, d, k in mi.DEFAULTS for n in [g] + o.split(',') + mi.MORE_NAMES.get(g, '').split(',') if n.strip()}


def test_draft_rows_are_complete_and_claim_each_name_once():
    names = [mi._norm(n) for g, o, *_ in mi.DEFAULTS 
             for n in {mi._norm(x) for x in [g] + o.split(',') + mi.MORE_NAMES.get(g, '').split(',') if x.strip()}]
    assert len(names) == len(set(names)) and set(mi.MORE_NAMES) <= {g for g, *_ in mi.DEFAULTS}
    for g, _o, does, know in mi.DEFAULTS:
        assert does and not does.endswith('.') and (not know or know.endswith('.')), g
        assert '|' not in does + know, g


def test_a_medicine_is_matched_by_product_then_by_name():
    info = _info()
    assert mi.match('ANYTHING', 'rosuvastatin', info)['generic'] == 'rosuvastatin'
    assert mi.match('ANYTHING', 'exampline', info) is None                       # mapped to a generic with no row: no guess
    assert mi.match('CRESTOR 40MG TABLET', None, info)['generic'] == 'rosuvastatin'
    assert mi.match('Perindopril arginine 5 mg tablet', None, info)['generic'] == 'perindopril'
    assert mi.match('SYMBICORT RAPIHALER 200/6 200MCG;6MCG', None, info)['generic'] == 'budesonide + formoterol'


def test_a_combination_product_gets_its_own_row_and_a_strength_per_volume_is_not_one():
    info = _info()
    assert mi.match('COVERSYL PLUS 5MG/1.25MG TABLET', None, info)['generic'] == 'perindopril + indapamide'
    assert mi.match('VENTOLIN NEBULES 5MG/2.5ML SOLUTION', None, info)['generic'] == 'salbutamol'


def test_a_combination_is_never_described_as_one_of_its_medicines():
    info = _info()
    for name in ('PERINDOPRIL 5MG;5MG TABLET', 'Irbesartan 150 mg + hydrochlorothiazide 12.5 mg tablet', 'TELMISARTAN 40/5 TABLET',
                 'PERINDOPRIL 5MG/1.25MG TABLET', 'Aspirin with codeine 300 mg', 'Metformin and gliptin 5 mg'):
        assert mi.match(name, None, info) is None, name


@needs_db
def test_only_approved_rows_are_used(ctx):  # noqa: F811
    from app.services import mapping_service as ms
    ctx.db.session.execute(ctx.db.text(f'DROP TABLE IF EXISTS mapdata_{mi.TABLE}'))
    ctx.db.session.commit()
    assert mi.ensure_table() and not mi.ensure_table()
    meds = [{'name': 'Rosuvastatin 20 mg tablet', 'dose': '1 daily', 'product_id': None},
            {'name': 'Exampline 5 mg', 'dose': '1 daily', 'product_id': None}]
    assert not any(m['does'] for m in mi.describe(meds))                         # drafts don't print
    rows, _ = ms.get_rows(mi.TABLE, page=1, per_page=5000)
    ms.cell_update(mi.TABLE, next(r['id'] for r in rows if r['generic'] == 'rosuvastatin'), 'approved', 'true')
    out = mi.describe(meds)
    assert out[0]['does'].startswith('Lowers cholesterol') and out[1]['does'] == ''
    # The same name on two rows: neither is used.
    ms.row_insert(mi.TABLE, {'generic': 'rosuvastatin', 'what_it_does': 'Something else', 'approved': True})
    assert not any(m['does'] for m in mi.describe(meds))


@needs_db
def test_the_second_batch_is_added_once_unapproved_and_changes_no_wording(ctx):  # noqa: F811
    from app.services import mapping_service as ms
    ctx.db.session.execute(ctx.db.text(f'DROP TABLE IF EXISTS mapdata_{mi.TABLE}'))
    ctx.db.session.commit()
    mi.ensure_table()
    ctx.db.session.execute(ctx.db.text(
        f"DELETE FROM mapdata_{mi.TABLE} WHERE generic IN ('warfarin', 'tramadol')"))
    ctx.db.session.execute(ctx.db.text(
        f"UPDATE mapdata_{mi.TABLE} SET what_it_does = 'Ours', approved = true, other_names = 'tramal' WHERE generic = 'simvastatin'"))
    ctx.db.session.commit()
    assert mi.add_missing() == (2, 2) and mi.add_missing() == (0, 0)
    rows = {r['generic']: r for r in ms.get_rows(mi.TABLE, page=1, per_page=5000)[0]}
    assert rows['simvastatin']['other_names'] == 'tramal, zocor, lipex' and rows['simvastatin']['what_it_does'] == 'Ours'
    assert rows['simvastatin']['approved'] and not rows['warfarin']['approved']
    assert rows['tramadol']['other_names'] == 'tramal sr'                        # a name the practice gave another row stays there


def test_the_plan_has_the_extra_columns_only_when_there_is_something_to_say(monkeypatch):
    from types import SimpleNamespace as NS
    from datetime import datetime
    from app.services import decision_layouts as dl
    rec = NS(patient_id=1, protocol_version=None, affirmed_at=datetime(2026, 12, 18), affirmed_by=None, statement='', basis='patient')
    monkeypatch.setattr(dl.pages, 'part_value', lambda r, k: None)
    monkeypatch.setattr(dl.pages, '_local', lambda *a: '18 December 2026')
    monkeypatch.setattr(dl, '_latest_for_targets', lambda *a: {})

    def plan(meds):
        doc = []
        dl._facts_and_review(rec, doc, [], [], meds, [], True)
        return '\n'.join(doc)
    plain = {'name': 'Exampline 5 mg', 'dose': '1 daily'}
    assert '| Medicine | Directions |\n' in plan([plain]) and '| Medicine | Directions |\n' in plan([{**plain, 'does': '', 'know': ''}])
    assert '| Exampline 5 mg | 1 daily | Helps | Note. |' in plan([{**plain, 'does': 'Helps', 'know': 'Note.'}])


def test_both_care_plans_print_the_approved_information(monkeypatch):
    """GPCCMP v1 as well as v2 (ADR-253)."""
    import json
    from datetime import datetime
    from types import SimpleNamespace as NS
    from app.services import decision_layouts as dl
    rec = NS(patient_id=1, protocol_version=None, affirmed_at=datetime(2026, 12, 18), affirmed_by=None, statement='', basis='patient')
    monkeypatch.setattr(dl.pages, 'part_value', lambda r, k: None)
    monkeypatch.setattr(dl.pages, 'ai_text', lambda r: '')
    monkeypatch.setattr(dl.pages, '_local', lambda *a: '18 December 2026')
    monkeypatch.setattr(dl, '_latest_for_targets', lambda *a: {})
    monkeypatch.setattr(dl, '_results', lambda pid: [])
    monkeypatch.setattr(dl, '_medicines', lambda pid: [{'name': 'Exampline 10 mg', 'dose': '1 daily', 'product_id': None}])
    letter = json.dumps({'opening': ['This plan is for you.'], 'health': [], 'you': [], 'team': [], 'gp_to_check': []})
    for layout, raw in ((dl.gpccmp_plan, '{}'), (dl.gpccmp_letter, letter)):
        monkeypatch.setattr(dl.medicine_info, 'describe', lambda meds: [{**m, 'does': 'Helps', 'know': 'Take with food'} for m in meds])
        assert '| Exampline 10 mg | 1 daily | Helps | Take with food |' in layout(rec, raw)[0]
        monkeypatch.setattr(dl.medicine_info, 'describe', lambda meds: [{**m, 'does': '', 'know': ''} for m in meds])
        assert 'Good to know' not in layout(rec, raw)[0]
