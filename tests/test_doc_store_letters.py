"""Sent letters: the doctor's part only (ADR-196). Pure functions; every letter here is invented."""
from app.services import doc_store_letters as letters

LETTERHEAD = """Invented Medical Centre
1 Example Street EXAMPLETOWN QLD 4000
ABN 00 000 000 000
Practice Nurses:
Nurse One, Nurse Two
"""

REFERRAL = LETTERHEAD + """
Dear Dr Specialist,

Re: Mr Invented Person, 1 Nowhere Road, Exampletown
DOB: 01/01/1950   Medicare: 0000000000   DVA:

Thank you for seeing this man with three months of exertional chest tightness.
Medications: I have started a low dose of an invented beta blocker.
ECG today showed sinus rhythm.

Past History:
|Hypertension||
Allergies:
Nil known
Current Medications:
Invented tablet 10 mg daily

Yours sincerely,



Dr Invented Doctor
MBBS FRACGP
Provider Number 000000X

Invented pasted report: lipids, renal function and full blood count.
""" + 'Result line\n' * 200


def test_keeps_the_doctors_part_and_the_signature():
    b = letters.body(REFERRAL)
    assert b.kind == 'cut' and b.cut
    assert b.text.startswith('Dear Dr Specialist,')
    assert 'exertional chest tightness' in b.text
    assert 'started a low dose' in b.text                 # a single 'Medications:' line is the doctor's
    assert b.text.rstrip().endswith('Provider Number 000000X')
    assert 'Yours sincerely,\nDr Invented Doctor\nMBBS FRACGP' in b.text
    for gone in ('ABN', 'Practice Nurses', 'Past History', 'Hypertension', 'Invented tablet',
                 'pasted report', 'Result line'):
        assert gone not in b.text
    assert len(b.text) < len(REFERRAL) / 5


def test_cut_at_the_sign_off_when_there_is_no_template_summary():
    text = LETTERHEAD + '\nDear Sir,\n\nPlease see this patient about a rash.\n\nKind regards,\n\nDr Invented\n\nAttached report\n'
    b = letters.body(text)
    assert b.kind == 'cut'
    assert b.text == 'Dear Sir,\n\nPlease see this patient about a rash.\n\nKind regards,\nDr Invented'


def test_signature_stops_at_a_blank_line_and_a_limit():
    text = 'Re: Invented\n\nBody text.\n\nYours faithfully,\n\nName\nOne\nTwo\nThree\nFour\nFive\n'
    b = letters.body(text)
    assert b.text.endswith('Yours faithfully,\nName\nOne\nTwo\nThree')


def test_health_summary_printout_has_no_doctors_part():
    text = 'Patient Health Summary\nInvented Person\nAllergies/Adverse reactions:\nCurrent Medications:\n'
    b = letters.body(text)
    assert b == letters.Body('', True, 'health_summary')
    # a health summary attached after a letter is not a printout: the letter is cut as usual
    b = letters.body('Dear Dr X,\n\nA few words.\n\nYours sincerely,\nDr Y\n\nPatient Health Summary\nMore\n')
    assert b.kind == 'cut' and 'Patient Health Summary' not in b.text


def test_letters_the_rule_cannot_place_are_kept_whole():
    no_opening = LETTERHEAD + '\nTo whom it may concern,\nThis person attended today.\n'
    assert letters.body(no_opening) == letters.Body(no_opening, False, 'whole')
    plain = 'Dear Dr X,\nShort note with nothing after it.'
    assert letters.body(plain) == letters.Body(plain, False, 'whole')
    assert letters.body('') == letters.Body('', False, 'whole')


def test_a_doctors_history_heading_does_not_cut_the_letter():
    text = ('Dear Team,\n\n**History**\nTwo days of fever.\n**Examination**\nUnwell.\n'
            'History:\nInvented history\nMedications:\nNone\nAllergies:\nNil\n\nYours sincerely,\nDr Z\n')
    b = letters.body(text)
    assert 'Two days of fever.' in b.text and 'Unwell.' in b.text
    assert 'Allergies' not in b.text and b.text.endswith('Yours sincerely,\nDr Z')
