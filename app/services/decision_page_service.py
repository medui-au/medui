"""The Decisions step (ADR-224): a page the doctor completes before a workflow's AI runs.

A workflow whose first step is 'decisions' opens the page instead of starting. The doctor's
answers are saved, so an interruption loses nothing; affirming locks the record and, for a page
with targets, updates the patient's targets in the same transaction. The run then reads the
affirmed record through the 'decisions' data block, which is redacted like all patient data.

The page is data (DecisionPage.definition), so a designer can edit the same thing later:
    {"intro": "...", "parts": [{"id", "type", "label", ...}], "prepared_label": "..."}
Part types:
    ticks        items from a source (below) or a fixed list; "ai_tag" sends the ticked ones to the AI
    text         typed or dictated; "ai_tag"
    choice       one of "options"; "default"
    targets      the patient's targets: practice, doctor and patient layers
    affirmation  the sentence the doctor affirms
MedUI never asks the AI to fill in a page, and nothing on a page is worked out from results.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.extensions import db
from app.models.decisions import DecisionPage, DecisionRecord
from app.models.protocol import MeasureScope, TargetBasis
from app.services import colonoscopy, doctor_target_service, screening_register, target_why
from app.services import patient_target_service as targets
from app.services import plan_phrases
from app.services import protocol_service as protocols
from app.services import vaccine_plan_lines

PART_TYPES = ('ticks', 'text', 'choice', 'targets', 'affirmation')
BASES = {'patient': 'the patient', 'carer': "the patient's carer", 'both': 'the patient and their carer'}
STATUSES = {'discussed': 'discussed already', 'discuss': 'discuss at this visit'}
MAX_TEXT = 4000
MAX_OWN = 4                                   # conditions the doctor adds in their own words
VALID_FOR = timedelta(hours=24)               # an affirmed page may start a run for this long


class DecisionError(ValueError):
    """A request the service refuses, with a message for the user."""


def _now():
    return datetime.now(timezone.utc)


def _utc(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ── Pages and steps ───────────────────────────────────────────────────────────

def check_definition(d) -> list[str]:
    """What is wrong with a page design; [] if it can be approved."""
    if not isinstance(d, dict) or not isinstance(d.get('parts'), list) or not d['parts']:
        return ['The page needs at least one part.']
    out, seen = [], set()
    for p in d['parts']:
        pid = p.get('id') if isinstance(p, dict) else None
        if not pid or not re.fullmatch(r'[a-z][a-z0-9_]{0,30}', str(pid)):
            out.append('Every part needs a short lower-case id.')
            continue
        if pid in seen:
            out.append(f'Part id "{pid}" is used twice.')
        seen.add(pid)
        if p.get('type') not in PART_TYPES:
            out.append(f'Part "{pid}": unknown type.')
        if p.get('type') == 'choice' and not p.get('options'):
            out.append(f'Part "{pid}": a choice needs options.')
        if p.get('type') == 'ticks' and p.get('source') not in SOURCES and not p.get('items'):
            out.append(f'Part "{pid}": unknown source.')
    n = sum(1 for p in d['parts'] if isinstance(p, dict) and p.get('type') == 'affirmation')
    if n != 1:
        out.append('A page has exactly one affirmation.')
    order = [p.get('source') for p in d['parts'] if isinstance(p, dict)]
    if 'plan_phrases' in order and 'plan_handles' not in order[:order.index('plan_phrases')]:
        out.append('The phrases need the condition handles above them.')
    if sum(1 for p in d['parts'] if isinstance(p, dict) and p.get('type') == 'targets') > 1:
        out.append('A page has at most one list of targets.')
    return out


def live_page(key: str) -> DecisionPage | None:
    return DecisionPage.query.filter_by(key=key, status='approved').order_by(DecisionPage.version.desc()).first()


def step_page_key(pipeline) -> str | None:
    """The page of a pipeline's Decisions step, or None if it has none. Raises if the step isn't
    first: nothing may run before the doctor's decisions."""
    for i, step in enumerate(pipeline.steps):
        if step.node_type == 'decisions':
            if i:
                raise DecisionError('The Decisions step must be the first step of this workflow.')
            try:
                return json.loads(step.config_json or '{}').get('page_key') or ''
            except ValueError:
                return ''
    return None


def page_for(pipeline) -> DecisionPage | None:
    key = step_page_key(pipeline)
    if key is None:
        return None
    page = live_page(key)
    if page is None:
        raise DecisionError('This workflow has no approved decisions page. Ask an administrator.')
    return page


def open_record(pipeline, patient_id: int, user) -> DecisionRecord:
    """This doctor's unfinished page for the patient and workflow, or a new one."""
    page = page_for(pipeline)
    if page is None:
        raise DecisionError('This workflow has no Decisions step.')
    rec = (DecisionRecord.query.filter_by(patient_id=patient_id, pipeline_id=pipeline.id, prepared_by_id=user.id,
                                          status='open', page_id=page.id)
           .order_by(DecisionRecord.id.desc()).first())
    if rec is None:
        rec = DecisionRecord(page_id=page.id, pipeline_id=pipeline.id, patient_id=patient_id,
                             prepared_by_id=user.id, status='open')
        db.session.add(rec)
        db.session.commit()
    return rec


def owned(record_id, pipeline, patient_id: int, user) -> DecisionRecord:
    """The record a posted page names, checked against the address it was posted to."""
    rec = db.session.get(DecisionRecord, record_id) if record_id else None
    if rec is None or rec.prepared_by_id != user.id or rec.patient_id != patient_id or rec.pipeline_id != pipeline.id:
        raise DecisionError('That page could not be found. Run the workflow again.')
    return rec


def completed(rec: DecisionRecord) -> dict:
    try:
        return json.loads(rec.completed_json) if rec and rec.completed_json else {}
    except (TypeError, ValueError):
        return {}


def part_value(rec: DecisionRecord, part_id: str, default=None):
    """One part's answer from an affirmed record."""
    for p in completed(rec).get('parts', []):
        if p.get('id') == part_id:
            return p.get('value', default)
    return default


def last_affirmed(patient_id: int, page_key: str) -> DecisionRecord | None:
    """The patient's most recent affirmed page of this kind, by any doctor."""
    return (DecisionRecord.query.join(DecisionPage, DecisionPage.id == DecisionRecord.page_id)
            .filter(DecisionPage.key == page_key, DecisionRecord.patient_id == patient_id,
                    DecisionRecord.status == 'affirmed')
            .order_by(DecisionRecord.affirmed_at.desc(), DecisionRecord.id.desc()).first())


# ── Where ticks come from ─────────────────────────────────────────────────────

def _modules(version):
    return list(version.modules) if version else []


def _conditions(ctx) -> list[dict]:
    """The protocol's conditions: those coded in the record are offered ticked, unless the last
    plan left them out; the rest can be added."""
    before = {i['key']: i for i in ctx.last.get('conditions') or []}
    out = []
    for m in _modules(ctx.version):
        coded = protocols.rule_matches(m.applies_when, protocols.active_only(ctx.flags))
        left_out = bool(before) and m.condition_key not in before and coded and m.condition_key in ctx.last_offered
        out.append({'key': m.condition_key, 'label': m.label, 'ticked': (coded and not left_out) or m.condition_key in before,
                    'note': 'left out of the last plan' if left_out else
                            'new since the last plan' if before and coded and m.condition_key not in before else
                            '' if coded else 'not coded', 'offered': coded})
    return out


def _actions(ctx) -> list[dict]:
    """The practice's standard goal, actions and services for each condition. The goal and actions
    start ticked; a service starts ticked only if the last plan had it."""
    before = {i['key']: i for i in ctx.last.get('actions') or []}
    prior = {c['key'] for c in ctx.last.get('conditions') or []}
    out = []
    for m in _modules(ctx.version):
        k = m.condition_key
        for kind, word, text in (('goal', 'Goal', m.goals), ('you', 'Patient', m.patient_info),
                                 ('team', 'Practice', m.monitoring)):
            if text:
                key = f'{k}.{kind}'
                out.append({'key': key, 'group': k, 'kind': kind, 'tag': word, 'label': text,
                            'ticked': key in before if k in prior else True, 'note': ''})
        for i, name in enumerate(m.services or []):
            key = f'{k}.svc{i}'
            same = key in before and before[key].get('label') == name
            out.append({'key': key, 'group': k, 'kind': 'service', 'tag': 'Referral', 'label': name, 'ticked': same,
                        'note': 'in the last plan' if same else '', 'purpose': before[key].get('purpose', '') if same else ''})
    return out


def _prevention(ctx) -> list[dict]:
    """The NIP vaccines the patient is eligible for with no dose recorded in the schedule's interval (ADR-231),
    then the practice protocol's prevention lines whose published rule matches recorded facts. Shown to
    the doctor with their source and never ticked: only the ones ticked go in the plan."""
    from app.services.careplan_service import _bp_section
    from app.services.gpccmp_draft_service import _age, _sex, prevention_lines
    facts = ctx.facts()
    lines = prevention_lines(ctx.version, _age(facts.get('age')), _sex(facts.get('sex')), ctx.flags, facts.get('smoking'))
    source = {p.key: p.source for p in (ctx.version.prevention if ctx.version else [])}
    ctx.vaccines = vaccine_plan_lines.for_patient(ctx.patient_id)
    if _age(facts.get('age')) is None and not ctx.vaccines['items']:
        ctx.vaccines['failed'] = True      # no age read: "none to offer" would be a guess
    scope = colonoscopy.for_patient(lambda q: _bp_section(ctx.patient_id, q))      # ADR-262
    ctx.screening_note = colonoscopy.doctor_note(scope)
    ctx.register_note = screening_register.doctor_note(        # ADR-263
        screening_register.for_patient(lambda q: _bp_section(ctx.patient_id, q)), scope)
    own = colonoscopy.plan_line(scope)
    return ctx.vaccines['items'] + ([own] if own else []) + [{'key': p['key'], 'label': f"{p['label']}: {p['wording']}", 'ticked': False,
             'note': source.get(p['key']) or ''} for p in lines]


def _handles(ctx) -> list[dict]:
    """The practice's condition handles (ADR-240): those coded in the record start ticked, unless the last
    plan left them out; the rest can be added."""
    handles, ctx.phrases, problems = plan_phrases.load()
    for p in problems:
        from flask import current_app
        current_app.logger.warning('care plan phrases: %s', p)
    ctx.no_names = not handles
    codes = plan_phrases.coded_items(ctx.patient_id)
    ctx.history_failed = codes is None
    codes = codes or {}
    named = set().union(*(h['codes'] for h in handles))
    ctx.unnamed = sorted({t for c, t in codes.items() if t and c not in named}, key=str.lower)
    before = {i['key']: i for i in ctx.last.get('conditions') or []}
    out = []
    for n, h in enumerate(handles):
        coded = bool(h['codes'] & set(codes))
        left_out = bool(before) and coded and h['key'] not in before and h['key'] in ctx.last_offered
        out.append({'key': h['key'], 'label': h['handle'], 'ticked': (coded and not left_out) or h['key'] in before,
                    'note': 'left out of the last plan' if left_out else
                            'new since the last plan' if before and coded and h['key'] not in before else
                            '' if coded else 'not coded', 'offered': coded, 'order': n})
    return out


def _phrases(ctx) -> list[dict]:
    """The practice's sentences for the conditions on the page (ADR-240). Never ticked by MedUI: a sentence starts
    ticked only if the last plan had it and it still reads the same. Every sentence is sent to the page, which
    shows those with a ticked condition."""
    names = {c['key']: c['label'] for c in ctx.chosen}
    before = {i['key']: i for i in ctx.last.get('phrases') or []}
    out = []
    for p in ctx.phrases:
        text = plan_phrases.fill(p['phrase'], [n for k, n in names.items() if k in p['handles']])
        was = before.get(p['key'])
        same = bool(was) and was.get('label') == text
        out.append({'key': p['key'], 'label': text or '', 'template': p['phrase'], 'handles': p['handles'], 'ticked': same,
                    'note': p['source'], 'changed': bool(was) and not same})
    return out


SOURCES = {'protocol_conditions': _conditions, 'protocol_actions': _actions, 'protocol_prevention': _prevention,
           'plan_handles': _handles, 'plan_phrases': _phrases}
CONDITION_SOURCES = ('protocol_conditions', 'plan_handles')      # what the other parts depend on


def _facts(patient_id: int) -> dict:
    from flask import current_app
    from app.services import careplan_service
    try:
        return {v['key']: v.get('value') for v in careplan_service.fetch_values(patient_id, ['age', 'sex', 'smoking'])}
    except Exception as e:  # BPSDB boundary: without them, age- and sex-based lines are left out
        current_app.logger.warning('decisions page facts unavailable: %s', type(e).__name__)
        return {}


# ── Targets: practice → doctor → patient ──────────────────────────────────────

def _candidates(options, flags, own, measure_id, figs=None, version=None) -> list[dict]:
    """The targets the coded conditions lead to, with the doctor's own in place of the practice's where
    there is one. standing: the doctor's choice for it, made once and still in step with the practice (ADR-285)."""
    out, seen = [], set()
    for o in protocols.matching_options(options, flags):
        mine = own.get((measure_id, o.code))
        if protocols.is_information(o) and not mine:
            continue
        standing = mine if mine and doctor_target_service.in_step(mine, o, version) else None
        if mine and mine.affirms:
            mine = None                          # the practice's own target, listed as such
        value = mine.value_text if mine else protocols.shown(o.label, figs or {})
        if value.strip().lower() in seen:
            continue
        seen.add(value.strip().lower())
        out.append({'choice': f'd{mine.id}' if mine else f'o{o.id}', 'value': value, 'option': o, 'own': mine, 'standing': standing,
                    'why': protocols.matching_flags(o.default_rule, flags)})
    return out


def _grouped(choices, offered) -> list[tuple]:
    """The list under two headings: the practice's targets for what is recorded, and its others."""
    kinds = {c['choice']: 'match' if c['choice'] in offered else 'other' if c['choice'][0] == 'o' else '' for c in choices}
    pick = lambda k: [c for c in choices if kinds[c['choice']] == k]          # noqa: E731
    standing = [c for c in pick('') if c['choice'] == 'cur']
    return [g for g in (('', standing), ('For what is recorded', pick('match')), ("The practice's others", pick('other')),
                        ('', [c for c in pick('') if c['choice'] != 'cur'])) if g[1]]


def _information(option, figs, height) -> str:
    text, sum_ = targets.information(option, figs), target_why.working(option, figs, height)
    return f'{text} ({sum_})' if ' = ' in sum_ else text


def target_rows(patient_id: int, user, flags: dict) -> list[dict]:
    """One row per measure. shown: on the page from the start (a target stands, or the coded
    conditions lead to one); the others can be added."""
    version = protocols.live_version()
    by_measure = protocols.options_by_measure(version)
    current = targets.current_targets(patient_id)
    own = doctor_target_service.current(user.id)
    figs = targets.figures(patient_id, [o for opts in by_measure.values() for o in opts])
    height = target_why.heights(patient_id, figs)
    rows = []
    for m in protocols.measures():
        options = by_measure.get(m.id, [])
        cur = current.get(m.id)
        cands = _candidates(options, flags, own, m.id, figs, version) if m.scope == MeasureScope.protocol else []
        choices = []
        if cur:
            choices.append({'choice': 'cur', 'label': f'{cur.value_text} (current)', 'needs_value': False})
        choices += [{'choice': c['choice'], 'label': f"{c['value']} (your default)", 'needs_value': False}
                    for c in cands if c['own']]
        listed = targets.one_per_label(options, [c['option'] for c in cands], cur)
        offered = {c['choice'] for c in cands}
        for o in sorted(listed, key=lambda o: f'o{o.id}' not in offered):          # those for this record first
            if cur and cur.option_id == o.id:
                continue
            choices.append({'choice': f'o{o.id}', 'label': protocols.shown(o.label, figs) + (' (practice)' if not o.gp_sets else ''),
                            'needs_value': o.gp_sets})
        choices.append({'choice': 'ind', 'label': "This patient's own target…", 'needs_value': True})
        if not cur:
            choices.append({'choice': 'none', 'label': 'No target', 'needs_value': False})
        default, flag, layer = 'none', '', ''
        if cur:
            default = 'cur'
            layer = f"this patient's, set {_local(cur.set_at, '%d/%m/%Y')}"
            # Only a target that was a default can be out of step with one; the doctor chose the others.
            # Another doctor's own defaults are theirs: they are never held against this one's.
            values = []
            if cur.basis in (TargetBasis.default, TargetBasis.doctor_default):
                if cur.set_by_id == user.id:
                    values = [c['value'] for c in cands]
                elif cur.basis == TargetBasis.default:
                    values = [protocols.shown(c['option'].label, figs) for c in cands]
            if values and cur.value_text not in values:
                flag = 'The default is now: ' + ' or '.join(values)
        elif len(cands) == 1:
            one, standing = cands[0], cands[0]['standing']
            default = one['choice'] if standing else ''          # filled in only from this doctor's own standing choice
            layer = 'your default' if one['own'] else 'practice target'
            if standing:
                layer += f", {'set' if one['own'] else 'affirmed'} by you {_local(standing.set_at, '%d/%m/%Y')}"
            elif own.get((m.id, one['option'].code)):
                flag = 'The practice target has changed since you chose it for all patients: choose here, and look at My default targets'
        elif cands:
            default = ''
            flag = 'More than one target matches the record: choose one'
        why = protocols.flag_words(sorted({w for c in cands for w in c['why']}), targets.FLAG_LABELS, flags)
        rows.append({'id': m.id, 'label': m.label, 'unit': m.unit or '', 'current': cur, 'choices': choices,
                     'default': default, 'layer': layer, 'flag': flag, 'why': why, 'new': not cur,
                     'shown': bool(cur or cands), 'groups': _grouped(choices, offered),
                     'info': [_information(o, figs, height) for o in protocols.matching_options(options, flags)
                              if protocols.is_information(o) and targets.information(o, figs)],
                     'whys': target_why.for_row(listed, cands, cur, version, flags, figs, height)})
    return rows


def _read_targets(form, rows) -> list[dict]:
    """The doctor's line for each measure from the posted form: [{choice, value, reason, status}]."""
    out = []
    allowed = {r['id']: {c['choice']: c for c in r['choices']} for r in rows}
    for r in rows:
        choice = (form.get(f"t_{r['id']}") or '').strip()
        out.append({'id': r['id'], 'choice': choice if choice in allowed[r['id']] else '',
                    'known': choice in allowed[r['id']] or choice == '',
                    'value': _clean(form.get(f"tv_{r['id']}"), 300), 'reason': _clean(form.get(f"tr_{r['id']}"), 500),
                    'status': form.get(f"ts_{r['id']}") if form.get(f"ts_{r['id']}") in STATUSES else 'discuss',
                    'seen': (form.get(f"tc_{r['id']}") or '').strip(), 'sent': f"t_{r['id']}" in form})
    return out


# ── The page ──────────────────────────────────────────────────────────────────

def _clean(v, limit: int) -> str:
    v = (v or '').replace('\r\n', '\n').strip()
    if len(v) > limit:
        raise DecisionError(f'A text is longer than {limit} characters. Shorten it.')
    return v


def _local(dt, fmt='%d/%m/%Y %H:%M') -> str:
    from flask import current_app
    return current_app.jinja_env.filters['localdt'](dt, fmt)


def _context(rec, user, flags):
    prev = last_affirmed(rec.patient_id, rec.page.key)
    done = completed(prev) if prev else {}
    last = {p['id']: p.get('value') for p in done.get('parts', [])}
    cache = {}

    def facts():
        if 'f' not in cache:
            cache['f'] = _facts(rec.patient_id)
        return cache['f']
    return SimpleNamespace(patient_id=rec.patient_id, user=user, flags=flags, version=protocols.live_version(),
                           prev=prev, last=last, last_offered=set(done.get('offered') or []), facts=facts, vaccines=None, screening_note='', register_note=None,
                           chosen=[], phrases=[], history_failed=False, unnamed=[], no_names=False)


def build(rec: DecisionRecord, user, flags: dict) -> dict:
    """The page as the doctor sees it: each part of the design with its items, and the answers
    saved so far in place of the defaults."""
    ctx = _context(rec, user, flags)
    saved = completed(rec).get('answers') or {}
    parts = []
    for p in rec.page.definition['parts']:
        part = dict(p)
        ans = saved.get(p['id'])
        if p['type'] == 'ticks':
            items = SOURCES[p['source']](ctx) if p.get('source') else \
                [{'key': str(i), 'label': t, 'ticked': False, 'note': ''} for i, t in enumerate(p.get('items') or [])]
            own = [i for i in (ctx.last.get(p['id']) or []) if i.get('own')]
            if isinstance(ans, dict):
                on = {i['key']: i for i in ans.get('items', [])}
                for it in items:
                    it['ticked'] = it['key'] in on
                    if 'purpose' in (on.get(it['key']) or {}):
                        it['purpose'] = on[it['key']]['purpose']
                own = ans.get('own') or []
            part['items'] = items
            if p.get('source') == 'plan_handles':
                ctx.chosen = [i for i in items if i['ticked']]
                part['failed'], part['unnamed'], part['no_names'] = ctx.history_failed, ctx.unnamed, ctx.no_names
            if p.get('source') == 'protocol_prevention':
                part['vaccines'], part['screening_note'] = ctx.vaccines, ctx.screening_note
                part['register_note'] = ctx.register_note
            part['own_items'] = [o['label'] for o in own][:MAX_OWN]
        elif p['type'] == 'text':
            part['value'] = ans or ''
            part['last'] = ctx.last.get(p['id']) or ''
        elif p['type'] == 'choice':
            last = ctx.last.get(p['id'])
            part['value'] = ans or (last if last in p['options'] else None) or p.get('default') or ''
        elif p['type'] == 'targets':
            rows = target_rows(rec.patient_id, user, flags)
            given = {a['id']: a for a in (ans or [])}
            for r in rows:
                a = given.get(r['id'])
                # A saved answer is kept only while it still means the same thing.
                same = a and a['seen'] == str(r['current'].id if r['current'] else '') and \
                    a['choice'] in {c['choice'] for c in r['choices']} | {''}
                if same and a.get('sent'):
                    r.update(default=a['choice'], value=a['value'], reason=a['reason'], status=a['status'], shown=True
                             if a['choice'] != 'none' else r['shown'])
            part['rows'] = rows
            part['first'] = not any(r['current'] for r in rows)
        elif p['type'] == 'affirmation':
            part['basis'] = ans or 'patient'
        parts.append(part)
    return {'parts': parts, 'prev': ctx.prev, 'version': ctx.version,
            'by_group': {i['key']: i['label'] for pt in parts if pt['type'] == 'ticks'
                         for i in pt['items'] if pt.get('source') in CONDITION_SOURCES}}


def read_form(rec: DecisionRecord, user, flags: dict, form) -> tuple[dict, dict]:
    """(answers as typed, the page as offered). Only offered items are kept."""
    page = build(rec, user, flags)
    answers = {}
    for p in page['parts']:
        pid = p['id']
        if p['type'] == 'ticks':
            on = set(form.getlist(pid))
            items = []
            for it in p['items']:
                if it['key'] in on:
                    entry = {'key': it['key']}
                    if it.get('kind') == 'service':
                        entry['purpose'] = _clean(form.get(f"purpose_{it['key']}"), 200)
                    items.append(entry)
            if (p.get('vaccines') or {}).get('failed'):      # keep the tick, so affirming says so rather than dropping it
                items += [{'key': k} for k in sorted(on) if k.startswith(vaccine_plan_lines.KEY)]
            own = []
            if p.get('allow_own'):
                for n in range(MAX_OWN):
                    label = _clean(form.get(f'{pid}_own_{n}'), 120)
                    if label:
                        own.append({'key': f'own_{n}', 'label': label, 'own': True})
            answers[pid] = {'items': items, 'own': own}
        elif p['type'] == 'text':
            answers[pid] = _clean(form.get(pid), MAX_TEXT)
        elif p['type'] == 'choice':
            answers[pid] = form.get(pid) if form.get(pid) in p['options'] else ''
        elif p['type'] == 'targets':
            answers[pid] = _read_targets(form, p['rows'])
        elif p['type'] == 'affirmation':
            answers[pid] = form.get(f'{pid}_basis') if form.get(f'{pid}_basis') in BASES else 'patient'
    return answers, page


def _locked(rec_id: int, user) -> DecisionRecord:
    rec = db.session.query(DecisionRecord).filter_by(id=rec_id).with_for_update().populate_existing().first()
    if rec is None or rec.prepared_by_id != user.id:
        raise DecisionError('This page belongs to another user.')
    if rec.status != 'open':
        raise DecisionError('This page has already been affirmed or discarded. Run the workflow again.')
    return rec


def save(rec_id: int, user, flags: dict, form) -> DecisionRecord:
    """Keep the answers so far; nothing is affirmed."""
    rec = _locked(rec_id, user)
    try:
        answers, _ = read_form(rec, user, flags, form)
    except DecisionError:
        db.session.rollback()
        raise
    rec.completed_json = json.dumps({'answers': answers})
    db.session.commit()
    return rec


def abandon(rec_id: int, user) -> None:
    _locked(rec_id, user).status = 'abandoned'
    db.session.commit()


def statement_text(part: dict, basis: str, to_discuss: list[str]) -> str:
    """The sentence the doctor affirms, exactly as stored and shown."""
    text = part['statement'].replace('{basis}', BASES[basis])
    if to_discuss and part.get('discuss_statement'):
        text += ' ' + part['discuss_statement'].replace('{items}', ', '.join(to_discuss))
    return text


def affirm(rec_id: int, user, flags: dict, form) -> DecisionRecord:
    """Lock the page as affirmed and update the patient's targets, or do neither."""
    if not targets.can_set(user):
        raise DecisionError('Only a doctor can affirm this page.')
    rec = _locked(rec_id, user)
    try:
        if live_page(rec.page.key) is None or live_page(rec.page.key).id != rec.page_id:
            raise DecisionError('This page has a newer version. Run the workflow again.')
        answers, page = read_form(rec, user, flags, form)
        if not form.get('affirmed'):
            raise DecisionError('Tick the affirmation first.')
        parts, choices, discuss, problems = _complete(page, answers)
        if problems:
            raise DecisionError(' '.join(problems))
        aff = next(p for p in page['parts'] if p['type'] == 'affirmation')
        rec.statement = statement_text(aff, answers[aff['id']], discuss)
        rec.basis = answers[aff['id']]
        rec.completed_json = json.dumps({
            'page': rec.page.key, 'version': rec.page.version, 'title': rec.page.title, 'parts': parts,
            # Which conditions were offered ticked, so the next plan can tell "left out" from "new".
            'offered': [i['key'] for p in page['parts'] if p.get('source') in CONDITION_SOURCES
                        for i in p['items'] if i.get('offered')]})
        rec.protocol_version_id = page['version'].id if page['version'] else None
        rec.status, rec.affirmed_by_id, rec.affirmed_at = 'affirmed', user.id, _now()
        db.session.flush()
        if choices:
            targets.confirm(rec.patient_id, user, choices, flags, context='decisions', decision_record_id=rec.id,
                            commit=False)
        db.session.commit()
    except (DecisionError, targets.TargetError) as e:
        db.session.rollback()
        # Keep what was typed, so a message never costs the doctor their answers.
        try:
            save(rec_id, user, flags, form)
        except DecisionError:
            pass
        raise DecisionError(str(e)) from e
    return rec


def _complete(page: dict, answers: dict):
    """(parts as stored, choices for the patient's targets, measures to discuss, problems)."""
    parts, choices, discuss, problems = [], [], [], []
    chosen: dict = {}                                          # condition key → its name
    for p in page['parts']:
        a, value = answers[p['id']], None
        if p['type'] == 'ticks':
            by_key = {i['key']: i for i in p['items']}
            value = []
            for i in a['items']:
                it = by_key.get(i['key'])
                if it is None:
                    problems.append('Vaccine eligibility could not be read from the record just now. Check '
                                    f"{p['label']} again, then affirm.")
                    break
                if it.get('group') and it['group'] not in chosen:
                    continue                                  # belongs to a condition left out
                if p.get('source') == 'plan_phrases':
                    names = [n for k, n in chosen.items() if k in it['handles']]
                    text = plan_phrases.fill(it['template'], names) if names else None
                    if text:                                  # S1, S2…: what the AI is told to place it by
                        value.append({'key': it['key'], 'ref': f'S{len(value) + 1}', 'label': text})
                    continue
                value.append({k: v for k, v in {'key': it['key'], 'label': it['label'], 'group': it.get('group'),
                                                'kind': it.get('kind'), 'purpose': i.get('purpose')}.items() if v})
            value += a['own']
            if p.get('source') in CONDITION_SOURCES:
                chosen = {v['key']: v['label'] for v in value}
            if p.get('required') and not value:
                problems.append(f"{p['label']}: choose at least one.")
        elif p['type'] in ('text', 'choice'):
            value = a
            if p.get('required') and not a:
                problems.append(f"{p['label']}: this is needed.")
        elif p['type'] == 'targets':
            value = []
            for r, t in zip(p['rows'], a):
                line, choice, problem = _target_line(r, t)
                if problem:
                    problems.append(problem)
                if choice:
                    choices.append(choice)
                if line:
                    value.append(line)
                    if line['status'] == 'discuss':
                        discuss.append(r['label'])
        elif p['type'] == 'affirmation':
            value = a
        parts.append({'id': p['id'], 'type': p['type'], 'label': p['label'], 'value': value,
                      **({'ai_tag': p['ai_tag']} if p.get('ai_tag') else {})})
    return parts, choices, discuss, problems


def _target_line(r: dict, t: dict):
    """(the stored line or None, the choice for patient_targets or None, a problem or None)."""
    cur, label = r['current'], r['label']
    if t['seen'] != str(cur.id if cur else ''):
        return None, None, f'{label}: the target was changed elsewhere since you opened this page. Check it again.'
    if not t['known']:
        return None, None, f'{label}: the choice is no longer available. Choose again.'
    ch = t['choice']
    if ch == 'none' and not cur:
        return None, None, None
    if not ch:
        return (None, None, f'{label}: choose a target.') if (r['shown'] or t['sent']) else (None, None, None)
    base = {'measure_id': r['id'], 'measure': label}
    if ch == 'cur':
        return {**base, 'value': cur.value_text, 'layer': 'patient', 'basis': cur.basis.value, 'status': 'standing'}, None, None
    needs = next(c['needs_value'] for c in r['choices'] if c['choice'] == ch)
    if needs and not t['value']:
        return None, None, f'{label}: type the target.'
    choice = {'measure_id': r['id'], 'reason': t['reason']}
    if ch == 'ind':
        value, layer = t['value'], 'individual'
        choice.update(option_id=None, value_text=value)
    elif ch[0] == 'd':
        value, layer = next(c['label'] for c in r['choices'] if c['choice'] == ch).removesuffix(' (your default)'), 'doctor'
        choice['doctor_target_id'] = int(ch[1:])
    else:
        value = t['value'] if needs else next(c['label'] for c in r['choices'] if c['choice'] == ch).removesuffix(' (practice)')
        layer = 'individual' if needs else 'practice'
        choice.update(option_id=int(ch[1:]), value_text=value)
    if cur and value == cur.value_text:
        return {**base, 'value': value, 'layer': 'patient', 'basis': cur.basis.value, 'status': 'standing'}, None, None
    return {**base, 'value': value, 'layer': layer, 'status': t['status'], **({'was': cur.value_text} if cur else {})}, choice, None


# ── The run ───────────────────────────────────────────────────────────────────

def check_for_run(record_id, pipeline, patient_id, user_id) -> DecisionRecord:
    """The affirmed record a run may use, or DecisionError. Nothing reaches the AI without it."""
    page = page_for(pipeline)
    rec = db.session.get(DecisionRecord, int(record_id)) if record_id else None
    if rec is None:
        raise DecisionError('This workflow needs the doctor to complete its decisions page first.')
    if rec.status != 'affirmed' or not rec.affirmed_at:
        raise DecisionError('The decisions page has not been affirmed.')
    if not patient_id or rec.patient_id != int(patient_id) or rec.pipeline_id != pipeline.id:
        raise DecisionError('The decisions page is for another patient or workflow.')
    if rec.affirmed_by_id != user_id:
        raise DecisionError('The decisions page was affirmed by another doctor.')
    if rec.page_id != page.id:
        raise DecisionError('The decisions page has a newer version. Complete it again.')
    if _now() - _utc(rec.affirmed_at) > VALID_FOR:
        raise DecisionError('The decisions page was affirmed more than a day ago. Complete it again.')
    return rec


def ai_text(rec: DecisionRecord) -> str:
    """The parts marked for the AI, as labelled text. Targets, reasons, who affirmed the page and whose
    discussions it rests on are never included."""
    out = []
    for p in completed(rec).get('parts', []):
        tag = p.get('ai_tag')
        if not tag:
            continue
        lines = []
        v = p.get('value')
        if p['type'] == 'ticks':
            for i in v or []:
                if i.get('group'):
                    kind = {'goal': 'goal', 'you': 'patient', 'team': 'practice', 'service': 'referral'}.get(i.get('kind'), 'item')
                    lines.append(f"{i['group']} | {kind}: {i['label']}" + (f" (purpose: {i['purpose']})" if i.get('purpose') else ''))
                else:
                    lines.append(f"{i.get('ref') or i['key']}: {i['label']}")
        elif v:
            lines.append(str(v))
        out.append(f'[{tag}]\n' + ('\n'.join(lines) or '(nothing entered)') + f'\n[/{tag}]')
    # The prompt is rendered once more after this goes in: a typed {{…}} must stay plain text.
    return '\n\n'.join(out).replace('{{', '{ {')


# ── "A care plan was prepared", for the scribe ────────────────────────────────

def _back_weekdays(end, hours: int):
    """The time `hours` before end, not counting Saturdays and Sundays (practice time)."""
    t, left = end, timedelta(hours=hours)
    while True:
        midnight = t.replace(hour=0, minute=0, second=0, microsecond=0)
        if t == midnight:
            midnight -= timedelta(days=1)
        span = t - midnight
        if midnight.weekday() < 5:
            if span >= left:
                return t - left
            left -= span
        t = midnight


def prepared_for_visit(patient_id: int, user_id: int | None, hours: int = 48) -> dict | None:
    """What was affirmed for this patient up to `hours` (weekends not counted) before this visit, or
    during it. None if nothing was: the scribe isn't told "no plan", as one may have been prepared
    outside MedUI. No target values: one nobody mentioned must not reach the note."""
    from zoneinfo import ZoneInfo
    from flask import current_app
    from app.models.consultation_transcript import ConsultationTranscript
    tz = ZoneInfo(current_app.config.get('PRACTICE_TIMEZONE', 'Australia/Brisbane'))
    now = _now()
    # The visit starts when its recording did; without a saved recording, now.
    q = ConsultationTranscript.query.filter(ConsultationTranscript.patient_id == patient_id,
                                            ConsultationTranscript.updated_at >= (now - timedelta(hours=18)).replace(tzinfo=None))
    if user_id:
        q = q.filter(ConsultationTranscript.user_id == user_id)
    visit = q.order_by(ConsultationTranscript.updated_at.desc()).first()
    start = (_utc(visit.created_at) if visit and visit.created_at else now).astimezone(tz)
    since = _back_weekdays(start, hours).astimezone(timezone.utc).replace(tzinfo=None)
    found = (DecisionRecord.query.filter(DecisionRecord.patient_id == patient_id, DecisionRecord.status == 'affirmed',
                                         DecisionRecord.affirmed_at >= since)
             .order_by(DecisionRecord.affirmed_at.desc(), DecisionRecord.id.desc()).all())
    out, seen = [], set()
    for rec in found:
        label = (rec.page.definition or {}).get('prepared_label')
        if not label or label in seen:
            continue
        seen.add(label)
        entry = {'Prepared': label, 'Targets affirmed': _local(rec.affirmed_at, '%d %b %Y %H:%M'),
                 'Affirmed by': 'the doctor in this consultation' if user_id and rec.affirmed_by_id == user_id
                                else 'a doctor at this practice'}
        discuss = [t['measure'] for p in completed(rec).get('parts', []) if p['type'] == 'targets'
                   for t in p.get('value') or [] if t.get('status') == 'discuss']
        if discuss:
            entry['Targets marked to discuss at this visit'] = discuss
        out.append(entry)
    if not out:
        return None
    return {'Note': 'Prepared for this consultation. Context only: it is not evidence that anything was '
                    'said, agreed or consented to.', 'Plans': out}
