"""Care plan wording (ADR-244): the practice edits and approves, row by row, the condition names, phrases and
medicine descriptions a care plan prints (Practice Protocols → Condition names, Phrases, Medicines).

The rows live in the mapping tables plan_phrases.HANDLES, plan_phrases.PHRASES and medicine_info.TABLE. Only an
approved row is used in a plan. Every change made here is recorded with the old and new wording, who and when.
These rows aren't part of a protocol version: a change applies to the next plan, and earlier plans keep theirs.
"""
import hashlib
import json
import re
import time
from collections import Counter
from datetime import date

from flask import current_app

from app.extensions import db
from app.models.decisions import CarePlanWordingChange
from app.services import mapping_service, medicine_info, plan_phrases

KINDS = {
    'names': {'table': plan_phrases.HANDLES, 'one': 'condition name', 'many': 'condition names', 'subject': 'key',
              'fields': ('handle', 'item_codes', 'note')},
    'phrases': {'table': plan_phrases.PHRASES, 'one': 'phrase', 'many': 'phrases', 'subject': 'phrase',
                'fields': ('phrase', 'handles', 'source')},
    'medicines': {'table': medicine_info.TABLE, 'one': 'medicine', 'many': 'medicines', 'subject': 'generic',
                  'fields': ('generic', 'other_names', 'what_it_does', 'good_to_know', 'source')},
}
GAP_MIN, GAP_MAX = 5, 40            # a gap is listed from 5 patients or entries up; the most common 40
_COUNTS_FOR = 600                   # seconds the practice's counts are kept
_counts: dict = {}


class WordingError(ValueError):
    """Something the person can put right; the text is shown to them."""


def _clean(v) -> str:
    return ' '.join(str(v or '').split())


def _raw(kind: str) -> list[dict]:
    table = KINDS[kind]['table']
    return mapping_service.get_rows(table, page=1, per_page=5000)[0] if mapping_service.get_table(table) else []


def stamp(kind: str, row: dict) -> str:
    """Changes when the row does, so nobody approves or overwrites wording they haven't seen."""
    seen = [_clean(row.get(f)) for f in KINDS[kind]['fields']] + [plan_phrases.approved(row), _active(row)]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()[:12]


def _active(row: dict) -> bool:
    return str(row.get('active')).strip().lower() not in ('false', '0', 'f', 'no', 'n')


def _in_use(row: dict) -> bool:
    return plan_phrases.approved(row) and _active(row)


def _subject(kind: str, row: dict) -> str:
    return _clean(row.get(KINDS[kind]['subject']))


def _record(kind: str, row_id: int, action: str, before: dict | None, after: dict | None, user) -> None:
    keep = (*KINDS[kind]['fields'], KINDS[kind]['subject'], 'approved')
    cut = lambda r: {k: r.get(k) for k in dict.fromkeys(keep)} if r else None  # noqa: E731
    db.session.add(CarePlanWordingChange(kind=kind, row_id=row_id, subject=_subject(kind, after or before), action=action,
                                         before=cut(before), after=cut(after), by_id=user.id if user else None))


def earlier(kind: str) -> set[str]:
    """What the practice has removed, and phrases as they read before it reworded them, so that adding new
    starter rows doesn't bring them back."""
    out = set()
    for c in CarePlanWordingChange.query.filter_by(kind=kind).filter(CarePlanWordingChange.before.isnot(None)):
        if c.action == 'removed' or (kind == 'phrases' and c.action == 'edited'):
            out.add(_subject(kind, c.before or {}))
    return out - {''}


# ── Checking ──────────────────────────────────────────────────────────────────

def _check(kind: str, v: dict, row_id: int | None, rows: list[dict]) -> None:
    others = [r for r in rows if r['id'] != row_id]
    if kind == 'names':
        if not v['handle']:
            raise WordingError('Enter how the condition reads to the patient.')
        codes = plan_phrases._split(v['item_codes'])
        bad = [c for c in codes if not c.isdigit()]
        if bad:
            raise WordingError(f'{", ".join(bad)}: a Best Practice code is a number.')
        for r in others:
            shared = set(codes) & set(plan_phrases._split(r.get('item_codes')))
            if shared:
                raise WordingError(f'Code {", ".join(sorted(shared))} already belongs to "{_clean(r.get("handle"))}".')
        v['item_codes'] = ', '.join(codes)
    elif kind == 'phrases':
        if not v['phrase']:
            raise WordingError('Enter the phrase.')
        if re.search(r'[{}]', plan_phrases.SLOT.sub('', v['phrase'])):
            raise WordingError('The only slots a phrase can have are {conditions} and {your conditions}.')
        keys = plan_phrases._split(v['handles'])
        known = {_clean(r.get('key')).lower() for r in _raw('names')}
        if not keys or set(keys) - known:
            raise WordingError('Choose at least one condition for the phrase.' if not keys else
                               f'There is no condition name called {", ".join(sorted(set(keys) - known))}.')
        if any(_clean(r.get('phrase')) == v['phrase'] for r in others):
            raise WordingError('Another row already has this phrase.')
        v['handles'] = ', '.join(keys)
    else:
        if not v['generic'] or not v['what_it_does']:
            raise WordingError('Enter the generic name and what the medicine does.')
        if '|' in v['what_it_does'] + v['good_to_know']:
            raise WordingError('The wording can\'t contain "|".')
        names = {medicine_info._norm(n) for n in [v['generic'], *v['other_names'].split(',')] if n.strip()}
        for r in others:
            shared = names & {medicine_info._norm(n) for n in [r.get('generic'), *str(r.get('other_names') or '').split(',')]
                              if str(n or '').strip()}
            if shared:
                raise WordingError(f'"{", ".join(sorted(shared))}" is already under {_clean(r.get("generic"))}.')


def _new_key(handle: str, rows: list[dict]) -> str:
    base = re.sub(r'[^a-z0-9]+', '_', re.sub(r'^(an?|the) ', '', handle.lower())).strip('_')[:36] or 'condition'
    base = base if base[0].isalpha() else f'c_{base}'[:36]
    taken, n, key = {_clean(r.get('key')).lower() for r in rows} | earlier('names'), 2, base
    while key in taken:
        key, n = f'{base}_{n}', n + 1
    return key


# ── Changing ──────────────────────────────────────────────────────────────────

def _find(kind: str, row_id: int, seen: str) -> tuple[dict, list[dict]]:
    rows = _raw(kind)
    row = next((r for r in rows if r['id'] == row_id), None)
    if row is None:
        raise WordingError('That row has been removed. Reload the page.')
    if stamp(kind, row) != seen:
        raise WordingError('Someone has changed this row since you opened the page. Reload it to see the current wording.')
    return row, rows


def _approved_cells(kind: str, row: dict) -> dict:
    """What approving sets. A source that calls the row a draft no longer holds."""
    cells = {'approved': True}
    if 'active' in row and not _active(row):
        cells['active'] = True
    if 'source' in KINDS[kind]['fields'] and _clean(row.get('source')).lower().startswith('draft'):
        cells['source'] = f'Approved by the practice, {date.today():%d/%m/%Y}'
    return cells


def save(kind: str, row_id: int | None, values: dict, approve: bool, user, seen: str = '') -> int:
    """Add or edit one row. Not approving an edit leaves the row unapproved, so wording nobody approved can't print."""
    k = KINDS[kind]
    v = {f: _clean(values.get(f)) for f in k['fields']}
    if row_id is None:
        rows, old = _raw(kind), None
    else:
        old, rows = _find(kind, row_id, seen)
    _check(kind, v, row_id, rows)
    cells = {f: x or None for f, x in v.items()}
    cells.update(_approved_cells(kind, {**(old or {}), **cells}) if approve else {'approved': False})
    if old is None:
        if kind != 'medicines':
            cells['active'] = True
            cells['sort_order'] = max([plan_phrases._int(r.get('sort_order'), 0) for r in rows] or [0]) + 10
        if kind == 'names':
            cells['key'] = _new_key(v['handle'], rows)
        row_id = mapping_service.row_insert(k['table'], cells)
        _record(kind, row_id, 'added', None, cells, user)
    else:
        worded = any(_clean(old.get(f)) != _clean(cells.get(f)) for f in k['fields'])
        if not worded and plan_phrases.approved(old) == approve and _active(old):
            return row_id
        mapping_service.row_update(k['table'], row_id, cells)
        _record(kind, row_id, 'edited' if worded else 'approved' if approve else 'unapproved', old, {**old, **cells}, user)
    db.session.commit()
    return row_id


def set_approved(kind: str, picked: list[tuple[int, str]], approve: bool, user) -> int:
    """Approve or unapprove rows as the person saw them: all of them, or none if any has changed since."""
    rows = {r['id']: r for r in _raw(kind)}
    done = 0
    for row_id, seen in picked:
        row = rows.get(row_id)
        if row is None or stamp(kind, row) != seen:
            db.session.rollback()
            raise WordingError('Some rows have changed since you opened the page, so nothing was changed. Reload it and look again.')
        if _in_use(row) == approve:
            continue
        cells = _approved_cells(kind, row) if approve else {'approved': False}
        mapping_service.row_update(KINDS[kind]['table'], row_id, cells)
        _record(kind, row_id, 'approved' if approve else 'unapproved', row, {**row, **cells}, user)
        done += 1
    db.session.commit()
    return done


def remove(kind: str, row_id: int, seen: str, user) -> None:
    row, _rows = _find(kind, row_id, seen)
    if kind == 'names':
        using = sum(_clean(row.get('key')).lower() in [x.lower() for x in plan_phrases._split(p.get('handles'))] for p in _raw('phrases'))
        if using:
            raise WordingError(f'{using} phrase{"s use" if using > 1 else " uses"} this name. Take it off them first, or unapprove it instead.')
    _record(kind, row_id, 'removed', row, None, user)
    mapping_service.row_delete(KINDS[kind]['table'], row_id)        # commits both


def add_starter(user) -> int:
    """The starter rows this practice doesn't have, all unapproved. Returns how many were added."""
    before = sum(len(_raw(k)) for k in KINDS)
    plan_phrases.ensure_tables()
    plan_phrases.add_missing_rows()
    medicine_info.ensure_table()
    medicine_info.add_missing()
    added = sum(len(_raw(k)) for k in KINDS) - before
    current_app.logger.info('care plan wording: %d starter rows added by user %s', added, user.id if user else None)
    return added


# ── Showing ───────────────────────────────────────────────────────────────────

def _read(query: str) -> list[dict] | None:
    from app.services import careplan_service
    from app.sql.query_loader import load_query
    try:
        with careplan_service._bp_session() as session:
            return session.execute(load_query(query))
    except Exception as e:  # BPSDB boundary: the wording can be edited without the counts
        current_app.logger.warning('care plan wording: %s unavailable: %s', query, type(e).__name__)
        return None


def practice_counts() -> dict:
    """What this practice's active patients have: {'codes': {code: patients}, 'texts': {code: name},
    'medicines': [(product id, name, entries)]}; None for a part Best Practice couldn't give."""
    if _counts and time.monotonic() - _counts['at'] < _COUNTS_FOR:
        return _counts
    from app.services import condition_codes
    codes, texts, terms, meds = (_read(q) for q in (
        'care_plan_code_counts', 'condition_item_texts', 'condition_term_names', 'care_plan_medicine_counts'))
    names = {c: t.split(' / ')[0] for c, t in condition_codes.bp_names(terms or []).items()}
    names.update(condition_codes.practice_names(texts or []))
    out = {'at': time.monotonic(), 'texts': names,
           'codes': None if codes is None else {int(r['ITEMCODE']): int(r['N']) for r in codes},
           'medicines': None if meds is None else [(r['PRODUCTID'], _clean(r['DRUGNAME']), int(r['N'])) for r in meds]}
    if codes is not None and meds is not None:
        _counts.clear()
        _counts.update(out)
    return out


def _medicine_use(counts: dict) -> tuple[Counter, Counter, int]:
    """(entries each row answers to, entries with no row by name, all entries), matched as a care plan does."""
    info = medicine_info.load(approved_only=False)
    meds = counts['medicines'] or []
    generic = medicine_info.generics([p for p, _n, _c in meds])
    use, gaps = Counter(), Counter()
    for product, name, n in meds:
        row = medicine_info.match(name, generic.get(product), info)
        if row:
            use[row['generic']] += n
        elif name:
            gaps[(generic.get(product) or re.split(r'\s+\d', name)[0], bool(generic.get(product)))] += n
    return use, gaps, sum(c for _p, _n, c in meds)


def view(kind: str) -> dict:
    """Everything a tab shows."""
    rows, counts = _raw(kind), practice_counts()
    last = {}
    for c in CarePlanWordingChange.query.filter_by(kind=kind).order_by(CarePlanWordingChange.id):
        last[c.row_id] = c
    out, gaps, coverage = [], [], None
    names = {_clean(r.get('key')).lower(): r for r in (rows if kind == 'names' else _raw('names') if kind == 'phrases' else [])}
    if kind == 'names':
        used_by = Counter(k.lower() for p in _raw('phrases') for k in plan_phrases._split(p.get('handles')))
    if kind == 'medicines':
        use, missing, total = _medicine_use(counts)
    for r in rows:
        item = {**r, 'id': r['id'], 'stamp': stamp(kind, r), 'in_use': _in_use(r), 'last': last.get(r['id']),
                'data': {f: _clean(r.get(f)) for f in KINDS[kind]['fields']}, 'use': None, 'note_to_admin': ''}
        if kind == 'names':
            codes = [int(c) for c in plan_phrases._split(r.get('item_codes')) if c.isdigit()]
            item['codes'] = [(c, counts['texts'].get(c, ''), (counts['codes'] or {}).get(c, 0)) for c in codes]
            item['use'] = None if counts['codes'] is None else sum(c[2] for c in item['codes'])
            item['phrases'] = used_by[_clean(r.get('key')).lower()]
        elif kind == 'phrases':
            keys = [k.lower() for k in plan_phrases._split(r.get('handles'))]
            item['conditions'] = [(_clean(names[k].get('handle')), _in_use(names[k])) for k in keys if k in names]
            item['example'] = plan_phrases.fill(_clean(r.get('phrase')), [h for h, _ok in item['conditions']][:1]) or _clean(r.get('phrase'))
            if not any(ok for _h, ok in item['conditions']):
                item['note_to_admin'] = 'Not offered until one of its condition names is approved.'
        else:
            item['use'] = None if counts['medicines'] is None else use[medicine_info._norm(r.get('generic'))]
        out.append(item)
    if kind != 'phrases':
        out.sort(key=lambda i: (-(i['use'] or 0), _subject(kind, i).lower()))
    else:
        out.sort(key=lambda i: (plan_phrases._int(i.get('sort_order'), 10 ** 6), i['id']))
    if kind == 'names' and counts['codes'] is not None:
        taken = {int(c) for r in rows for c in plan_phrases._split(r.get('item_codes')) if c.isdigit()}
        gaps = [{'name': counts['texts'].get(c) or f'Code {c}', 'code': c, 'use': n}
                for c, n in sorted(counts['codes'].items(), key=lambda x: -x[1]) if c not in taken and n >= GAP_MIN][:GAP_MAX]
    elif kind == 'medicines' and counts['medicines'] is not None:
        gaps = [{'name': name, 'generic': known, 'use': n} for (name, known), n in missing.most_common(GAP_MAX) if n >= GAP_MIN]
        if total:
            coverage = round(100 * sum(i['use'] for i in out if i['in_use']) / total)
    return {'kind': kind, 'rows': out, 'gaps': gaps, 'coverage': coverage, 'in_use': sum(i['in_use'] for i in out),
            'ready': bool(mapping_service.get_table(KINDS[kind]['table'])), 'counted': counts['codes' if kind == 'names' else 'medicines'] is not None,
            'names': sorted(({'key': k, 'handle': _clean(r.get('handle')), 'in_use': _in_use(r)} for k, r in names.items()),
                            key=lambda n: n['handle'].lower()) if kind == 'phrases' else [],
            'changes': CarePlanWordingChange.query.filter_by(kind=kind).order_by(CarePlanWordingChange.id.desc()).limit(100).all(),
            'words': KINDS[kind]}
