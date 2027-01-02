"""Practice protocols (ADR-171): versions, rules and editing.

One approved version is live at a time. Changes are made in a draft version: a copy of the live
one (or the first, seeded). Approving a draft retires the version it replaces. Approved and retired
versions are never edited, so a patient's target can always be traced to the exact option and
wording that applied when it was set.

Rules are small JSON objects over the Disease Profile flags (condition_codes.FLAGS):
  {"any": [...]}  at least one flag set
  {"all": [...]}  every flag set
  {"none": [...]} no flag set
  {"always": true} always (a fallback default)
Parts combine with AND. An empty or missing rule never matches.
"""
import re
from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.extensions import db
from app.models.careplan import CareplanGuideline
from app.models.protocol import (MeasureScope, ProtocolMeasure, ProtocolModule, ProtocolOption,
                                 ProtocolOptionCitation, ProtocolPreventionRule, ProtocolStatus,
                                 ProtocolVersion)
from app.services.condition_codes import FLAGS

RULE_KEYS = ('any', 'all', 'none', 'always')

# Flags MedUI works out from measurements, social history and demographics, not coded conditions (ADR-236, 248, 252). Rules use them
# like the coded flags. A measurement that isn't recorded, or a weight past its token's age limit,
# leaves the flag off: nothing is then listed on its account.
MEASURED_FLAGS = {
    'isBMI25plus': 'BMI 25 or over',          # latest weight and adult height, as the bmi token; 18 and over
    'isAge70plus': 'aged 70 or over',
    'isNonDrinker': 'recorded as a non-drinker',    # alcohol status Nil with no drinks entered; not "nothing recorded"
    'isATSI': 'recorded as Aboriginal and/or Torres Strait Islander',    # nothing recorded leaves it off (ADR-252)
    'isColonoscopyProgram': 'on a colonoscopy program',    # an open reminder, due ahead or in the last year (ADR-262)
    'isColonoscopyReview': 'colonoscopy reminder to review',    # lapsed, or own cancer or polyps with no reminder (ADR-262)
    # The cancer screening register, as Best Practice last checked (ADR-263). Not checked leaves them off.
    'isNCSRBowelFollowUp': 'bowel screening follow up needed (register)',
    'isNCSRBowelOverdue': 'overdue for bowel screening (register)',
    'isNCSRCervicalFollowUp': 'cervical screening follow up needed (register)',
    'isNCSRCervicalOverdue': 'overdue for cervical screening (register)',
}

# A prevention line kept from patients with colon cancer or polyps coded (the home bowel test) is also kept from
# those on a colonoscopy program or with a reminder to review (ADR-262), or whose bowel screening needs follow up,
# such as a positive FOBT (ADR-263), in every protocol, already approved or not.
COLON_FLAG = 'isColonCaPolyps'
COLONOSCOPY_FLAGS = frozenset({'isColonoscopyProgram', 'isColonoscopyReview'})
REGISTER_FLAGS = frozenset(f for f in MEASURED_FLAGS if f.startswith('isNCSR'))
NO_HOME_TEST_FLAGS = COLONOSCOPY_FLAGS | {'isNCSRBowelFollowUp'}

# A target label may hold a result token in braces, e.g. "{weight_bmi25} kg or less" (ADR-236):
# MedUI fills in the patient's value when the GP confirms it, and stores the filled-in text.
PLACEHOLDER = re.compile(r'\{([a-z0-9_]+)\}')


def placeholders(text) -> list[str]:
    return PLACEHOLDER.findall(text or '')


def fill(text: str, values: dict) -> str | None:
    """The label with each {token} replaced by the patient's value; None if one has no value."""
    missing = [k for k in placeholders(text) if values.get(k) in (None, '')]
    if missing:
        return None
    return PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), text or '')


def shown(text: str, values: dict) -> str:
    """The label as a GP sees it for this patient: filled in, or "[not recorded]" where a value is missing."""
    return PLACEHOLDER.sub(lambda m: str(values.get(m.group(1)) or '[not recorded]'), text or '')


def label_fits(label: str, value_text: str) -> bool:
    """Is a stored target this label, filled in for some patient? (Plain labels: the same text.)"""
    if not placeholders(label):
        return label == value_text
    pattern = ''.join(r'.+?' if i % 2 else re.escape(part)
                      for i, part in enumerate(PLACEHOLDER.split(label)))
    return re.fullmatch(pattern, value_text or '') is not None


class ProtocolError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc)


# ── Rules ─────────────────────────────────────────────────────────────────────

def validate_rule(rule) -> dict | None:
    """The rule, checked: known keys and known flags only. None stays None."""
    if rule in (None, '', {}):
        return None
    if not isinstance(rule, dict):
        raise ProtocolError('A rule must be an object such as {"any": ["isDiabetes"]}.')
    unknown = set(rule) - set(RULE_KEYS)
    if unknown:
        raise ProtocolError(f'Unknown rule part: {", ".join(sorted(unknown))}.')
    for part in ('any', 'all', 'none'):
        flags = rule.get(part)
        if flags is None:
            continue
        if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
            raise ProtocolError(f'"{part}" must be a list of flags.')
        bad = [f for f in flags if f not in FLAGS and f not in MEASURED_FLAGS]
        if bad:
            raise ProtocolError(f'Unknown flag: {", ".join(bad)}. Known: {", ".join(flag_labels())}.')
    if 'always' in rule and rule['always'] is not True:
        raise ProtocolError('"always" can only be true.')
    return rule


# A flag's value where only an inactive history item sets it (ADR-287): true for the targets and the prevention
# lines, and said to be inactive wherever the reason is shown.
INACTIVE = 'inactive'


def active_only(flags: dict) -> dict:
    """The flags without those set only by an inactive item: what a care plan's conditions start from."""
    return {k: 0 if v == INACTIVE else v for k, v in (flags or {}).items()}


def rule_matches(rule, flags: dict) -> bool:
    """Does the rule hold for these Disease Profile flags ({flag: 0|1})?"""
    if not rule:
        return False
    on = {k for k, v in (flags or {}).items() if v}
    checks = []
    if rule.get('always'):
        checks.append(True)
    if 'any' in rule:
        checks.append(bool(on & set(rule['any'])))
    if 'all' in rule:
        checks.append(set(rule['all']) <= on)
    if 'none' in rule:
        checks.append(not (on & set(rule['none'])))
    return bool(checks) and all(checks)


def matching_flags(rule, flags: dict) -> list[str]:
    """The set flags that made an any/all rule match, for the "why" line."""
    if not rule:
        return []
    on = {k for k, v in (flags or {}).items() if v}
    wanted = set(rule.get('any', [])) | set(rule.get('all', []))
    return sorted(on & wanted)


def matching_options(options: list, flags: dict) -> list:
    """Every option whose rule matches the record, in the protocol's order; those for "everyone else" only
    where nothing specific does. MedUI lists them and picks none (ADR-284)."""
    matched = [o for o in options if rule_matches(o.default_rule, flags)]
    specific = [o for o in matched if not (o.default_rule or {}).get('always')]
    return sorted(specific or matched, key=lambda o: (o.priority, o.id or 0))


def is_information(option) -> bool:
    """A label MedUI would have to work out for the patient ("{weight_bmi25} kg or less"): shown beside the
    measure as information, never offered as a target (ADR-284)."""
    return bool(placeholders(option.label))


# ── Versions ──────────────────────────────────────────────────────────────────

def live_version() -> ProtocolVersion | None:
    return ProtocolVersion.query.filter_by(status=ProtocolStatus.approved).first()


def draft_version() -> ProtocolVersion | None:
    return ProtocolVersion.query.filter_by(status=ProtocolStatus.draft).first()


def all_versions() -> list[ProtocolVersion]:
    return ProtocolVersion.query.order_by(ProtocolVersion.version.desc()).all()


def _next_number() -> int:
    top = db.session.query(db.func.max(ProtocolVersion.version)).scalar()
    return (top or 0) + 1


def start_draft(user, note: str = '') -> ProtocolVersion:
    """A new draft, copied from the live version (or empty if there is none)."""
    if draft_version():
        raise ProtocolError('There is already a draft version. Approve or discard it first.')
    live = live_version()
    draft = ProtocolVersion(version=_next_number(), status=ProtocolStatus.draft, change_note=note or None,
                            copied_from_id=live.id if live else None, created_by_id=user.id)
    db.session.add(draft)
    db.session.flush()
    if live:
        _copy_children(live, draft)
    db.session.commit()
    return draft


def _copy_children(src: ProtocolVersion, dst: ProtocolVersion) -> None:
    for o in src.options:
        new = ProtocolOption(version_id=dst.id, measure_id=o.measure_id, code=o.code, label=o.label,
                             plan_wording=o.plan_wording, patient_group=o.patient_group,
                             default_rule=o.default_rule, priority=o.priority, gp_sets=o.gp_sets,
                             rationale=o.rationale)
        db.session.add(new)
        db.session.flush()
        for c in o.citations:
            db.session.add(ProtocolOptionCitation(option_id=new.id, guideline_id=c.guideline_id,
                                                  section_ref=c.section_ref, quote=c.quote))
    for m in src.modules:
        db.session.add(ProtocolModule(
            version_id=dst.id, condition_key=m.condition_key, label=m.label, applies_when=m.applies_when,
            goals=m.goals, measures_text=m.measures_text, monitoring=m.monitoring, services=m.services,
            patient_info=m.patient_info, safety_netting=m.safety_netting, gp_reference=m.gp_reference,
            source_note=m.source_note, display_order=m.display_order))
    for p in src.prevention:
        db.session.add(ProtocolPreventionRule(version_id=dst.id, key=p.key, label=p.label, rule=p.rule,
                                              wording=p.wording, source=p.source, display_order=p.display_order))


def discard_draft() -> None:
    draft = draft_version()
    if not draft:
        raise ProtocolError('There is no draft to discard.')
    db.session.delete(draft)
    db.session.commit()


def approve(user, review_due_on: date, note: str = '') -> ProtocolVersion:
    """Make the draft live. The version it replaces is retired, never deleted."""
    draft = draft_version()
    if not draft:
        raise ProtocolError('There is no draft to approve.')
    if not review_due_on:
        raise ProtocolError('Give the next review date.')
    if review_due_on <= date.today():
        raise ProtocolError('The next review date must be in the future.')
    if not draft.options:
        raise ProtocolError('A protocol needs at least one target option.')
    from app.services import protocol_sections
    waiting = protocol_sections.unread(draft)
    if waiting:
        raise ProtocolError(f'{len(waiting)} section{"s are" if len(waiting) > 1 else " is"} still waiting to be read and accepted.')
    live = live_version()
    if live:
        live.status = ProtocolStatus.retired
    draft.status = ProtocolStatus.approved
    draft.approved_by_id = user.id
    draft.approved_at = _now()
    draft.review_due_on = review_due_on
    if note:
        draft.change_note = note
    db.session.commit()
    return draft


def _editable(item) -> ProtocolVersion:
    version = item if isinstance(item, ProtocolVersion) else item.protocol_version
    if version.status != ProtocolStatus.draft:
        raise ProtocolError('Only a draft version can be changed. Start a new draft first.')
    return version


# ── Editing a draft ───────────────────────────────────────────────────────────

OPTION_FIELDS = ('label', 'plan_wording', 'patient_group', 'rationale')
MODULE_FIELDS = ('label', 'goals', 'measures_text', 'monitoring', 'patient_info', 'safety_netting',
                 'gp_reference', 'source_note')
PREVENTION_FIELDS = ('label', 'wording', 'source')


def _clean(text) -> str | None:
    text = (text or '').strip()
    return text or None


def update_option(option: ProtocolOption, data: dict) -> ProtocolOption:
    _editable(option)
    for f in OPTION_FIELDS:
        if f in data:
            setattr(option, f, _clean(data[f]))
    if not option.label:
        raise ProtocolError('An option needs a label.')
    check_placeholders(option.label)
    if 'default_rule' in data:
        option.default_rule = validate_rule(data['default_rule'])
    if 'priority' in data:
        try:
            option.priority = int(data['priority'])
        except (TypeError, ValueError):
            raise ProtocolError('Priority must be a whole number.')
    if 'gp_sets' in data:
        option.gp_sets = bool(data['gp_sets'])
    db.session.commit()
    return option


def check_placeholders(label: str) -> None:
    """Every {token} in a target label must be a record or result token MedUI can fill in (ADR-236)."""
    keys = placeholders(label)
    if not keys:
        return
    from app.models.careplan import CareplanResultToken
    from app.services.careplan_service import FACT_TOKENS
    known = set(FACT_TOKENS) | {t.key for t in CareplanResultToken.query.filter_by(active=True).all()}
    bad = [k for k in keys if k not in known]
    if bad:
        raise ProtocolError(f'Unknown result token in the label: {", ".join(bad)}. Use a token key, such as {{weight_bmi25}}.')


def add_option(version: ProtocolVersion, measure: ProtocolMeasure, data: dict) -> ProtocolOption:
    _editable(version)
    code = _clean(data.get('code')) or ''
    if not code:
        raise ProtocolError('An option needs a short code.')
    if any(o.code == code for o in version.options):
        raise ProtocolError('That code is already used in this version.')
    option = ProtocolOption(version_id=version.id, measure_id=measure.id, code=code,
                            label=_clean(data.get('label')) or code, priority=100)
    db.session.add(option)
    db.session.flush()
    return update_option(option, data)


def delete_option(option: ProtocolOption) -> None:
    _editable(option)
    db.session.delete(option)
    db.session.commit()


def update_module(module: ProtocolModule, data: dict) -> ProtocolModule:
    _editable(module)
    for f in MODULE_FIELDS:
        if f in data:
            setattr(module, f, _clean(data[f]))
    if not module.label:
        raise ProtocolError('A module needs a label.')
    if 'applies_when' in data:
        module.applies_when = validate_rule(data['applies_when'])
    if 'services' in data:
        services = data['services']
        if isinstance(services, str):
            services = [s.strip() for s in services.splitlines() if s.strip()]
        module.services = services or []
    db.session.commit()
    return module


def update_prevention(rule: ProtocolPreventionRule, data: dict) -> ProtocolPreventionRule:
    _editable(rule)
    for f in PREVENTION_FIELDS:
        if f in data:
            setattr(rule, f, _clean(data[f]) or ('' if f == 'wording' else None))
    if 'rule' in data:
        if not isinstance(data['rule'], dict):
            raise ProtocolError('The rule must be an object.')
        rule.rule = data['rule']
    db.session.commit()
    return rule


def add_citation(option: ProtocolOption, guideline_id: int, section_ref: str = '', quote: str = ''):
    _editable(option)
    if not db.session.get(CareplanGuideline, guideline_id):
        raise ProtocolError('Choose a guideline from the library.')
    c = ProtocolOptionCitation(option_id=option.id, guideline_id=guideline_id,
                               section_ref=_clean(section_ref), quote=_clean(quote))
    db.session.add(c)
    db.session.commit()
    return c


def delete_citation(citation: ProtocolOptionCitation) -> None:
    _editable(citation.option)
    db.session.delete(citation)
    db.session.commit()


# Which care-plan result tokens may feed each measure's "latest value" (ADR-172 guard).
# 'fact': only that record-fact token. 'loinc': every LOINC code on the token must be one of
# these, and its unit must match. A measure with no entry takes no token at all: a matching unit
# alone is not enough (cholesterol, glucose and urate are all mmol/L).
MEASURE_SOURCES = {
    'bp':      {'fact': 'bp'},
    'alcohol': {'fact': 'alcohol'},
    'weight':  {'fact': 'weight'},
    'ldl':     {'loinc': {'22748-8', '39469-2'}, 'unit': 'mmol/L'},                 # LDL-C, moles/volume
    # Not 29765-5: that is cholesterol in body fluid, which laboratories also name "Cholesterol" (ADR-246).
    'cholesterol_total': {'loinc': {'14647-2'}, 'unit': 'mmol/L'},                  # serum or plasma, moles/volume
    'hba1c':   {'loinc': {'4548-4', '17856-6', 'AUSLAB^A1C'}, 'unit': '%'},         # patient_hba1c_series.sql
    # Codes the practice's laboratories send (counted from results since 2024, ADR-172).
    # 32343-6: one laboratory's uric acid, reported in mmol/L as "Uric Acid (Roche)" (ADR-235).
    'urate':   {'loinc': {'14933-6', '32343-6'}, 'unit': 'mmol/L'},                 # serum uric acid
    'uacr':    {'loinc': {'32294-1', '14959-1'}, 'unit': 'mg/mmol'},                # urine albumin/creatinine
}

LINK_OK, LINK_UNCHECKED, LINK_MISMATCH, LINK_NONE, LINK_MISSING = 'ok', 'unchecked', 'mismatch', 'none', 'missing'


def _codes(token) -> set[str]:
    return {str(c).strip() for c in (token.loinc_codes or []) if str(c).strip()}


def _same_unit(a, b) -> bool:
    return bool(a) and bool(b) and str(a).strip().lower() == str(b).strip().lower()


def token_check(measure: ProtocolMeasure, token) -> str:
    """LINK_OK or LINK_MISMATCH. (LINK_UNCHECKED is kept for links made before the check.)"""
    from app.services.careplan_service import FACT_TOKENS
    is_fact = token.key in FACT_TOKENS
    rule = MEASURE_SOURCES.get(measure.key)
    if rule and 'fact' in rule:
        return LINK_OK if token.key == rule['fact'] else LINK_MISMATCH
    if rule and 'loinc' in rule:
        codes = _codes(token)
        if is_fact or not codes or not codes <= rule['loinc']:
            return LINK_MISMATCH
        if token.expected_unit and not _same_unit(token.expected_unit, rule['unit']):
            return LINK_MISMATCH
        return LINK_OK
    return LINK_MISMATCH


def allowed_tokens(measure: ProtocolMeasure, tokens: list) -> list:
    """The active tokens that may be linked to this measure, with their check result."""
    out = []
    for t in tokens:
        status = token_check(measure, t)
        if status != LINK_MISMATCH:
            out.append((t, status))
    return out


def link_status(measure: ProtocolMeasure, tokens_by_key: dict) -> str:
    """How the measure's current link stands: none, ok, unchecked, mismatch, or missing (the
    token isn't there or isn't active)."""
    if not measure.token_key:
        return LINK_NONE
    token = tokens_by_key.get(measure.token_key)
    if token is None:
        return LINK_MISSING
    return token_check(measure, token)


def update_measure(measure: ProtocolMeasure, data: dict) -> ProtocolMeasure:
    """A measure's label, unit and the care-plan result token its latest value comes from
    (ADR-172). Measures aren't versioned: this changes the label everywhere, never a target.
    The token must pass token_check for this measure."""
    from app.models.careplan import CareplanResultToken
    label = _clean(data.get('label'))
    if not label:
        raise ProtocolError('A measure needs a label.')
    unit = _clean(data.get('unit'))
    key = _clean(data.get('token_key'))
    if key:
        token = CareplanResultToken.query.filter_by(key=key, active=True).first()
        if token is None:
            raise ProtocolError('Choose an active result token from the care-plan tokens.')
        probe = SimpleNamespace(key=measure.key, unit=unit)
        if token_check(probe, token) == LINK_MISMATCH:
            raise ProtocolError(f'The token "{key}" does not measure {label}: its codes or unit don\'t match.')
    scope = data.get('scope')
    if scope:
        try:
            measure.scope = MeasureScope(scope)        # protocol or individual (ADR-236)
        except ValueError:
            raise ProtocolError('Choose "GPCCMP protocol" or "Individual patients only".')
    measure.label, measure.unit, measure.token_key = label, unit, key
    db.session.commit()
    return measure


# ── Guidelines (the care-plan library, ADR-129) ──────────────────────────────

GUIDELINE_FIELDS = ('title', 'publisher', 'edition', 'url', 'licence_note')


def save_guideline(user, data: dict, guideline: CareplanGuideline | None = None) -> CareplanGuideline:
    g = guideline or CareplanGuideline(created_by_id=user.id)
    for f in GUIDELINE_FIELDS:
        if f in data:
            setattr(g, f, _clean(data[f]))
    for f in ('published_on', 'accessed_on'):
        if f in data:
            raw = _clean(data[f])
            try:
                setattr(g, f, date.fromisoformat(raw) if raw else None)
            except ValueError:
                raise ProtocolError(f'{f.replace("_", " ").capitalize()} must be a date (YYYY-MM-DD).')
    if 'superseded_by_id' in data:
        sid = data['superseded_by_id']
        sid = int(sid) if str(sid or '').strip() else None
        if sid and (sid == g.id or not db.session.get(CareplanGuideline, sid)):
            raise ProtocolError('Choose another guideline from the library as the replacement.')
        g.superseded_by_id = sid
    if not g.title:
        raise ProtocolError('A guideline needs a title.')
    if guideline is None:
        db.session.add(g)
    db.session.commit()
    return g


def guideline_uses(guideline_id: int) -> list[ProtocolOption]:
    return (ProtocolOption.query.join(ProtocolOptionCitation)
            .filter(ProtocolOptionCitation.guideline_id == guideline_id).all())


# ── For the screen ────────────────────────────────────────────────────────────

def measures() -> list[ProtocolMeasure]:
    return ProtocolMeasure.query.filter_by(active=True).order_by(ProtocolMeasure.display_order,
                                                                 ProtocolMeasure.id).all()


def options_by_measure(version: ProtocolVersion | None) -> dict[int, list[ProtocolOption]]:
    out: dict[int, list] = {}
    for o in (version.options if version else []):
        out.setdefault(o.measure_id, []).append(o)
    return out


def flag_labels() -> list[str]:
    return sorted(FLAGS) + sorted(MEASURED_FLAGS)


def scope_label(scope: MeasureScope) -> str:
    return 'GPCCMP protocol' if scope == MeasureScope.protocol else 'Individual patients only'


# ── Governance (ADR-176) ──────────────────────────────────────────────────────

def rule_text(rule) -> str:
    """An option's rule in words, e.g. "any of IHD, stroke/TIA coded"."""
    from app.services.patient_target_service import FLAG_LABELS
    if not rule:
        return 'no rule (the GP looks for it)'
    if rule.get('always'):
        return 'everyone else'
    parts = []
    if rule.get('any'):
        parts.append(f"any of {flag_words(rule['any'], FLAG_LABELS)}")
    if rule.get('all'):
        parts.append(f"all of {flag_words(rule['all'], FLAG_LABELS)}")
    if rule.get('none'):
        parts.append(f"none of {flag_words(rule['none'], FLAG_LABELS)}")
    return '; '.join(parts)


def flag_words(flags, labels: dict, state: dict | None = None) -> str:
    """'IHD, stroke/TIA coded'; measured flags are named without "coded": 'diabetes coded, BMI 25 or over'.
    state: the patient's flags, to say which rest on an inactive item: 'stroke/TIA (recorded, inactive)'."""
    old = [f for f in flags if (state or {}).get(f) == INACTIVE]
    coded = [labels.get(f, f) for f in flags if f not in MEASURED_FLAGS and f not in old]
    measured = [labels.get(f, f) for f in flags if f in MEASURED_FLAGS]
    return ', '.join(([f"{', '.join(coded)} coded"] if coded else [])
                     + [f'{labels.get(f, f)} (recorded, inactive)' for f in old] + measured)


def prevention_rule_text(rule) -> str:
    r = rule or {}
    parts = []
    if r.get('sex'):
        parts.append('women' if r['sex'] == 'F' else 'men')
    if 'age_min' in r and 'age_max' in r:
        parts.append(f"aged {r['age_min']}–{r['age_max']}")
    elif 'age_min' in r:
        parts.append(f"aged {r['age_min']}+")
    elif 'age_max' in r:
        parts.append(f"aged up to {r['age_max']}")
    from app.services.patient_target_service import FLAG_LABELS
    if r.get('flags_any'):
        parts.append('with ' + ' or '.join(FLAG_LABELS.get(f, f) for f in r['flags_any']) + ' coded')
    if r.get('flags_none'):
        parts.append('without ' + ' or '.join(FLAG_LABELS.get(f, f) for f in r['flags_none']) + ' coded')
        if COLON_FLAG in r['flags_none']:
            parts.append('not on a colonoscopy program or with one to review, no bowel screening follow up needed')
    if r.get('needs'):
        parts.append({'smoking_history': 'with a recorded smoking history'}.get(r['needs'], f"needing {r['needs']}"))
    return ', '.join(parts) or 'everyone'


def targets_to_review() -> list[dict]:
    """Patients' current targets that need a look at the next plan or review (ADR-176): set under an
    option that the protocol in use no longer has, or has worded differently, or that cites a
    guideline since marked superseded. Individual targets (no option) are the GP's own and aren't
    listed. Newest first."""
    from app.models.protocol import PatientTarget
    live = live_version()
    live_by_code = {o.code: o for o in (live.options if live else [])}
    out = []
    rows = (PatientTarget.query.filter(PatientTarget.superseded_at.is_(None), PatientTarget.option_id.isnot(None))
            .order_by(PatientTarget.set_at.desc()).all())
    for t in rows:
        reasons = []
        opt = t.option
        now = live_by_code.get(opt.code) if opt else None
        if live and opt and opt.version_id != live.id:
            if now is None:
                reasons.append(f'the option "{opt.label}" is no longer in protocol v{live.version}')
            elif not label_fits(now.label, t.value_text):
                reasons.append(f'protocol v{live.version} now reads "{now.label}"')
        for c in (opt.citations if opt else []):
            if c.guideline.superseded_by_id:
                reasons.append(f'cites "{c.guideline.title}", marked superseded')
        if reasons:
            out.append({'target': t, 'reasons': reasons})
    return out
