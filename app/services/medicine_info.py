"""Medicine information for care plans (ADR-241): the practice's own words on what a medicine does.

One admin mapping table, edited and approved in Admin → Practice Protocols (ADR-244), one row per generic medicine:

    medicine_info   generic, other names, what it does, good to know, approved

Best Practice product → generic name (drug_mappings, or the start of the medicine's name) → row.
Only an approved row is printed; with no row the plan leaves the space blank. Nothing here depends on the
patient's condition, dose or results, so "what it does" must be true whatever the medicine was prescribed for.
No AI writes or changes a row when a plan is made.
"""
import re

from flask import current_app

TABLE = 'medicine_info'
COLUMNS = (('generic', 'TEXT'), ('other_names', 'TEXT'), ('what_it_does', 'TEXT'), ('good_to_know', 'TEXT'),
           ('approved', 'BOOLEAN'), ('source', 'TEXT'))
ABOUT = (
    'What a care plan says about a medicine: the same words for every patient on it. One row per generic, written as in '
    'the medicine list\'s generic names; a combination has its own row ("budesonide + formoterol"). other_names are '
    'other names or brands Best Practice may show, comma-separated; never a brand that also contains another medicine. '
    'what_it_does must be true whatever the medicine was prescribed for. Nothing is printed until approved is ticked. '
    'source is for the practice only.')
_DRAFT = 'Drafted by AI from general knowledge, 18/12/2026: check against the CMI before approving'

_STATIN = 'Lowers cholesterol, which helps protect your heart and blood vessels'
_MUSCLE = 'Tell us about any new muscle pain or weakness.'
_BLEED = "Don't stop it without talking to us first. Tell us about unusual bleeding or bruising, or black stools."
_VESSELS = 'Relaxes the blood vessels, which lowers blood pressure and eases the work of the heart'
_ACE = ('Can cause a dry cough, or dizziness when you stand up. Call 000 if your face, lips or tongue swell (rare). '
        'Pause the medicine or call us for advice if you are vomiting or have diarrhoea.')
_ARB = 'Can cause dizziness when you stand up. Pause the medicine or call us for advice if you are vomiting or have diarrhoea.'
_BETA = ("Slows the heart rate and eases the work of the heart", "Don't stop it suddenly. Can cause tiredness, dizziness or cold hands.")
_SGLT2 = ('Helps the kidneys pass extra glucose and salt into the urine',
          'Withhold it for a few days before any surgery, and pause it during a feverish or dehydrating illness, such as gastroenteritis or vomiting. '
          'Tell us about genital itching or soreness.')
_GLP1 = ('Helps lower blood glucose and reduces appetite',
         'Nausea is common at first. Get medical help for severe stomach pain that does not go away.')
_ACID = ('Reduces the amount of acid the stomach makes', 'Ask us now and then whether you still need it, or could take less.')
_NSAID = ('Relieves pain and inflammation',
          "Can affect the stomach, kidneys and blood pressure. Don't take it with other anti-inflammatories, such as ibuprofen. "
          'Tell us about black stools (which could mean internal bleeding) or stomach pain.')
_MOOD = ('Acts on brain chemicals involved in mood and anxiety', "Can take several weeks to work fully. Don't stop it suddenly.")
_PAIN = ('Acts on brain chemicals involved in mood, anxiety and pain', "Can take several weeks to work fully. Don't stop it suddenly.")
_NERVE = ('Calms overactive nerves', "Can cause drowsiness or dizziness: take care with driving and alcohol. Don't stop it suddenly.")
_OPIOID = ('Relieves strong pain', "Can cause drowsiness and constipation, and can be habit-forming. Avoid alcohol, take care with driving, "
           "and keep it somewhere safe. Don't stop it suddenly.")
_CALMER = ("Can cause drowsiness and raise the risk of falls, and can be habit-forming. Avoid alcohol. If you take it most days, "
           "don't stop it suddenly.")
_MIND = ('Acts on brain chemicals involved in mood and thinking',
         "Can cause drowsiness or weight gain. Keep up your blood tests and check-ups. Don't stop it suddenly.")
_FOCUS = ('Acts on brain chemicals involved in attention',
          "Can raise heart rate and blood pressure, and reduce appetite. Keep it somewhere safe, and don't share it.")
_FLOW = ('Relaxes the blood vessels and increases blood flow',
         'Never use it with nitrates, such as glyceryl trinitrate. Call 000 for chest pain, and say you have taken it.')
_HYPO = 'Can cause low blood glucose: know the signs and carry something sugary. '
_TWO_BP = 'Two medicines that lower blood pressure in different ways'
_SUN = ' Protect your skin from the sun, and tell us about any new or changing skin spots.'
_STEROID = ('Reduces inflammation and calms the immune system',
            "If you take it by mouth, take it with food and don't stop it suddenly. Tell us about signs of infection.")
_TRIPTAN = ('Eases a migraine once it has started',
            'Call 000 for chest pain or tightness that does not ease. Tell us if you need it on 10 or more days a month.')
_EYE = ('Lowers the pressure inside the eye', "Use it every day and don't run out: you won't feel high eye pressure.")
_INHALED = ('Reduces swelling in the airways', "If it is an inhaler, rinse your mouth with water and spit it out after each use. "
            "Keep using it even when you feel well.")
_PREVENTER = ('Reduces swelling in the airways and helps keep them open', 'Rinse your mouth with water and spit it out after each use.')

# (generic, other names, what it does, good to know)
DEFAULTS = (
    ('rosuvastatin', 'crestor', _STATIN, _MUSCLE),
    ('atorvastatin', 'lipitor', _STATIN, _MUSCLE + ' Avoid large amounts of grapefruit.'),
    ('simvastatin', '', _STATIN, 'Usually taken in the evening. ' + _MUSCLE + ' Avoid grapefruit.'),
    ('ezetimibe', 'ezetrol', 'Lowers cholesterol by reducing how much is absorbed from food', 'Can be taken with or without food.'),
    ('ezetimibe (&) rosuvastatin', 'ezetimibe + rosuvastatin', 'Two medicines that lower cholesterol in different ways', _MUSCLE),
    ('aspirin', '', 'Helps stop blood clots forming', _BLEED),
    ('clopidogrel', 'plavix', 'Helps stop blood clots forming', _BLEED),
    ('apixaban', 'eliquis', 'Lowers the chance of harmful blood clots', "Don't miss doses or run out. " + _BLEED),
    ('rivaroxaban', 'xarelto', 'Lowers the chance of harmful blood clots',
     "Don't miss doses or run out. Take 15 mg and 20 mg tablets with food. " + _BLEED),
    ('perindopril', 'perindopril arginine, perindopril erbumine, coversyl', _VESSELS, _ACE),
    ('ramipril', 'tritace', _VESSELS, _ACE),
    ('irbesartan', 'avapro, karvea', _VESSELS, _ARB),
    ('telmisartan', 'micardis', _VESSELS, _ARB),
    ('candesartan', 'candesartan cilexetil, atacand', _VESSELS, _ARB),
    ('olmesartan', 'olmesartan medoxomil, olmetec', _VESSELS, _ARB),
    ('amlodipine', 'norvasc', _VESSELS, 'Can cause swollen ankles, flushing or headache.'),
    ('lercanidipine', 'zanidip', _VESSELS, 'Take at least 15 minutes before food. Can cause swollen ankles or headache. Avoid grapefruit.'),
    ('hydralazine', '', _VESSELS, 'Can cause headache or a fast heartbeat.'),
    ('hydrochlorothiazide', '', 'Helps the body remove extra salt and water, which lowers blood pressure',
     'Protect your skin from the sun, and tell us about any new or changing skin spots.'),
    ('indapamide', 'natrilix', 'Helps the body remove extra salt and water, which lowers blood pressure',
     'Can cause dizziness when you stand up.'),
    ('furosemide', 'frusemide, lasix, urex', 'Helps the body remove extra fluid',
     'You will pass more urine for a few hours after each dose. Can cause dizziness when you stand up. '
     'Call us for advice if you are vomiting or have diarrhoea.'),
    ('spironolactone', 'aldactone', 'Helps the body remove extra salt and water while keeping potassium',
     "Don't use salt substitutes or potassium supplements unless we have agreed to it. "
     'Call us for advice if you are vomiting or have diarrhoea.'),
    ('metoprolol', 'metoprolol tartrate, metoprolol succinate, betaloc', *_BETA),
    ('atenolol', 'tenormin', *_BETA),
    ('bisoprolol', 'bicor', *_BETA),
    ('digoxin', 'lanoxin', 'Slows and steadies the heartbeat', 'Tell us about nausea, loss of appetite, or blurred or yellow vision.'),
    ('sotalol', '', 'Helps keep the heartbeat steady', "Don't stop it suddenly. Call 000 if you faint or collapse."),
    ('flecainide', '', 'Helps keep the heartbeat steady', 'Call 000 if you faint or collapse.'),
    ('glyceryl trinitrate', '', 'Relaxes the blood vessels',
     'Never use it with medicines for erections, such as sildenafil or tadalafil. Can cause headache or dizziness.'),
    ('metformin', 'diabex, diaformin', 'Helps lower blood glucose',
     'Taking it with food can ease an upset stomach. Withhold it during any bodily stress, such as surgery, dehydrating illness or fever.'),
    ('gliclazide', 'diamicron', 'Helps the body release more insulin, which lowers blood glucose',
     "Can cause low blood glucose: know the signs, and don't skip meals."),
    ('dapagliflozin', 'forxiga', *_SGLT2),
    ('empagliflozin', 'jardiance', *_SGLT2),
    ('semaglutide', 'ozempic, wegovy', *_GLP1),
    ('tirzepatide', 'mounjaro', *_GLP1),
    ('levothyroxine', 'thyroxine, levothyroxine sodium, oroxine, eutroxsig', 'Replaces the thyroid hormone your body needs',
     'Take it on an empty stomach, at about the same time each day, and well apart from calcium and iron.'),
    ('allopurinol', 'zyloprim', 'Lowers uric acid, which helps prevent gout',
     'Keep taking it during a gout attack. Stop it and call us at once if you get a rash.'),
    ('colchicine', '', 'Reduces inflammation, including in gout',
     'Never take more than prescribed. Stop it and call us if you have vomiting or diarrhoea.'),
    ('denosumab', 'prolia', 'Slows bone loss and helps keep bones strong',
     "Don't delay or miss an injection: bone can be lost quickly if it is late. Tell your dentist you are using it, above all before an extraction."),
    ('paracetamol', 'panadol, panadol osteo', 'Relieves pain and fever',
     "Many cold and pain products also contain paracetamol: check labels so you don't take too much."),
    ('celecoxib', 'celebrex', *_NSAID),
    ('meloxicam', 'mobic', *_NSAID),
    ('esomeprazole', 'nexium', *_ACID),
    ('pantoprazole', 'somac', *_ACID),
    ('omeprazole', 'losec', *_ACID),
    ('rabeprazole', 'pariet', *_ACID),
    ('sertraline', 'zoloft', *_MOOD),
    ('escitalopram', 'lexapro', *_MOOD),
    ('citalopram', 'cipramil', *_MOOD),
    ('fluoxetine', 'prozac', *_MOOD),
    ('desvenlafaxine', 'pristiq', *_MOOD),
    ('venlafaxine', 'efexor-xr, efexor xr', *_MOOD),
    ('mirtazapine', 'avanza', _MOOD[0] + ', and can help with sleep', _MOOD[1] + ' Can cause drowsiness and increase appetite.'),
    ('duloxetine', 'cymbalta', *_PAIN),
    ('amitriptyline', 'endep', _PAIN[0], "Can cause drowsiness and a dry mouth. Don't stop it suddenly."),
    ('pregabalin', 'lyrica', *_NERVE),
    ('gabapentin', 'neurontin', *_NERVE),
    ('salbutamol', 'ventolin, asmol', 'Opens the airways quickly', 'Tell us if you need it more often than usual.'),
    ('budesonide + formoterol', 'symbicort, symbicort turbuhaler, symbicort rapihaler', *_PREVENTER),
    ('fluticasone propionate + salmeterol', 'seretide, seretide mdi, seretide accuhaler', *_PREVENTER),
    ('fluticasone furoate + vilanterol', 'breo ellipta', *_PREVENTER),
    ('tiotropium', 'spiriva', 'Helps keep the airways open', 'Use it every day, even when you feel well. It does not give quick relief.'),
    ('hydroxocobalamin', '', 'Replaces vitamin B12, which the body needs for healthy blood and nerves', 'Keep your injections up to date.'),
    ('colecalciferol', 'vitamin d, vitamin d3, ostelin vitamin d', 'Vitamin D: helps the body absorb calcium for bones', ''),
    # The second batch
    ('warfarin', 'marevan, coumadin', 'Lowers the chance of harmful blood clots',
     'Keep up your INR blood tests, and stay on the same brand. Check with us or your pharmacist before any new medicine, '
     'including herbal ones. ' + _BLEED),
    ('pravastatin', 'pravachol', _STATIN, _MUSCLE),
    ('ezetimibe + atorvastatin', 'atozet', 'Two medicines that lower cholesterol in different ways',
     _MUSCLE + ' Avoid large amounts of grapefruit.'),
    ('ezetimibe + simvastatin', 'vytorin', 'Two medicines that lower cholesterol in different ways', _MUSCLE + ' Avoid grapefruit.'),
    ('fenofibrate', 'lipidil', 'Lowers triglycerides, a type of fat in the blood', _MUSCLE),
    ('propranolol', 'inderal, deralin', 'Slows the heart rate and dampens the effects of adrenaline',
     "Don't stop it suddenly. Tell us if you have asthma. Can cause tiredness, dizziness or cold hands."),
    ('nebivolol', 'nebilet', *_BETA),
    ('amiodarone', 'cordarone, cordarone x, aratac', 'Helps keep the heartbeat steady',
     'Protect your skin from the sun. Keep up your blood tests. Tell us about new breathlessness, a cough or changes in your sight.'),
    ('isosorbide mononitrate', 'imdur, monodur, duride', 'Relaxes the blood vessels, which eases the work of the heart',
     'Never use it with medicines for erections, such as sildenafil or tadalafil. Can cause headache or dizziness.'),
    ('verapamil', 'isoptin, isoptin sr, cordilox sr', 'Relaxes the blood vessels and slows the heart rate',
     'Can cause constipation or dizziness. Avoid grapefruit.'),
    ('diltiazem', 'cardizem, cardizem cd, vasocardol cd', 'Relaxes the blood vessels and slows the heart rate',
     'Can cause swollen ankles, headache or dizziness.'),
    ('nifedipine', 'adalat oros, adefin xl', _VESSELS, 'Can cause swollen ankles, flushing or headache. Avoid grapefruit.'),
    ('moxonidine', 'physiotens', 'Calms the nerve signals that raise blood pressure',
     "Can cause a dry mouth or drowsiness. Don't stop it suddenly."),
    ('clonidine', 'catapres', 'Calms nerve signals, which relaxes the blood vessels',
     "Never stop it suddenly: blood pressure can rise sharply. Can cause drowsiness or a dry mouth."),
    ('prazosin', 'minipress', 'Relaxes the muscle in the blood vessels and around the prostate',
     'Can cause dizziness when you stand up, mostly after the first dose or a higher dose.'),
    ('enalapril', 'renitec', _VESSELS, _ACE),
    ('sacubitril + valsartan', 'entresto', 'Relaxes the blood vessels and helps the heart pump',
     'Never take it with perindopril, ramipril or similar medicines. Can cause a dry cough, or dizziness when you stand up. Call 000 if your '
     'face, lips or tongue swell (rare). Pause the medicine or call us for advice if you are vomiting or have diarrhoea.'),
    ('perindopril + amlodipine', 'coveram, perindopril/amlodipine', _TWO_BP, 'Can cause swollen ankles. ' + _ACE),
    ('perindopril + indapamide', 'coversyl plus, perindo combi', _TWO_BP, _ACE),
    ('irbesartan + hydrochlorothiazide', 'irbesartan and hydrochlorothiazide, irbesartan/hydrochlorothiazide, avapro hct, karvezide',
     _TWO_BP, _ARB + _SUN),
    ('candesartan + hydrochlorothiazide', 'atacand plus', _TWO_BP, _ARB + _SUN),
    ('telmisartan + hydrochlorothiazide', 'micardis plus', _TWO_BP, _ARB + _SUN),
    ('telmisartan + amlodipine', 'twynsta, telmisartan /amlodipine, telmisartan/amlodipine', _TWO_BP, 'Can cause swollen ankles. ' + _ARB),
    ('olmesartan + amlodipine', 'sevikar, olmesartan /amlodipine, olmesartan/amlodipine', _TWO_BP, 'Can cause swollen ankles. ' + _ARB),
    ('insulin glargine', 'optisulin, optisulin solostar, lantus, lantus solostar, toujeo',
     'Long-acting insulin: lowers blood glucose through the day and night', _HYPO + "Don't stop it without talking to us, even if you are unwell."),
    ('insulin detemir', 'levemir, levemir flexpen, levemir penfill',
     'Long-acting insulin: lowers blood glucose through the day and night', _HYPO + "Don't stop it without talking to us, even if you are unwell."),
    ('insulin aspart', 'novorapid, novorapid flexpen, novorapid penfill', 'Fast-acting insulin: lowers blood glucose around meals',
     _HYPO + 'Take it with food, as you have been shown.'),
    ('insulin degludec + insulin aspart', 'ryzodeg, ryzodeg penfill, ryzodeg flextouch',
     'A mix of long-acting and fast-acting insulin: lowers blood glucose', _HYPO + 'Take it with a main meal.'),
    ('glimepiride', 'amaryl', 'Helps the body release more insulin, which lowers blood glucose',
     "Can cause low blood glucose: know the signs, and don't skip meals."),
    ('sitagliptin', 'januvia', 'Helps the body release insulin when blood glucose is high',
     'Get medical help for severe stomach pain that does not go away.'),
    ('sitagliptin + metformin', 'janumet, janumet xr', 'Two medicines that lower blood glucose in different ways',
     'Take it with food. Get medical help for severe stomach pain that does not go away. Call us for advice if you are vomiting or have diarrhoea.'),
    ('empagliflozin + metformin', 'jardiamet', 'Two medicines that lower blood glucose in different ways', 'Take it with food. ' + _SGLT2[1]),
    ('carbimazole', 'neo-mercazole', 'Lowers the amount of thyroid hormone your body makes',
     'Stop it and contact us the same day if you have a sore throat, mouth ulcers or a fever.'),
    ('prednisolone', 'prednisolone sodium phosphate, panafcortelone, solone, redipred, predmix', *_STEROID),
    ('prednisone', 'panafcort, sone', *_STEROID),
    ('methotrexate', '', 'Calms an overactive immune system',
     'Take it once a week only, on the same day, never daily. Keep up your blood tests. Contact us the same day about a fever, mouth '
     'ulcers, a new cough or breathlessness.'),
    ('hydroxychloroquine', 'plaquenil', 'Calms an overactive immune system and reduces inflammation', 'Have your eyes checked as often as we advise.'),
    ('sulfasalazine', 'salazopyrin, salazopyrin en', 'Reduces inflammation, including in the joints and bowel',
     'Keep up your blood tests. Can turn urine orange. Contact us the same day about a fever, sore throat or rash.'),
    ('alendronate', 'fosamax, fosamax once weekly', 'Slows bone loss and helps keep bones strong',
     'Take it with a full glass of water before any food, and stay upright for at least 30 minutes. Tell your dentist you take it.'),
    ('estradiol', 'oestradiol, vagifem, vagifem low, estrogel, progynova', 'Replaces the hormone oestrogen',
     'Tell us about unexpected vaginal bleeding or a new breast lump.'),
    ('estriol', 'oestriol, ovestin, ovestin vaginal', 'Replaces the hormone oestrogen in the vagina', 'Tell us about unexpected vaginal bleeding.'),
    ('progesterone', 'prometrium', "Acts like the body's own progesterone", 'Can cause drowsiness. Tell us about unexpected vaginal bleeding.'),
    ('levonorgestrel + ethinylestradiol', '', 'Contains two hormones that prevent pregnancy',
     'Get medical help at once for chest pain, sudden breathlessness, a swollen painful leg, or a severe headache with changes in your '
     'sight. Tell us if you smoke or get migraines.'),
    ('drospirenone + ethinylestradiol', '', 'Contains two hormones that prevent pregnancy',
     'Get medical help at once for chest pain, sudden breathlessness, a swollen painful leg, or a severe headache with changes in your '
     'sight. Tell us if you smoke or get migraines.'),
    ('testosterone undecanoate', 'reandron', 'Replaces the hormone testosterone', 'Keep up your blood tests and your injection dates.'),
    ('tadalafil', 'cialis', *_FLOW),
    ('sildenafil', 'viagra, vedafil', *_FLOW),
    ('dutasteride + tamsulosin', 'duodart, doubluts', 'Shrinks the prostate and relaxes the muscle around it, which helps urine flow',
     'Can cause dizziness when you stand up. Tell your eye surgeon before a cataract operation. Anyone who is or could be pregnant should '
     'not touch a leaking capsule.'),
    ('tamsulosin', 'flomaxtra', 'Relaxes the muscle around the prostate, which helps urine flow',
     'Can cause dizziness when you stand up. Tell your eye surgeon before a cataract operation.'),
    ('oxybutynin', 'ditropan', 'Calms an overactive bladder',
     'Can cause a dry mouth, constipation or blurred vision. Tell us about any confusion or trouble passing urine.'),
    ('mirabegron', 'betmiga', 'Calms an overactive bladder', 'Can raise blood pressure. Tell us about trouble passing urine.'),
    ('methenamine hippurate', 'hiprex', 'Helps stop bacteria growing in the urine', "Don't take it with products that make urine less acidic, such as Ural."),
    ('melatonin', 'circadin', 'Helps the body get ready for sleep', "Can cause drowsiness: don't drive after taking it."),
    ('temazepam', 'temaze, temtabs, normison', 'Helps you sleep; works best for a short time', _CALMER),
    ('diazepam', 'valium, antenex', 'Calms the nervous system and relaxes muscles', _CALMER),
    ('oxazepam', 'serepax, murelax, alepam', 'Calms the nervous system', _CALMER),
    ('paroxetine', 'aropax', *_MOOD),
    ('fluvoxamine', 'luvox', *_MOOD),
    ('doxepin', 'deptran, sinequan', _MOOD[0], "Can cause drowsiness and a dry mouth. Don't stop it suddenly."),
    ('dosulepin', 'dothiepin, dothep, prothiaden', _MOOD[0], "Can cause drowsiness and a dry mouth. Don't stop it suddenly."),
    ('quetiapine', 'seroquel, seroquel xr', *_MIND),
    ('olanzapine', 'zyprexa', *_MIND),
    ('risperidone', 'risperdal', *_MIND),
    ('lithium carbonate', 'lithium, lithicarb, quilonum sr', 'Helps keep mood steady',
     'Keep up your blood tests. Contact us the same day if you are vomiting, have diarrhoea, or feel shaky or unsteady. Check with us before '
     'you take anti-inflammatory tablets such as ibuprofen.'),
    ('valproate', 'sodium valproate, valproate sodium, epilim, epilim ec', 'Calms overactive nerve signals in the brain',
     "Don't stop it suddenly. It can seriously harm an unborn baby: talk to us if you could become pregnant or are planning a family."),
    ('lamotrigine', 'lamictal', 'Calms overactive nerve signals in the brain', "Contact us the same day if you get a rash. Don't stop it suddenly."),
    ('levetiracetam', 'keppra', 'Calms overactive nerve signals in the brain', "Tell us about changes in mood or behaviour. Don't stop it suddenly."),
    ('carbamazepine', 'tegretol, tegretol cr', 'Calms overactive nerve signals',
     "Contact us the same day if you get a rash, a fever or mouth ulcers. Can stop the pill from working. Don't stop it suddenly."),
    ('phenytoin', 'dilantin', 'Calms overactive nerve signals in the brain',
     "Contact us the same day if you get a rash or feel unsteady. Can stop the pill from working. Don't stop it suddenly."),
    ('methylphenidate', 'ritalin, ritalin la, concerta, concerta extended release', *_FOCUS),
    ('lisdexamfetamine', 'vyvanse', *_FOCUS),
    ('dexamfetamine', 'dexamphetamine', *_FOCUS),
    ('levodopa + benserazide', 'madopar, madopar hbs', 'Tops up dopamine, a brain chemical that helps with movement',
     'Take it at the same times each day, and never stop it suddenly. Can cause dizziness when you stand up.'),
    ('pramipexole', 'sifrol, sifrol er', 'Acts like dopamine, a brain chemical that helps with movement',
     "Can cause sudden sleepiness: take care with driving. Tell us about strong new urges, such as to gamble, shop or eat. Don't stop it suddenly."),
    ('sumatriptan', 'imigran, sumatran, imigran fdt', *_TRIPTAN),
    ('rizatriptan', 'maxalt', *_TRIPTAN),
    ('oxycodone', 'endone, oxycontin', *_OPIOID),
    ('oxycodone + naloxone', 'targin', *_OPIOID),
    ('tapentadol', 'palexia, palexia sr', *_OPIOID),
    ('tramadol', 'tramal, tramal sr', *_OPIOID),
    ('diclofenac', 'voltaren, voltaren rapid', *_NSAID),
    ('naproxen', 'naprosyn, naprosyn sr', *_NSAID),
    ('ibuprofen', 'brufen, nurofen', _NSAID[0], _NSAID[1].replace(', such as ibuprofen', '')),
    ('indometacin', 'indomethacin, indocid, arthrexin', *_NSAID),
    ('fluticasone propionate', 'flixotide', *_INHALED),
    ('budesonide', 'pulmicort, pulmicort turbuhaler, pulmicort respules', *_INHALED),
    ('beclometasone', 'beclomethasone, qvar', *_INHALED),
    ('ciclesonide', 'alvesco', *_INHALED),
    ('terbutaline', 'bricanyl, bricanyl turbuhaler', 'Opens the airways quickly', 'Tell us if you need it more often than usual.'),
    ('montelukast', 'singulair', 'Reduces swelling in the airways', 'Tell us at once about changes in mood, behaviour or sleep.'),
    ('fluticasone furoate + umeclidinium + vilanterol', 'trelegy ellipta', *_PREVENTER),
    ('lansoprazole', 'zoton', *_ACID),
    ('potassium chloride', 'span-k, slow-k', 'Replaces potassium',
     "Swallow it whole with food and water. Keep up your blood tests. Don't use salt substitutes unless we have agreed to it."),
    ('magnesium aspartate', 'magmin', 'Tops up magnesium', 'Can cause loose bowel motions.'),
    ('thiamine', '', 'Vitamin B1: helps the nerves and brain work well', ''),
    ('folic acid', '', 'Vitamin B9: helps the body make healthy blood cells', ''),
    ('ferrous sulfate', 'ferro-gradumet, ferrograd', 'Replaces iron, which the body needs to make blood',
     'Can cause constipation and dark stools. Take it well apart from thyroid medicine and calcium. Keep it away from children.'),
    ('latanoprost', 'xalatan', _EYE[0], _EYE[1] + ' Can slowly darken the colour of the eye.'),
    ('latanoprost + timolol', 'xalacom', _EYE[0], _EYE[1] + ' Tell us if you have asthma or a slow heart rate.'),
    ('macrogol', 'movicol', 'Softens bowel motions by keeping water in them', 'Mix it with water as shown on the pack.'),
    ('docusate + senna', 'coloxyl with senna', 'Softens bowel motions and helps the bowel move', 'Tell us if you need it most days.'),
    ('betahistine', 'serc', 'Helps ease spinning dizziness', 'Tell us if you have had a stomach ulcer or asthma.'),
)
# Brands for rows of the first batch, added to other_names (the wording isn't touched).
MORE_NAMES = {
    'simvastatin': 'zocor, lipex', 'atorvastatin': 'atorvachol', 'ezetimibe (&) rosuvastatin': 'rosuzet composite pack',
    'aspirin': 'cardiprin, cartia, astrix', 'clopidogrel': 'iscover', 'perindopril': 'perindo', 'candesartan': 'candesan',
    'hydralazine': 'alphapress', 'indapamide': 'natrilix sr', 'metoprolol': 'minax', 'digoxin': 'lanoxin pg', 'flecainide': 'tambocor',
    'sotalol': 'sotacor', 'glyceryl trinitrate': 'anginine, transiderm-nitro, nitrolingual pumpspray', 'metformin': 'diabex xr',
    'gliclazide': 'diamicron mr', 'allopurinol': 'progout', 'colchicine': 'colgout, lengout', 'paracetamol': 'panamax, dymadon p',
    'omeprazole': 'acimax', 'sertraline': 'sertra', 'fluoxetine': 'lovan', 'salbutamol': 'ventolin nebules',
    'colecalciferol': 'cholecalciferol',
}


def ensure_table() -> bool:
    """Create and fill the table if it isn't there; an existing one is never changed. True if made now."""
    from app.services import mapping_service
    if mapping_service.get_table(TABLE):
        return False
    mapping_service.create_table(TABLE, 'Care plan: medicine information', ABOUT)
    for col, col_type in COLUMNS:
        mapping_service.column_add(TABLE, col, col_type)
    for generic, other, does, know in DEFAULTS:
        other = ', '.join(n for n in (other, MORE_NAMES.get(generic)) if n)
        mapping_service.row_insert(TABLE, {'generic': generic, 'other_names': other or None, 'what_it_does': does,
                                           'good_to_know': know or None, 'approved': False, 'source': _DRAFT})
    return True


def add_missing() -> tuple[int, int]:
    """Add to a table made earlier what it doesn't have: new medicines, unapproved, and MORE_NAMES for its own rows.
    A name any row already answers to is left with it, and no wording is changed. (rows added, names added)"""
    from app.services import mapping_service
    rows, _total = mapping_service.get_rows(TABLE, page=1, per_page=5000)
    def split(v): return [_norm(n) for n in str(v or '').split(',') if n.strip()]
    taken = {n for r in rows for n in [_norm(r.get('generic')), *split(r.get('other_names'))]}
    new_rows = new_names = 0
    for r in rows:
        more = [n for n in split(MORE_NAMES.get(str(r.get('generic') or '').strip().lower())) if n not in taken]
        if more:
            mapping_service.cell_update(TABLE, r['id'], 'other_names', ', '.join(filter(None, [r.get('other_names'), *more])))
            taken.update(more)
            new_names += len(more)
    from app.services import care_plan_wording as wording
    removed = {_norm(n) for n in wording.earlier('medicines')}
    for generic, other, does, know in DEFAULTS:
        if _norm(generic) in taken or _norm(generic) in removed:
            continue
        names = [n for n in split(other) if n not in taken]
        mapping_service.row_insert(TABLE, {'generic': generic, 'other_names': ', '.join(names) or None, 'what_it_does': does,
                                           'good_to_know': know or None, 'approved': False, 'source': _DRAFT})
        taken.update([_norm(generic), *names])
        new_rows += 1
    return new_rows, new_names


# ── Matching ──────────────────────────────────────────────────────────────────

def _norm(s) -> str:
    """Lower case, single spaces, and one way of writing a combination."""
    s = re.sub(r'\s*\(&\)\s*|\s*\+\s*|\s+&\s+', ' + ', str(s or '').lower())
    return ' '.join(s.split())


def _combination(name: str) -> bool:
    """More than one medicine in the product, by its name: "5mg;10mg", "200/6", "5mg/10mg" (not "5mg/2.5mL"), "a + b"."""
    return bool(re.search(r' \+ |;|\d\s*/\s*\d|\d\s*(mg|mcg|g)\s*/\s*[\d.]+\s*(mg|mcg|g)\b|\b(plus|with|and)\b', name))


def load(approved_only: bool = True) -> dict[str, dict]:
    """{name: row} for every name a row answers to. A name two rows claim belongs to neither."""
    from app.services import mapping_service
    if not mapping_service.get_table(TABLE):
        return {}
    rows, _total = mapping_service.get_rows(TABLE, page=1, per_page=5000)
    out, twice = {}, set()
    for r in rows:
        names = [_norm(r.get('generic'))] + [_norm(n) for n in str(r.get('other_names') or '').split(',')]
        row = {'generic': names[0], 'does': ' '.join(str(r.get('what_it_does') or '').split()),
               'know': ' '.join(str(r.get('good_to_know') or '').split()),
               'approved': str(r.get('approved')).strip().lower() in ('true', '1', 't', 'yes', 'y')}
        for n in {n for n in names if n}:
            if n in out:
                twice.add(n)
            out[n] = row
    for n in twice:
        current_app.logger.warning('medicine information: "%s" is in two rows, so neither is used', n)
        out.pop(n)
    return {n: r for n, r in out.items() if r['approved'] or not approved_only}


def generics(product_ids: list[int]) -> dict[int, str]:
    """The approved generic name of each product, where the practice has one."""
    from app.models.drug_mapping import DrugMapping
    ids = {i for i in product_ids if i}
    if not ids:
        return {}
    return {m.product_id: _norm(m.generic_name) for m in
            DrugMapping.query.filter(DrugMapping.product_id.in_(ids), DrugMapping.approved.is_(True)).all()}


def match(name: str, generic: str | None, info: dict[str, dict]) -> dict | None:
    """The row for a medicine: by its generic name if the practice has mapped the product, otherwise by a
    name in the table followed by a strength ("CRESTOR 40MG TABLET"). No guess for anything else."""
    if generic:
        return info.get(generic)
    text = _norm(name)
    for m in reversed(list(re.finditer(r' (?=\d)', text))):        # the longest name first
        row = info.get(text[:m.start()])
        if row:
            # A product with two medicines in it is never described as one of them.
            return row if _combination(text) == (' + ' in row['generic']) else None
    return None


def describe(medicines: list[dict]) -> list[dict]:
    """The medicines with 'does' and 'know' added, blank where there is no approved row."""
    info = load()
    by_product = generics([m.get('product_id') for m in medicines]) if info else {}
    out = []
    for m in medicines:
        row = match(m['name'], by_product.get(m.get('product_id')), info) or {}
        out.append({**m, 'does': row.get('does', ''), 'know': row.get('know', '')})
    return out
