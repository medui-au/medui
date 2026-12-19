"""Family history for the patient page and the AI (upstream ADR-247)."""
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader

from app.services.clinical_service import ClinicalService
from app.services.patient_json_service import PatientJsonService
from app.sql.query_loader import load_query


def test_deleted_entries_are_left_out():
    assert 'RECORDSTATUS = 1' in load_query('patient_family_history')


def test_family_history_block_holds_everything_the_page_shows(monkeypatch):
    """The AI was told "No family history recorded" for everyone: a wrong section name, its error hidden (upstream ADR-247)."""
    svc = PatientJsonService(repo=object())
    data = {'detail': [{'RELATIONNAME': 'Mother', 'CONDITION': 'Type 2 diabetes', 'DISEASECOMMENT': None},
                       {'RELATIONNAME': 'Brother', 'CONDITION': 'Bowel cancer', 'DISEASECOMMENT': ' aged 52'}],
            'overview': {'ADOPTED': 0, 'MATALIVE': 2, 'MATAGEATDEATH': 0, 'MATCAUSEOFDEATH': '   ', 'PATALIVE': 2,
                         'PATAGEATDEATH': 71, 'PATCAUSEOFDEATH': 'stroke   ', 'FHCOMMENT': 'No breast cancer\r\n\r\nAunt had gout '}}
    monkeypatch.setattr(ClinicalService, 'get_family_history', staticmethod(lambda pid: data))
    assert svc._get_family_history(1) == ['Mother died', 'Father died aged 71 of stroke', 'Mother - Type 2 diabetes',
                                          'Brother - Bowel cancer aged 52', 'Comment: No breast cancer; Aunt had gout']
    data['detail'] = []                                  # a comment alone is still family history
    data['overview'] = {'ADOPTED': 1, 'MATALIVE': 1, 'PATALIVE': 0, 'FHCOMMENT': 'Unknown'}
    assert svc._get_family_history(1) == ['Adopted', 'Comment: Unknown']
    for nothing in ({'ADOPTED': 0, 'MATALIVE': 1, 'PATALIVE': 0, 'FHCOMMENT': ' '}, None):
        data['overview'] = nothing
        assert svc._get_family_history(1) == ['No family history recorded']

    def fail(pid):
        raise RuntimeError('invented failure')
    monkeypatch.setattr(ClinicalService, 'get_family_history', staticmethod(fail))
    with pytest.raises(RuntimeError):                    # never "none recorded"
        svc._get_family_history(1)


def test_the_family_history_card_leaves_out_what_is_not_recorded():
    env = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / 'app' / 'templates'), autoescape=True)
    env.filters['clinical_date'] = lambda v: v
    env.globals['url_for'] = lambda *a, **k: '#'
    card = env.get_template('clinical/macros/clinical_components.html').module.render_family_history
    body = ' '.join(str(card({'detail': [], 'overview': {'ADOPTED': 0, 'MATALIVE': 2, 'MATAGEATDEATH': 0, 'MATCAUSEOFDEATH': '  ',
                    'PATALIVE': 2, 'PATAGEATDEATH': 71, 'PATCAUSEOFDEATH': 'stroke  ', 'FHCOMMENT': 'No gout'}})).split())
    assert 'Mother deceased.' in body and 'Father deceased (age 71) of stroke.' in body
    assert '<strong>Comment:</strong> No gout' in body and 'Legacy' not in body
