"""Core 0.2.25 and 0.2.26 (ADR-289, ADR-290): labelled numbers, clinic contacts and slips. Invented values only."""
import bps_redaction
import pytest

from test_core_0222_own_names_any_case import _redactor


def test_the_pinned_core_is_0226():
    assert tuple(int(p) for p in bps_redaction.__version__.split('.')) >= (0, 2, 26)


@pytest.mark.parametrize('text, gone', [
    ('Tumbleby Imaging ABN 51 824 753 556', '824'),
    ('Lab ID 123456789 collected today', '123456789'),
    ('Claim Number: 1234/56789', '56789'),
    ('reviewed by dr Quillfeather today', 'Quillfeather'),
])
def test_numbers_and_unlisted_clinicians_go(text, gone):
    r = _redactor()
    assert gone not in r.prompt(text, 1001, r.vault('k'))


def test_results_and_doses_stay():
    r = _redactor()
    text = 'HbA1c 7.2% on metformin 1000 mg, eGFR 58, BP 132/78'
    assert r.prompt(text, 1001, r.vault('k')) == text


def test_a_records_own_contacts_go():
    r = _redactor()
    out = r.record({'notes': ['See www.tumbleby.example.com.au or call 1300 555 012']}, 1001, r.vault('k'))[0]['notes'][0]
    assert 'tumbleby' not in out and '1300 555 012' not in out
