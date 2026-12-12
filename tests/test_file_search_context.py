"""File Search as AI context, phase 1 (ADR-213). All values here are invented."""
import json
from datetime import date

import pytest
from flask import Flask

from app.services.file_search import context as C
from app.services.file_search import matcher as M
from app.services.file_search import service as S
from app.services.file_search import sources as SRC


def _hit(key, when, text, word='metformin', score=1.0, kind='Progress note'):
    q = M.parse(word)
    it = SRC.Item('notes', kind, key, when, f'Title {key}', text)
    m = M.match(q, text)
    return S.Hit(it, m.kind, m.term, m.count, score, M.snippet(text, m), S._full(text, m))


def _result(hits):
    cov = SRC.Coverage()
    sc = cov.source('notes', 'Progress notes')
    sc.total, sc.searched = 10, 8
    sc.gap('confidential in BP', 2)
    cov.unread_documents = 3
    return S.SearchResult(query=M.parse('metformin'), hits=hits, coverage=cov,
                          caps=S.Capabilities(False, False, False), ms=5, items_searched=10)


FIXED = C.fixed_nodes(
    {'AGE': 67, 'GENDER': 'Female', 'HEIGHTVALUE': 1.62, 'HEIGHT_DATE': '2025-08-14',
     'WEIGHTVALUE': 78.4, 'WEIGHT_DATE': '2026-11-28', 'BP': '128/76', 'BP_DATE': '2026-11-28',
     'LAST_eGFR': '>90', 'LAST_eGFR_DATE': '2026-10-02', 'NAME': 'Patient', 'INTERNALID': 99},
    [{'YR': '2011', 'ItemText': 'TYPE 2 DIABETES', 'Status': 'Active'},
     {'YR': '', 'ItemText': 'APPENDICITIS', 'Status': 'Inactive'},
     {'YR': '2018', 'ItemText': 'FRACTURED WRIST (L)', 'Status': 'Inactive'}],
    {'date': date(2026, 10, 2), 'value': '7.1', 'unit': '%'})


def test_fixed_nodes_shape_units_and_nulls():
    assert FIXED['deid_demographics'] == {'age_years': 67, 'sex': 'F'}
    assert FIXED['vitals'] == {'height_m': 1.62, 'height_date': '2025-08-14', 'weight_kg': 78.4,
                               'weight_date': '2026-11-28', 'bp': '128/76', 'bp_unit': 'mmHg',
                               'bp_date': '2026-11-28'}
    assert FIXED['key_results']['egfr'] == '>90'          # as the laboratory wrote it
    assert FIXED['key_results']['last_hba1c_unit'] == '%'
    assert FIXED['history']['active'] == [{'diagnosis': 'TYPE 2 DIABETES', 'year': 2011}]
    assert {'diagnosis': 'APPENDICITIS', 'year': None} in FIXED['history']['inactive']
    assert len(FIXED['history']['inactive']) == 2          # every inactive item, no cap
    assert 'Patient' not in json.dumps(FIXED) and '99' not in json.dumps(FIXED)


def test_fixed_nodes_when_nothing_is_recorded():
    f = C.fixed_nodes(None, None, None)
    assert f['deid_demographics'] == {'age_years': None, 'sex': None}
    assert set(f['vitals'].values()) == {None}
    assert set(f['key_results'].values()) == {None}
    assert f['history'] == {'active': [], 'inactive': []}


def test_passages_join_overlapping_windows_and_mark_gaps():
    text = 'a ' * 300 + 'metformin started. ' + 'b ' * 20 + 'metformin increased. ' + 'c ' * 300
    h = _hit('v1', date(2020, 1, 1), text)
    p = C.passages(h.full, side=60)
    assert p.startswith('… ') and p.endswith(' …')
    assert p.count('metformin') == 2 and ' … ' not in p.strip('… ')   # one window: they overlap
    far = 'metformin ' + 'x ' * 500 + 'metformin again'
    p2 = C.passages(_hit('v2', date(2020, 1, 1), far).full, side=40)
    assert p2.count(' … ') == 1


def _ranked_hits():
    hits = [_hit(f'v{i}', date(2010 + i, 1, 1), f'note {i}: metformin ' + 'word ' * 200, score=1.0 - i / 20)
            for i in range(10)]
    return hits, sorted(hits, key=lambda h: h.score, reverse=True)


def test_pack_first_last_not_repeated_budget_whole_items_and_date_order():
    hits, ranked_hits = _ranked_hits()
    result = _result(hits)
    first, last, ranked = C.parts(result, ranked_hits, 'whole')
    assert first['date'] == '2010-01-01' and last['date'] == '2019-01-01'
    assert len(ranked) == 8 and all(e['date'] not in ('2010-01-01', '2019-01-01') for e in ranked)
    searched = C.searched_node(result)
    unlimited = C.pack(FIXED, searched, first, last, ranked, None)
    assert unlimited.included == 8 and unlimited.doc['best_match']['truncated_at'] is None
    total = unlimited.doc['best_match']['total']['tokens_est']
    budget = total - 700                                   # room for all but a couple
    r = C.pack(FIXED, searched, first, last, ranked, budget)
    best = r.doc['best_match']
    assert 0 < r.included < 8
    assert C.tokens(C.dumps(r.doc)) <= budget + 5          # estimate of the whole stays in budget
    assert sorted(e['rank'] for e in best['items']) == [e['rank'] for e in ranked[:r.included]]  # chosen by rank
    assert [e['date'] for e in best['items']] == sorted(e['date'] for e in best['items'])  # listed by date
    assert best['truncated_at'].endswith(f'out of {total:,} tokens'.replace(',', ' '))
    assert best['included']['items'] == r.included and best['total']['items'] == 8


def test_tiny_budget_is_over_and_includes_no_best_matches():
    hits, ranked_hits = _ranked_hits()
    first, last, ranked = C.parts(_result(hits), ranked_hits, 'whole')
    r = C.pack(FIXED, C.searched_node(_result(hits)), first, last, ranked, 100)
    assert r.over_budget and r.included == 0


def test_searched_node_says_what_was_not_searched():
    s = C.searched_node(_result([]))
    assert s['terms'] == ['metformin'] and s['mode'] == 'any'
    assert s['not_searched']['by_reason'] == {'confidential in BP': 2}
    assert s['not_searched']['documents_not_read'] == 3
    assert 'terms_ignored' not in s           # only when some were past the limit


def test_searched_node_names_ignored_terms():
    r = _result([])
    r.query = M.parse(' '.join(f'word{i}' for i in range(M.MAX_TERMS + 2)), synonyms=False)
    s = C.searched_node(r)
    assert s['terms_ignored']['terms'] == ['word20', 'word21']
    assert 'first 20 terms' in s['terms_ignored']['note']


def test_size_counts_json_share():
    s = C.size({'text': 'one two three'})
    assert s['words'] == 3 and s['value_chars'] == 13 and s['chars'] == len('{"text":"one two three"}')
    assert 0 < s['overhead_pct'] < 100 and s['tokens'] == C.tokens('{"text":"one two three"}')


@pytest.fixture
def app_ctx():
    app = Flask('ctx_test')
    with app.app_context():
        yield app


def test_estimates_size_every_choice_without_redacting(app_ctx, monkeypatch):
    def no_redact(*a, **k):
        raise AssertionError('estimates must not redact')
    monkeypatch.setattr(C, 'redactor', no_redact)
    monkeypatch.setattr(C, '_check', no_redact)
    hits, ranked_hits = _ranked_hits()
    rows = C.estimates(1, _result(hits), ranked_hits, fixed=FIXED)
    assert len(rows) == len(C.BUDGETS) * len(C.STYLES)
    assert all(set(r) == {'style', 'budget', 'included', 'total', 'tokens', 'over_budget'} for r in rows)
    nolimit = [r for r in rows if r['budget'] is None]
    assert all(r['included'] == r['total'] for r in nolimit)


def test_preview_redacts_once_and_logs_numbers_only(app_ctx, monkeypatch):
    calls = []

    def fake_redactor(pid):
        return _redactor(calls), {'ok': True}
    monkeypatch.setattr(C, 'redactor', fake_redactor)
    monkeypatch.setattr(C, '_check', lambda text, pid: {'top_tier': None, 'hits': 0, 'by_tier': {}})
    monkeypatch.setattr(S, 'order', lambda hits, view: hits)
    hits, _ = _ranked_hits()
    p = C.preview(1, _result(hits), 'passages', None, fixed=FIXED)
    assert 'searched' in calls[0]                       # the terms are redacted too
    assert p.built.redact_calls == len(calls) == 2      # no limit: the fixed parts, then one batch
    assert 'metformin' in p.shown['full'] and 'metformin' not in p.shown['redacted']
    json.loads(p.shown['redacted'])                     # still valid JSON
    assert p.built.included == p.built.total and p.built.doc['best_match']['truncated_at'] is None
    detail = json.dumps(p.as_detail())
    assert 'metformin' not in detail and 'note ' not in detail and 'DIABETES' not in detail


def test_redact_all_is_shared_with_the_pipeline():
    from app.services.pipeline.nodes import data_assembly
    import inspect
    src = inspect.getsource(data_assembly.DataAssemblyNode.execute)
    assert 'redact_all(raw_data, patient_id, self._vault)' in src
    assert 'redact_all' in inspect.getsource(C.redactor)


def test_full_twin_takes_the_same_items():
    hits, ranked_hits = _ranked_hits()
    result = _result(hits)
    first, last, ranked = C.parts(result, ranked_hits, 'whole')
    searched = C.searched_node(result)
    r = C.pack(FIXED, searched, first, last, ranked, 3000)
    ranks = {e['rank'] for e in r.doc['best_match']['items']}
    twin = C.pack(FIXED, searched, first, last, ranked, 3000, only=ranks)
    assert {e['rank'] for e in twin.doc['best_match']['items']} == ranks


# ── Searched context in an AI run (ADR-215). All values invented. ────────────

def test_clean_spec_fills_defaults_and_checks_values():
    s = C.clean_spec({'terms': '  metformin  '})
    assert s == {'label': 'metformin', 'terms': 'metformin', 'any': True, 'synonyms': True,
                 'close': True, 'categories': ['history', 'notes'], 'exclude_mapped': True, 'style': 'passages',
                 'budget': 10000}
    s = C.clean_spec({'terms': 'x', 'budget': 'none', 'style': 'whole', 'any': False,
                      'categories': ['ai', 'bogus'], 'label': 'Invented'})
    assert s['budget'] is None and s['style'] == 'whole' and not s['any']
    assert s['categories'] == ['ai'] and s['label'] == 'Invented'
    assert C.clean_spec({'terms': 'x', 'budget': 123})['budget'] == 10000      # not one of the four
    assert C.clean_spec({'terms': 'x', 'close': False})['close'] is False
    assert C.clean_spec({'terms': 'x', 'synonyms': 'yes'})['synonyms'] is True  # not a bool: default
    # The workflow's defaults come before the built-in ones.
    s = C.clean_spec({'terms': 'x'}, {'style': 'whole', 'budget': 'none'})
    assert s['style'] == 'whole' and s['budget'] is None
    assert C.clean_spec({'terms': 'x'}, {'budget': '20000'})['budget'] == 20000
    for bad in (None, 'metformin', {}, {'terms': '  '}, {'terms': 'x', 'categories': []}):
        with pytest.raises(C.SpecError):
            C.clean_spec(bad)


def test_model_limit():
    assert C.model_limit(None) == 20000
    assert C.model_limit(16000) == 10000
    assert C.model_limit(800) == 1000


def _fake_search(monkeypatch, hits):
    result = _result(hits)
    monkeypatch.setattr(S, 'run', lambda *a, **k: result)
    monkeypatch.setattr(C, 'load_fixed', lambda pid: FIXED)
    return result


def _redactor(calls):
    def fn(data):
        calls.append(data)
        return json.loads(json.dumps(data, default=str).replace('metformin', '[Redacted X]'))
    return fn


def test_build_for_run_redacts_only_what_can_fit(app_ctx, monkeypatch):
    hits = [_hit(f'n{i}', date(2020, 1, 1 + i), ('metformin ' + 'word ' * 300) * 2) for i in range(25)]
    _fake_search(monkeypatch, hits)
    calls = []
    spec = C.clean_spec({'terms': 'metformin', 'style': 'whole', 'budget': 5000})
    out = C.build_for_run(1, spec, None, _redactor(calls))
    assert out.budget == 5000 and out.total == 23 and 0 < out.included < 23
    assert C.tokens(C.dumps(out.doc)) <= 5000
    redacted_items = sum(len(c) for c in calls[1:])
    assert redacted_items < 23                         # the rest were never redacted
    best = out.doc['best_match']
    assert best['total'] == {'items': 23} and 'more matches left out' in best['truncated_at']
    assert 'metformin' not in C.dumps(out.doc) and 'metformin' in C.dumps(out.full_doc)
    assert out.doc['searched']['label'] == '[Redacted X]'        # the label is redacted too
    assert out.full_doc['searched']['label'] == 'metformin'
    # The model's limit caps any budget.
    out = C.build_for_run(1, {**spec, 'budget': None}, 3200, _redactor([]))
    assert out.budget == 2000


def test_build_for_run_everything_fits(app_ctx, monkeypatch):
    _fake_search(monkeypatch, [_hit(f'n{i}', date(2021, 1, 1 + i), 'metformin started') for i in range(4)])
    out = C.build_for_run(1, C.clean_spec({'terms': 'metformin'}), None, _redactor([]))
    assert out.included == out.total == 2 and out.doc['best_match']['truncated_at'] is None


def _node_run(monkeypatch, config, input_data, policy='redact_all'):
    from app.services.pipeline.context import WorkflowContext
    from app.services.pipeline.nodes import data_assembly as DA
    from app.utils.token_vault import TokenVault
    seen = {}

    def fake_build(pid, spec, ctx_tokens, redact_fn):
        seen['spec'] = spec
        return C.RunContext(doc={'searched': {'terms': ['[Redacted X]']}}, full_doc={}, budget=10000,
                            included=3, total=5, results=7)
    monkeypatch.setattr(C, 'build_for_run', fake_build)
    node = DA.DataAssemblyNode(vault=TokenVault('test-run'))
    ctx = WorkflowContext(run_id='r1', patient_id=1, redaction_policy=policy, input=input_data,
                          metadata={'context_tokens': None})
    return node.execute(ctx, config), seen


def test_data_assembly_searched_context(monkeypatch):
    app = Flask('da_test')
    app.config['BPSDB_URI'] = 'invented'
    with app.app_context():
        # Off: a search spec is refused.
        with pytest.raises(ValueError, match='does not use searched context'):
            _node_run(monkeypatch, {}, {'search': {'terms': 'metformin'}})
        # Always: searched, with the workflow's defaults; the document is in data.file_search too.
        ctx, seen = _node_run(monkeypatch, {'searched_context': 'always', 'search_style': 'whole'},
                              {'search': {'terms': 'metformin'}}, policy='redact_none')
        assert seen['spec']['style'] == 'whole'
        assert json.loads(ctx.data['file_search']) == {'searched': {'terms': ['[Redacted X]']}}
        assert ctx.data['blocks'] == [{'File Search': {'searched': {'terms': ['[Redacted X]']}}}]
        assert ctx.metadata['search']['included'] == 3 and not ctx.is_redacted
        # Always with no spec: the run stops, saying why.
        with pytest.raises(ValueError):
            _node_run(monkeypatch, {'searched_context': 'always'}, {}, policy='redact_none')


def test_data_assembly_source_none(monkeypatch):
    from app.services.pipeline.context import WorkflowContext
    from app.services.pipeline.nodes import data_assembly as DA
    from app.services.redaction_service import RedactionService
    from app.utils.token_vault import TokenVault
    app = Flask('da_none')
    app.config['BPSDB_URI'] = 'invented'
    monkeypatch.setattr(RedactionService, 'get_identifiers', staticmethod(lambda pid: ['Invented']))
    with app.app_context():
        node = DA.DataAssemblyNode(vault=TokenVault('t2'))
        ctx = node.execute(WorkflowContext(run_id='r2', patient_id=1), {'source': 'none'})
        assert ctx.data == {'blocks': []} and ctx.is_redacted and ctx.is_hcp_redacted


def test_build_for_run_stops_when_nothing_matched(app_ctx, monkeypatch):
    _fake_search(monkeypatch, [])
    with pytest.raises(C.SpecError, match='found nothing'):
        C.build_for_run(1, C.clean_spec({'terms': 'metformin'}), None, _redactor([]))
