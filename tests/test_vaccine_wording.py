"""NIP eligibility wording (ADR-110): neutral, schedule-and-record wording. Invented doses only."""
import re
from datetime import date

from app.services import vaccine_eligibility_service as v

TODAY = date(2026, 10, 24)
ADVICE = re.compile(r"\b(you|your|overdue|worth|consider|book|promptly|benefit|should)\b", re.I)


def dose(d, brand='Shingrix'):
    return {'date': d, 'brand_name': brand, 'generic_name': brand}


def notes():
    rows = [
        v._eval_influenza(70, False, TODAY, []), v._eval_influenza(70, False, TODAY, [dose(date(2026, 4, 1), 'Fluad')]),
        v._eval_influenza(30, False, TODAY, []), v._eval_influenza(30, True, TODAY, []),
        v._eval_covid(80, False, set(), {}, set(), set(), TODAY, []),
        v._eval_covid(80, False, set(), {}, set(), set(), TODAY, [dose(date(2025, 1, 1), 'Comirnaty')]),
        v._eval_covid(40, False, set(), {}, set(), set(), TODAY, [dose(date(2026, 6, 1), 'Comirnaty')]),
        v._eval_covid(40, False, {5}, {5: 'RISK CONDITION'}, {5}, set(), TODAY, []),
        v._eval_covid(70, False, set(), {}, set(), set(), TODAY, []), v._eval_covid(55, True, set(), {}, set(), set(), TODAY, []),
        v._eval_covid(10, False, set(), {}, set(), set(), TODAY, []),
        v._eval_pneumococcal(70, False, set(), {}, set(), set(), TODAY, []),
        v._eval_pneumococcal(70, False, set(), {}, set(), set(), TODAY, [dose(date(2026, 3, 1), 'Prevenar 13')]),
        v._eval_pneumococcal(70, False, set(), {}, set(), set(), TODAY, [dose(date(2020, 3, 1), 'Prevenar 13')]),
        v._eval_pneumococcal(40, False, {5}, {5: 'RISK CONDITION'}, {5}, set(), TODAY, []),
        v._eval_pneumococcal(40, False, {5}, {5: 'RISK CONDITION'}, set(), {5}, TODAY, []),
        v._eval_pneumococcal(40, False, set(), {}, set(), set(), TODAY, []),
        v._eval_zoster(70, False, set(), {}, set(), set(), TODAY, []),
        v._eval_zoster(70, False, set(), {}, set(), set(), TODAY, [dose(date(2026, 10, 1))]),
        v._eval_zoster(70, False, set(), {}, set(), set(), TODAY, [dose(date(2026, 7, 1))]),
        v._eval_zoster(70, False, set(), {}, set(), set(), TODAY, [dose(date(2025, 1, 1))]),
        v._eval_zoster(70, False, set(), {}, set(), set(), TODAY, [dose(date(2026, 1, 1)), dose(date(2025, 9, 1))]),
        v._eval_zoster(70, False, set(), {}, set(), set(), TODAY, [dose(date(2015, 1, 1), 'Zostavax')]),
        v._eval_zoster(40, False, {5}, {5: 'RISK CONDITION'}, {5}, set(), TODAY, []),
        v._eval_zoster(40, False, {5}, {5: 'RISK CONDITION'}, set(), {5}, TODAY, []),
        v._eval_zoster(40, False, set(), {}, set(), set(), TODAY, []),
    ]
    for age in (80, 65, 55, 30):
        rows.append(v._eval_rsv(age, False, {5}, {5}, TODAY, []))
    rows.append(v._eval_rsv(62, True, set(), set(), TODAY, []))
    rows.append(v._eval_rsv(80, False, set(), set(), TODAY, [dose(date(2025, 6, 1), 'Arexvy')]))
    return rows


def test_no_patient_addressed_or_advisory_wording():
    for r in notes():
        for field in ('note', 'eligibility_basis', 'product'):
            text = r.get(field) or ''
            assert not ADVICE.search(text), (r['vaccine'], text)


def test_rules_unchanged():
    assert v._eval_influenza(70, False, TODAY, [])['dose_due_now'] is True
    assert v._eval_zoster(70, False, set(), {}, set(), set(), TODAY, [dose(date(2025, 1, 1))])['dose_due_now'] is True
    assert v._eval_rsv(65, False, set(), set(), TODAY, [])['eligible_for_funded_dose'] is False


def test_covid_nip_groups():
    c = lambda age, atsi=False, risk=False: v._eval_covid(age, atsi, {5} if risk else set(), {5: 'X'}, {5}, set(), TODAY, [])
    assert c(80)['eligible_for_funded_dose'] and 'two doses a year' in c(80)['note']
    assert c(70)['eligible_for_funded_dose'] and 'one dose a year' in c(70)['note']
    assert c(55, atsi=True)['eligible_for_funded_dose']
    assert not c(55)['eligible_for_funded_dose']                 # 50-64 without ATSI or risk: not funded
    assert c(40, risk=True)['eligible_for_funded_dose'] and not c(40, risk=True)['confirm_with_gp']
    assert c(40, risk=True)['note'].startswith('Funded: a recorded condition (X) is a severe immunocompromise.')
    # ADR-203: a possibly eligible code (severe only during or soon after treatment): the doctor decides.
    maybe = v._eval_covid(40, False, {6}, {6: 'INVENTED LYMPHOMA'}, set(), {6}, TODAY, [])
    assert maybe['eligible_for_funded_dose'] and maybe['confirm_with_gp'] and maybe['possibly_eligible']
    assert maybe['note'].startswith('Possibly funded: a recorded condition (INVENTED LYMPHOMA)')
    assert maybe['note'].endswith('Confirm eligibility against the NIP schedule.')
    assert maybe['matched_conditions'] == ['INVENTED LYMPHOMA']
    assert not c(70, risk=True)['matched_conditions']             # age-based: no condition named
    assert not c(16, risk=True)['eligible_for_funded_dose']      # under 18
    # ADR-186: a second dose in the year, and the unfunded 18–64 group.
    for row in (c(70), c(55, atsi=True)):
        assert 'second dose in the year with a medical risk condition' in row['note']
    assert 'The schedule allows a second dose in the year.' in c(40, risk=True)['note']
    assert 'second dose' not in c(80)['note']
    plain = c(40)
    assert not plain['eligible_for_funded_dose'] and plain['eligibility_basis'] == 'Age 18–64 without severe immunocompromise'
    assert 'Not funded under the NIP' in plain['note'] and 'a dose each year as an option' in plain['note']
    assert 'Handbook' in c(16)['note']
    six_months_ago = [dose(date(2026, 4, 1), 'Comirnaty')]
    assert v._eval_covid(80, False, set(), {}, set(), set(), TODAY, six_months_ago)['dose_due_now'] is True
    assert v._eval_covid(70, False, set(), {}, set(), set(), TODAY, six_months_ago)['dose_due_now'] is False


def test_eligible_and_possibly_eligible_conditions():
    """ADR-203: an eligible code is funded with no confirm; a possibly eligible code is possibly
    funded, the doctor decides; both carry the schedule advisory. Invented codes."""
    for ev in (v._eval_pneumococcal, v._eval_zoster):
        yes = ev(40, False, {5}, {5: 'CONDITION A'}, {5}, set(), TODAY, [])
        assert yes['eligible_for_funded_dose'] and not yes['confirm_with_gp'] and not yes['possibly_eligible']
        assert yes['note'].startswith('Funded: ') and 'CONDITION A' in yes['note']
        maybe = ev(40, False, {6}, {6: 'CONDITION B'}, {5}, {6}, TODAY, [])
        assert maybe['confirm_with_gp'] and maybe['possibly_eligible']
        assert maybe['note'].startswith('Possibly funded: ') and 'the doctor decides' in maybe['note']
        both = ev(40, False, {5, 6}, {5: 'CONDITION A', 6: 'CONDITION B'}, {5}, {6}, TODAY, [])
        assert not both['possibly_eligible'] and both['matched_conditions'] == ['CONDITION A']
        for r in (yes, maybe):
            assert r['note'].endswith('Confirm eligibility against the NIP schedule.')
        assert not ev(40, False, set(), {}, {5}, {6}, TODAY, [])['eligible_for_funded_dose']
