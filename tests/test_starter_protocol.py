"""The starter protocol (ADR-282): the data, loading it once as a draft, and accepting it section by section.
Invented people only. The database part needs MEDUI_TEST_DATABASE_URL (a throwaway *_test database)."""
import re
from datetime import date, timedelta

import pytest

from app.services import protocol_catalogue as cat
from app.services import protocol_sections as ps
from app.services import protocol_service as svc
from app.services import starter_protocol as sp
from test_practice_protocols import _client, ctx, needs_db  # noqa: F401
from test_protocol_wizard import _all_answers, no_wording  # noqa: F401

CODES = {o[1]: o for o in sp.OPTIONS}


def test_every_option_is_valid_and_cites_known_guidelines():
    measures = {m[0] for m in cat.MEASURES}
    assert len(CODES) == len(sp.OPTIONS) == 19 and {o[0] for o in sp.OPTIONS} == measures
    assert sp.PRACTICE_CHOICES <= set(CODES)
    for mkey, code, label, wording, group, rule, priority, gp_sets, why, citations in sp.OPTIONS:
        svc.validate_rule(rule)
        assert label and wording and group, code
        assert all(g in cat.GUIDELINES and section and quote for g, section, quote in citations), code
        assert citations or code in sp.PRACTICE_CHOICES, code             # no uncited target passes as a guideline's
        assert (code in sp.PRACTICE_CHOICES) == (why or '').startswith('Practice choice'), code


def test_nothing_names_a_practice_or_its_working_notes():
    from app.services import medicine_info, plan_phrases
    text = repr((sp.OPTIONS, sp.NOTE, cat.MODULES, cat.PREVENTION, cat.GUIDELINES, plan_phrases.DEFAULT_HANDLES,
                 plan_phrases.DEFAULT_PHRASES, medicine_info.DEFAULTS))
    for bad in (r'\bDecision \d', r'[Pp]ractice (library|plans|protocol v)', r'\bv[1-9]\b', r'[Cc]linical policy', r'Management Plan library',
                r'Reviewed by', r'Approved by', r'2024 plans', r'@', r'\b0[2-478]\d{8}\b', r'\(0\d\)', r'\bDr [A-Z]'):
        assert not re.search(bad, text), bad


def _default(mkey, flags):
    from types import SimpleNamespace as NS
    options = [NS(id=i, code=o[1], default_rule=o[5], priority=o[6]) for i, o in enumerate(sp.OPTIONS) if o[0] == mkey]
    chosen = svc.default_option(options, flags)
    return chosen and chosen.code


def test_each_patient_is_offered_one_target():
    assert _default('ldl', {'isIHD': 1, 'isDiabetes': 1}) == 'ldl_ascvd' and _default('ldl', {'isHT': 1}) == 'ldl_high'
    assert _default('ldl', {}) == 'ldl_aspirational' and _default('cholesterol_total', {'isHT': 1}) == 'tc_high_risk'
    assert _default('bp', {'isHT': 1}) == 'bp_general' and _default('bp', {'isCKDRecorded': 1}) == 'bp_high_risk'
    assert _default('weight', {'isBMI25plus': 1}) == 'weight_bmi25' and _default('weight', {'isBMI25plus': 1, 'isAge70plus': 1}) is None
    assert _default('hba1c', {}) is None and _default('home_bgl', {'isDiabetes': 1}) is None


@needs_db
def test_a_new_installation_gets_a_draft_nobody_uses(ctx, no_wording):
    from app.commands.install import _care_plan_items_to_add, _seed_gpccmp_pipeline
    assert any('starter protocol' in line for line in _care_plan_items_to_add())
    _seed_gpccmp_pipeline()
    d = svc.draft_version()
    assert (len(d.options), len(d.modules), len(d.prevention)) == (19, 16, 10) and d.sections_read == {}
    assert svc.live_version() is None
    weight = next(o.measure for o in d.options if o.code == 'weight_bmi25')
    assert weight.scope.value == 'protocol'
    from app.models.careplan import CareplanResultToken
    by_key = {t.key: t for t in CareplanResultToken.query}
    assert {svc.link_status(m, by_key) for m in svc.measures() if m.token_key} == {svc.LINK_OK}
    assert sum(len(o.citations) for o in d.options) == sum(len(o[9]) for o in sp.OPTIONS)
    _seed_gpccmp_pipeline()
    assert len(svc.all_versions()) == 1
    svc.discard_draft()                                      # a practice that doesn't want it isn't given it again…
    assert not any('starter protocol' in line for line in _care_plan_items_to_add())
    _seed_gpccmp_pipeline()
    assert svc.all_versions() == []
    adm = _client(ctx, ctx.admin)                            # …but can ask for it
    assert 'Load the starter protocol' in adm.get('/admin/protocols/').get_data(as_text=True)
    adm.post('/admin/protocols/draft/starter')
    assert svc.draft_version().sections_read == {}


@needs_db
def test_an_upgrade_leaves_a_practices_own_protocol_alone(ctx, no_wording):
    from app.commands.install import _seed_gpccmp_pipeline
    _client(ctx, ctx.admin).post('/admin/protocols/wizard', data=_all_answers())
    mine = svc.draft_version()
    assert mine.sections_read is None
    _seed_gpccmp_pipeline()
    assert [v.id for v in svc.all_versions()] == [mine.id]
    svc.approve(ctx.admin, date.today() + timedelta(days=300))     # its own draft needs only the sign-off, as before
    assert svc.live_version().id == mine.id


@needs_db
def test_approval_waits_for_every_section(ctx):
    v = sp.load()
    adm = _client(ctx, ctx.admin)
    url = f'/admin/protocols/draft/{v.id}/section'
    all_sections = ps.sections(v)
    assert len(all_sections) == 11 + 6 + 16 + 10 and len({s['key'] for s in all_sections}) == 43
    assert {s['key'][7:] for s in all_sections if s['choice']} == sp.PRACTICE_CHOICES
    for tab, words in (('measures', 'Leave out'), ('modules', 'Read and accepted'), ('prevention', 'Read and accepted')):
        body = adm.get(f'/admin/protocols/?tab={tab}').get_data(as_text=True)
        assert words in body and '0 of 43 sections accepted' in body and body.count('class="pp-accept ') == sum(s['tab'] == tab for s in all_sections)
    versions = adm.get('/admin/protocols/?tab=versions').get_data(as_text=True)
    assert '43 sections are' in versions and 'Approve version' not in versions

    assert [s['key'] for s in all_sections[:2]] == ['choice:bp_high_risk', 'measure:bp']     # as they stand on the page
    first = all_sections[0]
    assert _client(ctx, ctx.manager).post(url, data=first).status_code == 403
    r = _client(ctx, ctx.admin).post(url, data=dict(key=first['key'], digest=first['digest']))
    assert r.headers['Location'].endswith('#' + all_sections[1]['anchor'])       # on to the next one waiting
    due = (date.today() + timedelta(days=365)).isoformat()
    adm.post('/admin/protocols/draft/approve', data={'review_due_on': due, 'attest': '1'})
    assert svc.live_version() is None
    for s in ps.sections(svc.draft_version()):
        last = ps.accept(v.id, s['key'], s['digest'], ctx.admin)
    assert last is None
    assert 'Approve version' in adm.get('/admin/protocols/?tab=versions').get_data(as_text=True)
    adm.post('/admin/protocols/draft/approve', data={'review_due_on': due, 'attest': '1'})
    assert svc.live_version().id == v.id
    record = adm.get(f'/admin/protocols/record?v={v.id}').get_data(as_text=True)
    assert '43 of 43 sections by Admin' in ' '.join(record.split())
    with pytest.raises(svc.ProtocolError):
        ps.undo(v.id, first['key'])                          # an approved version's record doesn't change
    assert svc.start_draft(ctx.admin).sections_read is None       # its successors are the practice's own


@needs_db
def test_a_changed_section_waits_again(ctx):
    from app.models.protocol import ProtocolOption
    v = sp.load()
    seen = {s['key']: s for s in ps.sections(v)}
    for key in ('measure:ldl', 'choice:ldl_high', 'module:gout', 'measure:bp'):
        ps.accept(v.id, key, seen[key]['digest'], ctx.admin)
    o = ProtocolOption.query.filter_by(version_id=v.id, code='ldl_high').one()
    svc.update_option(o, {'label': '< 1.8 mmol/L'})
    svc.update_module(next(m for m in v.modules if m.condition_key == 'gout'), {'goals': 'Fewer attacks.'})
    read = {s['key'] for s in ps.sections(v) if s['read']}
    assert read == {'measure:bp'}
    with pytest.raises(svc.ProtocolError, match='changed since you opened'):
        ps.accept(v.id, 'choice:ldl_high', seen['choice:ldl_high']['digest'], ctx.admin)    # a page opened before the edit
    ps.undo(v.id, 'measure:bp')
    assert not any(s['read'] for s in ps.sections(v))
    r = _client(ctx, ctx.admin).post(f'/admin/protocols/draft/{v.id}/section', data=dict(key='module:gout', digest='old'))
    assert r.status_code == 302 and '#mod-' in r.headers['Location']


@needs_db
def test_a_practice_choice_can_be_left_out_and_put_back(ctx):
    v = sp.load()
    adm, url = _client(ctx, ctx.admin), f'/admin/protocols/draft/{v.id}/section'
    seen = {s['key']: s for s in ps.sections(v)}
    ps.accept(v.id, 'measure:bp', seen['measure:bp']['digest'], ctx.admin)
    adm.post(url, data=dict(key='choice:bp_high_risk', digest='old', leave_out='1'))
    assert ps.left_out(v) == {}                                             # not as it stood when the page was opened
    r = adm.post(url, data=dict(key='choice:bp_high_risk', digest=seen['choice:bp_high_risk']['digest'], leave_out='1'))
    assert r.headers['Location'].endswith('#' + seen['measure:bp']['anchor'])       # the rest of that measure is read again
    assert ps.left_out(svc.draft_version()) == {'bp': [{'code': 'bp_high_risk', 'label': '< 130/80 mmHg'}]}
    bp = [o for o in svc.draft_version().options if o.measure.key == 'bp']
    assert svc.default_option(bp, {'isDiabetes': 1}).code == 'bp_general'
    for code in ('tc_high_risk', 'tc_aspirational'):
        ps.leave_out(v.id, f'choice:{code}', seen[f'choice:{code}']['digest'])
    assert 'measure:cholesterol_total' not in {s['key'] for s in ps.sections(v)}     # a measure with no target left has nothing to accept
    body = adm.get('/admin/protocols/?tab=measures').get_data(as_text=True)
    assert body.count('Practice choice left out:') == 3 and body.count('>Put back<') == 3
    adm.post(url, data=dict(put_back='bp_high_risk'))
    back = {s['key']: s for s in ps.sections(svc.draft_version())}
    assert back['choice:bp_high_risk']['digest'] == seen['choice:bp_high_risk']['digest'] and not back['choice:bp_high_risk']['read']
    for bad in ('bp_high_risk', 'bp_general', 'nothing'):                   # there already, not a choice, unknown
        with pytest.raises(svc.ProtocolError):
            ps.put_back(v.id, bad)
    with pytest.raises(svc.ProtocolError):
        ps.leave_out(v.id, 'measure:ldl', seen['measure:ldl']['digest'])


@needs_db
def test_a_target_added_without_a_guideline_is_a_practice_choice(ctx):
    from app.models.protocol import ProtocolMeasure
    v = sp.load()
    svc.add_option(v, ProtocolMeasure.query.filter_by(key='waist').one(), {'code': 'waist_ours', 'label': 'Under 100 cm'})
    assert 'choice:waist_ours' in {s['key'] for s in ps.unread(v)}
