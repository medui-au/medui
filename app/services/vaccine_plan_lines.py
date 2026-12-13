"""The NIP vaccine lines a decisions page offers for the plan (ADR-231).

The eligibility rules are vaccine_eligibility_service's; this only says which results are offered to the
doctor, in what words they would print, and which are already recorded. Nothing here is sent to the AI.
"""
import logging

KEY = 'nip.'
NAMES = {'Influenza': 'Flu (influenza) vaccine', 'COVID-19': 'COVID-19 vaccine', 'Pneumococcal': 'Pneumococcal (pneumonia) vaccine',
         'Varicella Zoster': 'Shingles vaccine (Shingrix)', 'RSV': 'RSV (respiratory syncytial virus) vaccine'}
_log = logging.getLogger(__name__)


def _doses(r: dict) -> str:
    """The schedule's doses, in words for the patient."""
    v = r['vaccine']
    if v == 'Influenza':
        return 'one dose each year, usually from April'
    if v == 'COVID-19':
        return 'a dose about every 6 months' if r['eligibility_basis'] == 'Age 75+' else 'one dose a year'
    if v == 'Varicella Zoster':
        return 'the second of two doses' if r['last_dose_product'] == 'Shingrix' else 'two doses, 2 to 6 months apart'
    if v == 'Pneumococcal' and r['last_dose_date']:
        return 'a single dose of the newer vaccine (Capvaxive)'      # an earlier one was an older vaccine
    return 'a single dose'


def lines(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """(lines to offer, unticked; what is already recorded) from the eligibility results."""
    offer, recorded = [], []
    for r in rows:
        if not r['eligible_for_funded_dose']:
            continue
        name, last = NAMES.get(r['vaccine'], r['vaccine']), r['last_dose_date']
        if not r['dose_due_now']:
            recorded.append(f"{name}{f' ({last})' if last else ''}")
            continue
        funded = 'May be government-funded: your doctor will confirm.' if r.get('possibly_eligible') else 'Government-funded for you.'
        offer.append({'key': KEY + r['vaccine'].lower().replace(' ', '_').replace('-', '_'), 'kind': 'vaccine',
                      'label': f"{name}: {_doses(r)}. {funded} " + (f'Last dose in our records: {last}.' if last else 'None in our records.'),
                      'ticked': False, 'note': r['note']})
    return offer, recorded


def for_patient(patient_id: int) -> dict:
    """{'items', 'recorded', 'failed', 'schedule'} for the page. A failed read is said, never shown as none."""
    from app.services import vaccine_eligibility_service as nip
    from app.services.patient_json_service import PatientJsonService
    try:
        items, recorded = lines(PatientJsonService().get_atomic_block('vaccine_eligibility', patient_id))
        failed = False
    except Exception as e:  # BPSDB boundary: the rest of the page still works
        _log.warning('vaccine eligibility unavailable for the decisions page: %s', type(e).__name__)
        items, recorded, failed = [], [], True
    return {'items': items, 'recorded': recorded, 'failed': failed, 'schedule': nip.SCHEDULE_TEXT}
