"""Layouts for a workflow's Compose step (ADR-224): MedUI writes the document around the AI's
wording. Everything that is a fact or a decision (targets, results, medicines, referrals' names,
review date, who affirmed) is printed here from the affirmed page and the record; the AI supplies only
sentences, and each is checked against what the doctor entered. No AI is called.

A layout takes (record, AI reply) and returns (markdown text, checks).
"""
import json
import re
from datetime import date

from flask import current_app

from app.services import decision_page_service as pages, medicine_info
from app.services.vaccine_eligibility_service import SCHEDULE
from app.services.gpccmp_draft_service import (_CONSENT_RE, _DOSE_RE, _JUDGE_RE, _TARGET_RE, review_due)

_PRIORITY_RE = re.compile(r'\b(urgent(?:ly)?|priorit(?:y|ies)|highest[- ]risk|high risk|very high risk|outlook|prognosis|'
                          r'reassuring|on track|going well|stable|improving|worsening|excellent|up to date|overdue)\b', re.I)
_NUM_RE = re.compile(r'\d+(?:[.,/]\d+)*')


def _items(text: str) -> list[str]:
    """A protocol text as the practice laid it out: one item a line, words unchanged."""
    return [x.strip().lstrip('-•').strip() for x in text.splitlines() if x.strip()]


def _once(lines: list[str], label: str, printed: dict) -> list[str]:
    """A condition's practice lines, without those already printed word for word under an earlier one; it
    says where those are instead (clinical lead, 2026-12-13). printed: {line: the condition it is under}."""
    out, above = [], []
    for line in lines:
        first = printed.setdefault(' '.join(line.split()), label)
        if first == label:
            out.append(line)
        elif first not in above:
            above.append(first)
    if above:
        out.append('Some checks listed under ' + ' and '.join(f'"{a}"' for a in above) + ' also apply here.')
    return out


def _join(items) -> str:
    return '\n'.join(f'- {i}' for i in items)


def _list(v) -> list[str]:
    return [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []


def parse_plan(raw: str) -> dict | None:
    """The AI's JSON object, tolerating code fences or text around it. None if unreadable."""
    t = (raw or '').strip()
    start, end = t.find('{'), t.rfind('}')
    if start < 0 or end <= start:
        return None
    try:
        o = json.loads(t[start:end + 1])
    except ValueError:
        return None
    if not isinstance(o, dict) or not isinstance(o.get('conditions'), list):
        return None
    conds = [{'key': str(c.get('key') or '').strip(), 'goal': str(c.get('goal') or '').strip(),
              'you': _list(c.get('you')), 'team': _list(c.get('team'))} for c in o['conditions'] if isinstance(c, dict)]
    return {'conditions': conds, 'other_agreed': _list(o.get('other_agreed')), 'gp_to_check': _list(o.get('gp_to_check'))}


def ai_lines(plan: dict, labels: dict) -> list[tuple[str, str]]:
    """(where, sentence) for every sentence the AI wrote."""
    out = []
    for c in plan['conditions']:
        name = labels.get(c['key'], c['key'])
        out += [(f'{name}: what matters to you', c['goal'])] if c['goal'] else []
        out += [(f'{name}: what you will do', s) for s in c['you']] + [(f'{name}: what we will do', s) for s in c['team']]
    return out + [('Also in your plan', s) for s in plan['other_agreed']]


def _left_out(typed: str, used: list[str]) -> list[str]:
    """The doctor's sentences the AI seems to have dropped: fewer than half of their longer words are
    anywhere in its reply. Words are compared by their first five letters (walk/walking)."""
    stems = lambda t: {w[:5] for w in re.findall(r"[a-z]{4,}", t.lower())}      # noqa: E731
    there = stems(' '.join(used))
    out = []
    for s in re.split(r'(?<=[.!?;])\s+|\n+', typed.strip()):
        want = stems(s)
        if want and len(want & there) * 2 < len(want):
            out.append(f'Possibly left out: "{s.strip()}"')
    return out


def plan_checks(plan: dict, conditions: list[dict], services: list[str], given: str, medicines: list[str]) -> list[dict]:
    """Fixed-rule checks of the AI's sentences against what it was given. [{key, label, ok, details}].
    services: the practice's referral names, to find one the doctor didn't mention."""
    labels = {c['key']: c['label'] for c in conditions}
    got = [c['key'] for c in plan['conditions']]
    det = [f'Added, and not printed: {k}' for k in dict.fromkeys(got) if k not in labels]
    det += ['A condition appears twice.'] if len(got) != len(set(got)) else []
    return [{'key': 'conditions', 'label': 'Only conditions you chose', 'ok': not det, 'details': det}] + \
        sentence_checks(ai_lines(plan, labels), plan['gp_to_check'], services, given, medicines)


def sentence_checks(lines: list[tuple[str, str]], to_check: list[str], services: list[str], given: str,
                    medicines: list[str]) -> list[dict]:
    """The checks that apply to any layout: each (where, sentence) the AI wrote against what it was given."""
    given = given.replace('(nothing entered)', '')
    typed = re.search(r'\[AGREED\](.*?)\[/AGREED\]', given, re.S)
    given = re.sub(r'\[/?[A-Z ]+\]', '', given)      # the labels round the text aren't the doctor's words
    low = given.lower()
    out = []

    def add(key, label, details):
        out.append({'key': key, 'label': label, 'ok': not details, 'details': details})

    def found(regex):
        return [f'{w}: "{m.group(0).strip()}"' for w, s in lines for m in regex.finditer(s) if m.group(0).strip().lower() not in low]

    add('used', 'Everything you typed is in the plan', _left_out(typed.group(1) if typed else '', [s for _, s in lines] + to_check))
    words = {w for s in services for w in re.findall(r'[a-z]{8,}', s.lower()) if w not in ('recorded', 'practice', 'medicine', 'medicines')}
    words |= {'referral', 'specialist'}
    add('referrals', 'No referral you did not mention',
        [f'{w}: {x}' for w, s in lines for x in sorted(words) if x in s.lower() and x not in low])

    numbers = set(_NUM_RE.findall(given))
    add('numbers', 'No numbers you did not type',
        [f'{w}: {n}' for w, s in lines for n in _NUM_RE.findall(s) if n not in numbers])
    add('targets', 'No targets written by the AI (MedUI prints yours)', found(_TARGET_RE))
    add('judgement', 'No judgement of results, risk or priority', found(_JUDGE_RE) + found(_PRIORITY_RE))
    agreed = re.search(r'\bagree', low)      # the AI may say "you agreed" only if the doctor did
    add('consent', 'No agreement or consent you did not type', found(_CONSENT_RE)
        + ([] if agreed else [f'{w}: says the patient agreed' for w, s in lines if re.search(r'\bagreed?\b', s, re.I)]))
    first = {m.split()[0].lower() for m in medicines if m.split() and len(m.split()[0]) > 4}
    add('medicines', 'No medicines or doses you did not type', found(_DOSE_RE) +
        [f'{w}: {n}' for w, s in lines for n in sorted(first) if re.search(rf'\b{re.escape(n)}\b', s, re.I) and n not in low])
    return out


# ── Facts printed by MedUI ────────────────────────────────────────────────────

def _medicines(patient_id: int) -> list[dict] | None:
    """Current medicines, names and directions in full. None if BP can't be read."""
    from app.services import careplan_service as cps
    try:
        rows = cps._bp_section(patient_id, 'patient_plan_medications')
    except Exception as e:  # BPSDB boundary
        current_app.logger.warning('plan layout: medicines unavailable: %s', type(e).__name__)
        return None
    return [{'name': str(r.get('DRUGNAME') or '').strip(), 'dose': str(r.get('DOSESTRING') or '').strip(), 'product_id': r.get('PRODUCTID')}
            for r in rows or [] if str(r.get('DRUGNAME') or '').strip()]


def _results(patient_id: int) -> list[dict] | None:
    """The latest result for each care-plan result token, with the laboratory's own range and flag.
    No comparison with a target, and no verdict."""
    from app.services import careplan_service as cps
    tokens = [t for t in cps.active_tokens().values() if t.key not in cps.FACT_TOKENS]
    try:
        rows = cps._bp_section(patient_id, 'patient_result_history', 2) if tokens else []
        bp = next((v for v in cps.fetch_values(patient_id, ['bp']) if v.get('value')), None)
    except Exception as e:  # BPSDB boundary
        current_app.logger.warning('plan layout: results unavailable: %s', type(e).__name__)
        return None
    out = []
    if bp:
        out.append({'key': 'bp', 'name': 'Blood pressure', 'value': f"{bp['value']} {bp.get('unit') or ''}".strip(),
                    'date': cps._fmt_date(bp.get('date')), 'range': '', 'flag': ''})
    for t in tokens:
        v = cps.pick_latest(rows, t, date.today())
        if not v['value']:
            continue
        src = next((r for r in rows if cps._trim(r.get('LoincCode')) == v['loinc'] and cps._as_date(r.get('ReportDate')) is not None
                    and cps._as_date(r.get('ReportDate')).isoformat() == v['date']
                    and (r.get('ResultValue') or '').strip() == v['value']), {})
        out.append({'key': t.key, 'name': t.label, 'value': f"{v['value']} {v['unit'] or ''}".strip(), 'date': cps._fmt_date(v['date']),
                    'range': (src.get('Range') or '').strip(), 'flag': (src.get('AbnormalFlag') or '').strip()})
    return out


def _drinks(value: str) -> str:
    """'6 (over 3 days)' (patient_social_history.sql) in words a patient can read; anything else as recorded."""
    m = re.fullmatch(r'(\d+) \(over (\d+) days\)', value)
    if not m:
        return value
    n, d = m.groups()
    return f"{n} standard drink{'' if n == '1' else 's'} a week, over {d} day{'' if d == '1' else 's'}"


def _latest_for_targets(patient_id: int, target_lines: list[dict]) -> dict:
    """{measure id: {key, value, date}}: the latest recorded value of each measure with a target, through the
    practice's own link from measure to result. Printed beside the target; MedUI doesn't compare them."""
    from app.services import careplan_service as cps
    from app.services import patient_target_service as targets
    from app.services import protocol_service as protocols
    ids = {t['measure_id'] for t in target_lines}
    measures = [m for m in protocols.measures() if m.id in ids]
    latest = targets.latest_values(patient_id, measures)
    out = {}
    for m in measures:
        v = latest.get(m.token_key) or {}
        if v.get('value'):
            value = f"{v['value']} {v.get('unit') or ''}".strip()
            out[m.id] = {'key': m.token_key, 'value': _drinks(value) if m.token_key == 'alcohol' else value,
                         'date': cps._fmt_date(v.get('date'))}
    return out


def _cell(s) -> str:
    return re.sub(r'\s+', ' ', str(s or '')).replace('|', '/').strip()


def _table(head: list[str], rows: list[list]) -> str:
    return '\n'.join(['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
                     + ['| ' + ' | '.join(_cell(c) for c in r) + ' |' for r in rows])


# ── The GP Chronic Condition Management Plan ──────────────────────────────────

def gpccmp_plan(rec, raw: str) -> tuple[str, list[dict]]:
    typed = (pages.part_value(rec, 'concerns') or '').strip()
    # With nothing typed there is nothing for the AI to word, so whatever it replied is left out.
    plan = parse_plan(raw) if typed else {'conditions': [], 'other_agreed': [], 'gp_to_check': []}
    if plan is None:
        raise ValueError('The AI reply could not be read as a plan. Your decisions are saved: press Run again.')
    conditions = pages.part_value(rec, 'conditions') or []
    actions = pages.part_value(rec, 'actions') or []
    target_lines = pages.part_value(rec, 'targets') or []
    meds, results = _medicines(rec.patient_id), _results(rec.patient_id)
    meds = medicine_info.describe(meds) if meds else meds
    pv = rec.protocol_version
    checks = plan_checks(plan, conditions, [s for m in (pv.modules if pv else []) for s in m.services or []],
                         pages.ai_text(rec), [m['name'] for m in meds or []]) if typed else []
    by_key = {c['key']: c for c in plan['conditions']}
    names = [c['label'] for c in conditions]
    doc = ['## Your plan', 'This plan covers: ' + '; '.join(names) + '.']
    # Only the doctor's conditions, in their order. The practice's lines are printed exactly as
    # affirmed; the AI's are only what the doctor typed (clinical lead, 2026-12-13).
    printed = {}      # practice line -> the condition it was first printed under
    for c in conditions:
        ai = by_key.get(c['key']) or {'goal': '', 'you': [], 'team': []}
        std = {k: [a['label'] for a in actions if a.get('group') == c['key'] and a.get('kind') == k] for k in ('goal', 'you', 'team')}
        doc.append(f"### {c['label']}")
        if std['goal']:
            doc.append('**Goal:** ' + ' '.join(std['goal']))
        if ai['goal']:
            doc.append(f"**What matters to you:** {ai['goal']}")
        if ai['you']:
            doc.append('**What you will do:**\n' + _join(ai['you']))
        team = ai['team'] + _once([x for t in std['team'] for x in _items(t)], c['label'], printed)
        if team:
            doc.append('**What we will do:**\n' + _join(team))
        if std['you']:
            doc.append('**Advice:** ' + ' '.join(' '.join(_items(t)) for t in std['you']))
        if not (ai['goal'] or ai['you'] or ai['team'] or any(std.values())):
            doc.append('To complete with your GP.')
    if plan['other_agreed']:
        doc.append('### Also in your plan\n\n' + _join(plan['other_agreed']))
    services = list(dict.fromkeys((a['label'], (a.get('purpose') or '').strip()) for a in actions if a.get('kind') == 'service'))
    if services:
        doc.append('### Referrals\n\n' + _join(n + (f': {why}' if why else '') for n, why in services))
    _facts_and_review(rec, doc, checks, plan['gp_to_check'], meds, results, bool(typed))
    return '\n\n'.join(doc), checks


# Consent, sharing and the copy offered go in the consultation's notes, not on the plan (clinical lead, 2026-12-19).
CLOSING = ('This plan was prepared based on our protocols and on our belief that you understand and agree with the stated goals. '
           'If you notice something which conflicts with your understanding, please bring it to our attention at your next visit.')


def _facts_and_review(rec, doc: list[str], checks: list[dict], to_check: list[str], meds, results, ai_used: bool,
                      left_out: str = 'Unclear to the AI, so left out of the plan') -> None:
    """The end of every care plan, all of it MedUI's: targets, results, medicines, prevention, review, agreement."""
    target_lines, pv = pages.part_value(rec, 'targets') or [], rec.protocol_version
    when = pages._local(rec.affirmed_at, '%-d %B %Y')
    who = (rec.affirmed_by.display_name or rec.affirmed_by.username) if rec.affirmed_by else 'your doctor'
    latest = _latest_for_targets(rec.patient_id, target_lines) if results is not None else {}
    if target_lines:
        rows = []
        for t in target_lines:
            row = [t['measure'], t['value'] + (' (to discuss at this visit)' if t.get('status') == 'discuss' else '')]
            if results is not None:
                r = latest.get(t['measure_id'])
                row += [r['value'], r['date']] if r else ['', '']
            rows.append(row)
        doc.append('### Your targets' + (' and latest results' if results is not None else '') + '\n\n'
                   + _table(['Measure', 'Your target'] + (['Latest result', 'Date'] if results is not None else []), rows))
        settled = [t for t in target_lines if t.get('status') != 'discuss']
        if settled:
            whom = {'carer': 'your carer', 'both': 'you and your carer'}.get(rec.basis, 'you')
            # The plan says "mutually agreed" only if that is what the doctor affirmed.
            everything, agreed = len(settled) == len(target_lines), 'mutually agreed' in (rec.statement or '')
            start = ('These mutually agreed targets were' if agreed else 'These targets were') if everything else \
                    ('The other targets are mutually agreed, and were' if agreed else 'The other targets were')
            doc.append(f'{start} affirmed by {who} on {when}, based on our previous discussions with {whom}.')
    if results is None:
        doc.append('### Your recent results\n\nCould not be read from the record when this plan was written.')
    # A result with no target keeps the laboratory's range and flag; beside a target they would compete with it.
    others = [r for r in results or [] if r['key'] not in {v['key'] for v in latest.values()}]
    if others:
        doc.append('### Other recent results\n\n' + _table(['Test', 'Result', 'Date', 'Laboratory range', 'Laboratory flag'],
                   [[r['name'], r['value'], r['date'], r['range'], r['flag']] for r in others]))
    if meds is None:
        doc.append('### Your medicines\n\nCould not be read from the record when this plan was written.')
    elif meds:
        told = any(m.get('does') or m.get('know') for m in meds)      # the practice's medicine information (ADR-241)
        doc.append('### Your medicines\n\n' + _table(['Medicine', 'Directions'] + (['What it does', 'Good to know'] if told else []),
                   [[m['name'], m['dose']] + ([m['does'], m['know']] if told else []) for m in meds])
                   + '\n\nAsk your doctor or pharmacist about food, timing and missed doses.')
    prevention = pages.part_value(rec, 'prevention') or []
    vaccines = any(p.get('kind') == 'vaccine' for p in prevention)
    if prevention:
        doc.append('### Vaccines and screening to talk about\n\n' + _join(p['label'] for p in prevention))
    interval = pages.part_value(rec, 'review') or '3 months'
    due = review_due(interval, rec.affirmed_at.date())
    doc.append(f'### Next review\n\nIn {interval}' + (f", after {due.strftime('%d/%m/%Y')}" if due else '') + '. Sooner if things change.')
    doc.append(CLOSING)
    doc.append('---\n\n*Clinical content: ' + who + (f' and practice protocol v{pv.version}' if pv else '')
               + ('. Vaccines: ' + SCHEDULE if vaccines else '')
               + ('. AI was used to word what we agreed.*' if ai_used else '.*'))
    for s in to_check:
        checks.append({'key': 'gp_to_check', 'label': left_out, 'ok': False, 'details': [s]})
    if results is None or meds is None:
        checks.append({'key': 'record', 'label': 'Results and medicines read from the record', 'ok': False,
                       'details': ['Best Practice could not be read. Run again before using this plan.']})


# ── The letter with the practice's own sentences in it (ADR-240) ──────────────

LETTER = (('opening', 'What this plan is for'), ('health', 'Looking after your health'),
          ('you', 'What you will do'), ('team', 'What we will do'))
_MARK = re.compile(r'\[\s*(S\d+)\s*\]')


def parse_letter(raw: str) -> dict | None:
    """The AI's letter: a list of sentences for each heading in LETTER. None if unreadable."""
    t = (raw or '').strip()
    start, end = t.find('{'), t.rfind('}')
    try:
        o = json.loads(t[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        return None
    if not isinstance(o, dict) or not any(k in o for k, _ in LETTER):
        return None
    def as_list(v):      # a reference on its own without its brackets is still a reference
        return [re.sub(r'^\W*(S\d+)\W*$', r'[\1]', i) for i in _list([v] if isinstance(v, str) else v)]
    return {k: as_list(o.get(k)) for k in [k for k, _ in LETTER] + ['gp_to_check']}


def place(letter: dict, sentences: list[dict]) -> tuple[dict, list[str]]:
    """The letter with each [S1] marker replaced by the doctor's chosen sentence, word for word, and what had
    to be put right: a sentence the AI left out is added under "Looking after your health"."""
    text = {s['ref']: s['label'] for s in sentences}
    used, notes = set(), []

    def one(m):
        ref = m.group(1)
        if ref not in text:
            notes.append(f'The AI placed a sentence that does not exist ({ref}): taken out.')
            return ''
        if ref in used:
            notes.append(f'The AI placed this twice, printed once: "{text[ref]}"')
            return ''
        used.add(ref)
        return f'\x00{ref}\x00'

    out = {}
    for k, _title in LETTER:
        lines = []
        for line in letter[k]:
            line = _MARK.sub(one, line)
            # Stray punctuation beside a marker goes: the sentence has its own.
            line = re.sub(r'\x00(S\d+)\x00\s*[.;,]', '\x00\\1\x00', line)
            line = re.sub(r'\x00(S\d+)\x00', lambda m: f' {text[m.group(1)]} ', line)
            line = re.sub(r'\s+([.,;])', r'\1', ' '.join(line.split()))
            if line.strip(' .,;'):
                lines.append(line)
        out[k] = lines
    for s in sentences:
        if s['ref'] not in used:
            out['health'].append(s['label'])
            notes.append(f'The AI left this out, so MedUI added it: "{s["label"]}"')
    return out, notes


def _restated(lines: list[tuple[str, str]], sentences: list[dict]) -> list[str]:
    """AI sentences that seem to say a chosen sentence again: most of their longer words are in it."""
    stems = lambda t: {w[:5] for w in re.findall(r'[a-z]{4,}', t.lower())}      # noqa: E731
    out = []
    for where, line in lines:
        for part in re.split(r'(?<=[.!?])\s+', line):
            mine = stems(part)
            if len(mine) >= 4 and any(len(mine & stems(s['label'])) >= 0.7 * len(mine) for s in sentences):
                out.append(f'{where}: "{part.strip()}"')
    return out


def gpccmp_letter(rec, raw: str) -> tuple[str, list[dict]]:
    """A warm letter by the AI round the practice's finished sentences, then MedUI's tables."""
    letter = parse_letter(raw)
    if letter is None:
        raise ValueError('The AI reply could not be read as a plan. Your decisions are saved: press Run again.')
    sentences = pages.part_value(rec, 'phrases') or []
    meds, results, pv = _medicines(rec.patient_id), _results(rec.patient_id), rec.protocol_version
    meds = medicine_info.describe(meds) if meds else meds
    written = [(title, _MARK.sub('', s).strip(' .')) for k, title in LETTER for s in letter[k]]
    written = [(w, s) for w, s in written if s]
    placed, notes = place(letter, sentences)
    checks = [{'key': 'sentences', 'label': 'Your chosen sentences, each once and word for word', 'ok': not notes, 'details': notes}]
    again = _restated(written, sentences)
    checks.append({'key': 'restated', 'label': 'No chosen sentence said again in other words', 'ok': not again, 'details': again})
    begins = {'you': r'(you (will|might|may|can|agreed)\b)', 'team': r'(we (will|might|may|can)\b)'}
    odd = [f'{title}: "{s}"' for k, title in LETTER if k in begins for s in letter[k]
           if _MARK.sub('', s).strip(' .') and not re.match(begins[k], _MARK.sub('', s).strip(), re.I)]
    checks.append({'key': 'lists', 'label': 'Only things to do in the lists of what you and we will do', 'ok': not odd, 'details': odd})
    checks += sentence_checks(written, letter['gp_to_check'], [s for m in (pv.modules if pv else []) for s in m.services or []],
                              pages.ai_text(rec), [m['name'] for m in meds or []])
    doc = []
    for k, title in LETTER:
        if placed[k]:
            doc.append(('## ' if not doc else '### ') + title + '\n\n' + (_join(placed[k]) if k in ('you', 'team') else '\n\n'.join(placed[k])))
    _facts_and_review(rec, doc, checks, letter['gp_to_check'], meds, results, True,
                      left_out='Left out of the plan for you to decide: a note about the patient, or unclear')
    return '\n\n'.join(doc), checks


LAYOUTS = {'gpccmp_plan': gpccmp_plan, 'gpccmp_letter': gpccmp_letter}
