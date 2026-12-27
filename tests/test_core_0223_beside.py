"""Core 0.2.23 (ADR-281): dates of birth, IDs and names told by what stands beside them. Invented values only."""
import bps_redaction
import pytest

from test_core_0222_own_names_any_case import _redactor


def test_the_pinned_core_is_0223():
    assert tuple(int(p) for p in bps_redaction.__version__.split('.')) >= (0, 2, 23)


@pytest.mark.parametrize('text, gone', [
    ('Birthdate:03/07/1950Sex:F  Collected 4 May', '03/07/1950'),
    ('Seen with her grandson Zephyrino today', 'Zephyrino'),
])
def test_what_stands_beside_it_tells(text, gone):
    r = _redactor()
    v = r.vault('k')
    out = r.prompt(text, 1001, v)
    assert gone not in out
    assert r.deredact(out, v.get_reverse_map()).text == text


def test_family_history_is_not_taken_as_a_name():
    r = _redactor()
    text = 'Family history: Sister Breast Cancer'
    assert r.prompt(text, 1001, r.vault('k')) == text
