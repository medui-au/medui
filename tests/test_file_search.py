"""Full Patient File Search (ADR-212). All text here is invented."""
from app.services.file_search import matcher as M


# ── matcher ───────────────────────────────────────────────────────────────────

def test_exact_phrase_and_synonym_kinds():
    q = M.parse('heart failure')
    assert [g.text for g in q.groups] == ['heart failure']      # a listed condition stays one term
    assert 'ccf' in q.synonyms
    assert M.match(q, 'Known heart  failure, stable.').kind == 'exact'
    assert M.match(q, 'Background CCF.').kind == 'synonym'


def test_phrase_words_may_be_split_by_punctuation():
    q = M.parse('heart failure')
    assert M.match(q, 'heart-failure clinic').kind == 'exact'


def test_word_start_for_long_words_only():
    assert M.match(M.parse('diabet'), 'Type 2 diabetes').kind == 'exact'
    assert M.match(M.parse('af', synonyms=False), 'review after lunch') is None
    assert M.match(M.parse('af'), 'paroxysmal AF.').kind == 'exact'


def test_word_start_not_middle():
    assert M.match(M.parse('betes'), 'diabetes') is None


def test_spaces_and_commas_are_the_same():
    a, b = M.parse('metformin renal'), M.parse('metformin, renal')
    assert [g.text for g in a.groups] == [g.text for g in b.groups] == ['metformin', 'renal']


def test_all_needs_every_term():
    q = M.parse('metformin renal', mode='all')
    m = M.match(q, 'Metformin held. Renal function repeat in 3 months.')
    assert m.kind == 'all_words'
    assert m.count == 2
    assert M.match(q, 'Metformin continued.') is None


def test_any_needs_one_term_and_ranks_more_terms_higher():
    q = M.parse('metformin renal gliclazide')
    one = M.match(q, 'Metformin continued.')
    two = M.match(q, 'Metformin held, renal function down.')
    assert (one.kind, one.found, one.total) == ('some', 1, 3)
    assert one.term == 'metformin'
    assert M.score(two) > M.score(one)
    every = M.match(q, 'Metformin and gliclazide; renal review.')
    assert every.kind == 'all_words' and M.score(every) > M.score(two)
    assert M.match(q, 'Nothing relevant.') is None
    hf = M.match(M.parse('heart failure, metformin'), 'Background CCF.')
    assert (hf.kind, hf.term) == ('some', 'heart failure (as ccf)')


def test_terms_side_by_side_rank_first():
    q = M.parse('renal function', synonyms=False)
    assert M.match(q, 'renal function stable').kind == 'exact'
    assert M.match(q, 'function of the renal team').kind == 'all_words'


def test_quotes_are_an_exact_phrase():
    q = M.parse('"hearing impaired"')
    assert [(g.text, g.quoted) for g in q.groups] == [('hearing impaired', True)]
    assert M.match(q, 'Patient is hearing impaired.').kind == 'exact'
    assert M.match(q, 'impaired hearing') is None
    assert M.match(q, 'hearing impairedness') is None              # whole words inside quotes
    assert not M.parse('"heart failure"').synonyms
    assert M.match(M.parse('"heart failure"'), 'Background CCF.') is None


def test_quotes_mix_with_words():
    q = M.parse('"hearing impaired" aid', mode='all')
    assert [g.label for g in q.groups] == ['"hearing impaired"', 'aid']
    assert M.match(q, 'Hearing impaired; hearing aid fitted.') is not None
    assert M.match(q, 'Hearing aid fitted.') is None


def test_terms_list_includes_synonyms():
    q = M.parse('heart failure, metformin')
    terms = q.terms
    assert terms[0] == ('heart failure', False)
    assert ('ccf', True) in terms
    assert ('metformin', False) in terms


def test_single_listed_word_brings_its_synonyms():
    q = M.parse('af')
    assert 'atrial fibrillation' in q.synonyms
    assert M.match(q, 'atrial fibrillation on warfarin').kind == 'synonym'


def test_comma_ends_a_condition_run():
    q = M.parse('heart, failure')
    assert [g.text for g in q.groups] == ['heart', 'failure']


def test_empty_query_and_text():
    assert M.parse('   ').empty
    assert M.parse(', , ""').empty
    assert M.match(M.parse('x'), None) is None


def test_too_many_terms_are_dropped_counted_and_named():
    words = [f'word{i}' for i in range(M.MAX_TERMS + 3)]
    q = M.parse(' '.join(words) + ' word21 "past the end"', synonyms=False)
    assert M.MAX_TERMS == 20
    assert len(q.groups) == M.MAX_TERMS and q.dropped == 4
    assert q.ignored == ('word20', 'word21', 'word22', '"past the end"')   # each named once


def test_twenty_terms_are_all_used():
    q = M.parse(', '.join(f'word{i}' for i in range(20)), synonyms=False)
    assert len(q.groups) == 20 and q.dropped == 0 and q.ignored == ()


def test_the_search_boxes_take_room_for_twenty_terms():
    from app.services.file_search import context as C
    assert M.MAX_CHARS == C.TERMS_MAX == 400
    long = ', '.join(f'"invented term {i}"' for i in range(20))         # 20 quoted phrases, 388 chars
    assert len(long) <= M.MAX_CHARS and len(M.parse(long).groups) == 20


def test_snippet_marks_hits_and_trims():
    text = 'A' * 300 + ' new diagnosis of heart failure referred ' + 'B' * 300
    q = M.parse('heart failure')
    parts = M.snippet(text, M.match(q, text), side=20)
    assert parts[0] == ('… ', False)
    assert ('heart failure', True) in parts
    assert parts[-1] == (' …', False)


def test_snippet_collapses_whitespace():
    text = 'line one\n\n  heart failure\tnoted'
    parts = M.snippet(text, M.match(M.parse('heart failure'), text))
    assert all('\n' not in p and '\t' not in p for p, _ in parts)


def test_score_order():
    q = M.parse('heart failure')
    exact = M.match(q, 'heart failure')
    syn = M.match(q, 'ccf')
    assert M.score(exact) > M.score(syn)
    assert M.score(exact, field_weight=1.2) > M.score(exact)
    assert M.score(exact, years_ago=0) > M.score(exact, years_ago=12)


def test_synonyms_can_be_switched_off():
    q = M.parse('heart failure', synonyms=False)
    assert not q.synonyms
    assert M.match(q, 'Background CCF.') is None


# ── collectors and coverage (a fake BP; every record here is invented) ────────

import io
import zipfile
from datetime import date

import pytest
from flask import Flask

from app.services.file_search import service as S
from app.services.file_search import sources as SRC

RTF = r'{\rtf1\ansi Patient reviewed. Known \b heart failure\b0, stable.\par}'


def _zipped(s: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('body.rtf', s)
    return buf.getvalue()


class FakeBP:
    def visits(self, pid):
        return [
            {'VISITID': 1, 'ItemDate': '2024-05-01', 'DrName': 'Dr Invented', 'Confidential': 0,
             'History': None, 'VisitNotes': RTF, 'Reason': 'Review'},
            {'VISITID': 2, 'ItemDate': '2024-06-01', 'DrName': 'Dr Invented', 'Confidential': 1,
             'History': None, 'VisitNotes': None, 'Reason': None},
        ]

    def reports(self, pid):
        return [
            {'Source': 'investigation', 'REPORTID': 10, 'ItemDate': '2023-01-02', 'TestName': 'BNP',
             'ProviderName': 'Invented Lab', 'Confidential': 0, 'Comment': None,
             'ReportHeader': None, 'ReportBody': _zipped(r'{\rtf1 Consistent with heart failure.\par}'),
             'HasPages': 0},
            {'Source': 'investigation', 'REPORTID': 11, 'ItemDate': '2023-02-02', 'TestName': 'ECHO',
             'ProviderName': 'Invented Imaging', 'Confidential': 0, 'Comment': None,
             'ReportHeader': None, 'ReportBody': None, 'HasPages': 1},
            {'Source': 'inbox', 'REPORTID': 12, 'ItemDate': '2023-03-02', 'TestName': 'HIV',
             'ProviderName': 'Invented Lab', 'Confidential': 1, 'Comment': None,
             'ReportHeader': None, 'ReportBody': None, 'HasPages': 0},
        ]

    def scans(self, pid):
        return [
            {'DOCUMENTID': 20, 'ItemDate': '2022-04-04', 'Confidential': 0, 'ClinicalImage': 0,
             'Category': 'Letter', 'Subject': 'Cardiology review', 'Detail': None,
             'ContactName': 'Dr Heart', 'Comment': None},
            {'DOCUMENTID': 21, 'ItemDate': '2022-05-04', 'Confidential': 0, 'ClinicalImage': 1,
             'Category': 'Photo', 'Subject': 'Wound', 'Detail': None, 'ContactName': None, 'Comment': None},
            {'DOCUMENTID': 22, 'ItemDate': '2022-06-04', 'Confidential': 1, 'ClinicalImage': 0,
             'Category': None, 'Subject': None, 'Detail': None, 'ContactName': None, 'Comment': None},
        ]

    def letters(self, pid):
        return [
            {'RECORDID': 30, 'ItemDate': '2021-07-07', 'Confidential': 0, 'STORED': 1, 'Category': None,
             'Subject': 'Referral', 'ContactName': 'Dr Specialist', 'Comment': None},
            {'RECORDID': 31, 'ItemDate': '2021-08-07', 'Confidential': 0, 'STORED': 1, 'Category': None,
             'Subject': 'Report', 'ContactName': 'Dr Specialist', 'Comment': None},
        ]

    def structured(self, pid):
        return [{'Lane': 'history', 'Kind': 'Past history', 'ItemKey': '5', 'ItemDate': '2015-03-12',
                 'Title': 'Congestive cardiac failure', 'B1': None, 'B2': None, 'B3': None}]

    def structured_by_part(self, pid):
        return FakeBP.structured(self, pid), ['Social history', 'Pregnancies']

    def prescribing(self, pid):
        return [{'Lane': 'meds', 'Kind': 'Prescribed', 'ItemKey': 'rx:Frusemide 40mg', 'ItemDate': '2024-02-01',
                 'Title': 'Frusemide 40mg', 'B1': 'Prescribed 3 times, first 01/01/2023', 'B2': 'One daily',
                 'B3': None}]


class FakeReader:
    def letter_binary(self, record_id, stored):
        if record_id == 30:
            return rb'{\rtf1 Thank you for seeing this man with heart failure.\par}'
        return b'%PDF-1.4 invented'


@pytest.fixture
def app_ctx():
    app = Flask('file_search_test')
    with app.app_context():
        yield app


def _collect(store_on=False, ocr_on=True):
    cov = SRC.Coverage()
    items, docs = SRC.bp_items(FakeBP(), 1, cov)
    items += SRC.store_items(1, docs, cov, store_on=store_on, ocr_on=ocr_on, ai_on=store_on,
                             bp_reader=FakeReader())
    return items, cov


def test_confidential_records_are_counted_not_read(app_ctx):
    items, cov = _collect()
    assert cov.sources['notes'].gaps == {'confidential in BP': 1}
    assert cov.sources['notes'].searched == 1
    assert cov.sources['results'].gaps['confidential in BP'] == 1
    assert cov.sources['scans'].gaps['confidential in BP'] == 1
    assert not any(i.key in ('visit:2', 'inbox:12') for i in items)


def test_rtf_notes_and_zipped_results_are_searched(app_ctx):
    items, _ = _collect()
    hits = S.match_items(M.parse('heart failure'), items)
    keys = {h.item.key for h in hits}
    assert 'visit:1' in keys and 'investigation:10' in keys


def test_store_off_scans_are_listing_only_and_said_so(app_ctx):
    _, cov = _collect(store_on=False)
    sc = cov.sources['scans']
    assert sc.gaps['listing only: the document store is off on this installation'] == 1
    assert sc.gaps['a photo: listing searched'] == 1
    assert sc.searched == 0 and sc.total == 3
    assert cov.sources['results'].gaps['kept as a document; the document store is off on this installation'] == 1
    assert not cov.can_read_now


def test_letters_are_read_from_bp_when_not_stored(app_ctx):
    items, cov = _collect()
    lc = cov.sources['letters']
    assert lc.searched == 1
    assert lc.gaps == {'listing only: a PDF or image, and the document store is off on this installation': 1}
    assert any(i.key == 'letter:30' and 'heart failure' in i.text for i in items)


def test_every_item_is_searched_or_has_a_reason(app_ctx):
    _, cov = _collect()
    for s in cov.sources.values():
        assert s.searched + sum(s.gaps.values()) == s.total, s.label


class DemoBP(FakeBP):
    """A BP database without some tables or columns (as the demo data is)."""
    def __init__(self, missing):
        self.missing = missing

    def __getattribute__(self, name):
        from app.repositories.file_search_repository import NotInThisBP
        if name in object.__getattribute__(self, 'missing'):
            def fail(pid):
                raise NotInThisBP(f'file_search_{name}')
            return fail
        return object.__getattribute__(self, name)


def test_prescribing_history_is_searched(app_ctx):
    items, cov = _collect()
    assert any(i.kind == 'Prescribed' and 'One daily' in i.text for i in items)
    assert cov.sources['bp:Prescribed'].searched == 1


def test_a_source_this_bp_lacks_is_skipped_and_said_so(app_ctx):
    cov = SRC.Coverage()
    items, _ = SRC.bp_items(DemoBP({'prescribing'}), 1, cov)
    assert cov.sources['bp:Prescribed'].note == SRC.NOT_IN_THIS_BP
    assert cov.sources['bp:Prescribed'].total == 0
    assert any(i.kind == 'Past history' for i in items)        # the rest of the record still searched
    assert any(i.kind == 'Progress note' for i in items)
    assert 'bp:structured' not in cov.sources                  # no note when nothing was skipped


def test_each_bp_source_can_be_skipped_alone(app_ctx):
    for name, key in [('visits', 'notes'), ('reports', 'results'), ('scans', 'scans'),
                      ('letters', 'letters')]:
        cov = SRC.Coverage()
        items, _ = SRC.bp_items(DemoBP({name}), 1, cov)
        assert cov.sources[key].note == SRC.NOT_IN_THIS_BP, name
        assert any(i.kind == 'Prescribed' for i in items), name


def test_structured_falls_back_to_its_parts_and_names_the_rest(app_ctx):
    cov = SRC.Coverage()
    items, _ = SRC.bp_items(DemoBP({'structured'}), 1, cov)
    assert any(i.kind == 'Past history' for i in items)            # the parts that ran are searched
    note = cov.sources['bp:structured'].note
    assert 'Social history, Pregnancies' in note and "doesn't have what they need" in note


def test_structured_parts_split_label_and_name_the_columns():
    from app.repositories import file_search_repository as R
    from app.sql.query_loader import load_query
    parts = R.structured_parts(load_query('file_search_structured'))
    assert len(parts) == R.STRUCTURED_PARAMS == sum(n for _, _, n in parts)
    assert parts[0][0] == 'Past history' and parts[1][0] == 'Allergies and reactions'
    for label, statement, n in parts:
        assert statement.startswith('SELECT * FROM (SELECT ') and 'UNION' not in statement, label
        assert statement.endswith('AS part (Lane, Kind, ItemKey, ItemDate, Title, B1, B2, B3)'), label
        assert '--' not in statement and n == 1, label


class _PartSession:
    """Fails the whole query and any part that reads an invented missing table."""
    def execute(self, sql, params):
        import pyodbc
        if 'UNION ALL' in sql or 'FROM CLINICAL' in sql:
            raise pyodbc.ProgrammingError('42S02', '[42S02] invented: missing table (208)')
        return [dict(zip(('Lane', 'Kind', 'ItemKey', 'ItemDate', 'Title', 'B1', 'B2', 'B3'),
                         ('history', 'x', '1', None, 't', None, None, None)))]


def test_structured_by_part_skips_only_the_failing_parts():
    from app.repositories.file_search_repository import BPRecord, NotInThisBP
    bp = BPRecord(_PartSession())
    with pytest.raises(NotInThisBP):
        bp.structured(1)
    rows, missing = bp.structured_by_part(1)
    assert 'Social history' in missing and 'Past history' not in missing
    assert len(rows) + len(missing) == 24


class _FakeSession:
    def __init__(self, state):
        self.state = state

    def execute(self, sql, params):
        import pyodbc
        raise pyodbc.ProgrammingError(self.state, f'[{self.state}] invented message (207)')


def test_repository_names_only_missing_tables_and_columns():
    from app.repositories.file_search_repository import BPRecord, NotInThisBP
    import pyodbc
    for state in ('42S02', '42S22'):
        with pytest.raises(NotInThisBP):
            BPRecord(_FakeSession(state)).visits(1)
    with pytest.raises(pyodbc.ProgrammingError):           # anything else still fails as before
        BPRecord(_FakeSession('42000')).visits(1)


def test_query_placeholders_match_the_parameters():
    from app.repositories import file_search_repository as R
    from app.sql.query_loader import load_query
    assert load_query('file_search_structured').count('?') == R.STRUCTURED_PARAMS
    assert load_query('file_search_prescribing').count('?') == 1
    code = [l.split('--')[0] for l in load_query('file_search_visits').splitlines()]
    assert not any('EXAM' in l.upper() for l in code)


def _hit(kind, group, when=date(2024, 1, 1), score=1.0):
    it = SRC.Item('scans', kind, f'{kind}:{group}', when, 't', 'x', group=group)
    return S.Hit(it, 'exact', 'x', 1, score, [], [])


def test_fold_keeps_the_text_and_names_the_rest():
    hits = S.fold([_hit('Summary', 'scan:1', score=0.9), _hit('Document listing', 'scan:1', score=0.5),
                   _hit('Document in', 'scan:1', score=0.8), _hit('Document in', 'scan:2')])
    assert len(hits) == 2
    one = next(h for h in hits if h.item.group == 'scan:1')
    assert one.item.kind == 'Document in'
    assert one.score == 0.9
    assert one.also == ['the summary', 'the listing']


def test_order_by_date_and_best():
    old, new = _hit('Document in', 'a', date(2010, 1, 1), 2.0), _hit('Document in', 'b', date(2024, 1, 1), 1.0)
    assert S.order([old, new], 'date')[0] is new
    assert S.order([old, new], 'best')[0] is old


# ── Notes / History / AI Generated ────────────────────────────────────────────

def test_items_sort_into_the_three_categories():
    def item(kind, lane='other'):
        return SRC.Item(lane, kind, kind, None, 't', 'x')
    assert item('Progress note', 'notes').category == 'notes'
    assert item('Scribe transcript', 'medui').category == 'notes'
    assert item('Chat', 'medui').category == 'ai'
    assert item('AI output', 'medui').category == 'ai'
    for kind in ('Result', 'Letter out', 'Document in', 'Summary', 'Past history', 'Care plan', 'Appointment'):
        assert item(kind).category == 'history'
    assert SRC.DEFAULT_CATEGORIES == {'notes', 'history'}


def test_coverage_only_the_ticked_categories():
    cov = SRC.Coverage()
    for key, n in (('notes', 5), ('results', 3), ('chats', 4), ('ai', 2), ('transcripts', 1)):
        s = cov.source(key, key)
        s.total = s.searched = n
    cov.unread(date(2020, 1, 1))
    cov.can_read_now = True
    only = cov.only({'notes', 'history'})
    assert list(only.sources) == ['notes', 'results', 'transcripts']
    assert only.total == 9 and only.left_out == {'AI Generated': 6}
    assert only.unread_documents == 1 and only.can_read_now
    notes = cov.only({'notes'})
    assert notes.unread_documents == 0 and not notes.can_read_now
    assert notes.left_out == {'History': 3, 'AI Generated': 6}


# ── close spellings (phase 2) ─────────────────────────────────────────────────

def test_close_spellings_from_the_file():
    v = M.vocabulary(['Metformin 500mg. Diabeties review. metfromin; Dementia.'])
    q = M.with_close_spellings(M.parse('metfromin'), v)          # the user's typo
    assert q.close_spellings == [('metfromin', ['metformin'])]
    m = M.match(q, 'Metformin 500mg bd')
    assert (m.kind, m.term) == ('close', 'metformin')
    q = M.with_close_spellings(M.parse('diabetes', synonyms=False), v)   # the file's typo
    assert 'diabeties' in q.close_spellings[0][1]


def test_close_spellings_rules():
    v = M.vocabulary(['afib aspirin asprin xspirin crp'])
    assert M.with_close_spellings(M.parse('"aspirin"'), v).close_spellings == []    # quoted: exact
    assert M.with_close_spellings(M.parse('crps'), v).close_spellings == []         # under 5 letters
    found = M.with_close_spellings(M.parse('aspirin'), v).close_spellings[0][1]
    assert found == ['asprin']                                   # same first letter only
    assert M.with_close_spellings(M.parse('aspirin'), set()).close_spellings == []


def _finds(word, in_file):
    return bool(M.with_close_spellings(M.parse(word, synonyms=False), {in_file}).close_spellings)


@pytest.mark.parametrize('word,in_file', [
    ('heart', 'heat'), ('heart', 'heard'), ('chest', 'chess'), ('throat', 'threat'),
    ('cough', 'couch'), ('statin', 'station'),
    ('hypertension', 'hypotension'), ('hypotension', 'hypertension'),
    ('hyperthyroidism', 'hypothyroidism'), ('hyperglycaemia', 'hypoglycaemia'),
    ('macrocytic', 'microcytic'), ('abduction', 'adduction')])
def test_two_different_real_words_are_not_close_spellings(word, in_file):
    """ADR-220."""
    assert not _finds(word, in_file)


@pytest.mark.parametrize('word,in_file', [
    ('haert', 'heart'), ('metfromin', 'metformin'),                     # the user's slip
    ('diabetes', 'diabeties'), ('warfarin', 'warfrin'), ('hypertension', 'hypertention'),
    ('tumour', 'tumor'), ('anemia', 'anaemia'), ('haemorrhage', 'hemorrhage'),
    ('stents', 'stent'), ('headaches', 'headache')])
def test_misspellings_variants_and_plurals_still_are(word, in_file):
    assert _finds(word, in_file)


@pytest.mark.parametrize('close,found', [(True, 1), (False, 0)])
def test_close_spellings_switch(monkeypatch, close, found):
    """Off: the search never looks for them (ADR-220)."""
    item = SRC.Item('notes', 'Progress note', 'n1', None, 'Progress note', 'Takes metfromin daily.')
    monkeypatch.setattr(S, 'capabilities', lambda: None)
    monkeypatch.setattr(S, 'collect', lambda *a: ([item], SRC.Coverage()))
    with Flask(__name__).app_context():
        r = S.run(1, 'metformin', categories=frozenset({item.category}), close=close)
    assert len(r.hits) == found and len(r.query.close_spellings) == found


def test_close_ranks_below_synonym_and_exact():
    q = M.with_close_spellings(M.parse('metformin'), M.vocabulary(['metfromin']))
    exact, close = M.match(q, 'metformin'), M.match(q, 'metfromin')
    assert close.kind == 'close' and M.score(exact) > M.score(close)
    assert M.KIND_WEIGHT['close'] < M.KIND_WEIGHT['synonym']


# ── Exclude mapped docs (ADR-214) ─────────────────────────────────────────────

def _signatures(monkeypatch, sigs):
    from app.services import patient_json_service
    monkeypatch.setattr(patient_json_service, '_exclusion_signatures', lambda: sigs)


def _collect_x(exclude, store_on=False):
    cov = SRC.Coverage()
    items, docs = SRC.bp_items(FakeBP(), 1, cov, exclude=exclude)
    items += SRC.store_items(1, docs, cov, store_on=store_on, ocr_on=True, ai_on=store_on,
                             bp_reader=FakeReader(), exclude=exclude)
    return SRC.drop_filtered(items, cov), cov


def test_title_signatures_leave_documents_out_and_say_so(app_ctx, monkeypatch):
    _signatures(monkeypatch, [
        {'signature': 'cardiology', 'match_in': 'title', 'label': 'Invented A'},
        {'signature': 'referral', 'match_in': 'title', 'label': 'Invented B'},
        {'signature': 'bnp', 'match_in': 'any', 'label': 'Invented C'},
    ])
    items, cov = _collect_x(True)
    keys = {i.key for i in items}
    assert not keys & {'scanlist:20', 'letter:30', 'investigation:10'}
    assert cov.sources['scans'].gaps[SRC.FILTERED] == 1
    assert cov.sources['letters'].gaps[SRC.FILTERED] == 1
    assert cov.sources['results'].gaps[SRC.FILTERED] == 1
    assert 'letter:31' in keys and 'scanlist:21' in keys
    for s in cov.sources.values():
        assert s.searched + sum(s.gaps.values()) == s.total, s.label


def test_text_signature_drops_the_whole_document(app_ctx, monkeypatch):
    # Letter 30's text (read live from BP) has the words; its listing goes too.
    _signatures(monkeypatch, [{'signature': 'thank you for seeing', 'match_in': 'summary',
                               'label': 'Invented'}])
    items, cov = _collect_x(True)
    assert not any(i.group == 'letter:30' for i in items)
    assert cov.sources['letters'].gaps[SRC.FILTERED] == 1
    assert cov.sources['letters'].searched == 0
    # A "title" signature isn't looked for in the text.
    _signatures(monkeypatch, [{'signature': 'thank you for seeing', 'match_in': 'title',
                               'label': 'Invented'}])
    items, cov = _collect_x(True)
    assert any(i.key == 'letter:30' for i in items)


def test_rtf_result_text_signature(app_ctx, monkeypatch):
    _signatures(monkeypatch, [{'signature': 'consistent with', 'match_in': 'any', 'label': 'Invented'}])
    items, cov = _collect_x(True)
    assert not any(i.key == 'investigation:10' for i in items)
    assert cov.sources['results'].gaps[SRC.FILTERED] == 1


def test_unticked_searches_everything_as_before(app_ctx, monkeypatch):
    _signatures(monkeypatch, [{'signature': 'cardiology', 'match_in': 'any', 'label': 'Invented'},
                              {'signature': 'heart failure', 'match_in': 'any', 'label': 'Invented'}])
    on_keys = {i.key for i in _collect_x(False)[0]}
    _signatures(monkeypatch, [])
    plain_keys = {i.key for i in _collect()[0]}
    assert on_keys == plain_keys
    _, cov = _collect_x(False)
    assert not any(SRC.FILTERED in s.gaps for s in cov.sources.values())


def test_no_signatures_changes_nothing(app_ctx, monkeypatch):
    _signatures(monkeypatch, [])
    assert {i.key for i in _collect_x(True)[0]} == {i.key for i in _collect()[0]}
