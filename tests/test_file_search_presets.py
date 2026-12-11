"""Search presets and the [TL] Timeline links (ADR-219). All values here are invented."""
from app.services.file_search import context as C
from app.services.file_search import matcher as M
from app.services.file_search import presets as P
from app.services.file_search import prompt_seed as seed


def _row(**kw):
    base = {'id': 7, 'label': 'Kidney history', 'conditions': 'ckd', 'item_codes': '9001, 9002',
            'search_terms': 'dialysis, nephrologist', 'any_terms': None, 'synonyms': None,
            'style': None, 'budget': None, 'workflow': None, 'menu': None, 'active': None}
    base.update(kw)
    return base


def test_row_blanks_mean_yes_for_any_synonyms_and_active_no_for_menu():
    p = P.from_row(_row())
    assert p.any and p.synonyms and not p.menu and p.coded and not p.in_menu
    assert p.conditions == ('ckd',) and p.item_codes == frozenset({9001, 9002})
    assert p.style is None and p.budget is None


def test_inactive_unlabelled_or_wordless_rows_are_skipped():
    assert P.from_row(_row(active=False)) is None
    assert P.from_row(_row(active='no')) is None
    assert P.from_row(_row(label='  ')) is None
    assert P.from_row(_row(search_terms='')) is None


def test_codes_and_conditions_parse_loosely():
    p = P.from_row(_row(conditions='CKD; ihd, ckd', item_codes='9001;x, 9002 ,'))
    assert p.conditions == ('ckd', 'ihd')
    assert p.item_codes == frozenset({9001, 9002})


def test_a_preset_covers_its_codes_and_its_conditions_codes():
    p = P.from_row(_row())
    assert P.codes_of(p, {'ckd': frozenset({100, 101}), 'ihd': frozenset({5})}) == {9001, 9002, 100, 101}
    by = P.by_item_code([p], {'ckd': frozenset({100})})
    assert set(by) == {9001, 9002, 100} and by[100] is p


def test_the_first_preset_wins_a_shared_code():
    a = P.from_row(_row(id=1, label='A', item_codes='5', conditions=''))
    b = P.from_row(_row(id=2, label='B', item_codes='5, 6', conditions=''))
    by = P.by_item_code([a, b], {})
    assert by[5] is a and by[6] is b


def test_canned_searches_and_menu_ticked_presets_are_in_the_menu():
    coded = P.from_row(_row(id=1))
    canned = P.from_row(_row(id=2, conditions='', item_codes=''))
    ticked = P.from_row(_row(id=3, menu=True))
    assert not canned.coded and canned.in_menu
    assert P.menu([coded, canned, ticked]) == [canned, ticked]
    assert P.by_item_code([canned], {}) == {}          # no [TL] link without codes


def test_preset_spec_passes_clean_spec_with_its_own_or_the_workflows_choices():
    p = P.from_row(_row(style='whole', budget=5000, any_terms=False, synonyms='false'))
    spec = C.clean_spec(p.spec())
    assert spec['terms'] == 'dialysis, nephrologist' and spec['label'] == 'Kidney history'
    assert spec['style'] == 'whole' and spec['budget'] == 5000
    assert spec['any'] is False and spec['synonyms'] is False
    blank = C.clean_spec(P.from_row(_row(style='odd')).spec(), {'style': 'passages', 'budget': '20000'})
    assert blank['style'] == 'passages' and blank['budget'] == 20000
    assert p.request() == 'Timeline of what is recorded about Kidney history.'


def test_heart_history_starting_row():
    row = P.DEFAULT_ROWS[0]
    p = P.from_row({'id': 1, **row})
    assert p.label == 'Heart history' and p.menu and p.coded
    assert set(p.conditions) == {'ihd', 'af', 'cardiomyopathy', 'pacemaker', 'revascularisation'}
    assert {1345, 3694, 4172, 2214, 4509} <= p.item_codes and len(p.item_codes) == 19
    q = M.parse(p.terms, synonyms=True)
    assert len(q.groups) == 14 and q.dropped == 0             # within the 20-term limit (ADR-218)
    assert not {'heart', 'cardiac'} & {g.text.lower() for g in q.groups}
    assert len(p.terms) <= M.MAX_CHARS and (p.style, p.budget) == ('passages', 20000)


def test_conditions_in_heart_history_exist_in_condition_codes():
    from app.services import condition_codes as CC
    for c in P.from_row({'id': 1, **P.DEFAULT_ROWS[0]}).conditions:
        assert c in CC.DEFAULTS


def test_timeline_request_has_the_placeholders_and_the_wording():
    t = seed.TL_USER_PROMPT
    for token in ('{{input.search_label}}', '{{data.file_search}}', '{{input.user_prompt}}'):
        assert token in t
    assert 'No interpretation, no assessment' in t and 'what was not searched' in t
    assert seed.TL_CLASSIFIER == '[TL]' and seed.TL_PIPELINE_NAME == 'Timeline'


def test_get_ignores_unknown_and_bad_ids(monkeypatch):
    p = P.from_row(_row(id=4))
    monkeypatch.setattr(P, 'presets', lambda: [p])
    assert P.get('4') is p and P.get(4) is p
    assert P.get('5') is None and P.get('x') is None and P.get(None) is None


def test_no_timeline_links_while_ai_is_switched_off(monkeypatch):
    from types import SimpleNamespace

    from flask import Flask

    from app.blueprints.clinical import routes as R
    p = P.from_row(_row(conditions=''))
    monkeypatch.setattr(P, 'presets', lambda: [p])
    monkeypatch.setattr(P, 'timeline_workflow', lambda: object())
    monkeypatch.setattr(P, 'by_item_code', lambda items: {9001: p})
    monkeypatch.setattr(R, 'current_user', SimpleNamespace(can_use_ai=True))
    rows = [{'ItemCode': 9001}, {'ItemCode': 5}]
    app = Flask(__name__)
    with app.app_context():
        assert R._timeline_links(rows) == {'9001': p}         # not set means on
        app.config['AI_ENABLED'] = False
        assert R._timeline_links(rows) == {}


def test_the_ask_ai_links_and_quick_reports_check_the_ai_switch():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / 'app' / 'templates'
    switch = "{% if config.get('AI_ENABLED', True) and "
    for name, rest in (
            ('file_search/page.html', 'current_user.can_use_ai %}'),
            ('file_search/_context.html', 'current_user.can_use_ai %}'),
            ('components/topnav.html',
             '(topnav_pipelines or topnav_presets) and current_user.can_use_ai %}')):
        assert switch + rest in (root / name).read_text(), name


def test_the_starting_rows_notes_stand_alone():
    for row in P.DEFAULT_ROWS:
        assert 'scope' not in row['note'] and '§' not in row['note']
