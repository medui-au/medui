"""Care plan wording: approval, editing and the change record (ADR-244). Invented data only."""
import json
import re

import pytest

from app.services import care_plan_wording as cw
from app.services import medicine_info as mi
from app.services import plan_phrases as pp
from tests.test_patient_targets import _client, ctx, needs_db  # noqa: F401

COUNTS = {'care_plan_code_counts': [{'ITEMCODE': 677, 'N': 12}, {'ITEMCODE': 99001, 'N': 30}, {'ITEMCODE': 99002, 'N': 2}],
          'condition_item_texts': [{'ITEMCODE': 99001, 'ITEMTEXT': 'Exampleitis', 'N': 30}],
          'condition_term_names': [{'TERMID': 677, 'TERMNAME': 'Stroke', 'RECORDSTATUS': 1}],
          'care_plan_medicine_counts': [{'PRODUCTID': 1, 'DRUGNAME': 'CRESTOR 10MG TABLET', 'N': 30},
                                        {'PRODUCTID': 2, 'DRUGNAME': 'EXAMPLINE 5MG TABLET', 'N': 10}]}


@pytest.fixture
def words(ctx, monkeypatch):  # noqa: F811
    for k in cw.KINDS.values():
        ctx.db.session.execute(ctx.db.text(f"DROP TABLE IF EXISTS mapdata_{k['table']}"))
    ctx.db.session.commit()
    cw._counts.clear()
    monkeypatch.setattr(cw, '_read', lambda q: COUNTS[q])
    assert cw.add_starter(ctx.admin) > 200 and cw.add_starter(ctx.admin) == 0
    yield ctx
    cw._counts.clear()


def _row(kind, **want):
    return next(r for r in cw._raw(kind) if all(r[k] == v for k, v in want.items()))


def _ref(kind, row):
    return row['id'], cw.stamp(kind, row)


def _approve(ctx, kind, *rows):
    return cw.set_approved(kind, [_ref(kind, r) for r in rows], True, ctx.admin)


def test_a_medicine_name_is_matched_whole_and_longest_first():
    info = {n: {'generic': n} for n in ('exampline', 'exampline sr', 'exampline 25')}
    assert mi.match('EXAMPLINE SR 5MG TABLET', None, info)['generic'] == 'exampline sr'
    assert mi.match('Exampline 25 25mg tablet', None, info)['generic'] == 'exampline 25'
    assert mi.match('Exampline 10mg tablet', None, info)['generic'] == 'exampline'
    assert mi.match('Examplinex 10mg', None, info) is None and mi.match('Exampline cream', None, info) is None


@needs_db
def test_nothing_is_used_until_it_is_approved(words):
    assert pp.load() == ([], [], []) and mi.load() == {}
    stroke = _row('names', key='stroke')
    phrase = next(r for r in cw._raw('phrases') if r['phrase'].startswith('Know the signs of stroke'))
    _approve(words, 'phrases', phrase)
    assert pp.load() == ([], [], [])                                            # its names are waiting, which isn't a fault
    assert 'Not offered until' in next(r for r in cw.view('phrases')['rows'] if r['id'] == phrase['id'])['note_to_admin']
    assert _approve(words, 'names', stroke) == 1 and _approve(words, 'names', _row('names', key='stroke')) == 0
    handles, phrases, problems = pp.load()
    assert [h['key'] for h in handles] == ['stroke'] and phrases[0]['handles'] == ['stroke'] and problems == []
    cw.set_approved('names', [_ref('names', _row('names', key='stroke'))], False, words.admin)
    assert pp.load() == ([], [], [])


@needs_db
def test_approving_a_draft_changes_its_source_and_is_recorded(words):
    row = _row('medicines', generic='rosuvastatin')
    _approve(words, 'medicines', row)
    now = _row('medicines', generic='rosuvastatin')
    assert now['source'].startswith('Approved by the practice, ') and now['what_it_does'] == row['what_it_does']
    last = cw.view('medicines')['changes'][0]
    assert (last.action, last.subject, last.by_id) == ('approved', 'rosuvastatin', words.admin.id)
    assert last.before['source'].startswith('Drafted by AI') and last.before['approved'] is False


@needs_db
def test_changed_rows_are_not_approved_or_overwritten_unseen(words):
    a, b = _row('medicines', generic='rosuvastatin'), _row('medicines', generic='atorvastatin')
    seen = [_ref('medicines', a), _ref('medicines', b)]
    values = {**{f: b[f] for f in cw.KINDS['medicines']['fields']}, 'what_it_does': 'Something new'}
    cw.save('medicines', b['id'], values, False, words.admin, cw.stamp('medicines', b))
    with pytest.raises(cw.WordingError):
        cw.set_approved('medicines', seen, True, words.admin)
    assert not _row('medicines', generic='rosuvastatin')['approved']                                # none, not some
    with pytest.raises(cw.WordingError):
        cw.save('medicines', b['id'], values, True, words.admin, cw.stamp('medicines', b))


@needs_db
def test_an_edit_saved_without_approving_stops_being_used(words):
    row = _row('medicines', generic='rosuvastatin')
    _approve(words, 'medicines', row)
    row = _row('medicines', generic='rosuvastatin')
    cw.save('medicines', row['id'], {**row, 'what_it_does': 'New words'}, False, words.admin, cw.stamp('medicines', row))
    assert 'rosuvastatin' not in mi.load()
    change = cw.view('medicines')['changes'][0]
    assert change.action == 'edited' and change.before['what_it_does'] == row['what_it_does'] and change.after['what_it_does'] == 'New words'


@needs_db
def test_what_can_not_be_saved(words):
    def bad(kind, **v):
        with pytest.raises(cw.WordingError) as e:
            cw.save(kind, None, v, True, words.admin)
        return str(e.value)
    assert 'a history of stroke' in bad('names', handle='exampleitis', item_codes='99001, 677')
    assert 'number' in bad('names', handle='exampleitis', item_codes='abc') and bad('names', handle=' ')
    assert 'slots' in bad('phrases', phrase='Hello {name}.', handles='stroke')
    assert 'at least one' in bad('phrases', phrase='Hello.', handles='') and 'nobody' in bad('phrases', phrase='Hello.', handles='nobody')
    assert 'rosuvastatin' in bad('medicines', generic='exampline', other_names='Crestor', what_it_does='Helps')
    assert bad('medicines', generic='exampline', what_it_does='')


@needs_db
def test_add_use_and_remove_a_condition(words):
    new = cw.save('names', None, {'handle': 'an exampleitis', 'item_codes': '99001,'}, True, words.admin)
    row = next(r for r in cw._raw('names') if r['id'] == new)
    assert row['key'] == 'exampleitis' and row['item_codes'] == '99001'
    p = cw.save('phrases', None, {'phrase': 'Rest with {your conditions}.', 'handles': 'exampleitis'}, True, words.admin)
    assert [x['phrase'] for x in pp.load()[1]] == ['Rest with {your conditions}.']
    with pytest.raises(cw.WordingError):
        cw.remove('names', *_ref('names', row), words.admin)
    cw.remove('phrases', *_ref('phrases', _row('phrases', id=p)), words.admin)
    cw.remove('names', *_ref('names', row), words.admin)
    assert [c.action for c in cw.view('names')['changes'][:2]] == ['removed', 'added']


@needs_db
def test_starter_rows_removed_or_reworded_do_not_come_back(words):
    phrase = next(r for r in cw._raw('phrases') if r['phrase'].startswith('You have gout'))
    cw.save('phrases', phrase['id'], {**phrase, 'phrase': 'Our own words about gout.'}, True, words.admin, cw.stamp('phrases', phrase))
    cw.remove('medicines', *_ref('medicines', _row('medicines', generic='warfarin')), words.admin)
    assert cw.add_starter(words.admin) == 0


@needs_db
def test_the_tabs_show_use_and_gaps(words):
    names, meds = cw.view('names'), cw.view('medicines')
    assert names['rows'][0]['key'] == 'stroke' and names['rows'][0]['use'] == 12
    assert [(g['name'], g['code'], g['use']) for g in names['gaps']] == [('Exampleitis', 99001, 30)]          # 2 patients: not listed
    assert meds['rows'][0]['generic'] == 'rosuvastatin' and meds['coverage'] == 0
    assert [g['name'] for g in meds['gaps']] == ['EXAMPLINE']
    _approve(words, 'medicines', _row('medicines', generic='rosuvastatin'))
    assert cw.view('medicines')['coverage'] == 75


@needs_db
def test_the_screens(words, monkeypatch):
    from app.models.user import User
    mgr = User(username='mgr', display_name='Manager A', security_level=7, password_hash='x')
    words.db.session.add(mgr)
    words.db.session.commit()
    row = _row('medicines', generic='rosuvastatin')
    body = {'rows': [{'id': row['id'], 'stamp': cw.stamp('medicines', row)}], 'approve': True}
    reader = _client(words, mgr)
    for kind in cw.KINDS:
        r = reader.get(f'/admin/protocols/?tab={kind}')
        assert r.status_code == 200 and 'data-edit' not in r.get_data(as_text=True)
    assert reader.post('/admin/protocols/wording/medicines/approve', json=body).status_code == 403
    adm = _client(words, words.admin)
    page = adm.get('/admin/protocols/?tab=phrases').get_data(as_text=True)
    assert 'data-edit' in page and '0 of 52 phrases approved' in page
    raw = re.search(r'data-values="([^"]+)"', page).group(1)
    import html
    assert set(json.loads(html.unescape(raw))) == {'phrase', 'handles', 'source'}
    assert adm.post('/admin/protocols/wording/medicines/approve', json=body).get_json() == {'ok': True, 'changed': 1}
    assert adm.post('/admin/protocols/wording/medicines/approve', json=body).status_code == 409           # already changed
    assert adm.post('/admin/protocols/wording/medicines/approve', json={'rows': 'x'}).status_code == 400
    assert adm.post('/admin/protocols/wording/nothing/approve', json=body).status_code == 404
    monkeypatch.setattr(cw, '_read', lambda q: None)
    cw._counts.clear()
    assert "Best Practice couldn&#39;t be read" in adm.get('/admin/protocols/?tab=names').get_data(as_text=True) \
        or "Best Practice couldn't be read" in adm.get('/admin/protocols/?tab=names').get_data(as_text=True)
