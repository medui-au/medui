"""Documents to Best Practice as a PDF in an HL7 .oru file (ADR-225). Invented people throughout."""
import base64
import io
import os
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from xml.dom import minidom

import pytest
from flask import Flask

from app.services import document_html as docs
from app.services import document_rtf as rtf
from app.services.document_pdf import make_pdf
from app.services import oru_service as oru
from tests.test_practice_protocols import _client, ctx, needs_db  # noqa: F401

try:
    import pymupdf      # reads the PDFs back. AGPL, so never in requirements.txt: install it yourself to run these tests
except ImportError:
    class pymupdf:      # noqa: N801
        @staticmethod
        def open(*_):
            pytest.skip('needs PyMuPDF to read the PDF back')

PATIENT = {'SURNAME': 'Patient', 'FIRSTNAME': 'Test', 'DOB': '2001-01-01', 'MEDICARENO': '2951 invented', 'ADDRESS': '1 Example Rd'}
DOCTOR = SimpleNamespace(display_name='Al', bp_display_name='Dr. Alexandra Example', title='Dr.', bpsdb_provider_no='123456 7a')
NOW = datetime(2026, 12, 13, 9, 54, 49, tzinfo=timezone(timedelta(hours=10)))
PDF = b'%PDF-1.4 invented'


@pytest.fixture
def app(monkeypatch, tmp_path):
    store = {'general.practice_name': 'Example & Sons Practice', 'oru_export_path': '', 'pit_export_path': str(tmp_path)}
    monkeypatch.setattr(oru.SystemSetting, 'get', staticmethod(lambda k, d=None: store.get(k, d)))
    app = Flask(__name__)
    with app.app_context():
        yield store


def _message(**kw):
    args = dict(patient=PATIENT, title='Care Plan', user=DOCTOR, payloads=[oru.Payload('pdf', PDF)], practice='Example Practice', now=NOW)
    return oru.build_message(**{**args, **kw})


def _fields(message):
    out = {}
    for s in message.split('\r'):
        f = s.split('|')
        out.setdefault(f[0], []).append([f[0], '|'] + f[1:] if f[0] == 'MSH' else f)
    return out


def _pdf_text(pdf):
    return [unicodedata.normalize('NFKC', ' '.join(p.get_text().split())) for p in pymupdf.open('pdf', pdf)]


# ── The message ───────────────────────────────────────────────────────────────

def test_the_segments_best_practice_reads(app):
    m = _message()
    assert m.endswith('\r') and '\n' not in m
    f = _fields(m)
    assert [s.split('|')[0] for s in m.split('\r')] == ['FHS', 'BHS', 'MSH', 'PID', 'PV1', 'ORC', 'OBR', 'OBX', 'BTS', 'FTS', '']
    msh, pid, obr, obx = f['MSH'][0], f['PID'][0], f['OBR'][0], f['OBX'][0]
    assert msh[2] == '^~\\&' and msh[7] == '20261213095449+1000' and msh[9] == 'ORU^R01^ORU_R01' and msh[11] == 'P'
    assert msh[12] == '2.3.1^AUS&&ISO^AS4700.2&&L' and msh[18] == 'Windows-1252'
    assert pid[5] == 'Patient^Test^^^^^L' and pid[7] == '20010101'
    assert f['PV1'][0][9] == '1234567A^Example^Alexandra^^^Dr^^^AUSHICPR^L^^^UPIN'
    assert obr[4] == 'MEDUI^Care Plan^L' and obr[7] == '20261213+1000' and obr[25] == 'F' and obr[3] == f['ORC'][0][3]
    assert obx[2:4] == ['ED', 'PDF^Display in PDF Format^AUSPDI'] and obx[11] == 'F'
    assert base64.b64decode(obx[5].split('^')[4]) == PDF and obx[5].split('^')[1:4] == ['AP', 'PDF', 'Base64']


def test_only_name_and_date_of_birth_identify_the_patient(app):
    m = _message()
    assert '2951' not in m and 'Example Rd' not in m and len(_fields(m)['PID'][0]) == 8


def test_each_message_is_new_but_the_sender_is_the_same(app):
    a, b = _fields(_message()), _fields(_message())
    assert a['MSH'][0][10] != b['MSH'][0][10] and a['OBR'][0][3] != b['OBR'][0][3] and a['MSH'][0][4] == b['MSH'][0][4]


def test_names_and_titles_cannot_change_the_message(app):
    m = _message(patient={**PATIENT, 'SURNAME': "O'Brien|^X\rPID|2", 'FIRSTNAME': 'Zoë & őu'}, title='A|B^C~D\\E\r\nOBX|9')
    f = _fields(m)
    assert len(f['PID']) == 1 and len(f['OBX']) == 1
    assert f['PID'][0][5] == "O'Brien\\F\\\\S\\X PID\\F\\2^Zoë \\T\\ ou^^^^^L"
    assert f['OBR'][0][4] == 'MEDUI^A\\F\\B\\S\\C\\R\\D\\E\\E OBX\\F\\9^L'
    m.encode('cp1252')


@pytest.mark.parametrize('change, says', [
    ({'patient': {**PATIENT, 'DOB': ''}}, 'date of birth'), ({'patient': {**PATIENT, 'DOB': 'unknown'}}, 'date of birth'),
    ({'patient': {**PATIENT, 'SURNAME': ' '}}, "patient's name"), ({'patient': {**PATIENT, 'FIRSTNAME': None}}, "patient's name"),
    ({'patient': None}, "patient's name"), ({'title': '  '}, 'title'), ({'payloads': []}, 'nothing to send'),
    ({'payloads': [oru.Payload('pdf', b'<html>')]}, 'PDF'), ({'payloads': [oru.Payload('pdf', PDF)] * 2}, 'one document in each'),
    ({'payloads': [oru.Payload('exe', b'x')]}, 'one document in each'),
])
def test_nothing_is_made_without_what_it_needs(app, change, says):
    with pytest.raises(oru.OruError, match=says):
        _message(**change)


def test_other_formats(app):
    m = _fields(_message(payloads=[oru.Payload('html', '<p>≤ 7</p>'), oru.Payload('rtf', '{\\rtf1 x}'), oru.Payload('text', 'One | two\n  ≤ 7')]))['OBX']
    assert [o[1] for o in m] == ['1', '2', '3'] and [o[2] for o in m] == ['ED', 'ED', 'FT']
    assert base64.b64decode(m[0][5].split('^')[4]) == b'<p>&#8804; 7</p>' and '^TEXT^HTML^Base64^' in m[0][5]
    assert base64.b64decode(m[1][5].split('^')[4]) == b'{\\rtf1 x}' and m[2][5] == 'One \\F\\ two\\.br\\  <= 7'


def test_a_doctor_without_a_provider_number(app):
    user = SimpleNamespace(display_name='Example, Alexandra', title=None, bpsdb_provider_no=None)
    assert _fields(_message(user=user))['PV1'][0][8] == '^Example^Alexandra^^^'


# ── The document ──────────────────────────────────────────────────────────────

def test_screen_markup_is_reduced_to_a_document():
    out = docs.clean_html('<div onclick="x()">Hello <b style="a">you</b></div><script>alert(1)</script><img src="http://x/y"><h3>H</h3>'
                          '<ul><li>one<li>two</ul>loose &lt;130<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1 &amp; 2</td></tr></tbody></table>'
                          '<a href="http://x">link</a><p>open <em>end')
    assert out == ('<p>Hello <b>you</b></p><h3>H</h3><ul><li>one</li><li>two</li></ul><p>loose &lt;130</p>'
                   '<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1 &amp; 2</td></tr></tbody></table><p>link</p><p>open <em>end</em></p>')
    minidom.parseString(f'<x>{out}</x>')


@pytest.mark.parametrize('messy', [
    'a<p>b<h3>c</h3>d</p>e', '<li>stray</li><td>cell</td>', '<ul><li><p>a</p><p>b</p></li></ul>', '<b><p>x</b>y</p>',
    '<table><tr><td>a<div>b</div></td></tr>after', '<div><div>a</div><div><br></div>b</div>', '</p></td>z', '<ul><li>a<ul><li>b</li></ul></li></ul>c',
    '<table><tbody><tr><td><ul><li>a</li></ul></td><td>b</td></tr></tbody></table>', '<p>a<!-- no -->b</p>', '<h3><p>t</p></h3>u'])
def test_untidy_markup_keeps_its_words_and_is_well_formed(messy):
    out = docs.clean_html(messy)
    minidom.parseString(f'<x>{out}</x>')
    assert docs.words(out).replace(' ', '') == docs.words(messy.replace('<!-- no -->', '')).replace(' ', '')


def test_the_pdf_holds_every_word_and_names_the_patient_on_each_page(app):
    rows = ''.join(f'<tr><td>Row {i}</td><td>{"words " * 12}</td></tr>' for i in range(90))
    html = '<h3>Targets</h3><p>≤ 7% – café</p>' + '<p>Filler text.</p>' * 20 + f'<h3>Long</h3><table><thead><tr><th>Name</th><th>Text</th></tr></thead><tbody>{rows}</tbody></table><p>After.</p>'
    made = oru.render(PATIENT, 'Care Plan', html, date(2026, 12, 13), note='Filed by A', formats=('pdf', 'html'))
    pdf, xhtml = made['pdf'], made['html']
    pages = _pdf_text(pdf)
    assert len(pages) > 2 and '≤ 7% – café' in pages[0] and 'PATIENT, Test' in pages[0] and 'Born 01/01/2001' in pages[0] and '13/12/2026' in pages[0]
    for i, p in enumerate(pages, 1):
        assert f'PATIENT, Test, born 01/01/2001 · Page {i} of {len(pages)}' in p
    found = [f'Row {i} ' for p in pages for i in range(90) if f'Row {i} ' in p]
    assert found == [f'Row {i} ' for i in range(90)]                      # each once, in order
    assert all('Name Text' in p for p in pages if 'Row' in p)             # the heading on every page of it
    assert 'After.' in pages[-1] and 'Filed by A' in pages[-1]
    minidom.parse(io.BytesIO(xhtml.encode('ascii', 'xmlcharrefreplace')))


def test_a_short_table_and_a_heading_stay_with_their_text(app):
    table = '<table><thead><tr><th>Measure</th></tr></thead><tbody>' + ''.join(f'<tr><td>T{i}x</td></tr>' for i in range(8)) + '</tbody></table>'
    for n in range(26, 46, 3):
        pages = _pdf_text(make_pdf('<p>Line</p>' * n + '<h3>Heading</h3>' + table))
        assert sum(all(w in p for w in ['Heading', 'Measure'] + [f'T{i}x' for i in range(8)]) for p in pages) == 1, n


def test_one_very_long_paragraph_runs_over_pages():
    text = ' '.join(f'w{i}' for i in range(4000))
    pages = _pdf_text(make_pdf(f'<p>{text}</p>'))
    assert len(pages) > 1 and ' '.join(p.rsplit(' Page ', 1)[0] for p in pages).split() == text.split()


# ── Rich text, plain text and Markdown (ADR-226) ──────────────────────────────

ANSWER = """# Review summary
**Plan:** check *soon* — café, ≤ 7%
Problems:
- Diabetes
  - HbA1c **7.1%**
- Blood pressure
1. First step

Between.

2. Second step
| Test | Result | Comment |
|---|---|---|
| HbA1c | **7.1%** | Above {target} |
| eGFR | 38 | back\\slash and a | is tricky |

## Next
Ask <home> team, <130 a & b. Signed: ________"""


def _rtf_words(r):
    from striprtf.striprtf import rtf_to_text
    return ' '.join(re.sub(r'[|•]', ' ', rtf_to_text(r)).split())


def test_an_ai_answer_is_read_whole():
    out = docs.markdown_to_html(ANSWER)
    assert '<ul><li>Diabetes<ul><li>HbA1c <strong>7.1%</strong></li></ul>' in out and '<ol><li>First step</li></ol>' in out
    assert '<ol start="2"><li>Second step</li></ol>' in out and '<td>back\\slash and a | is tricky</td>' in out
    assert 'Ask &lt;home&gt; team, &lt;130 a &amp; b. Signed: ________' in out
    minidom.parseString(f'<x>{out}</x>')


def test_an_answer_markdown_would_cut_goes_as_paragraphs(monkeypatch):
    monkeypatch.setattr('app.services.email_body_renderer._md_to_html', lambda t: '<p>only this</p>')
    assert docs.markdown_to_html('**only this** and that\n\nmore') == '<p>**only this** and that</p><p>more</p>'


def test_rich_text_has_the_table_and_every_word():
    html = docs.markdown_to_html(ANSWER)
    r = rtf.make_rtf(html)
    assert r.isascii() and r.startswith('{\\rtf1') and re.sub(r'\\[{}\\]', '', r).count('{') == re.sub(r'\\[{}\\]', '', r).count('}')
    assert r.count('\\trowd') == r.count('\\row\n') == 3 and r.count('\\cell ') == 9 and r.count('\\trhdr') == 1
    assert '{\\b Plan:} check {\\i soon}' in r and "caf\\'e9" in r and '\\u8804' in r and 'Above \\{target\\}' in r and 'back\\\\slash' in r
    assert '\\li720' in r and '2.\\tab Second step' in r
    got = _rtf_words(r)
    for w in docs.words(html).split():
        assert w == '|' or w in got, w


def test_rich_text_table_columns_fit_the_page():
    html = '<table><tbody><tr><td>a</td><td>' + 'long words ' * 60 + '</td><td></td></tr><tr><td>only one</td></tr></tbody></table>'
    r = rtf.make_rtf(html)
    for row in r.split('\\trowd')[1:]:
        edges = [int(x) for x in re.findall(r'\\cellx(\d+)', row)]
        assert len(edges) == 3 == row.count('\\cell ') and edges == sorted(set(edges)) and edges[-1] == rtf.WIDTH


def test_lists_and_lines_inside_a_cell_stay_in_it():
    r = rtf.make_rtf('<table><tbody><tr><td>x<ul><li>one</li><li>two</li></ul></td><td>a<br/>b</td></tr></tbody></table>')
    assert 'x\\line \\bullet one\\line \\bullet two\\cell a\\line b\\cell \\row' in r


def test_plain_text_lines_up_a_table_or_lists_it():
    t = rtf.make_text(docs.markdown_to_html(ANSWER))
    assert 'Test    Result   Comment\n-----   ------   ---' in t and 'HbA1c   7.1%     Above {target}' in t and '  - HbA1c 7.1%' in t and '2. Second step' in t
    wide = rtf.make_text('<table><thead><tr><th>Measure</th><th>Target</th><th>Why</th></tr></thead><tbody><tr><td>LDL</td><td>&lt; 1.4</td><td>'
                         + 'because ' * 12 + '</td></tr></tbody></table>')
    assert wide.startswith('- LDL - Target: < 1.4; Why: because because')


@pytest.mark.parametrize('messy', ['<ul></ul>', '<table></table>', '<p>\ufffe\ud800x</p>', '<table><tr><td>a</td></tr><tr><td>b</td><td>c</td></tr></table>',
                                   '<pre>a\n  b</pre>', '<ol start="x"><li>a</li></ol>', '<ol start="3"><li>a<ol><li>b</li></ol></li></ol>', '<hr><p>x</p>'])
def test_odd_documents_still_make_every_format(messy):
    html = docs.clean_html(messy)
    r, t = rtf.make_rtf(html), rtf.make_text(html)
    assert r.isascii()
    for w in docs.words(html).split():
        assert w in t and (not w.isascii() or w in r)


def test_each_format_carries_the_patient_and_title(app):
    made = oru.render(PATIENT, 'Review ≤ 7', docs.markdown_to_html(ANSWER), date(2026, 12, 13), note='Filed by A', formats=('rtf', 'text', 'html', 'pdf'))
    texts = {'rtf': _rtf_words(made['rtf']), 'text': made['text'], 'html': docs.words(made['html']), 'pdf': ' '.join(_pdf_text(made['pdf']))}
    for kind, t in texts.items():
        for part in ('PATIENT, Test', 'Born 01/01/2001', 'Review ', '13/12/2026', 'Second step', 'Filed by A'):
            assert part in t, (kind, part)
    with pytest.raises(oru.OruError, match='Choose PDF'):
        oru.render(PATIENT, 'T', '<p>x</p>', date(2026, 12, 13), formats=('docx',))


def test_a_numbered_list_keeps_its_first_number_in_every_format():
    html = docs.clean_html('<ol><li>one</li></ol><p>a &lt; b<br>c</p><ol start="9"><li>nine<ul><li>in</li></ul></li><li>ten</li></ol>'
                           '<table><tr><td></td><td>z</td></tr></table>')
    pdf = ' '.join(' '.join(_pdf_text(make_pdf(html))).split())
    assert '1. one' in pdf and 'a < b c' in pdf and '9. nine' in pdf and '10. ten' in pdf and 'z' in pdf
    assert '9. nine' in rtf.make_text(html) and '10.\\tab ten' in rtf.make_rtf(html)


def _spans(pdf):
    return [(x['text'], x['font']) for p in pymupdf.open('pdf', pdf) for b in p.get_text('dict')['blocks'] for ln in b.get('lines', []) for x in ln['spans']]


def test_the_pdf_keeps_bold_and_italic_and_carries_its_fonts():
    pdf = make_pdf('<h3>Head</h3><p>plain <strong>strong</strong> <em>slanted</em> <strong><em>both</em></strong> <code>code</code></p>'
                   '<table><thead><tr><th>Top</th></tr></thead><tbody><tr><td>cell</td></tr></tbody></table>')
    font = {t.strip(): f for t, f in _spans(pdf)}
    assert 'Bold' in font['Head'] and 'Bold' in font['strong'] and 'Bold' in font['Top'] and 'Bold' not in font['plain'] + font['cell']
    assert 'Italic' in font['slanted'] and 'BoldItal' in font['both'] and 'Mono' in font['code']
    d = pymupdf.open('pdf', pdf)
    assert all(d.extract_font(f[0])[3] for f in d.get_page_fonts(0) if 'Liberation' in f[3] or 'DejaVu' in f[3])


def test_rare_characters_are_printed_in_a_font_that_has_them():
    got = {t.strip(): f for t, f in _spans(make_pdf('<p>a ≤ 7 µ café ő → α</p><p>✓ ☐ <strong>⚠</strong></p>'))}
    assert 'DejaVu' in next(f for t, f in got.items() if '✓' in t) and 'DejaVu' in next(f for t, f in got.items() if '⚠' in t)
    assert 'Liberation' in next(f for t, f in got.items() if '≤ 7 µ café ő → α' in t)


def test_text_that_looks_like_layout_commands_is_only_text():
    words = '<img src="http://x/y.png"/> <b>not bold &amp; <para>'
    pdf = make_pdf('<p>' + words.replace('&', '&amp;').replace('<', '&lt;') + '</p>', footer='A <b> & C', title='T <b>')
    text = _pdf_text(pdf)[0]
    assert words in text and 'A <b> & C · Page 1 of 1' in text


def test_a_cell_longer_than_a_page_runs_on():
    text = ' '.join(f'w{i}' for i in range(5000))
    got = ' '.join(_pdf_text(make_pdf(f'<table><thead><tr><th>Head</th><th>More</th></tr></thead><tbody><tr><td>a</td><td>{text}</td></tr><tr><td>z</td><td>last</td></tr></tbody></table>')))
    assert [w for w in text.split() if f' {w} ' not in got] == [] and 'last' in got


def test_pdfs_made_at_once_do_not_mix():
    import sys
    from concurrent.futures import ThreadPoolExecutor
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)      # makes a clash between threads likely
    try:
        with ThreadPoolExecutor(8) as ex:
            made = list(ex.map(lambda i: make_pdf(f'<p><strong>Patient {i}x</strong> {"word " * 900}</p>', footer=f'F{i}x'), range(24)))
    finally:
        sys.setswitchinterval(before)
    for i, pdf in enumerate(made):
        pages = _pdf_text(pdf)
        assert f'Patient {i}x' in pages[0] and all(f'F{i}x' in p for p in pages) and sum(t.count('word') for t in pages) == 900


def test_the_pdf_maker_needs_no_agpl_package():
    """medui_os keeps GPL and AGPL packages out (ADR-206, ADR-228); tests may read PDFs with PyMuPDF."""
    from pathlib import Path
    for f in Path('app').rglob('*.py'):
        assert not re.search(r'^\s*(import|from)\s+(pymupdf|fitz)\b', f.read_text(encoding='utf-8'), re.M), f


def test_the_pdf_has_no_joined_letters():
    raw = ''.join(p.get_text() for p in pymupdf.open('pdf', make_pdf('<p>affirmed first flow office</p>', header='<h1>Effort</h1>')))
    assert 'affirmed first flow office' in raw and 'Effort' in raw


# ── Delivery ──────────────────────────────────────────────────────────────────

def test_the_file_is_whole_and_does_not_name_the_patient(app, tmp_path, monkeypatch):
    monkeypatch.setattr('app.services.practice_time.zone', lambda: timezone(timedelta(hours=10)))
    name = oru.send_document(PATIENT, 'Care Plan', DOCTOR, html='<p>Walk more – café</p>', when=date(2026, 12, 1), formats=('pdf', 'html'))
    assert os.listdir(tmp_path) == [name] and name.endswith('.oru') and 'atient' not in name
    f = _fields((tmp_path / name).read_bytes().decode('cp1252'))
    assert f['OBR'][0][7] == '20261201+1000' and len(f['OBX']) == 2 and 'Example \\T\\ Sons Practice' in f['MSH'][0][4]
    assert 'Walk more – café' in _pdf_text(base64.b64decode(f['OBX'][0][5].split('^')[4]))[0]


def test_a_folder_of_its_own_or_the_pit_folder(app, tmp_path):
    assert oru.folder() == str(tmp_path)
    app['oru_export_path'] = '/no/such/folder/for/medui'
    with pytest.raises(oru.OruError, match="doesn't exist"):
        oru.deliver('x')
    app.update(oru_export_path='', pit_export_path='')
    with pytest.raises(oru.OruError, match='No PIT folder'):
        oru.deliver('x')
    assert os.listdir(tmp_path) == []


def test_a_failed_write_leaves_nothing_for_best_practice(app, tmp_path, monkeypatch):
    def fail(a, b):
        raise OSError('gone')
    monkeypatch.setattr(oru.os, 'replace', fail)
    with pytest.raises(oru.OruError, match="couldn't be written"):
        oru.deliver('x')
    assert os.listdir(tmp_path) == []


# ── The screen ────────────────────────────────────────────────────────────────

@needs_db
def test_the_route_sends_what_is_on_screen_under_the_records_name(ctx, tmp_path, monkeypatch):   # noqa: F811
    from app.models.system_setting import SystemSetting
    from app.services.clinical_service import ClinicalService
    patient = dict(PATIENT)
    monkeypatch.setattr(ClinicalService, 'get_patient_demographics', staticmethod(lambda pid: patient))
    SystemSetting.set('pit_export_path', str(tmp_path))
    url, doc = '/clinical/patient/4242/export-document', _client(ctx, ctx.doc)
    r = doc.post(url, json={'title': 'Care Plan', 'date': '2026-12-13', 'html': '<p>Edited by the doctor</p>', 'SURNAME': 'Other'})
    assert r.status_code == 200 and r.get_json() == {'ok': True}, r.get_json()
    f = _fields(next(tmp_path.iterdir()).read_bytes().decode('cp1252'))
    assert f['PID'][0][5] == 'Patient^Test^^^^^L' and 'Edited by the doctor' in _pdf_text(base64.b64decode(f['OBX'][0][5].split('^')[4]))[0]
    for body, says in (({'title': 'T', 'html': '<p> </p>'}, 'nothing to send'), ({'title': '', 'html': '<p>x</p>'}, 'title'),
                       ({'title': 'T', 'html': '<p>x</p>', 'date': 'soon'}, 'date')):
        r = doc.post(url, json=body)
        assert r.status_code == 400 and says in r.get_json()['error']
    before = set(tmp_path.iterdir())
    for fmt, code in (('rtf', 'RTF^Display in RTF Format^AUSPDI'), ('text', 'TXT^Display in Text Format^AUSPDI'), ('html', 'HTML^Display in HTML Format^AUSPDI')):
        assert doc.post(url, json={'title': 'T', 'format': fmt, 'markdown': '**Plan:** walk'}).status_code == 200
        new = (set(tmp_path.iterdir()) - before).pop()
        assert _fields(new.read_bytes().decode('cp1252'))['OBX'][0][3] == code
        new.unlink()
    assert doc.post(url, json={'title': 'T', 'format': 'exe', 'markdown': 'x'}).status_code == 400
    patient['DOB'] = ''
    assert 'date of birth' in doc.post(url, json={'title': 'T', 'text': 'x'}).get_json()['error']
    assert len(list(tmp_path.iterdir())) == 1
    from flask import g
    g.pop('_login_user', None)
    assert ctx.app.test_client().post(url, json={}).status_code in (302, 401)
