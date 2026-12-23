"""Patient targets (ADR-172): each patient's current target per measure, set by their GP.

The practice protocol (ADR-171) supplies the options and a preselect rule over coded conditions.
The GP confirms the preselected option, chooses another, or sets an individual value; nothing is
stored until they confirm. Rows are append-only: a change closes the current row and adds a new one.
MedUI never sets a target itself and never says whether one is met.
"""
from datetime import datetime, timezone

from flask import current_app

from app.extensions import db
from app.models.protocol import (MeasureScope, PatientTarget, ProtocolMeasure, ProtocolOption,
                                 TargetBasis)
from app.services import colonoscopy, screening_register
from app.services import protocol_service as protocols

# Disease Profile flag → how a GP reads it in "why preselected".
FLAG_LABELS = {
    'isDiabetes': 'diabetes', 'isIDDM': 'type 1 diabetes', 'isNIDDM': 'type 2 diabetes', 'isIHD': 'IHD',
    'isHT': 'hypertension', 'isAF': 'atrial fibrillation', 'isCVA': 'stroke/TIA', 'isVasculopathy': 'vasculopathy',
    'isColonCaPolyps': 'colon cancer or polyps', 'isFHCaColon': 'family history of colon cancer',
    'isHypercholesterolaemia': 'hypercholesterolaemia', 'isCardiomyopathy': 'cardiomyopathy',
    'isCovid19': 'COVID-19', 'isPacemaker': 'pacemaker', 'isCKDRecorded': 'CKD',
    'isFH': 'familial hypercholesterolaemia', 'isRevascularisation': 'revascularisation',
    **protocols.MEASURED_FLAGS,
}

SET_LEVEL = 5      # doctors set and change targets
VIEW_LEVEL = 3     # nurses see them


class TargetError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc)


def can_view(user) -> bool:
    return bool(user.is_authenticated and user.has_level(VIEW_LEVEL))


def can_set(user) -> bool:
    return bool(user.is_authenticated and user.has_level(SET_LEVEL))


def current_targets(patient_id: int) -> dict[int, PatientTarget]:
    rows = PatientTarget.query.filter_by(patient_id=patient_id, superseded_at=None).all()
    return {t.measure_id: t for t in rows}


def history(patient_id: int) -> dict[int, list[PatientTarget]]:
    """Every target ever set for this patient, newest first, by measure."""
    out: dict[int, list] = {}
    for t in (PatientTarget.query.filter_by(patient_id=patient_id)
              .order_by(PatientTarget.set_at.desc(), PatientTarget.id.desc()).all()):
        out.setdefault(t.measure_id, []).append(t)
    return out


def why_text(option, flags: dict, version) -> str:
    """'Practice protocol v1: IHD, diabetes coded', or the fallback wording."""
    if option is None:
        return ''
    rule = option.default_rule or {}
    found = protocols.matching_flags(rule, flags)
    vtag = f'Practice protocol v{version.version}' if version else 'Practice protocol'
    if found:
        return f'{vtag}: {protocols.flag_words(found, FLAG_LABELS)}'
    if rule.get('always'):
        return f'{vtag}: the default for everyone else'
    return vtag


def one_per_label(options: list, default=None, current=None) -> list:
    """The options a GP chooses between, one per label (ADR-182). A wizard-built protocol has one row per
    patient group, so the same target can appear more than once; the GP sees it once, as the row that
    is preselected for this patient (or holds the current target), else the first by priority."""
    current_id = getattr(current, 'option_id', None)
    default_id = default.id if default else None
    chosen = {}
    for o in sorted(options, key=lambda o: (o.id != current_id, o.id != default_id, o.priority, o.id or 0)):
        chosen.setdefault(o.label.strip().lower(), o)
    picked = {o.id for o in chosen.values()}
    return [o for o in options if o.id in picked]


def build_rows(patient_id: int, flags: dict, latest: dict | None = None) -> dict:
    """What the targets screen shows.

    rows: one per measure that is relevant (a protocol option is preselected for these coded
    conditions) or already has a target. addable: the other active measures, for "Add a measure".
    latest: {token_key: fetch_values row} for the latest value beside each target."""
    version = protocols.live_version()
    by_measure = protocols.options_by_measure(version)
    current = current_targets(patient_id)
    hist = history(patient_id)
    latest = latest or {}
    rows, addable = [], []
    figs = figures(patient_id, [o for opts in by_measure.values() for o in opts])
    for m in protocols.measures():
        options = by_measure.get(m.id, [])
        default = protocols.default_option(options, flags) if m.scope == MeasureScope.protocol else None
        options = one_per_label(options, default, current.get(m.id))
        row = {
            'measure': m, 'options': options, 'default': default,
            'why': why_text(default, flags, version), 'current': current.get(m.id),
            'history': hist.get(m.id, [])[1:] if current.get(m.id) else hist.get(m.id, []),
            'latest': latest.get(m.token_key) if m.token_key else None,
            'shown': {o.id: protocols.shown(o.label, figs) for o in options},
        }
        (rows if (default or row['current']) else addable).append(row)
    return {'version': version, 'rows': rows, 'addable': addable}


def coded_flags(patient_id: int) -> dict:
    """The Disease Profile's coded flags, plus the measured ones (ADR-236); {} for what BP can't
    give (nothing is then preselected on its account)."""
    from app.services.clinical_service import ClinicalService
    try:
        profile = ClinicalService.get_disease_profile(patient_id) or {}
    except Exception as e:  # BPSDB boundary
        current_app.logger.error('patient targets: disease profile error: %s', type(e).__name__)
        profile = {}
    flags = {k: v for k, v in profile.items() if k in FLAG_LABELS and k not in protocols.MEASURED_FLAGS}
    flags.update(colonoscopy.flags(profile.get('colonoscopy')))
    flags.update(screening_register.flags(profile.get('screening_register')))
    flags.update(measured_flags(patient_id))
    return flags


def measured_flags(patient_id: int) -> dict:
    """isBMI25plus from the bmi token, adults only (a weight past the token's age limit doesn't count), isAge70plus
    from the age token, isNonDrinker from the alcohol token (ADR-248), isATSI as recorded (ADR-252). Recorded values only: none says
    anything is good or bad."""
    return {**_body_flags(patient_id), **_alcohol_flag(patient_id), **_atsi_flag(patient_id)}


def _alcohol_flag(patient_id: int) -> dict:
    """Read on its own, so that a failed read loses only this flag. Nothing recorded gives no flag."""
    from app.services import careplan_service
    try:
        v = careplan_service.fetch_values(patient_id, ['alcohol'])[0]
    except Exception as e:  # BPSDB boundary
        current_app.logger.warning('patient targets: alcohol status unavailable: %s', type(e).__name__)
        return {}
    return {'isNonDrinker': int(v['value'] == 'Non Drinker')} if v.get('status') == 'found' else {}


def _atsi_flag(patient_id: int) -> dict:
    """Nothing recorded gives no flag: it isn't the same as "neither"."""
    from app.services import careplan_service
    try:
        rows = careplan_service._bp_section(patient_id, 'patient_atsi')
    except Exception as e:  # BPSDB boundary
        current_app.logger.warning('patient targets: Aboriginal and Torres Strait Islander status unavailable: %s', type(e).__name__)
        return {}
    value = rows[0].get('IsATSI') if rows else None
    return {} if value is None else {'isATSI': int(value)}


def _body_flags(patient_id: int) -> dict:
    from app.services import careplan_service
    try:
        vals = {v['key']: v for v in careplan_service.fetch_values(patient_id, ['bmi', 'age'])}
    except Exception as e:  # BPSDB boundary
        current_app.logger.warning('patient targets: measurements unavailable: %s', type(e).__name__)
        return {}
    out = {}
    age = _number((vals.get('age') or {}).get('value'))
    if (vals.get('age') or {}).get('unit') != 'years':
        age = None                       # months or weeks: a baby
    if age is not None:
        out['isAge70plus'] = int(age >= 70)
    bmi = vals.get('bmi') or {}
    # The adult cut-off: a child's BMI is read against centiles, so the flag is for 18 and over only.
    if age is not None and age >= 18 and bmi.get('status') == 'found' and _number(bmi.get('value')) is not None:
        out['isBMI25plus'] = int(_number(bmi['value']) >= 25)
    return out


def _number(v) -> float | None:
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def coded_labels(flags: dict) -> list[str]:
    """The coded conditions that are set, for "Coded:" lines (measured flags left out)."""
    return [FLAG_LABELS[f] for f, v in flags.items() if v and f in FLAG_LABELS and f not in protocols.MEASURED_FLAGS]


def measured_labels(flags: dict) -> list[str]:
    return [FLAG_LABELS[f] for f, v in flags.items() if v and f in protocols.MEASURED_FLAGS]


def figures(patient_id: int, options) -> dict:
    """{token: value} for the tokens the options' labels hold (ADR-236); {} if there are none or BP
    can't be read (the label then shows "[not recorded]" and can't be confirmed)."""
    keys = sorted({k for o in options for k in protocols.placeholders(o.label)})
    if not keys:
        return {}
    from app.services import careplan_service
    try:
        return {v['key']: v['value'] for v in careplan_service.fetch_values(patient_id, keys)
                if v.get('status') in ('found', 'stale') and v.get('value') not in (None, '')}
    except Exception as e:  # BPSDB boundary
        current_app.logger.warning('patient targets: figures unavailable: %s', type(e).__name__)
        return {}


BASIS_WORDS = {
    TargetBasis.default: 'the practice protocol default, confirmed by the doctor',
    TargetBasis.option: 'another practice protocol option, chosen by the doctor',
    TargetBasis.individual: 'set individually for this patient by the doctor',
    TargetBasis.doctor_default: "the doctor's own default, confirmed by the doctor",
}

AI_NOTE = ("The targets this patient's doctor has set, from MedUI's patient targets page, one row per "
           "measure that applies to the patient. A row with a blank Target has not been set or approved "
           "by a doctor: do not suggest, assume or imply a target for it.")


def ai_block(patient_id: int) -> dict:
    """The 'patient_targets' data block (ADR-234): every measure that applies to this patient, with
    the target only where a doctor has set or confirmed one. The practice's preselected option is
    left out until then, and so are the doctor's name and free-text reason."""
    flags = coded_flags(patient_id)
    data = build_rows(patient_id, flags, latest_values(patient_id, protocols.measures()))
    version = data['version']
    rows = []
    for r in data['rows']:
        m, cur, last = r['measure'], r['current'], r['latest'] or {}
        latest = ''
        if last.get('value') not in (None, ''):
            latest = ' '.join(str(x) for x in (last.get('value'), last.get('unit')) if x)
            if last.get('date'):
                latest += f" on {last['date']}"
        rows.append({
            'Measure': m.label,
            'Unit': m.unit or '',
            'Target': cur.value_text if cur else '',
            'Status': 'set by the doctor' if cur else 'not set yet',
            'Set on': cur.set_at.strftime('%d %b %Y') if cur and cur.set_at else '',
            'How it was set': BASIS_WORDS.get(cur.basis, '') if cur else '',
            'Latest result': latest,
        })
    return {
        'Note': AI_NOTE,
        'Practice protocol': f'version {version.version}' if version else 'none in force',
        'Coded conditions': coded_labels(flags),
        'Measured': measured_labels({k: v for k, v in flags.items()    # the AI isn't told (ADR-252); demographics has it (ADR-262, 263)
                                     if k != 'isATSI' and k not in protocols.COLONOSCOPY_FLAGS | protocols.REGISTER_FLAGS}),
        'Targets': rows,
    }


def latest_values(patient_id: int, measures: list[ProtocolMeasure]) -> dict:
    """{token_key: latest value row} from Best Practice through the care-plan tokens (ADR-129).
    Empty if BP can't be read: the screen still works without them."""
    from app.models.careplan import CareplanResultToken
    by_key = {t.key: t for t in CareplanResultToken.query.filter_by(active=True).all()}
    # A link that no longer passes the check shows no value rather than the wrong test's.
    keys = [m.token_key for m in measures
            if m.token_key and protocols.link_status(m, by_key) in (protocols.LINK_OK, protocols.LINK_UNCHECKED)]
    if not keys:
        return {}
    from app.services import careplan_service
    try:
        return {v['key']: v for v in careplan_service.fetch_values(patient_id, keys)}
    except Exception as exc:  # BPSDB boundary: the values are shown for reference only
        current_app.logger.warning('patient targets: latest values unavailable: %s', type(exc).__name__)
        return {}


def confirm(patient_id: int, user, choices: list[dict], flags: dict, context: str = 'standalone',
            decision_record_id: int | None = None, commit: bool = True) -> list[PatientTarget]:
    """Store the GP's choices. Each choice: {measure_id, option_id | None, value_text, reason}.
    option_id None means an individual value; doctor_target_id, one of this doctor's own defaults.
    A choice that repeats the current target is skipped. All or nothing: one bad choice stores none.
    commit=False leaves the caller to commit (the Decisions page saves its record in the same
    transaction, ADR-224)."""
    if not can_set(user):
        raise TargetError('Only a doctor can set or change targets.')
    version = protocols.live_version()
    by_measure = protocols.options_by_measure(version)
    current = current_targets(patient_id)
    try:
        new_rows = _apply(patient_id, user, choices, flags, context, version, by_measure, current)
    except TargetError:
        db.session.rollback()
        raise
    for row in new_rows:
        row.decision_record_id = decision_record_id
    if commit:
        db.session.commit()
    return new_rows


def _apply(patient_id, user, choices, flags, context, version, by_measure, current) -> list[PatientTarget]:
    new_rows = []
    figs = figures(patient_id, [o for opts in by_measure.values() for o in opts])
    for c in choices:
        measure = db.session.get(ProtocolMeasure, int(c['measure_id']))
        if measure is None or not measure.active:
            raise TargetError('Unknown measure.')
        value = (c.get('value_text') or '').strip()
        reason = (c.get('reason') or '').strip() or None
        option = None
        if c.get('doctor_target_id'):
            from app.models.decisions import DoctorTarget
            own = db.session.get(DoctorTarget, int(c['doctor_target_id']))
            if own is None or own.user_id != user.id or own.measure_id != measure.id or own.superseded_at:
                raise TargetError(f'{measure.label}: that is no longer one of your defaults.')
            value, basis = own.value_text, TargetBasis.doctor_default
        elif c.get('option_id'):
            option = db.session.get(ProtocolOption, int(c['option_id']))
            if option is None or option not in by_measure.get(measure.id, []):
                raise TargetError(f'{measure.label}: that option is not in the protocol in use.')
            if option.gp_sets:
                if not value:
                    raise TargetError(f'{measure.label}: enter the target you are setting.')
                basis = TargetBasis.individual
            else:
                value = protocols.fill(option.label, figs) if protocols.placeholders(option.label) else option.label
                if value is None:
                    raise TargetError(f'{measure.label}: "{option.label}" needs a measurement this patient '
                                      'has no record of: set an individual target instead.')
                default = protocols.default_option(by_measure.get(measure.id, []), flags)
                basis = TargetBasis.default if default is not None and default.id == option.id else TargetBasis.option
        else:
            if not value:
                raise TargetError(f'{measure.label}: enter the individual target.')
            basis = TargetBasis.individual
        if len(value) > 300:
            raise TargetError(f'{measure.label}: the target is too long.')
        prev = current.get(measure.id)
        if prev and prev.value_text == value and prev.option_id == (option.id if option else None):
            continue
        row = PatientTarget(patient_id=patient_id, measure_id=measure.id, option_id=option.id if option else None,
                            value_text=value, basis=basis, reason=reason, set_by_id=user.id, set_at=_now(),
                            protocol_version_id=version.id if version else None, context=context)
        db.session.add(row)
        db.session.flush()
        if prev:
            prev.superseded_at = row.set_at
            prev.superseded_by_id = row.id
        new_rows.append(row)
    return new_rows
