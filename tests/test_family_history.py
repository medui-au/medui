"""Family history for the patient page and the AI (upstream ADR-247)."""
import pytest

from app.services.clinical_service import ClinicalService
from app.services.patient_json_service import PatientJsonService
from app.sql.query_loader import load_query


def _read(monkeypatch, fn):
    monkeypatch.setattr(ClinicalService, 'get_family_history', staticmethod(fn))
    return PatientJsonService(repo=object())


def test_deleted_entries_are_left_out():
    assert 'RECORDSTATUS = 1' in load_query('patient_family_history')


def test_the_block_holds_the_entries(monkeypatch):
    rows = [{'RELATIONNAME': 'Mother', 'CONDITION': 'Type 2 diabetes', 'DISEASECOMMENT': None},
            {'RELATIONNAME': 'Brother', 'CONDITION': 'Bowel cancer', 'DISEASECOMMENT': ' aged 52'}]
    svc = _read(monkeypatch, lambda pid: {'detail': rows, 'overview': None})
    assert svc.get_atomic_block('fh', 1) == ['Mother - Type 2 diabetes', 'Brother - Bowel cancer aged 52']
    rows.clear()
    assert svc.get_atomic_block('fh', 1) == ["No relatives' conditions recorded"]


def test_a_failed_read_is_never_no_history(monkeypatch):
    def fail(pid):
        raise RuntimeError('invented failure')
    with pytest.raises(RuntimeError):
        _read(monkeypatch, fail).get_atomic_block('fh', 1)
