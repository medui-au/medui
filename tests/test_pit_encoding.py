"""PIT files are written as Best Practice reads them: Windows-1252, with the RTF body in plain
ASCII (ADR-194). Before, the file was UTF-8, so an em dash showed in BP as 'â€”'. All values
are invented."""
from types import SimpleNamespace

import pytest
from flask import Flask
from striprtf.striprtf import rtf_to_text

from app.utils import pit_utils

PATIENT = {'SURNAME': 'Example', 'FIRSTNAME': 'José', 'INTERNALID': 4242, 'DOB': '1950-01-01',
           'GENDER': 'Female', 'PHONE_MOBILE': '0400 000 000', 'ADDRESS': '1 Invented St',
           'MEDICARENO': '1234567890 1'}
USER = SimpleNamespace(title='Dr', display_name='Invented Doctor', bpsdb_provider_no='1234567A')
TITLE = '[CHATBOT] Cholesterol and statin discussion — 2026-09-20'
BODY = 'LDL ≥ 2.5 mmol/L — “target” met at 37 °C, 5 µg; next → review ✓ 🙂'


def test_rtf_body_is_ascii_and_reads_back_as_written():
    rtf = pit_utils.text2rtf(BODY)
    assert rtf.isascii()
    assert "\\'97" in rtf and '\\u8805' in rtf                       # — as Windows-1252, ≥ as Unicode
    back = rtf_to_text(rtf, encoding='cp1252')
    for part in ('LDL ≥ 2.5', '— “target”', '37 °C', '5 µg', '→ review ✓'):
        assert part in back, part


def test_to_cp1252_keeps_what_it_can_and_stands_in_for_the_rest():
    assert pit_utils.to_cp1252('a — b “c” é °') == 'a — b “c” é °'
    assert pit_utils.to_cp1252('\u2265 \u2264 \u2192 \u2011 x\u200by') == '>= <= -> - xy'
    assert pit_utils.to_cp1252('a\u00a0b') == 'a\u00a0b'                     # in Windows-1252: kept
    assert pit_utils.to_cp1252('🙂ok') == 'ok'
    pit_utils.to_cp1252(BODY).encode('cp1252')                          # never fails


def test_the_written_file_shows_the_title_and_body_correctly_in_windows_1252(tmp_path, monkeypatch):
    from app.models.system_setting import SystemSetting
    monkeypatch.setattr(SystemSetting, 'get', classmethod(lambda cls, k, d=None: str(tmp_path)))
    app = Flask(__name__)
    app.config['PIT_EXPORT_ENABLED'] = True
    with app.app_context():
        assert pit_utils.send_as_pit(PATIENT, TITLE, BODY, USER)
    raw = next(tmp_path.iterdir()).read_bytes()
    assert b'\xe2\x80\x94' not in raw                                   # no UTF-8 em dash anywhere
    text = raw.decode('cp1252')
    assert f'205 Name of Test :        {TITLE} ' in text               # the title BP files it under
    assert '100 Start Patient :       Example, José' in text
    body_line = next(line for line in text.split('\r\n') if line.startswith('301 '))
    assert body_line.isascii() and '— “target”' in rtf_to_text(body_line[4:], encoding='cp1252')
    assert '\r\n' in text and '\n\n' not in text.replace('\r\n', '')    # Windows line ends kept


def _read_rtf(rtf):
    """The characters a reader gets from our escapes: a number runs to the first non-digit, one space after it belongs to it,
    and the one character after that is the fallback, skipped."""
    import re
    out, i = [], 0
    while i < len(rtf):
        if m := re.compile(r'\\u(-?\d+) ?').match(rtf, i):
            out.append(int(m[1]) % 65536)
            i = m.end() + 1
        elif m := re.compile(r"\\'(..)").match(rtf, i):
            out.append(ord(bytes([int(m[1], 16)]).decode('cp1252')))
            i = m.end()
        else:
            out.append(ord(rtf[i]))
            i += 1
    return b''.join(u.to_bytes(2, 'little') for u in out).decode('utf-16-le')


@pytest.mark.parametrize('text', ['6.9 × 10⁹/L', 'CO₂ 24', 'CHA₂DS₂-VASc', 'B₁₂ 250', '10⁻⁶', '5\u202fmg', '250\u2009mcg', '1\u202f500\u202fmL', '≥\u202f5', 'a\u2011b', '①2', '😀3'])
def test_nothing_beside_an_escaped_character_is_lost_or_changed(text):
    """"10⁹/L" reached Best Practice with a Chinese character for "⁹/", and "5 mg" with a narrow space would have been "5 g" (ADR-279)."""
    assert _read_rtf(pit_utils._rtf_escape_non_ascii(text)) == text

