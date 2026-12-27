"""Care plan handles, phrases and the GPCCMP v2 layout (ADR-240). Invented data only."""
import json
import re

import pytest

from app.services import decision_layouts as layouts
from app.services import decision_page_service as pages
from app.services import plan_phrases as pp
from app.services import plan_letter_seed as seed
from tests.test_decisions_step import first_choice
from tests.test_patient_targets import PID, ctx, needs_db  # noqa: F401

S = [{'ref': 'S1', 'label': 'You have angina. Not smoking helps.'}, {'ref': 'S2', 'label': 'We will arrange scans.'}]


def _letter(**kw):
    return layouts.parse_letter(json.dumps({'opening': [], 'health': [], 'you': [], 'team': [], 'gp_to_check': [], **kw}))


def test_slots_read_as_a_sentence():
    h = ['a history of stroke', 'peripheral artery disease', 'an aortic aneurysm']
    assert pp.fill('You have {conditions}.', h) == \
        'You have a history of stroke, peripheral artery disease and an aortic aneurysm.'
    assert pp.fill('Because of {your conditions}, rest.', h[:1]) == 'Because of your history of stroke, rest.'
    assert pp.fill('{Conditions} matter.', h[1:]) == 'Peripheral artery disease and an aortic aneurysm matter.'
    assert pp.fill('You have {conditions}.', []) is None and pp.fill('Call 000.', []) == 'Call 000.'


def test_starter_rows_fit_together():
    keys = [k for k, *_ in pp.DEFAULT_HANDLES]
    codes = [c for _, _, cs, _ in pp.DEFAULT_HANDLES for c in re.findall(r'\d+', cs)]
    assert len(keys) == len(set(keys)) and len(codes) == len(set(codes))
    for phrase, handles, source in pp.DEFAULT_PHRASES:
        assert set(pp._split(handles)) <= set(keys) and source
        assert not re.search(r'[{}]', pp.SLOT.sub('', phrase))


def test_the_test_page_is_sound_and_sends_no_targets():
    assert pages.check_definition(seed.PAGE) == []
    assert {p['id'] for p in seed.PAGE['parts'] if p.get('ai_tag')} == {'conditions', 'phrases', 'concerns'}
    swapped = {'parts': [p for p in seed.PAGE['parts'] if p['id'] != 'conditions']}
    assert pages.check_definition(swapped) == ['The phrases need the condition handles above them.']


def test_sentences_are_printed_word_for_word():
    placed, notes = layouts.place(_letter(health=['[S1].'], team=['S2']), S)
    assert placed['health'] == [S[0]['label']] and placed['team'] == [S[1]['label']] and notes == []


def test_a_missing_twice_placed_or_invented_sentence_is_put_right_and_said():
    placed, notes = layouts.place(_letter(opening=['[S1]'], health=['[S1]', '[S9]']), S)
    assert placed['opening'] == [S[0]['label']] and placed['health'] == [S[1]['label']] and len(notes) == 3


def test_a_sentence_said_again_is_found():
    assert layouts._restated([('x', 'You want to keep walking with your friends.')], [{'label': 'We will arrange regular scans.'}]) == []
    again = [('x', 'Not smoking helps protect your heart and blood vessels.')]
    assert layouts._restated(again, [{'label': 'Not smoking helps to protect your heart and blood vessels.'}])


def test_an_unreadable_letter_is_refused():
    assert layouts.parse_letter('Dear patient') is None and layouts.parse_letter('{"a": 1}') is None
    assert layouts.parse_letter('```json\n{"opening": "Hello."}\n```')['opening'] == ['Hello.']


# ── Database ──────────────────────────────────────────────────────────────────

@pytest.fixture
def trial(ctx, monkeypatch):  # noqa: F811
    from app.commands.decisions import seed_test_gpccmp
    from app.models.pipeline import Pipeline
    ctx.codes = {677: 'Stroke', 9533: 'Aortic root dilatation', 8084: 'Dilated aortic root', 4591: 'Metabolic syndrome'}
    monkeypatch.setattr(pp, 'coded_items', lambda pid: ctx.codes)
    monkeypatch.setattr(pages, '_facts', lambda pid: {'age': 61, 'sex': 'F'})
    for t in (pp.HANDLES, pp.PHRASES):              # the shared fixture doesn't clear mapping tables
        ctx.db.session.execute(ctx.db.text(f'DROP TABLE IF EXISTS mapdata_{t}'))
    ctx.db.session.commit()
    out = seed_test_gpccmp()
    assert seed_test_gpccmp()['made'] == []                                         # new rows only, once
    for t in (pp.HANDLES, pp.PHRASES):              # they arrive unapproved, and only approved rows are used (ADR-244)
        assert not any(pp.approved(r) for r in pp._rows(t))
        ctx.db.session.execute(ctx.db.text(f'UPDATE mapdata_{t} SET approved = true'))
    ctx.db.session.commit()
    ctx.pl = ctx.db.session.get(Pipeline, out['pipeline_id'])
    return ctx


def _post(trial, conditions, pick):
    """Affirm the page with these conditions and the phrases whose template contains one of `pick`."""
    from werkzeug.datastructures import MultiDict
    rec = pages.open_record(trial.pl, PID, trial.doc)
    page = pages.build(rec, trial.doc, {})
    d = MultiDict({'record': rec.id, 'affirmed': '1', 'affirmation_basis': 'patient', 'concerns': '', 'review': '3 months'})
    for p in page['parts']:
        if p['id'] == 'conditions':
            d.setlist('conditions', conditions)
        elif p['id'] == 'phrases':
            d.setlist('phrases', [i['key'] for i in p['items'] if any(w in i['template'] for w in pick)])
        elif p['type'] == 'targets':
            for r in p['rows']:
                d[f"t_{r['id']}"], d[f"tc_{r['id']}"] = 'cur' if r['current'] else 'none', str(r['current'].id) if r['current'] else ''
                if not r['current'] and 'none' not in {c['choice'] for c in r['choices']}:
                    d[f"t_{r['id']}"] = first_choice(r)
    pages.affirm(rec.id, trial.doc, {}, d)
    return rec


@needs_db
def test_codes_bring_handles_and_phrases_forward_unticked(trial):
    rec = pages.open_record(trial.pl, PID, trial.doc)
    parts = {p['id']: p for p in pages.build(rec, trial.doc, {})['parts']}
    assert [i['label'] for i in parts['conditions']['items'] if i['ticked']] == ['a history of stroke', 'a dilated aortic root']
    assert parts['conditions']['unnamed'] == ['Metabolic syndrome']           # coded, but no handle has its code
    shown = [i for i in parts['phrases']['items'] if i['label'] and {'stroke', 'aortic_root'} & set(i['handles'])]
    assert len(shown) >= 4 and not any(i['ticked'] for i in parts['phrases']['items'])


@needs_db
def test_only_ticked_phrases_with_a_ticked_condition_are_stored(trial):
    rec = _post(trial, ['stroke'], ['Not smoking, and keeping', 'heavy lifting'])
    stored = pages.part_value(rec, 'phrases')
    assert [s['ref'] for s in stored] == ['S1'] and stored[0]['label'].startswith('You have a history of stroke. Not smoking')
    sent = pages.ai_text(rec)
    assert 'S1: You have a history of stroke.' in sent and 'aortic' not in sent
    # Next time: the same sentence starts ticked; with another condition added it reads differently, so it doesn't.
    nxt = pages.build(pages.open_record(trial.pl, PID, trial.doc), trial.doc, {})['parts']
    assert [i['label'] for i in nxt[0]['items'] if i['ticked']] == ['a history of stroke']    # aortic root was left out
    assert [i['ticked'] for i in nxt[1]['items'] if 'Not smoking, and keeping' in i['template']] == [True]
    trial.codes[1534] = 'Coronary artery disease'
    nxt = pages.build(pages.open_record(trial.pl, PID, trial.doc), trial.doc, {})['parts']
    again = next(i for i in nxt[1]['items'] if 'Not smoking, and keeping' in i['template'])
    assert not again['ticked'] and again['changed']


@needs_db
def test_an_unreadable_history_is_said(trial):
    trial.codes = None
    part = pages.build(pages.open_record(trial.pl, PID, trial.doc), trial.doc, {})['parts'][0]
    assert part['failed'] and not any(i['ticked'] for i in part['items'])


@needs_db
def test_the_letter_prints_the_sentences_and_medui_the_rest(trial, monkeypatch):
    monkeypatch.setattr(layouts, '_medicines', lambda pid: [])
    monkeypatch.setattr(layouts, '_results', lambda pid: [])
    rec = _post(trial, ['stroke'], ['Not smoking, and keeping', 'Know the signs'])
    text, checks = layouts.gpccmp_letter(rec, json.dumps({'opening': ['This plan brings together what we talked about.'],
                                                          'health': ['[S1]', '[S2]']}))
    for s in pages.part_value(rec, 'phrases'):
        assert text.count(s['label']) == 1
    assert '[S' not in text and all(c['ok'] for c in checks), [c for c in checks if not c['ok']]
    _, checks = layouts.gpccmp_letter(rec, json.dumps({'you': ['[S1]', '[S2]', 'You are tired of diets.'], 'gp_to_check': ['Shy']}))
    assert {c['key'] for c in checks if not c['ok']} == {'lists', 'gp_to_check'}
    with pytest.raises(ValueError):
        layouts.gpccmp_letter(rec, 'Sorry')


@needs_db
def test_a_bad_row_is_left_out_and_named(trial):
    from app.services import mapping_service
    mapping_service.row_insert(pp.HANDLES, {'key': 'extra', 'handle': 'gout', 'item_codes': '677, x', 'active': True, 'approved': True})
    mapping_service.row_insert(pp.PHRASES, {'phrase': 'Hello {name}.', 'handles': 'stroke', 'active': True, 'approved': True})
    mapping_service.row_insert(pp.PHRASES, {'phrase': 'Hello.', 'handles': 'nobody', 'active': True, 'approved': True})
    handles, phrases, problems = pp.load()
    assert next(h for h in handles if h['key'] == 'extra')['codes'] == set()
    assert not any(p['phrase'].startswith('Hello') for p in phrases) and len(problems) >= 4


@needs_db
def test_new_starter_rows_are_added_once_and_leave_the_practices_rows_alone(trial):
    from app.services import mapping_service as ms
    rows = {t: ms.get_rows(t, page=1, per_page=5000)[0] for t in (pp.HANDLES, pp.PHRASES)}
    angina = next(r for r in rows[pp.HANDLES] if r['key'] == 'angina')
    trial.db.session.execute(trial.db.text(f"DELETE FROM mapdata_{pp.HANDLES} WHERE key IN ('gout', 'asthma', 'copd')"))
    trial.db.session.execute(trial.db.text(f"UPDATE mapdata_{pp.HANDLES} SET item_codes = '226, 281' WHERE id = {angina['id']}"))
    trial.db.session.execute(trial.db.text(f"DELETE FROM mapdata_{pp.PHRASES} WHERE phrase LIKE 'You have gout.%'"))
    trial.db.session.execute(trial.db.text(f"UPDATE mapdata_{pp.PHRASES} SET phrase = 'Ours.' WHERE phrase LIKE 'Know the signs%'"))
    trial.db.session.commit()
    assert pp.add_missing_rows() == {pp.HANDLES: 3, pp.PHRASES: 1}
    assert pp.add_missing_rows() == {pp.HANDLES: 0, pp.PHRASES: 0}
    trial.db.session.execute(trial.db.text(f'UPDATE mapdata_{pp.HANDLES} SET approved = true'))
    handles, phrases, problems = pp.load()
    by = {h['key']: h['codes'] for h in handles}
    assert 281 in by['angina'] and 281 not in by['asthma'] and 282 in by['asthma'] and problems == []
    assert len([p for p in phrases if p['phrase'] == 'Ours.']) == 1
    assert not any(p['phrase'].startswith('Know the signs') for p in phrases)            # a reworded row isn't added back


@needs_db
def test_the_page_says_so_when_no_name_is_approved(trial):
    trial.db.session.execute(trial.db.text(f'UPDATE mapdata_{pp.HANDLES} SET approved = false'))
    trial.db.session.commit()
    parts = pages.build(pages.open_record(trial.pl, PID, trial.doc), trial.doc, {})['parts']
    assert parts[0]['no_names'] and parts[0]['items'] == [] and parts[1]['items'] == []


@needs_db
def test_care_plan_workflows_are_renamed_once_and_still_found(trial):
    """ADR-249: only the names MedUI gave, with the prompt links following; a practice's own name is left alone."""
    import importlib.util
    import json
    from pathlib import Path
    from app.extensions import db
    from app.models.pipeline import Pipeline, PipelineStep
    from app.models.prompt import SystemPrompt, UserPrompt
    from app.commands.decisions import seed_gpccmp, seed_test_gpccmp
    path = next((Path(__file__).parent.parent / 'migrations' / 'versions').glob('e2f6b9c3a741*.py'))
    spec = importlib.util.spec_from_file_location('m249', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    v1, v2 = seed_gpccmp()['pipeline_id'], seed_test_gpccmp()['pipeline_id']
    step = PipelineStep.query.filter_by(pipeline_id=v2, node_type='prompt_assembly').one()
    step.config_json = json.dumps({**json.loads(step.config_json), 'system_prompt_name': 'GPCCMP v2'})
    db.session.flush()
    conn = db.session.connection()
    back = [(t, new, old) for t, old, new in m.NAMES], [(k, new, old) for k, old, new in m.TITLES]
    m.rename(conn, *back)
    db.session.expire_all()
    assert db.session.get(Pipeline, v2).name == 'testGPCCMP'
    assert UserPrompt.query.filter_by(name='GPCCMP One-Page Plan').one().system_prompt_name == 'GPCCMP One-Page Plan (wording only)'
    db.session.get(Pipeline, v1).name = 'Our care plan'
    db.session.flush()
    m.rename(conn, m.NAMES, m.TITLES)
    db.session.expire_all()
    assert db.session.get(Pipeline, v1).name == 'Our care plan' and db.session.get(Pipeline, v2).name == 'GPCCMP v2'
    for n in ('GPCCMP v1', 'GPCCMP v2'):
        assert UserPrompt.query.filter_by(name=n).one().system_prompt_name == n and SystemPrompt.query.filter_by(name=n).count() == 1
    assert json.loads(db.session.get(PipelineStep, step.id).config_json)['system_prompt_name'] == 'GPCCMP v2'
    assert seed_test_gpccmp()['made'] == []
    db.session.get(Pipeline, v1).name = 'GPCCMP v1'
    db.session.commit()


def test_starter_wording_names_no_practice():
    """The public edition ships these rows: nothing in them may read as another practice's approval (ADR-250)."""
    assert {s for _p, _h, s in pp.DEFAULT_PHRASES} == {'Draft, for the clinical lead to check'}
    assert all(any(p.startswith(new) for p, _h, _s in pp.DEFAULT_PHRASES) for new in pp.REWORDED)
