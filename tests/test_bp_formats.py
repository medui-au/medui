"""The format chosen beside each BP button (ADR-227). Invented people throughout."""
import base64
import re
from datetime import datetime

import pytest

from app.services import document_html as docs
from tests.test_oru_export import PATIENT, _fields, _pdf_text
from tests.test_practice_protocols import _client, ctx, needs_db  # noqa: F401

PID = 4242
CODES = {'pdf': 'PDF', 'rtf': 'RTF', 'text': 'TXT', 'html': 'HTML'}
NOTE = '**Plan:** walk\n\n| Test | Result |\n|---|---|\n| HbA1c | 7.1% |'


@pytest.fixture
def bp(ctx, tmp_path, monkeypatch):   # noqa: F811
    """Best Practice's folder, and the patient it would give."""
    from app.models.system_setting import SystemSetting
    from app.services.clinical_service import ClinicalService
    patient = dict(PATIENT, INTERNALID=PID, patient_id=PID)
    monkeypatch.setattr(ClinicalService, 'get_patient_demographics', staticmethod(lambda pid: patient))
    ctx.app.config.update(PIT_EXPORT_ENABLED=True, AI_ENABLED=True)
    SystemSetting.set('pit_export_path', str(tmp_path))

    def newest():
        f = max(tmp_path.iterdir(), key=lambda p: p.stat().st_mtime_ns)
        raw = f.read_bytes().decode('cp1252')
        f.unlink()
        assert not list(tmp_path.iterdir())
        return f.suffix.lower(), raw
    ctx.patient, ctx.newest, ctx.folder = patient, newest, tmp_path
    return ctx


def _email(ctx, channel='email', patient_id=PID, body=NOTE, subject='Your results'):   # noqa: F811
    from app.models.patient_message import MessageChannel, MessageStatus, PatientMessage
    m = PatientMessage(patient_id=patient_id, channel=MessageChannel(channel), subject=subject, status=MessageStatus.sent,
                       created_by_id=ctx.doc.id, sent_at=datetime(2026, 11, 30, 20, 0))      # UTC: 1 December here
    m.body = body
    ctx.db.session.add(m)
    ctx.db.session.commit()
    return m


BUTTONS = {
    'scribe': (f'/voice/patient/{PID}/export-pit', '[CONSULT NOTE]'),
    'comms': (f'/clinical/comms/api/patient/{PID}/file-bp', '[DOCUMENT]'),
}


@needs_db
@pytest.mark.parametrize('button', BUTTONS)
def test_each_button_sends_the_format_chosen(bp, button):
    url, label = BUTTONS[button]
    doc = _client(bp, bp.doc)
    for fmt, code in CODES.items():
        r = doc.post(url, json={'content': NOTE, 'format': fmt})
        assert r.status_code == 200 and r.get_json() == {'ok': True}, (fmt, r.get_json())
        suffix, raw = bp.newest()
        f = _fields(raw)
        assert suffix == '.oru' and f['OBX'][0][3].startswith(code + '^') and len(f['OBX']) == 1
        assert f['PID'][0][5] == 'Patient^Test^^^^^L' and label in f['OBR'][0][4]
        value = f['OBX'][0][5]
        if fmt == 'text':
            assert 'Plan: walk' in value and 'HbA1c   7.1%' in value and '**' not in value
        elif fmt == 'rtf':
            assert b'\\trowd' in base64.b64decode(value.split('^')[4])
    for body in ({'content': NOTE}, {'content': NOTE, 'format': 'pit'}):      # a page left open, and PIT chosen
        assert doc.post(url, json=body).get_json() == {'ok': True}
        suffix, raw = bp.newest()
        assert suffix != '.oru' and raw.startswith('001 ') and 'HbA1c' in raw
    assert doc.post(url, json={'content': NOTE, 'format': 'docx'}).status_code == 400
    assert doc.post(url, json={'content': '  ', 'format': 'pdf'}).status_code == 400
    bp.patient['DOB'] = ''
    r = doc.post(url, json={'content': NOTE, 'format': 'text'})
    assert r.status_code == 400 and 'date of birth' in r.get_json()['error'] and not list(bp.folder.iterdir())


@needs_db
def test_a_message_is_filed_once_sent_for_its_own_patient(bp):
    doc = _client(bp, bp.doc)
    m = _email(bp)
    url = f'/clinical/comms/api/patient/{PID}/{m.id}/export-pit'
    assert doc.post(url.replace(str(PID), '99'), json={'format': 'rtf'}).status_code == 404 and not list(bp.folder.iterdir())
    bp.patient['DOB'] = ''
    assert 'date of birth' in doc.post(url, json={'format': 'rtf'}).get_json()['error']
    bp.db.session.refresh(m)
    assert not m.bp_exported                                    # not marked as filed when it wasn't
    bp.patient['DOB'] = '2001-01-01'
    assert doc.post(url, json={'format': 'rtf'}).get_json() == {'ok': True}
    f = _fields(bp.newest()[1])
    assert f['OBR'][0][4] == 'MEDUI^Your results^L' and f['OBR'][0][7].startswith('20261201')
    bp.db.session.refresh(m)
    assert m.bp_exported and m.bp_exported_at
    assert doc.post(url).get_json() == {'ok': True} and bp.newest()[1].startswith('001 ')      # no body at all: PIT


@needs_db
def test_an_sms_is_words_not_markdown(bp):
    m = _email(bp, channel='sms', body='Take 1*2 tablets\n# 5 today', subject=None)
    assert _client(bp, bp.doc).post(f'/clinical/comms/api/patient/{PID}/{m.id}/export-pit', json={'format': 'text'}).status_code == 200
    f = _fields(bp.newest()[1])
    assert 'Take 1*2 tablets\\.br\\# 5 today' in f['OBX'][0][5] and 'Patient SMS' in f['OBR'][0][4]


@needs_db
def test_the_history_offers_the_format_that_suits_the_message(bp):
    _email(bp)
    _email(bp, channel='sms', body='Hello', subject=None)
    from flask import render_template
    from app.models.patient_message import PatientMessage
    with bp.app.test_request_context():
        rows = [render_template('clinical_comms/partials/comms_message_row.html', msg=m, patient_id=PID)
                for m in PatientMessage.query.order_by(PatientMessage.id)]
    assert 'data-default="rtf"' in rows[0] and 'data-default="text"' in rows[1]


@needs_db
def test_a_grid_plan_goes_as_a_pdf(bp):
    from app.services import careplan_service
    plan = careplan_service.start_draft(PID, bp.doc)
    data = careplan_service.draft_data(plan)
    data['rows'][0].update(issue_label='Hypertension', goals='Under 130/80', management='- Walk daily\n- Less salt')
    careplan_service.save_draft(plan, bp.doc, plan.draft_revision, data)
    doc = _client(bp, bp.doc)
    for fmt in ('pdf', 'rtf', 'text'):
        r = doc.post(f'/careplan/plan/{plan.id}/export-bp', json={'format': fmt})
        assert r.get_json() == {'ok': True}, r.get_json()
        value = _fields(bp.newest()[1])['OBX'][0][5]
        text = ' '.join(_pdf_text(base64.b64decode(value.split('^')[4]))) if fmt == 'pdf' else value if fmt == 'text' else \
            base64.b64decode(value.split('^')[4]).decode()
        for part in ('Hypertension', 'Under 130/80', 'Walk daily', 'Less salt'):
            assert part in text, (fmt, part)
        assert 'Walk daily - Less' not in text and text.count('GP Chronic Condition Management Plan') == 1
    r = doc.post(f'/careplan/plan/{plan.id}/export-bp', json={'format': 'docx'})
    assert r.status_code == 400 and 'Choose PDF' in r.get_json()['error']
    page = doc.get(f'/careplan/plan/{plan.id}/edit').get_data(as_text=True)
    assert 'data-default="pdf"' in page


def test_a_reply_that_is_a_web_page_keeps_its_words():
    page = '<!DOCTYPE html><html><head><style>p{}</style><title>t</title></head><body><h1>Leaflet</h1><table><tr><td>A</td></tr></table></body></html>'
    for reply in (page, f'Here it is:\n\n```html\n{page}\n```\n\nAnything else?'):
        out = docs.markdown_to_html(reply)
        assert '<h1>Leaflet</h1><table><tr><td>A</td></tr></table>' in out and '&lt;' not in out and '`' not in out
    assert 'Here it is:' in out and 'Anything else?' in out
    mixed = docs.markdown_to_html('Text\n\n<table class="x"><tr><td>B</td></tr></table>\n\nmore <b>bold</b>')
    assert '<td>B</td>' in mixed and '<b>bold</b>' in mixed and '&lt;' not in mixed


@needs_db
def test_the_file_name_traces_the_patient(bp):
    doc = _client(bp, bp.doc)
    for first, last, want in ((bp.patient['FIRSTNAME'], bp.patient['SURNAME'], None), ('Élodie', "O'Example", 'EO'), ('..', '/x', 'XX')):
        bp.patient.update(FIRSTNAME=first, SURNAME=last)
        want = want or first[0] + last[0]
        assert doc.post(BUTTONS['comms'][0], json={'content': NOTE, 'format': 'rtf'}).status_code == 200
        f = next(bp.folder.iterdir())
        assert re.fullmatch(rf'MEDUI_\d{{14}}_{want}_{PID}_RTF_[0-9a-f]{{8}}\.oru', f.name), f.name
        f.unlink()
