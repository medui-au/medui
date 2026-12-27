"""Care plan handles and phrases (ADR-240): the practice's own finished sentences for a care plan.

Two admin mapping tables, edited and approved in Admin → Practice Protocols (care_plan_wording, ADR-244):

    condition_handles   one row per condition as a patient would hear it ("a dilated aortic root"),
                        with the Best Practice item codes that mean it
    plan_phrases        one row per sentence, with the handles it applies to

    item codes → handle → phrases

Only approved rows are used. New starter rows arrive unapproved.

A coded condition brings its phrases forward for the doctor to choose; nothing is ticked for them and
no phrase is worked out from a result. A phrase names only the conditions the doctor leaves on:
{conditions} is filled with "a history of stroke and a dilated aortic root", {your conditions}
with "your history of stroke and dilated aortic root". No AI writes or changes a phrase.
These lists are separate from condition_codes, so editing them never changes a badge or a target.
"""
import re

from flask import current_app

HANDLES, PHRASES = 'condition_handles', 'plan_phrases'
HANDLE_COLUMNS = (('key', 'TEXT'), ('handle', 'TEXT'), ('item_codes', 'TEXT'), ('sort_order', 'INTEGER'),
                  ('active', 'BOOLEAN'), ('note', 'TEXT'), ('approved', 'BOOLEAN'))
PHRASE_COLUMNS = (('phrase', 'TEXT'), ('handles', 'TEXT'), ('sort_order', 'INTEGER'), ('active', 'BOOLEAN'),
                  ('source', 'TEXT'), ('approved', 'BOOLEAN'))
HANDLES_ABOUT = (
    'How a care plan names a condition to the patient. handle must read well after both "You have" and '
    '"your": "a history of heart bypass surgery", not "CABG". item_codes are the Best Practice past-history '
    'codes that mean it, comma-separated; each code belongs to one handle. Two codes share a handle only if the '
    'practice would say the same things about both. key links it to plan_phrases: don\'t change it. '
    'sort_order is the order in a list. Clear active to stop using a row.')
PHRASES_ABOUT = (
    'The practice\'s finished sentences for a care plan, offered to the doctor when one of the handles is '
    'coded in the record, and printed word for word if ticked. One message per row. {conditions} lists the '
    'chosen conditions ("a history of stroke and a dilated aortic root"); {your conditions} lists them '
    'after "your". handles are keys from condition_handles, comma-separated. source is shown to the doctor only.')
REWORDED = {            # starter phrase now: its start before ADR-250, so a table that has (or had) that one isn't given both
    'We will recommend regular scans': 'We will arrange regular scans',
    'We will ask how you are going': 'We will ask how you are going',
    'We will refer you for blood tests': 'We will arrange blood tests',
    'We will refer you for an HbA1c': 'We will arrange your HbA1c',
    'We will advise a podiatrist check': 'We will check your feet and nerves',
    'We will recommend an eye check': 'We will arrange an eye check',
    'Because of {your conditions}, we will recommend a blood test for diabetes': 'Because of {your conditions}, we will arrange a blood test for diabetes',
}
FIRST_PHRASES = 8      # the heart phrases every table started with; since reworded by the practice, so never added again
SLOT = re.compile(r'\{(your )?conditions\}', re.I)
_KEY = re.compile(r'[a-z][a-z0-9_]{0,40}')

_DRAFT = 'Draft, for the clinical lead to check'
DEFAULT_HANDLES = (
    ('coronary_disease', 'coronary artery disease', '1534, 2556', ''),
    ('angina', 'angina', '226, 8251', ''),
    ('heart_attack', 'a history of heart attack',
     '2376, 7847, 7846, 6847, 2377, 2378, 2379, 2380, 2381, 2382, 27508, 27693, 27694, 30100',
     'Not type 2 (27509) or MINOCA (28856): decide whether they need their own handle'),
    ('coronary_stent', 'a coronary stent', '3579, 7337, 7338', ''),
    ('coronary_angioplasty', 'a history of coronary angioplasty', '3576', ''),
    ('heart_bypass', 'a history of heart bypass surgery', '3578, 27602', ''),
    ('stroke', 'a history of stroke', '677, 678, 679, 681', ''),
    ('tia', 'a history of mini-stroke (TIA)', '4253', ''),
    ('cerebrovascular', 'cerebrovascular disease', '682', ''),
    ('carotid', 'carotid artery disease', '3392, 5340, 11751', ''),
    ('carotid_treated', 'a history of carotid artery surgery or stenting', '3544, 5883, 6454', ''),
    ('peripheral_artery', 'peripheral artery disease', '3083, 2110, 777, 7212, 9372, 9373, 9374', ''),
    ('abdominal_aneurysm', 'an abdominal aortic aneurysm', '214', ''),
    ('abdominal_aneurysm_repaired', 'a repaired abdominal aortic aneurysm', '3481, 27761', ''),
    ('thoracic_aneurysm', 'a thoracic aortic aneurysm', '215', ''),
    ('aortic_aneurysm', 'an aortic aneurysm', '4658', ''),
    ('aortic_root', 'a dilated aortic root', '9533, 8084', ''),
    ('bicuspid_valve', 'a bicuspid aortic valve', '6005', ''),
    ('aortic_stenosis', 'a narrowed aortic valve', '3391', ''),
    ('aortic_regurgitation', 'a leaking aortic valve', '249', ''),
    ('mitral_regurgitation', 'a leaking mitral valve', '2317', ''),
    ('valve_replaced', 'a replaced heart valve', '3692, 3694, 3695, 13256', ''),
    ('atrial_fibrillation', 'atrial fibrillation', '1079, 1080, 1081, 5319, 9519, 9520, 27726', ''),
    ('atrial_flutter', 'atrial flutter', '1113', ''),
    ('heart_failure', 'heart failure', '1345, 1346, 1347, 1348, 1350, 1475, 6178, 6179, 11800, 27698', ''),
    ('high_blood_pressure', 'high blood pressure', '1470, 5, 1476, 1480, 1481, 8012', 'Not borderline (1471) or white coat (1472)'),
    ('high_cholesterol', 'high cholesterol', '1438, 1445, 4, 27697', ''),
    ('familial_cholesterol', 'inherited high cholesterol', '1446, 6376, 6377, 6378', 'Familial hypercholesterolaemia'),
    # Mental health
    ('depression', 'depression', '757, 758, 760, 5205, 5893, 7920, 27517', 'Not postnatal (759); adjustment disorder has its own name'),
    ('depression_anxiety', 'depression with anxiety', '2233, 243', ''),
    ('low_mood', 'low mood', '1054, 13246', 'Best Practice uses 1054 for dysthymia and for "feeling sad"'),
    ('anxiety', 'anxiety', '245, 246, 244, 29080', 'Includes social anxiety and health anxiety'),
    ('adjustment_disorder', 'an adjustment disorder', '5262, 5263, 5264, 5266', 'With or without low mood or anxiety'),
    ('panic', 'panic attacks', '247', ''),
    ('ptsd', 'post-traumatic stress disorder (PTSD)', '3059', ''),
    ('ocd', 'obsessive compulsive disorder (OCD)', '2557', ''),
    ('bipolar', 'bipolar disorder', '2262, 7111, 7112, 7113', ''),
    ('schizophrenia', 'schizophrenia', '3233, 3237, 3238', ''),
    ('schizoaffective', 'schizoaffective disorder', '5200', ''),
    ('insomnia', 'trouble sleeping', '2032', ''),
    # Joints and bones
    ('osteoarthritis', 'osteoarthritis', '2572, 2573, 2574, 2575, 7288, 7538, 7539, 7540, 8299, 27778',
     'Any joint without its own name here'),
    ('arthritis_knee', 'arthritis of the knee', '2577, 29021, 11691', ''),
    ('arthritis_hip', 'arthritis of the hip', '2576', ''),
    ('arthritis_spine', 'arthritis of the spine', '3373, 3374, 3376, 3377, 2578, 7425',
     'Spondylosis; Best Practice uses 3374 and 3377 for disc degeneration too'),
    ('arthritis', 'arthritis', '263', 'Type not recorded'),
    ('knee_replaced', 'a replaced knee joint', '3793, 3794, 10609', ''),
    ('hip_replaced', 'a replaced hip joint', '3718, 3719', ''),
    ('shoulder_replaced', 'a replaced shoulder joint', '5854, 11703', ''),
    ('gout', 'gout', '1464, 2060', 'Best Practice uses 1464 for high uric acid without gout too'),
    ('rheumatoid', 'rheumatoid arthritis', '3170', ''),
    ('psoriatic', 'psoriatic arthritis', '265, 7893', ''),
    ('ankylosing', 'ankylosing spondylitis', '233', ''),
    ('inflammatory_arthritis', 'inflammatory arthritis', '267, 7665, 7687', 'Includes seronegative arthritis'),
    ('polymyalgia', 'polymyalgia rheumatica', '2752', ''),
    ('lupus', 'lupus', '3340', 'Systemic; not skin-only lupus (815)'),
    ('fibromyalgia', 'fibromyalgia', '1082', ''),
    ('osteoporosis', 'osteoporosis', '2588, 2589', ''),
    ('osteoporosis_fracture', 'osteoporosis with a past fracture', '7669', ''),
    ('low_bone_density', 'low bone density', '7744', 'Osteopenia'),
    # Diabetes
    ('diabetes_type1', 'type 1 diabetes', '776', ''),
    ('diabetes_type2', 'type 2 diabetes', '778', ''),
    ('diabetes', 'diabetes', '774, 775, 3, 11998', 'Type not recorded, or type 3c'),
    ('diabetic_eye', 'diabetic eye disease', '3157, 3158, 29034', ''),
    ('diabetic_nerve', 'diabetic nerve damage', '2507', ''),
    ('diabetic_kidney', 'diabetic kidney disease', '2487', ''),
    ('prediabetes', 'prediabetes', '1563, 779', 'Includes impaired fasting glucose'),
    ('gestational_diabetes', 'a history of diabetes in pregnancy', '780', 'Untick it if the patient is pregnant now'),
    # Lungs and breathing
    ('asthma', 'asthma', '281, 282, 283, 284, 6848, 6849, 7394', 'Not childhood asthma (7188), which may be past'),
    ('copd', 'chronic obstructive pulmonary disease (COPD)', '598, 418, 928, 929', 'Includes emphysema and chronic bronchitis'),
    ('bronchiectasis', 'bronchiectasis', '414', ''),
    ('lung_scarring', 'scarring of the lungs (pulmonary fibrosis)', '176, 3063, 4871', ''),
    ('interstitial_lung', 'interstitial lung disease', '4870', ''),
    ('sleep_apnoea', 'sleep apnoea', '3347, 8070, 8071', ''),
    # Kidneys
    ('kidney_disease', 'chronic kidney disease', '662, 7502, 7503, 7504, 7505, 7506, 8119, 8120', 'The stage is not named'),
    ('reduced_kidney', 'reduced kidney function', '3132, 1564',
     'Best Practice uses 3132 for renal impairment and kidney failure; not acute (258, 13509)'),
    ('urine_protein', 'protein in the urine', '4368, 4408', ''),
    ('polycystic_kidney', 'polycystic kidney disease', '2664, 11915', ''),
    ('kidney_transplant', 'a kidney transplant', '3765', ''),
    ('dialysis', 'kidney disease treated with dialysis', '2882, 2853', ''),
    ('kidney_stones', 'a history of kidney stones', '435', ''),
    # Other conditions
    ('haemochromatosis', 'haemochromatosis', '2039, 5184, 9419, 28812, 28813', 'All forms'),
    ('reflux', 'gastro-oesophageal reflux disease', '3127', 'GORD'),
    ('colonic_polyps', 'a history of colonic polyps', '1036, 2429, 7579, 2805, 13463', ''),
    ('vitamin_b12_deficiency', 'vitamin B12 deficiency', '741, 203, 193', ''),
    ('fatty_liver', 'metabolic dysfunction-associated steatotic liver disease (MASLD)', '1037, 13718, 27675, 27775', 'Fatty liver disease'),
    ('adhd', 'ADHD', '113, 28899, 28900, 28901, 28902, 28903', 'All forms'),
    ('excess_weight', 'excess weight', '993, 2540, 7028, 8286, 8287, 11839, 2539, 8288', 'All grades'),
    ('prostate_cancer', 'prostate cancer', '478', ''),
    ('breast_cancer', 'breast cancer', '449', ''),
    ('skin_cancer', 'non-melanoma skin cancer', '483, 484, 3229, 3936, 329, 3933, 7160, 8362', ''),
    ('melanoma', 'melanoma (past or current)', '2273, 5599, 5602, 5603, 5607, 5608, 5875, 29049', ''),
    ('psoriasis', 'psoriasis', '3051, 3053, 5121, 5691, 5747, 8015, 13156, 3050, 5690', 'Not scalp psoriasis'),
)
_HEART = 'coronary_disease, angina, heart_attack, coronary_stent, coronary_angioplasty, heart_bypass'
_BRAIN = 'stroke, tia, cerebrovascular, carotid, carotid_treated'
_ANEURYSM = 'abdominal_aneurysm, thoracic_aneurysm, aortic_aneurysm, aortic_root'
_VALVE = 'bicuspid_valve, aortic_stenosis, aortic_regurgitation, mitral_regurgitation, valve_replaced'
_MOOD = 'depression, depression_anxiety, low_mood, anxiety, adjustment_disorder, panic, ptsd, ocd'
_SEVERE = 'bipolar, schizophrenia, schizoaffective'
_OSTEO = 'osteoarthritis, arthritis_knee, arthritis_hip, arthritis_spine, arthritis'
_INFLAMED = 'rheumatoid, psoriatic, ankylosing, inflammatory_arthritis, polymyalgia, lupus'
_REPLACED = 'knee_replaced, hip_replaced, shoulder_replaced'
_BONES = 'osteoporosis, osteoporosis_fracture'
_DIABETES = 'diabetes_type1, diabetes_type2, diabetes'
_SCARRED = 'lung_scarring, interstitial_lung'
_KIDNEY = 'kidney_disease, reduced_kidney, urine_protein, polycystic_kidney, diabetic_kidney'
DEFAULT_PHRASES = (
    ('You have {conditions}. Not smoking, and keeping your blood pressure and cholesterol at your targets, '
     'help protect your heart and blood vessels.',
     f'{_HEART}, {_BRAIN}, peripheral_artery, abdominal_aneurysm_repaired, {_ANEURYSM}, high_blood_pressure, '
     'high_cholesterol, familial_cholesterol', _DRAFT),
    ('We will recommend regular scans or check-ups for {your conditions}, as often as your doctor or specialist advises.',
     f'{_ANEURYSM}, {_VALVE}', _DRAFT),
    ('Because of {your conditions}, please check with us before you take up heavy lifting or strenuous exercise.',
     _ANEURYSM, _DRAFT),
    ('Because {your conditions} can raise the risk of stroke, it is important to take your medicines as prescribed.',
     'atrial_fibrillation, atrial_flutter', _DRAFT),
    ('Because of {your conditions}, weigh yourself each morning and tell us if you gain 2 kg or more over 2 days.',
     'heart_failure', _DRAFT),
    ('Keep taking your heart and blood vessel medicines every day, even when you feel well, and talk to us before '
     'stopping any of them.',
     f'{_HEART}, {_BRAIN}, peripheral_artery, atrial_fibrillation, atrial_flutter, heart_failure', _DRAFT),
    ('Call 000 for chest pain lasting more than 10 minutes, or with sweating or breathlessness.', _HEART, _DRAFT),
    ('Know the signs of stroke: Face, Arms, Speech, Time. Call 000 at once if you notice them.',
     f'{_BRAIN}, atrial_fibrillation, atrial_flutter', _DRAFT),
    # Mental health
    ('You have {conditions}. Regular sleep, being active and staying in touch with people you trust can all help, '
     'alongside your treatment.', f'{_MOOD}, {_SEVERE}', _DRAFT),
    ('If you take medicine for {your conditions}, keep taking it even when you feel better, and talk to us before you '
     'change or stop it.', f'{_MOOD}, {_SEVERE}', _DRAFT),
    ('We will ask how you are going at each review, and can refer you for counselling or to a psychologist if you would like that.',
     f'{_MOOD}, {_SEVERE}', _DRAFT),
    ('Learn your own early warning signs, and contact us or your mental health team soon if you notice them.', _SEVERE, _DRAFT),
    ('As part of your care for {conditions}, we will check your weight, blood pressure, blood glucose and cholesterol '
     'at least every 12 months.', _SEVERE, _DRAFT),
    ('If you feel unsafe or have thoughts of harming yourself, call Lifeline on 13 11 14 at any time, or 000 in an emergency.',
     f'{_MOOD}, {_SEVERE}', _DRAFT),
    ('To help with {your conditions}, get up at the same time each day, and ask us about sleep treatments that do not '
     'rely on tablets.', 'insomnia', _DRAFT),
    # Joints and bones
    ('You have {conditions}. Regular movement and strengthening exercise, at a level you can manage, can ease pain and '
     'keep you moving.', f'{_OSTEO}, rheumatoid, psoriatic, ankylosing, inflammatory_arthritis, fibromyalgia', _DRAFT),
    ('Ask us about an exercise program with a physiotherapist or exercise physiologist.',
     f'{_OSTEO}, {_REPLACED}, rheumatoid, psoriatic, ankylosing, inflammatory_arthritis, fibromyalgia, {_BONES}', _DRAFT),
    ('If you are above a healthy weight, losing some weight can ease the load on your joints.',
     'osteoarthritis, arthritis_knee, arthritis_hip, arthritis_spine', _DRAFT),
    ('Check with us or your pharmacist before you take anti-inflammatory tablets such as ibuprofen, including ones '
     'you can buy without a prescription.',
     f'{_OSTEO}, gout, {_KIDNEY}, kidney_transplant, dialysis, heart_failure, high_blood_pressure', _DRAFT),
    ('We will refer you for blood tests and check-ups for {your conditions} as often as your doctor or specialist advises.',
     _INFLAMED, _DRAFT),
    ('Contact us early if you have a flare of {conditions}, or a fever or other signs of infection.', _INFLAMED, _DRAFT),
    ('If you take steroid tablets such as prednisolone, do not stop them suddenly. Talk to us first.', _INFLAMED, _DRAFT),
    ('You have gout. If you take a medicine to prevent attacks, keep taking it every day, even when you feel well and '
     'during an attack.', 'gout', _DRAFT),
    ('Contact us the same day if a replaced joint becomes newly painful, red, hot or swollen, or you have a fever.', _REPLACED, _DRAFT),
    ('You have {conditions}. Weight-bearing and strengthening exercise, enough calcium and vitamin D, and not smoking '
     'help keep your bones strong.', f'{_BONES}, low_bone_density', _DRAFT),
    ('If you have injections for your bones, have each one on time, and talk to us before you delay or stop them.',
     _BONES, _DRAFT),
    ('Tell us if you have a fall or feel unsteady, so that we can help you lower your risk of a broken bone.', _BONES, _DRAFT),
    # Diabetes
    ('You have {conditions}. Keeping your blood glucose, blood pressure and cholesterol at your targets helps protect '
     'your heart, eyes, kidneys, nerves and feet.', f'{_DIABETES}, diabetic_eye, diabetic_nerve, diabetic_kidney', _DRAFT),
    ('We will refer you for an HbA1c blood test every 3 to 6 months, as your GP decides, and at least every 12 months.',
     _DIABETES, _DRAFT),
    ('We will advise a podiatrist check of the feeling and circulation in your feet at least every 12 months.', f'{_DIABETES}, diabetic_nerve', _DRAFT),
    ('We will recommend an eye check with an optometrist or eye specialist every 1 to 2 years, or at least every year if '
     'your risk is higher.', _DIABETES, _DRAFT),
    ('Because of {your conditions}, see your eye specialist as often as they advise, even if your sight seems fine.',
     'diabetic_eye', _DRAFT),
    ('Check your feet every day, and contact us soon about any cut, blister, sore or change in colour.',
     f'{_DIABETES}, diabetic_nerve', _DRAFT),
    ('If you take insulin or another medicine that can cause low blood glucose (a hypo), know the signs and always carry '
     'something sugary.', _DIABETES, _DRAFT),
    ('Never stop your insulin, even if you are unwell or not eating. Follow your sick day plan, and ask us for one if '
     'you do not have it.', 'diabetes_type1', _DRAFT),
    ('You have {conditions}. Being active, eating well and losing some weight if you need to can lower your chance of '
     'type 2 diabetes.', 'prediabetes, gestational_diabetes', _DRAFT),
    ('We will check your blood glucose with a blood test every 12 months.', 'prediabetes', _DRAFT),
    ('Because of {your conditions}, we will recommend a blood test for diabetes at least every 3 years.',
     'gestational_diabetes', _DRAFT),
    # Lungs and breathing
    ('You have {conditions}. Not smoking, and staying away from other people\'s smoke, helps protect your lungs.',
     f'asthma, copd, bronchiectasis, {_SCARRED}', _DRAFT),
    ('Use your inhalers the way we have prescribed them, even when you feel well. We will check how you use them at each review.',
     'asthma, copd', _DRAFT),
    ('Follow your written action plan for {your conditions}, and ask us for one if you do not have it.', 'asthma, copd', _DRAFT),
    ('Tell us if asthma wakes you at night, or if you need your reliever on more than 2 days a week.', 'asthma', _DRAFT),
    ('Call 000 if you are struggling to breathe and your reliever is not helping.', 'asthma, copd', _DRAFT),
    ('Contact us early if you are more breathless, or cough up more phlegm or phlegm of a different colour.',
     'copd, bronchiectasis', _DRAFT),
    ('Ask us about pulmonary rehabilitation, an exercise and education program that can make breathing easier.',
     f'copd, bronchiectasis, {_SCARRED}', _DRAFT),
    ('You have {conditions}. If you have a CPAP machine or mouthguard, use it whenever you sleep, and do not drive if you '
     'feel sleepy.', 'sleep_apnoea', _DRAFT),
    # Kidneys
    ('You have {conditions}. Keeping your blood pressure at your target and not smoking help protect your kidneys.',
     _KIDNEY, _DRAFT),
    ('We will check your kidneys with a blood test and a urine test at least every 12 months, or more often if your GP decides.',
     f'{_KIDNEY}, {_DIABETES}', _DRAFT),
    ('Call us the same day if you are vomiting, have diarrhoea or cannot drink enough, as some medicines may need to be paused.',
     f'{_KIDNEY}, kidney_transplant, diabetes_type2, diabetes, heart_failure', _DRAFT),
    ('Take your transplant medicines at the same times every day, and contact us or your kidney team the same day if you '
     'have a fever.', 'kidney_transplant', _DRAFT),
    ('Keep to the food, fluid and medicine plan from your kidney team.', 'dialysis, kidney_transplant', _DRAFT),
    ('Because of {your conditions}, drink water through the day, unless you have been told to limit your fluids.',
     'kidney_stones', _DRAFT),
)


# ── Wording ───────────────────────────────────────────────────────────────────

def join(words: list[str]) -> str:
    """'a', 'a and b', 'a, b and c'."""
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}" if words else ''


def fill(phrase: str, handles: list[str]) -> str | None:
    """The sentence with its conditions named; None if it has a slot and there is nothing to name."""
    if SLOT.search(phrase) and not handles:
        return None

    def one(m):
        if not m.group(1):
            text = join(handles)
            return text[:1].upper() + text[1:] if m.group(0)[1].isupper() else text
        return m.group(1) + join([re.sub(r'^an? ', '', h) for h in handles])
    return SLOT.sub(one, phrase)


# ── The tables ────────────────────────────────────────────────────────────────

def ensure_tables() -> list[str]:
    """Create and fill whichever table isn't there. Names of those created now. An existing table
    is never changed."""
    from app.services import mapping_service
    made = []
    rows = {
        HANDLES: ('Care plan: condition handles', HANDLES_ABOUT, HANDLE_COLUMNS,
                  [{'key': k, 'handle': h, 'item_codes': c, 'sort_order': n * 10, 'active': True, 'note': note or None,
                    'approved': False}
                   for n, (k, h, c, note) in enumerate(DEFAULT_HANDLES, 1)]),
        PHRASES: ('Care plan: phrases', PHRASES_ABOUT, PHRASE_COLUMNS,
                  [{'phrase': p, 'handles': h, 'sort_order': n * 10, 'active': True, 'source': s, 'approved': False}
                   for n, (p, h, s) in enumerate(DEFAULT_PHRASES, 1)])}
    for name, (label, about, columns, defaults) in rows.items():
        if mapping_service.get_table(name):
            continue
        mapping_service.create_table(name, label, about)
        for col, col_type in columns:
            mapping_service.column_add(name, col, col_type)
        for row in defaults:
            mapping_service.row_insert(name, row)
        made.append(name)
    return made


def add_missing_rows() -> dict[str, int]:
    """Add the starter handles and phrases that tables made earlier don't have. Rows already there are never
    changed: a handle is skipped if its key is there, and a code another handle has is left with it."""
    from app.services import mapping_service
    added = {HANDLES: 0, PHRASES: 0}
    have = {t: mapping_service.get_rows(t, page=1, per_page=5000)[0] for t in added}        # inactive rows too
    last = {t: max([_int(r.get('sort_order'), 0) for r in rows] or [0]) for t, rows in have.items()}
    keys = {str(r.get('key') or '').strip().lower() for r in have[HANDLES]}
    codes = {c for r in have[HANDLES] for c in _split(r.get('item_codes'))}
    texts = {' '.join(str(r.get('phrase') or '').split()) for r in have[PHRASES]}
    from app.services import care_plan_wording as wording
    keys |= wording.earlier('names')            # removed by the practice, or reworded since: not added back
    texts |= wording.earlier('phrases')
    for k, h, c, note in DEFAULT_HANDLES:
        free = [x for x in _split(c) if x not in codes]
        if k not in keys and free:
            last[HANDLES] += 10
            mapping_service.row_insert(HANDLES, {'key': k, 'handle': h, 'item_codes': ', '.join(free), 'active': True,
                                                 'sort_order': last[HANDLES], 'note': note or None, 'approved': False})
            added[HANDLES] += 1
    for p, h, source in DEFAULT_PHRASES[FIRST_PHRASES:]:
        was = next((old for new, old in REWORDED.items() if p.startswith(new)), None)
        if p not in texts and not (was and any(t.startswith(was) for t in texts)):
            last[PHRASES] += 10
            mapping_service.row_insert(PHRASES, {'phrase': p, 'handles': h, 'sort_order': last[PHRASES], 'active': True,
                                                 'source': source, 'approved': False})
            added[PHRASES] += 1
    return added


def _rows(table: str) -> list[dict]:
    from app.services import mapping_service
    if not mapping_service.get_table(table):
        return []
    rows, _total = mapping_service.get_rows(table, page=1, per_page=5000)
    rows = [r for r in rows if str(r.get('active')).strip().lower() not in ('false', '0', 'f', 'no', 'n')]
    return sorted(rows, key=lambda r: (_int(r.get('sort_order'), 10 ** 6), r['id']))


def approved(row: dict) -> bool:
    return str(row.get('approved')).strip().lower() in ('true', '1', 't', 'yes', 'y')


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _split(v) -> list[str]:
    return list(dict.fromkeys(p.strip() for p in str(v or '').replace(';', ',').split(',') if p.strip()))


def load() -> tuple[list[dict], list[dict], list[str]]:
    """(handles, phrases, problems). handles: [{key, handle, codes}]; phrases: [{key, phrase, handles, source}].
    A row with something wrong is left out, or the part that is wrong is, and problems says so in words. An
    unapproved row is left out too, which isn't a problem; so is a phrase none of whose handles is approved."""
    handles, phrases, problems, owner, waiting = [], [], [], {}, set()
    for r in _rows(HANDLES):
        key, text = str(r.get('key') or '').strip().lower(), ' '.join(str(r.get('handle') or '').split())
        if not _KEY.fullmatch(key) or not text:
            problems.append(f"Handle row {r['id']}: needs a short lower-case key and a handle.")
            continue
        if not approved(r):
            waiting.add(key)
            continue
        if any(h['key'] == key for h in handles):
            problems.append(f'Handle "{key}": the key is used twice; the first row is used.')
            continue
        codes = set()
        for c in _split(r.get('item_codes')):
            if not c.isdigit():
                problems.append(f'Handle "{key}": "{c}" is not a code.')
            elif int(c) in owner:
                problems.append(f'Code {c} is under both "{owner[int(c)]}" and "{key}"; the first is used.')
            else:
                owner[int(c)] = key
                codes.add(int(c))
        handles.append({'key': key, 'handle': text, 'codes': codes})
    known = {h['key'] for h in handles}
    for r in _rows(PHRASES):
        text = ' '.join(str(r.get('phrase') or '').split())
        if not text or not approved(r):
            continue
        wanted = [k.lower() for k in _split(r.get('handles'))]
        missing = [k for k in wanted if k not in known | waiting]
        if missing:
            problems.append(f"Phrase row {r['id']}: no handle called {', '.join(missing)}.")
        if re.search(r'[{}]', SLOT.sub('', text)):
            problems.append(f"Phrase row {r['id']}: left out, its only slots can be {{conditions}} and {{your conditions}}.")
            continue
        held = any(k in waiting for k in wanted)
        wanted = [k for k in wanted if k in known]
        if not wanted and held:
            continue
        if not wanted:
            problems.append(f"Phrase row {r['id']}: left out, it has no handle.")
            continue
        phrases.append({'key': f"p{r['id']}", 'phrase': text, 'handles': wanted, 'source': str(r.get('source') or '').strip()})
    return handles, phrases, problems


def coded_items(patient_id: int) -> dict[int, str] | None:
    """The patient's active coded past-history items, {code: its name there}; None if Best Practice can't be read."""
    from app.services import careplan_service
    from app.services.condition_codes import ACTIVE_STATUS
    try:
        rows = careplan_service._bp_section(patient_id, 'patient_history_codes')
    except Exception as e:  # BPSDB boundary: the page says the record couldn't be read
        current_app.logger.warning('care plan phrases: history unavailable: %s', type(e).__name__)
        return None
    return {_int(r.get('ITEMCODE')): str(r.get('ITEMTEXT') or '').strip() for r in rows or []
            if _int(r.get('STATUSCODE')) in ACTIVE_STATUS}
