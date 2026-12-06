"""Core 0.2.22 (ADR-208): the patient's own first name, surname and preferred name in any case. Invented values only."""
import bps_redaction


def _redactor(**demo):
    from bps_redaction import Redactor, StaticLists
    from bps_redaction.adapters.fixture import FixtureSource
    data = {'patients': {'1001': {'demographics': {
        'FIRSTNAME': 'Hazel', 'MIDDLENAME': 'May', 'SURNAME': 'Pennyworth',
        'NAME': 'Mrs Hazel Pennyworth', 'PREFERREDNAME': 'Rose', 'DOB': '1950-07-03', **demo}}}}
    return Redactor(FixtureSource(data), lists=StaticLists({}))


def test_the_pinned_core_is_0222():
    assert tuple(int(p) for p in bps_redaction.__version__.split('.')) >= (0, 2, 22)


def test_own_names_go_in_lower_case_and_come_back():
    r = _redactor()
    text = 'phone call from hazel; rose rang; re: pennyworth.'
    v = r.vault('k')
    out = r.prompt(text, 1001, v)
    for piece in ('hazel', 'rose', 'pennyworth'):
        assert piece not in out
    assert r.deredact(out, v.get_reverse_map()).text.lower() == text.lower()


def test_middle_name_and_plural_keep_the_old_rule():
    r = _redactor()
    text = 'the dose may be reduced; roses in the garden.'
    assert r.prompt(text, 1001, r.vault('k')) == text


def test_an_email_with_the_name_goes_whole():
    r = _redactor()
    out = r.prompt('write to hazel.pennyworth@example.net today', 1001, r.vault('k'))
    assert '@' not in out and 'example' not in out and '[Redacted Email' in out
