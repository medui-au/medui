"""The starter protocol (ADR-282): targets published in Australian guidelines, with their sources, loaded as a DRAFT for a
practice to accept, change or leave out, instead of having to write its own.

Six more targets (PRACTICE_CHOICES) are one general practice's own choices: no guideline cited sets them for the whole
group. They are marked, and each is accepted or left out on its own. The guidelines, condition wording and
prevention lines are the wizard's (protocol_catalogue). Nothing here is used for a patient until an administrator of
the practice has accepted every section (protocol_sections) and approved the version.

It is added once: on a new installation, or on an upgrade where the practice has no protocol version at all. A
practice that discards it isn't given it again, but an administrator can load it from the Practice Protocols page.
"""
from app.extensions import db
from app.models.protocol import (MeasureScope, ProtocolMeasure, ProtocolModule, ProtocolOption,
                                 ProtocolOptionCitation, ProtocolPreventionRule, ProtocolStatus,
                                 ProtocolVersion)
from app.services import protocol_catalogue as cat
from app.services import protocol_service as svc

SEEDED = 'starter_protocol_seeded'      # system setting: added by an installation or upgrade once
NOTE = ('Starter protocol: targets published in Australian guidelines, and marked choices of one general practice, '
        'for this practice to accept, change or leave out.')
INDIVIDUAL = 'Individual patients (set by the GP)'
_HIGH = ['isDiabetes', 'isCKDRecorded']

# Targets that are one practice's decision, or go further than the guideline passage cited: each is accepted on its own.
PRACTICE_CHOICES = {'bp_high_risk', 'ldl_high', 'ldl_aspirational', 'tc_high_risk', 'tc_aspirational', 'weight_bmi25'}

# (measure, code, label, plan wording, patient group, rule, order, GP sets, why, citations: guideline, section, quote)
OPTIONS = (
    ('bp', 'bp_high_risk', '< 130/80 mmHg', 'The practice target for your blood pressure is below 130/80.',
     'Diabetes, CKD, or established cardiovascular disease (coronary disease, stroke/TIA, PVD)',
     {'any': _HIGH + cat.ASCVD}, 10, False,
     "Practice choice: the diabetes handbook's figure for diabetes with CKD, applied to the whole higher-risk group.",
     [('racgp_t2d', 'Goals for optimum management', 'Diabetes with CKD: < 130/80 mmHg')]),
    ('bp', 'bp_general', '< 140/90 mmHg (the GP may set lower)',
     'The practice target for your blood pressure is below 140/90; your GP may set a lower one.',
     'Hypertension without diabetes, CKD or known cardiovascular disease', {'always': True}, 90, False,
     'National guidance. The GP can set a lower target for a patient.',
     [('hf_htn2016', 'Treatment targets', '< 140/90 mmHg or lower if tolerated'),
      ('racgp_t2d', 'Goals for optimum management', 'Generally ≤ 140/90 mmHg'),
      ('cvd2023', 'Blood pressure-lowering treatment',
       'consider setting a target based on individual CVD risk factors, in collaboration with the person')]),
    ('bp', 'bp_individual', 'GP sets individually (aged 80+ or frail)', 'Your GP has set your blood pressure target.',
     'Aged 80 or over, or frail (the GP decides)', None, 100, True,
     'The guidelines cited give no single figure for the very old.',
     [('cvd2023', 'Blood pressure-lowering treatment',
       'In older people, monitor for medicine-related adverse effects such as orthostatic hypotension or syncope')]),
    ('ldl', 'ldl_ascvd', '< 1.4 mmol/L', 'The practice target for your LDL cholesterol is below 1.4 mmol/L.',
     'Established atherosclerotic disease: coronary disease or MI, stroke/TIA, PVD, revascularisation',
     {'any': cat.ASCVD}, 10, False,
     'National guidance for established disease. The guidelines also ask for a reduction of at least 50% from the level before treatment.',
     [('acs2025', 'Recovery and secondary prevention',
       'an initial target LDL-C level of < 1.4 mmol/L and a reduction of at least 50% from baseline'),
      ('racgp_t2d', 'Summary of recommendations', 'Diabetes with ASCVD: LDL-C < 1.4 mmol/L and ≥ 50% reduction')]),
    ('ldl', 'ldl_high', '< 2.0 mmol/L', 'The practice target for your LDL cholesterol is below 2.0 mmol/L.',
     'Diabetes, hypertension, CKD or familial hypercholesterolaemia, without established atherosclerotic disease',
     {'any': _HIGH + ['isFH', 'isHT'], 'none': cat.ASCVD}, 20, False,
     'Practice choice: an earlier RACGP diabetes goal, applied to a wider group. The 2023 cardiovascular guideline does not treat '
     'diabetes or hypertension alone as high risk.',
     [('racgp_t2d', 'Goals for optimum management (earlier edition, about 2020)', 'LDL-C < 2.0 mmol/L'),
      ('cvd2023', 'Clinically determined high risk',
       'moderate-to-severe CKD and confirmed familial hypercholesterolaemia are managed as high risk')]),
    ('ldl', 'ldl_aspirational', 'Aspirational: < 2.0 mmol/L',
     "The practice's aspirational target for your LDL cholesterol is below 2.0 mmol/L.",
     'Everyone else in a plan (primary prevention)', {'always': True}, 90, False,
     'Practice choice, for goal-setting. The 2023 cardiovascular guideline decides treatment by five-year risk, not by a lipid target.',
     [('cvd2023', 'Lipid-modifying treatment',
       'It is uncertain whether treating to a specific, lower, plasma lipid target in primary prevention')]),
    ('cholesterol_total', 'tc_high_risk', '< 4.0 mmol/L', 'The practice target for your total cholesterol is below 4.0 mmol/L.',
     'Coronary disease, stroke/TIA, vascular disease, diabetes, CKD, familial hypercholesterolaemia or hypertension',
     {'any': cat.ASCVD + _HIGH + ['isFH', 'isHT']}, 10, False,
     'Practice choice: no guideline in the library sets a target for total cholesterol.', []),
    ('cholesterol_total', 'tc_aspirational', '< 4.0 mmol/L (aspirational)',
     "The practice's aspirational target for your total cholesterol is below 4.0 mmol/L.",
     'Everyone else with a care plan', {'always': True}, 100, False,
     'Practice choice: no guideline in the library sets a target for total cholesterol.', []),
    ('hba1c', 'hba1c_general', 'Generally ≤ 7% (53 mmol/mol), individualised by the GP',
     "The practice's general aim for your HbA1c is 7% (53 mmol/mol) or less; your GP may set an individual target.",
     'Type 2 diabetes', {'any': ['isDiabetes']}, 10, False, 'The RACGP diabetes handbook, individualised.',
     [('racgp_t2d', 'Goals for optimum management', 'Generally ≤7% (53 mmol/mol)')]),
    ('hba1c', 'hba1c_individual', 'GP sets individually', 'Your GP has set your HbA1c target.',
     'Frail, palliative, or where the GP individualises', None, 100, True, 'Less strict goals where life expectancy is limited.',
     [('racgp_t2d', 'HbA1c targets and individualisation', 'needs individualisation according to patient circumstances')]),
    ('home_bgl', 'bgl_racgp', 'Fasting / before meals 4.0–7.0; 2 hours after meals 5.0–10.0 mmol/L',
     'If you check your blood glucose at home, aim for 4.0–7.0 mmol/L fasting or before meals and 5.0–10.0 mmol/L two hours after meals.',
     'Only where the GP has asked the patient to check their glucose at home', None, 10, False,
     "No rule: home monitoring is the GP's decision.",
     [('racgp_t2d', 'Self-monitoring of blood glucose', 'fasting and preprandial 4.0–7.0 mmol/L; 2-hour postprandial 5.0–10.0')]),
    ('alcohol', 'alcohol_nil', 'Maintain non-drinking status', 'Your goal is to maintain your non-drinking status.',
     'Recorded as a non-drinker', {'all': ['isNonDrinker']}, 5, False, None,
     [('redbook', 'Alcohol', 'there is no level of drinking with no risk')]),
    ('alcohol', 'alcohol_nhmrc', 'No more than 10 standard drinks a week and no more than 4 on any one day',
     'No more than 10 standard drinks a week and no more than 4 on any one day. The less you drink, the lower your risk.',
     'Other adults', {'always': True}, 10, False, 'The current national guideline.',
     [('nhmrc_alcohol', 'Guideline 1', 'no more than 10 standard drinks a week and no more than 4 standard drinks on any one day'),
      ('redbook', 'Alcohol', 'there is no level of drinking with no risk')]),
    ('activity', 'activity_guidelines',
     'Stepwise increase in physical activity to 150–300 min moderate (or 75–150 vigorous) a week, plus strength exercises on 2+ days',
     'Aim for 150 to 300 minutes of moderate activity a week (or 75 to 150 minutes of vigorous activity), plus muscle-strengthening '
     'activity on at least 2 days. From 65, include balance activities on 3 or more days.',
     'Adults; from 65, add balance activities on 3 or more days', {'always': True}, 10, False, None,
     [('redbook', 'Physical activity',
       'at least 150-300 minutes a week of moderate activity; muscle strengthening on 2 or more days')]),
    ('weight', 'weight_bmi25', '{weight_bmi25} kg or less (the weight at a BMI of 25)',
     'Weight reduction towards ideal range is the most impactful intervention that you can make in setting the trajectory of your future health.',
     'BMI 25 or over, under 70', {'all': ['isBMI25plus'], 'none': ['isAge70plus']}, 5, False,
     "Practice choice: no guideline cited sets this figure as a patient's goal weight. MedUI works it out from the latest recorded height and shows it for information, not as a target to choose.", []),
    ('weight', 'weight_5_10', '5–10% weight loss', 'Your goal is to lose 5 to 10% of your body weight.',
     'Individual patients who are overweight (set by the GP)', None, 10, False, 'An individual goal the GP may set.',
     [('racgp_t2d', 'Goals for optimum management', '5–10% weight loss for people who are overweight or obese')]),
    ('uacr', 'uacr_racgp', 'Women < 3.5 mg/mmol; men < 2.5 mg/mmol', 'Your target urine albumin-to-creatinine ratio is below {value}.',
     INDIVIDUAL, None, 10, False, 'Not part of the GPCCMP protocol: the GP may set it for one patient.',
     [('racgp_t2d', 'Goals for optimum management', 'women <3.5 mg/mmol; men <2.5 mg/mmol')]),
    ('urate', 'urate_treat_to_target', '< 0.36 mmol/L (< 0.30 mmol/L with tophi)', 'Your target serum urate is below {value}.',
     'Individual patients with gout (set by the GP)', None, 10, False,
     'Not part of the GPCCMP protocol: the GP may set it for one patient.',
     [('gout', 'Urate-lowering therapy', 'under 0.36 mmol/L for non-tophaceous gout and under 0.30 mmol/L for tophaceous gout')]),
    ('waist', 'waist_redbook', 'Men < 94 cm; women < 80 cm', 'Your target waist measurement is below {value}.',
     INDIVIDUAL, None, 10, False, 'Not part of the GPCCMP protocol: the Red Book thresholds for increased risk.',
     [('redbook', 'Overweight and obesity',
       'men 94 cm or more increased risk (102 greatly increased); women 80 cm and 88 cm')]),
)


def add_option(version: ProtocolVersion, spec: tuple, measure: ProtocolMeasure, guidelines: dict) -> ProtocolOption:
    """One row of OPTIONS into a draft. The caller commits."""
    _mkey, code, label, wording, group, rule, priority, gp_sets, why, citations = spec
    option = ProtocolOption(version_id=version.id, measure_id=measure.id, code=code, label=label, plan_wording=wording,
                            patient_group=group, default_rule=svc.validate_rule(rule), priority=priority, gp_sets=gp_sets, rationale=why)
    db.session.add(option)
    db.session.flush()
    for key, section, quote in citations:
        if guidelines.get(key):
            db.session.add(ProtocolOptionCitation(option_id=option.id, guideline_id=guidelines[key].id, section_ref=section, quote=quote))
    return option


def load(user_id: int | None = None) -> ProtocolVersion:
    """The starter protocol as a new draft, every section waiting to be accepted. Refuses while a draft exists."""
    from app.services import protocol_wizard as wiz
    from app.services.careplan_service import ensure_fact_tokens
    if svc.draft_version():
        raise svc.ProtocolError('There is already a draft version. Approve or discard it first.')
    wiz.seed_guidelines(user_id)
    wiz.seed_result_tokens()
    ensure_fact_tokens()
    guidelines = wiz._guidelines()
    had_weight = ProtocolMeasure.query.filter_by(key='weight').first() is not None
    measures = wiz._measures()
    if not had_weight:
        measures['weight'].scope = MeasureScope.protocol      # its first option has a rule; the wizard's never do
    version = ProtocolVersion(version=svc._next_number(), status=ProtocolStatus.draft, created_by_id=user_id,
                              change_note=NOTE, sections_read={})
    db.session.add(version)
    db.session.flush()
    for spec in OPTIONS:
        add_option(version, spec, measures[spec[0]], guidelines)
    for i, (key, label, applies, fields) in enumerate(cat.MODULES, 1):
        db.session.add(ProtocolModule(version_id=version.id, condition_key=key, label=label,
                                      applies_when=svc.validate_rule(applies), display_order=i * 10, **fields))
    for i, (key, label, rule, wording, source) in enumerate(cat.PREVENTION, 1):
        db.session.add(ProtocolPreventionRule(version_id=version.id, key=key, label=label, rule=rule, wording=wording,
                                              source=source, display_order=i * 10))
    db.session.commit()
    return version


def wanted() -> bool:
    """Whether an installation or upgrade adds it: no protocol version of any kind, and not added before."""
    from app.models.system_setting import SystemSetting
    return ProtocolVersion.query.first() is None and not SystemSetting.get(SEEDED)


def seed() -> ProtocolVersion | None:
    """For install and upgrade: add it once. None if the practice has a protocol, or was given this one before."""
    from app.models.system_setting import SystemSetting
    if not wanted():
        return None
    version = load()
    SystemSetting.set(SEEDED, True, 'The starter protocol was added as a draft; not added again by an upgrade.')
    return version
