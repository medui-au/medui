"""Why a target is offered or stands (ADR-283): the practice protocol's rule in full, what was found in
this patient's record, the guideline cited (or that none is) and any calculation. For the doctor to
read and check beside each target. Nothing here chooses a target or says whether one is met, and none
of it is sent to the AI."""
from flask import current_app

from app.models.protocol import TargetBasis
from app.services import protocol_service as protocols
from app.services.patient_target_service import FLAG_LABELS


def record_text(rule, flags: dict) -> str:
    """What the record holds now of the things the rule names. Something BP gave no answer for is said to
    be not known, never "not found"."""
    rule, flags = rule or {}, flags or {}
    wanted, excluded = [*rule.get('any', []), *rule.get('all', [])], rule.get('none', [])
    words = lambda names: protocols.flag_words(names, FLAG_LABELS, flags)          # noqa: E731
    parts = []
    if wanted:
        found = [f for f in wanted if flags.get(f)]
        known = any(f in flags for f in wanted)
        parts += [f'found: {words(found)}'] if found else ['none of these found'] if known else []
        missing = [f for f in rule.get('all', []) if f in flags and not flags[f]]
        parts += [f'not found: {words(missing)}'] if found and missing else []
    if excluded:
        found = [f for f in excluded if flags.get(f)]
        if found:
            parts.append(f'found, so the rule leaves this patient out: {words(found)}')
        elif any(f in flags for f in excluded):
            parts.append('none of what it excludes found')
    unknown = [f for f in [*wanted, *excluded] if f not in flags]
    parts += [f'not known: {words(unknown)}'] if unknown else []
    return '; '.join(parts)


def heights(patient_id: int, figs: dict) -> dict:
    """The height behind the weight at BMI 25, read only when a target holds that weight."""
    if 'weight_bmi25' not in figs:
        return {}
    from app.services import careplan_service
    try:
        row = careplan_service.fetch_values(patient_id, ['height'])[0]
    except Exception as e:  # BPSDB boundary: the working is left out, the target still shows
        current_app.logger.warning('target why: height unavailable: %s', type(e).__name__)
        return {}
    return row if row.get('value') not in (None, '') else {}


def working(option, figs: dict, height: dict) -> str:
    """The sum behind a figure MedUI filled in, e.g. the weight at a BMI of 25."""
    keys = protocols.placeholders(option.label)
    if not keys:
        return ''
    if any(figs.get(k) in (None, '') for k in keys):
        return 'needs a measurement this patient has no record of'
    if keys != ['weight_bmi25'] or not height:
        return 'filled in from the measurements in the record'
    h, on = height['value'], f", recorded {height['date']}" if height.get('date') else ''
    if f'{25 * float(h) ** 2:.0f}' == str(figs['weight_bmi25']):
        return f"25 × {h} m × {h} m = {figs['weight_bmi25']} kg; height {h} m{on}"
    return f"25 × height × height, to the nearest kg (height about {h} m{on})"      # the height shown is itself rounded


def sources(option) -> list[dict]:
    return [{'title': c.guideline.title, 'edition': c.guideline.edition or '', 'section': c.section_ref or '', 'quote': c.quote or '',
             'url': c.guideline.url or '', 'superseded': bool(c.guideline.superseded_by_id)} for c in option.citations]


def _option(option, version, flags, figs, height) -> dict:
    rule = option.default_rule
    return {'from': f'Practice protocol v{version.version}' if version else 'Practice protocol',
            'group': option.patient_group or '', 'rule': protocols.rule_text(rule), 'record': record_text(rule, flags),
            'working': working(option, figs, height), 'note': option.rationale or '', 'sources': sources(option),
            'uncited': not option.citations and not option.gp_sets}


def _name(user) -> str:
    return (user.display_name or user.username) if user else 'not recorded'


def _day(dt) -> str:
    return current_app.jinja_env.filters['localdt'](dt, '%d/%m/%Y') if dt else 'date not recorded'


def practice_step(version) -> str:
    return f'Practice: protocol v{version.version} approved by {_name(version.approved_by)}, {_day(version.approved_at)}' if version else ''


def doctor_step(own, whose='You') -> str:
    if own is None:
        return ''
    what = "affirmed the practice's target" if own.affirms else f"chose {own.value_text} in place of the practice's {own.practice_label}"
    return f'Doctor: {whose} {what} for all patients it fits, {_day(own.set_at)}'


def for_row(options, cands, cur, version, flags: dict, figs: dict, height: dict) -> list[dict]:
    """One entry per choice in a row's list, keyed as the list is ('cur', 'o12', 'd3', 'ind').
    offered: the record leads to it, so it is shown while the doctor has yet to choose."""
    offered = {c['choice'] for c in cands}
    out = []
    if cur:
        opt = cur.option
        entry = _option(opt, cur.protocol_version, flags, figs, height) if opt else {'from': ''}
        if opt and protocols.placeholders(opt.label) and protocols.fill(opt.label, figs) != cur.value_text:
            entry['working'] = 'worked out from the measurement recorded when it was set'
        if version and cur.protocol_version and opt and cur.protocol_version_id != version.id:
            entry['from'] += f', when it was set (v{version.version} is in use now)'
        how = {TargetBasis.individual: 'set individually'}.get(cur.basis, 'affirmed' if cur.doctor_target else 'chosen')
        entry['chain'] = [s for s in (practice_step(cur.protocol_version) if cur.basis != TargetBasis.individual else '',
                                      doctor_step(cur.doctor_target, _name(cur.set_by)),
                                      f'This patient: {how} by {_name(cur.set_by)}, {_day(cur.set_at)}') if s]
        entry['how'] = {TargetBasis.individual: 'Set for this patient by the doctor, not by a practice rule.',
                        TargetBasis.doctor_default: "A doctor's own default, not the practice's target.",
                        TargetBasis.default: "The practice's target for what was recorded, chosen by the doctor.",
                        TargetBasis.option: 'Chosen by the doctor from the practice protocol.'}.get(cur.basis, '')
        out.append({**entry, 'choice': 'cur', 'reason': cur.reason or '', 'offered': False})
    for c in cands:
        if c['own']:
            out.append({**_option(c['option'], version, flags, figs, height), 'choice': c['choice'], 'offered': True,
                        'how': f"Your own default, in place of the practice's {protocols.shown(c['option'].label, figs)}. The rule and any source below are for the practice's.",
                        'reason': c['own'].reason})
    standing = {c['choice']: c['standing'] for c in cands}
    out += [{**_option(o, version, flags, figs, height), 'choice': f'o{o.id}', 'offered': f'o{o.id}' in offered} for o in options]
    for w in out:
        if w['choice'] != 'cur':
            w['chain'] = [s for s in (practice_step(version), doctor_step(standing.get(w['choice'])),
                                      'This patient: yours to confirm or change on this page') if s]
    out.append({'choice': 'ind', 'offered': False, 'from': '', 'chain': ['This patient: your own target, confirmed with this page'], 'how': 'Your own target for this patient: no practice rule or guideline is given for it.'})
    return out
