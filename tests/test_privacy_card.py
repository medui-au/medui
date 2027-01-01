"""The privacy card says which redaction core and detector a run used."""
from app.services.privacy_check_service import card_from_precheck


def test_the_card_says_which_redaction_core_a_run_used():
    from bps_redaction import __version__
    from app.services.checker import scan
    pre = {'top_tier': None, 'hits': [], 'detector_version': 'v', 'scanned_ms': 1}
    assert card_from_precheck({**pre, 'core_version': '0.2.26'})['core_version'] == '0.2.26'
    assert card_from_precheck(pre)['core_version'] is None            # an older run: not today's version
    assert scan.CORE_VERSION == __version__


def test_a_check_records_the_redaction_core(monkeypatch):
    from types import SimpleNamespace
    from app.services.checker import scan
    monkeypatch.setattr(scan, 'redactor', lambda: SimpleNamespace(verdict=lambda text, pid: {'top_tier': None, 'hits': [], 'detector_version': 'v'}))
    out = scan.scan('Invented text', None)
    assert out['core_version'] == scan.CORE_VERSION and out['detector_version'] == 'v'
