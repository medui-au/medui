"""Blocks a doctor can add to a finished care plan on the output page (ADR-245).

Each is made from the record by MedUI when asked for; no AI is called. A block is a heading and small-print
paragraphs (<p><small>), which every way out of the page (print, PDF, rich text, text) knows.
To add one: a function (patient_id) -> html, and its line in INSERTS.
"""
from datetime import date
from html import escape

_SIDE = {1: 'left', 2: 'right', 3: 'both sides'}


class InsertError(Exception):
    """The block couldn't be made; the message is for the doctor."""


def _esc(v) -> str:
    return escape(' '.join(str(v or '').split()), quote=False)


def _line(label: str, items: list[str]) -> str:
    """One category as flowing text. items: HTML."""
    return f'<p><small><strong>{label}:</strong> {"; ".join(items)}</small></p>'


def history_items(rows: list[dict]) -> tuple[list[str], list[str]]:
    """(current, past) items as 'Name, left (2015): <em>notes</em>', in the order given. An item recorded more
    than once is one item with all its years and notes; it is current if any of its entries is."""
    found: dict[tuple, dict] = {}
    for r in rows:
        name, note = _esc(r.get('ItemText')), _esc(r.get('Details')).rstrip(' .;')
        if not name:
            continue
        side = _SIDE.get(r.get('LocationCode'), '')
        item = found.setdefault((name.lower(), side), {'name': name, 'side': side, 'years': [], 'notes': [], 'current': False, 'sure': False})
        if r.get('ItemYear') and r['ItemYear'] not in item['years']:
            item['years'].append(r['ItemYear'])
        if note and note not in item['notes']:
            item['notes'].append(note)
        item['current'] |= r.get('StatusCode') != 2
        item['sure'] |= not r.get('Provisional')
    current, past = [], []
    for i in found.values():
        about = ([] if i['sure'] else ['provisional']) + [str(y) for y in sorted(i['years'])]
        text = i['name'] + (f", {i['side']}" if i['side'] else '') + (f" ({', '.join(about)})" if about else '')
        (current if i['current'] else past).append(text + (f": <em>{' / '.join(i['notes'])}</em>" if i['notes'] else ''))
    return current, past


def social_items(row: dict | None) -> list[str]:
    """Smoking, alcohol, marital status and occupation, as recorded. What isn't recorded is left out."""
    from app.services.decision_layouts import _drinks
    row = {k: _esc(v) for k, v in (row or {}).items()}
    drinks = row.get('ALCOHOLPERWEEK', '')
    amount = {'No Data': '', 'Non Drinker': 'none'}.get(drinks, _drinks(drinks))
    alcohol = [x for x in (amount, row.get('ALCOHOLTEXT')) if x]
    return [x for x in (row.get('SMOKING'), f"Alcohol: {', '.join(alcohol)}" if alcohol else '',
                        row.get('MaritalStatus'), f"Occupation: {row['Occupation']}" if row.get('Occupation') else '') if x]


def family_items(rows: list[dict], overview: dict | None) -> list[str]:
    """The parents' causes of death, each relative's conditions together, and the general comment."""
    o = {str(k).upper(): v for k, v in (overview or {}).items()}
    out = ['Adopted'] if o.get('ADOPTED') == 1 else []
    for who, key in (('Mother', 'MAT'), ('Father', 'PAT')):
        if o.get(f'{key}ALIVE') == 2:
            age, cause = o.get(f'{key}AGEATDEATH'), _esc(o.get(f'{key}CAUSEOFDEATH'))
            out.append(f'{who} died' + (f' aged {age}' if age else '') + (f' of {cause}' if cause else ''))
    relatives: dict[str, list[str]] = {}
    for r in rows:
        condition, comment = _esc(r.get('Condition')), _esc(r.get('Comment'))
        text = condition + (f' ({comment})' if condition and comment else comment)
        if text and text not in relatives.setdefault(_esc(r.get('Relation')), []):
            relatives[_esc(r.get('Relation'))].append(text)
    out += [f"{who or 'Relative'}: {', '.join(what)}" for who, what in relatives.items() if what]
    return out + ([_esc(o['FHCOMMENT'])] if _esc(o.get('FHCOMMENT')) else [])


# The Disease Profile's badges in words a patient can read. Diabetes and CKD are worded below.
_ALERTS = (('isIHD', 'Ischaemic heart disease'), ('isHT', 'High blood pressure'), ('isAF', 'Atrial fibrillation'),
           ('isCVA', 'Stroke or TIA'), ('isVasculopathy', 'Vascular disease'), ('isCovid19', 'COVID-19'),
           ('isPacemaker', 'Pacemaker'), ('isFH', 'Familial hypercholesterolaemia'),
           ('isRevascularisation', 'Bypass, stent or similar procedure'))


def alert_items(profile: dict) -> tuple[list[str], list[str]]:
    """(recorded, from results): the Disease Profile's badges. The second are results that meet its rules where
    the condition isn't coded. They are given as results: meeting a rule isn't a diagnosis."""
    def seen(r, value):
        return f"{_esc(r.get(value))} ({r['date']:%b %Y})"
    recorded, results = [], []
    if profile.get('isDiabetes'):
        kind = ' type 1' if profile.get('isIDDM') else ' type 2' if profile.get('isNIDDM') else ''
        a1c = profile.get('hba1c_latest')
        recorded.append(f'Diabetes{kind}' + (f", latest HbA1c {seen(a1c, 'pct')}" if a1c else ''))
    if profile.get('isCKDRecorded'):
        stage, egfr = str(profile.get('CKDRecordedStage') or '').upper(), profile.get('egfr_latest')
        recorded.append('Chronic kidney disease' + (f" stage {_esc(stage.split('STAGE')[-1])}" if 'STAGE' in stage else '')
                        + (f", latest eGFR {seen(egfr, 'value')}" if egfr else ''))
    recorded += [label for key, label in _ALERTS if profile.get(key) == 1]
    scope = profile.get('colonoscopy_badge')
    if scope and not scope['lapsed']:
        recorded.append(scope['label'])
    egfr, a1c = profile.get('egfr_badge') or {}, profile.get('hba1c_badge') or {}
    if egfr.get('state') == 'met':
        results.append(f"eGFR {seen(egfr['latest'], 'value')}, kidney disease not recorded")
    if a1c.get('state') == 'met':
        results.append('HbA1c ' + ', '.join(seen(r, 'pct') for r in a1c['results']) + ', diabetes not recorded')
    try:
        if float(profile.get('BMI') or 0) > 30:
            results.append(f"BMI {_esc(profile['BMI'])}")
    except ValueError:
        pass
    return recorded, results


def vitals_items(demo: dict | None) -> list[str]:
    """The side column's Wt and Vitals lines as one: weight, height and BMI, then blood pressure and eGFR."""
    d = {k: _esc(v) for k, v in (demo or {}).items()}

    def seen(key):
        try:
            return f" ({date.fromisoformat(d.get(key, '')[:10]):%b %Y})"
        except ValueError:
            return ''
    out = []
    if d.get('WEIGHTVALUE'):
        try:
            out.append(f"weight {round(float(d['WEIGHTVALUE']), 1):g} kg{seen('WEIGHT_DATE')}")
        except ValueError:
            out.append(f"weight {d['WEIGHTVALUE']} kg{seen('WEIGHT_DATE')}")
    if d.get('HEIGHTVALUE'):
        out.append(f"height {d['HEIGHTVALUE']} m" + ('' if out else seen('HEIGHT_DATE')))
    if d.get('BMI'):
        out.append(f"BMI {d['BMI']}" + (f" {d['WEIGHT_EXCESS']}" if d.get('WEIGHT_EXCESS') else ''))
    if d.get('SYSTOLICBP'):
        out.append(f"blood pressure {d['SYSTOLICBP']}/{d.get('DIASTOLICBP', '')}{seen('SYSTOLICBP_DATE')}")
    if d.get('LAST_eGFR'):
        value = d['LAST_eGFR'].replace('^', '')      # some laboratories send '>^90'
        out.append(f"eGFR {value}{seen('LAST_eGFR_DATE')}")
    return out


def medical_history(patient_id: int) -> str:
    """The patient's medical history as recorded in Best Practice, one flowing paragraph for each category."""
    from app.services.careplan_service import _bp_section, contact_line
    from app.services.clinical_service import ClinicalService
    current, past = history_items(_bp_section(patient_id, 'patient_history_brief'))
    reactions = []
    for r in _bp_section(patient_id, 'patient_allergies'):
        name, what = _esc(r.get('ItemName')), _esc(r.get('Reaction'))
        if name:
            reactions.append(name + (f' ({what})' if what else ''))
    contact = contact_line(_bp_section(patient_id, 'patient_careplan_contact'))      # 'Next of kin: name, phones'
    label, _, who = contact.partition(': ')
    overview = _bp_section(patient_id, 'patient_fhoverview')
    family = family_items(_bp_section(patient_id, 'patient_family_brief'), overview[0] if overview else None)
    social = social_items((_bp_section(patient_id, 'patient_social_history') or [None])[0])
    # Both results rules, whatever the user shows on the patient's page: the doctor asked for them here.
    profile = ClinicalService.get_disease_profile(patient_id, show_hba1c_rule=True, show_egfr_rule=True)
    if 'BMI' not in profile or not (profile.get('isCKDRecorded') or 'egfr_badge' in profile):
        raise RuntimeError('disease profile incomplete')      # it hides a failed query, which would read as "no alert"
    if (profile.get('colonoscopy') or {}).get('status') == 'unknown':
        raise RuntimeError('colonoscopy reminders unavailable')
    recorded, results = alert_items(profile)
    vitals = vitals_items(ClinicalService.get_patient_demographics(patient_id))
    none = ['none recorded']
    return ('<h3>Your medical history in brief</h3>' + _line(label or 'Emergency contact', [_esc(who)] if who else none)
            + (_line('Chart alerts', recorded + results) if recorded or results else '')
            + (_line('Vitals', vitals) if vitals else '')
            + _line('Current conditions', current or none) + (_line('Past conditions', past) if past else '')
            + _line('Allergies and reactions', list(dict.fromkeys(reactions)) or none)
            + _line('Social history', social or none) + _line('Family history', family or none))


INSERTS = {'history': ('Medical history (small print)', medical_history)}


def choices() -> list[tuple[str, str]]:
    return [(k, label) for k, (label, _) in INSERTS.items()]


def make(kind: str, patient_id: int) -> str:
    from flask import current_app
    if kind not in INSERTS:
        raise InsertError('That is not something MedUI can add.')
    try:
        return INSERTS[kind][1](patient_id)
    except Exception as e:      # BPSDB boundary
        current_app.logger.warning('plan insert %s unavailable: %s', kind, type(e).__name__)
        raise InsertError('Best Practice could not be read, so nothing was added.')
