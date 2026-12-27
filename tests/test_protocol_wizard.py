"""The protocol setup wizard, guideline seeding and the GP chooser's one-per-label list (ADR-182).
Invented data only. Database tests need MEDUI_TEST_DATABASE_URL (a throwaway *_test database)."""
import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.services import patient_target_service as pts
from app.services import protocol_catalogue as cat
from app.services import protocol_service as svc
from app.services import protocol_wizard as wiz
from tests.test_practice_protocols import _client, ctx, needs_db  # noqa: F401  (ctx is a fixture)


# ── No database ───────────────────────────────────────────────────────────────

def test_catalogue_cites_known_guidelines_and_valid_rules():
    for mkey, opts in cat.OPTIONS.items():
        for o in opts:
            assert o['citations'], o['code']
            for g, _sec, quote in o['citations']:
                assert g in cat.GUIDELINES, g
                assert len(quote.split()) <= 25, (o['code'], 'quotes stay short')
            assert 'default_rule' not in o and 'priority' not in o, 'the catalogue pre-chooses nothing'
    for mkey, groups in cat.GROUPS.items():
        assert mkey in cat.OPTIONS
        for g in groups:
            svc.validate_rule(g['rule'])
    for _k, _l, applies, _f in cat.MODULES:
        svc.validate_rule(applies)


def test_catalogue_is_de_identified():
    text = repr((cat.GUIDELINES, cat.OPTIONS, cat.MODULES, cat.PREVENTION)).lower()
    assert 'practice library' not in text and 'internal' not in text
    assert not re.search(r'decision \d', text)
    for _k, _l, _a, fields in cat.MODULES:
        for f in ('goals', 'patient_info', 'safety_netting'):
            assert not re.search(r'\d+\s*mg\b|paracetamol|statin|metformin|aspirin', (fields.get(f) or '').lower())


def test_catalogue_guidelines_are_australian_and_dated():
    for row in cat.GUIDELINES.values():
        assert row['title'] and row.get('url', '').startswith('https://')
    assert cat.ACCESSED.year >= 2026


def _o(i, label, priority=10):
    return SimpleNamespace(id=i, label=label, priority=priority)


def test_one_per_label_keeps_the_matching_or_current_row():
    a1, a2, b = _o(1, '< 130/80 mmHg', 10), _o(2, '< 130/80 mmHg', 20), _o(3, '< 140/90 mmHg', 30)
    assert [o.id for o in pts.one_per_label([a1, a2, b])] == [1, 3]
    assert [o.id for o in pts.one_per_label([a1, a2, b], matched=[a2])] == [2, 3]
    assert [o.id for o in pts.one_per_label([a1, a2, b], matched=[a2], current=SimpleNamespace(option_id=1))] == [1, 3]


# ── Database ──────────────────────────────────────────────────────────────────

@pytest.fixture
def no_wording(ctx):  # noqa: F811
    """No care plan wording tables yet, as on a new installation: the shared fixture doesn't clear mapping tables."""
    for t in ('condition_handles', 'plan_phrases', 'medicine_info'):
        ctx.db.session.execute(ctx.db.text(f'DROP TABLE IF EXISTS mapdata_{t}'))
    ctx.db.session.commit()


def _all_answers(choice: dict | None = None) -> dict:
    """A complete form: every measure used, each group given the first option (or the override)."""
    form = {}
    for mkey, groups in cat.GROUPS.items():
        form[f'm_{mkey}'] = 'use'
        for g in groups:
            form[f'g_{mkey}_{g["key"]}'] = wiz.codes_for(mkey, g)[0]
    for k, *_ in cat.MEASURES:
        if (k, 'individual') in [(m[0], m[4]) for m in cat.MEASURES]:
            form[f'i_{k}'] = 'keep'
    for k, *_ in cat.MODULES:
        form[f'mod_{k}'] = 'keep'
    for k, *_ in cat.PREVENTION:
        form[f'prev_{k}'] = 'drop'
    form.update(choice or {})
    return form


@needs_db
def test_seed_guidelines_is_insert_only(ctx):
    from app.models.careplan import CareplanGuideline
    from app.services.protocol_wizard import seed_guidelines
    title = cat.GUIDELINES['redbook']['title']
    ctx.db.session.add(CareplanGuideline(title=title, edition='edited by the practice'))
    ctx.db.session.commit()
    assert seed_guidelines() == (len(cat.GUIDELINES) - 1, 1)
    assert seed_guidelines() == (0, len(cat.GUIDELINES))
    assert CareplanGuideline.query.filter_by(title=title).one().edition == 'edited by the practice'


@needs_db
def test_wizard_needs_every_answer_and_builds_a_draft(ctx):
    assert _client(ctx, ctx.manager).get('/admin/protocols/wizard').status_code == 403
    adm = _client(ctx, ctx.admin)
    body = adm.get('/admin/protocols/wizard').get_data(as_text=True)
    assert 'Leave out' in body
    assert not re.search(r'<input[^>]*type="radio"[^>]*\bchecked\b', body)   # nothing chosen for the practice
    incomplete = _all_answers()
    del incomplete['g_ldl_ascvd']
    r = adm.post('/admin/protocols/wizard', data=incomplete)
    assert r.status_code == 400 and 'Still to answer' in r.get_data(as_text=True)
    assert svc.draft_version() is None

    form = _all_answers({'g_bp_general': 'bp_130_80', 'g_ldl_ascvd': 'ldl_14_50', 'g_ldl_high_risk': 'ldl_20',
                         'g_ldl_general': 'gp', 'm_activity': 'leave', 'mod_diabetes_glucose': 'drop',
                         'prev_bowel': 'keep'})
    assert adm.post('/admin/protocols/wizard', data=form).status_code == 302
    d = svc.draft_version()
    assert d and d.status.value == 'draft' and svc.live_version() is None
    codes = {o.code: o for o in d.options}
    assert codes['ldl_14_50__ascvd'].default_rule == {'any': cat.ASCVD} and codes['ldl_14_50__ascvd'].citations
    assert codes['ldl_gp__general'].gp_sets and codes['ldl_gp__general'].default_rule == {'always': True}
    assert 'ldl_gp' not in codes and 'bp_gp' in codes and codes['bp_gp'].default_rule is None
    assert not any(c.startswith('activity') for c in codes)
    assert codes['bgl_racgp__monitoring'].default_rule is None
    assert {m.condition_key for m in d.modules} == {m[0] for m in cat.MODULES} - {'diabetes_glucose'}
    assert [p.key for p in d.prevention] == ['bowel']

    # LDL: established disease beats diabetes, which beats GP-sets for everyone else.
    ldl = [o for o in d.options if o.measure.key == 'ldl']
    codes = lambda flags: [o.code for o in svc.matching_options(ldl, flags)]        # noqa: E731
    assert codes({'isDiabetes': 1, 'isIHD': 1})[0] == 'ldl_14_50__ascvd'
    assert codes({'isDiabetes': 1}) == ['ldl_20__high_risk'] and codes({}) == ['ldl_gp__general']
    # BP: the same target chosen for both groups shows once in the GP's list.
    bp = [o for o in d.options if o.measure.key == 'bp']
    assert len(bp) == 3 and len(pts.one_per_label(bp)) == 2

    assert adm.post('/admin/protocols/wizard', data=form).status_code == 302   # refused: a draft exists
    assert len(svc.all_versions()) == 1
    due = (date.today() + timedelta(days=365)).isoformat()
    adm.post('/admin/protocols/draft/approve', data={'review_due_on': due, 'attest': '1'})
    assert svc.live_version().version == 1


@needs_db
def test_wizard_refuses_a_protocol_with_nothing_in_it(ctx):
    from app.services.protocol_wizard import build_draft, read_answers
    form = _all_answers({f'm_{k}': 'leave' for k in cat.GROUPS})
    form.update({k: 'drop' for k in form if k.startswith('i_')})
    answers, missing = read_answers(form)
    assert not missing
    with pytest.raises(svc.ProtocolError):
        build_draft(ctx.admin, answers)
    assert svc.draft_version() is None


@needs_db
def test_guidelines_seed_button(ctx):
    from app.models.careplan import CareplanGuideline
    assert _client(ctx, ctx.manager).post('/admin/protocols/guidelines/seed').status_code == 403
    adm = _client(ctx, ctx.admin)
    assert adm.post('/admin/protocols/guidelines/seed').status_code == 302
    assert CareplanGuideline.query.count() == len(cat.GUIDELINES)


@needs_db
def test_install_seeds_add_the_guidelines_once(ctx, no_wording):
    from app.commands.install import _seed_gpccmp_pipeline
    from app.models.careplan import CareplanGuideline
    _seed_gpccmp_pipeline()
    _seed_gpccmp_pipeline()
    assert CareplanGuideline.query.count() == len(cat.GUIDELINES)
    assert svc.live_version() is None   # the starter protocol is only a draft (test_starter_protocol)


def test_seeded_result_tokens_fit_the_measures_that_link_to_them():
    """Every laboratory token a catalogue measure names is seeded and passes that measure's code and unit check;
    no code is in two tokens (one result would fill both)."""
    from types import SimpleNamespace as NS
    from app.services.careplan_service import FACT_TOKENS, _KEY_RE
    seeded = {k: NS(key=k, loinc_codes=codes, expected_unit=unit) for k, _, codes, unit in cat.RESULT_TOKENS}
    linked = [(m[0], m[3]) for m in cat.MEASURES if m[3] and m[3] not in FACT_TOKENS]
    assert {t for _, t in linked} == {'ldl_c', 'cholesterol_total', 'hba1c_ngsp', 'uacr', 'urate'}
    for measure, token in linked:
        assert svc.token_check(NS(key=measure), seeded[token]) == svc.LINK_OK, measure
    codes = [c for t in seeded.values() for c in t.loinc_codes]
    assert len(codes) == len(set(codes)) and all(_KEY_RE.match(k) and k not in FACT_TOKENS for k in seeded)


@needs_db
def test_seed_result_tokens_leaves_the_practices_own_alone(ctx):
    from app.models.careplan import CareplanResultToken as T
    from app.services.protocol_wizard import seed_result_tokens
    ctx.db.session.add_all([
        T(key='acr', label='Ours', loinc_codes=['32294-1 '], expected_unit='mg/mmol', active=True),   # same code, other key
        T(key='urate', label='Edited', loinc_codes=['99999-9'], expected_unit='mmol/L', active=False)])  # same key, turned off
    ctx.db.session.commit()
    n = len(cat.RESULT_TOKENS)
    assert seed_result_tokens() == (n - 2, 2)
    assert seed_result_tokens() == (0, n)
    assert T.query.filter_by(key='uacr').first() is None
    urate = T.query.filter_by(key='urate').one()
    assert (urate.label, urate.loinc_codes, urate.active) == ('Edited', ['99999-9'], False)


@needs_db
def test_wizard_measures_have_their_tokens_on_a_new_installation(ctx, no_wording):
    from app.commands.install import _seed_gpccmp_pipeline
    from app.models.careplan import CareplanResultToken as T
    from app.services.careplan_service import ensure_fact_tokens
    _seed_gpccmp_pipeline()
    assert sum(bool(t.loinc_codes) for t in T.query) == len(cat.RESULT_TOKENS)
    svc.discard_draft()                             # the starter protocol, for a practice that prefers the wizard
    assert _client(ctx, ctx.admin).post('/admin/protocols/wizard', data=_all_answers()).status_code == 302
    assert svc.draft_version().sections_read is None
    ensure_fact_tokens()
    by_key = {t.key: t for t in T.query.all()}
    assert T.query.count() == len(by_key)
    status = {m.key: svc.link_status(m, by_key) for m in svc.measures() if m.token_key}
    assert set(status.values()) == {svc.LINK_OK}, status


@needs_db
def test_install_seeds_add_the_one_page_care_plan_once(ctx, no_wording, monkeypatch):
    """Both care plans as drafts with no model; GPCCMP v1 is in the top menu once an administrator activates it; the
    older draft's workflow only where its pages are switched on. All of v2's wording waits for the practice's approval."""
    import json
    from app.commands.install import _seed_gpccmp_pipeline
    from app.models.decisions import DecisionPage
    from app.models.pipeline import Pipeline
    from app.services import mapping_service, medicine_info, plan_phrases
    from app.commands.install import _care_plan_items_to_add
    monkeypatch.delenv('GRID_CARE_PLANS_ENABLED', raising=False)
    new = _care_plan_items_to_add()                 # what an upgrade's dry run lists before asking
    assert new[:2] == ['workflow: GPCCMP v1', 'workflow: GPCCMP v2'] and len(new) == 6
    _seed_gpccmp_pipeline()
    assert _care_plan_items_to_add() == []
    _seed_gpccmp_pipeline()
    plans = {p.name: p for p in Pipeline.query}
    assert set(plans) == {'GPCCMP v1', 'GPCCMP v2'} and DecisionPage.query.count() == 2
    for pl in plans.values():
        assert pl.status.value == 'draft' and pl.redaction_policy.value == 'redact_all' and pl.show_in_topnav == (pl.name == 'GPCCMP v1')
        assert [s.node_type for s in pl.steps] == ['decisions', 'data_assembly', 'prompt_assembly', 'inference', 'deredaction', 'compose']
        assert 'model_id' not in json.loads(pl.steps[3].config_json)
    for t, n in ((plan_phrases.HANDLES, len(plan_phrases.DEFAULT_HANDLES)), (plan_phrases.PHRASES, len(plan_phrases.DEFAULT_PHRASES)),
                 (medicine_info.TABLE, len(medicine_info.DEFAULTS))):
        rows, total = mapping_service.get_rows(t, page=1, per_page=5000)
        assert total == n and not any(plan_phrases.approved(r) for r in rows), t
    assert plan_phrases.load() == ([], [], []) and medicine_info.load() == {}
    monkeypatch.setenv('GRID_CARE_PLANS_ENABLED', 'true')
    _seed_gpccmp_pipeline()
    assert {p.name for p in Pipeline.query} == {'GPCCMP v1', 'GPCCMP v2', 'GP Chronic Condition Management Plan (draft)'}


@pytest.mark.parametrize('env, shown', [({}, True), ({'AI_ENABLED': 'true'}, False),
                                        ({'AI_ENABLED': 'true', 'GRID_CARE_PLANS_ENABLED': 'true'}, True), ({'GRID_CARE_PLANS_ENABLED': 'false'}, False)])
def test_the_grid_care_plan_stays_where_ai_is_off(env, shown):
    """The one-page plan needs AI, so a practice without it keeps the care plan it has."""
    import os
    import subprocess
    import sys
    base = {k: v for k, v in os.environ.items() if k not in ('AI_ENABLED', 'GRID_CARE_PLANS_ENABLED')}
    out = subprocess.run([sys.executable, '-c', 'from app.config import Config; print(Config.GRID_CARE_PLANS_ENABLED)'],
                         env={**base, 'SECRET_KEY': 'x' * 40, 'PRACTICE_TIMEZONE': 'Australia/Brisbane', **env}, capture_output=True, text=True)
    assert out.stdout.strip() == str(shown), out.stderr[-400:]


def test_no_patient_fits_two_groups():
    """Two specific groups that fit the same patient would leave the doctor to choose every time (ADR-250)."""
    from itertools import combinations
    for mkey, groups in cat.GROUPS.items():
        specific = [g for g in groups if g['rule'] and not g['rule'].get('always')]
        flags = {f for g in specific for part in g['rule'].values() for f in part}
        for n in range(len(flags) + 1):
            for on in combinations(sorted(flags), n):
                fits = [g['key'] for g in specific if svc.rule_matches(g['rule'], dict.fromkeys(on, 1))]
                assert len(fits) < 2, (mkey, on, fits)


def test_each_group_is_offered_only_its_own_options():
    adults, non_drinker = cat.GROUPS['alcohol'][1], cat.GROUPS['alcohol'][0]
    assert wiz.codes_for('alcohol', adults) == ['alcohol_nhmrc'] and 'alcohol_nil' in wiz.codes_for('alcohol', non_drinker)
    assert wiz.codes_for('ldl', cat.GROUPS['ldl'][0]) == [o['code'] for o in cat.OPTIONS['ldl']]
    answers, missing = wiz.read_answers(_all_answers({'g_alcohol_adults': 'alcohol_nil'}))
    assert missing == ['Alcohol: Other adults']


def test_help_example_gives_each_patient_one_target():
    """The rules printed in the help's worked example do what the text under it says."""
    import json
    from pathlib import Path
    text = (Path(__file__).parent.parent / 'app' / 'help' / 'practice-protocols.md').read_text()
    rows = re.findall(r'^\| .* \| (.+?) \| \d+ \| `(\{.*\})` \|$', text[text.index('{#example}'):text.index('{#wizard}')], re.M)
    rules = [(t, svc.validate_rule(json.loads(r))) for t, r in rows]
    assert len(rules) == 3
    def fits(*on): return [t for t, r in rules if not r.get('always') and svc.rule_matches(r, dict.fromkeys(on, 1))]
    assert fits('isIHD', 'isDiabetes') == ['< 1.4 mmol/L'] and fits('isDiabetes') == ['< 2.0 mmol/L'] and fits() == []
