"""A document to Best Practice as an HL7 message file, .oru (ADR-225).

A PIT file carries text only. This carries the finished document itself, as a PDF (or HTML, RTF or plain
text), in the display segment Australian HL7 v2 defines for it (codes AUSPDI, HL7 Australia "Observation
Reporting" 4.5). The segments follow a message Best Practice is known to receive. It names the patient by
surname, first name and date of birth only (clinical lead, 2026-12-13), and MedUI as the sender.

    send_document(patient, title, user, html=…, formats=('rtf',))   → writes the file; raises OruError with the reason
    build_message(...)                                              → the message, for a caller with its own payload
"""
import base64
import os
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from html import escape

from flask import current_app

from app.models.system_setting import SystemSetting
from app.services import document_html as docs

MAX_PAYLOAD = 10 * 1024 * 1024
ENCODING = 'cp1252'                     # MSH-18 Windows-1252, as Best Practice reads PIT files too (ADR-194)
FOLDER_SETTING = 'oru_export_path'


class OruError(ValueError):
    """Why the document wasn't sent, in words for the user."""


@dataclass
class Payload:
    """One rendering of the document. A message may carry several, one of each kind, all with the same content."""
    kind: str                           # pdf, html, rtf or text
    data: bytes | str


# kind: OBX-2 value type, OBX-3 code and name, OBX-5 type and subtype
_KINDS = {
    'pdf':  ('ED', 'PDF^Display in PDF Format^AUSPDI', 'AP^PDF'),
    'html': ('ED', 'HTML^Display in HTML Format^AUSPDI', 'TEXT^HTML'),
    'rtf':  ('ED', 'RTF^Display in RTF Format^AUSPDI', 'TEXT^RTF'),
    'text': ('FT', 'TXT^Display in Text Format^AUSPDI', ''),
}


# ── HL7 text ──────────────────────────────────────────────────────────────────

def _separators(text: str) -> str:
    return (text.replace('\\', '\\E\\').replace('|', '\\F\\').replace('^', '\\S\\')
            .replace('&', '\\T\\').replace('~', '\\R\\'))


def esc(value, limit: int | None = None) -> str:
    """A value that can't be read as HL7 structure: separators escaped, line breaks and control characters
    made spaces, and only characters the message's character set holds."""
    from app.utils.pit_utils import to_cp1252
    text = re.sub(r'[\x00-\x1f\x7f-\x9f]+', ' ', unicodedata.normalize('NFC', str(value or '')))
    return _separators(' '.join(to_cp1252(text).split())[:limit])


def _formatted(text: str) -> str:
    """Plain text as an HL7 FT value: lines and spacing kept."""
    from app.utils.pit_utils import to_cp1252
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', ' ', text.replace('\r\n', '\n').replace('\r', '\n')).expandtabs(4)
    return '\\.br\\'.join(_separators(to_cp1252(line.rstrip())) for line in text.split('\n'))


def _payload_field(p: Payload, app_id: str) -> str:
    value_type, _, sub = _KINDS[p.kind]
    if value_type == 'FT':
        return _formatted(p.data if isinstance(p.data, str) else p.data.decode('utf-8'))
    raw = p.data if isinstance(p.data, bytes) else p.data.encode('ascii', 'xmlcharrefreplace')
    if not raw:
        raise OruError('The document is empty.')
    if len(raw) > MAX_PAYLOAD:
        raise OruError('The document is too large to send to Best Practice.')
    if p.kind == 'pdf' and not raw.startswith(b'%PDF-'):
        raise OruError('The PDF could not be made.')
    return f'{app_id}^{sub}^Base64^{base64.b64encode(raw).decode("ascii")}'      # one unbroken run


# ── The people ────────────────────────────────────────────────────────────────

def _dob(value) -> str:
    """YYYYMMDD, or an OruError: a message without a date of birth could reach the wrong patient."""
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y%m%d')
    for fmt, n in (('%Y-%m-%d', 10), ('%d/%m/%Y', 10), ('%Y%m%d', 8)):
        try:
            return datetime.strptime(str(value or '').strip()[:n], fmt).strftime('%Y%m%d')
        except ValueError:
            continue
    raise OruError("The patient's date of birth could not be read from Best Practice, so nothing was sent.")


def _patient(patient: dict | None) -> tuple[str, str, str]:
    surname = ' '.join(str((patient or {}).get('SURNAME') or '').split())
    first = ' '.join(str((patient or {}).get('FIRSTNAME') or '').split())
    if not surname or not first:
        raise OruError("The patient's name could not be read from Best Practice, so nothing was sent.")
    return surname, first, _dob(patient.get('DOB'))


def _person(user) -> tuple[str, str, str, str]:
    """(provider number, surname, first names, title) of the doctor sending it."""
    name = ' '.join((getattr(user, 'bp_display_name', None) or getattr(user, 'display_name', None) or '').split())
    title = (getattr(user, 'title', None) or '').strip().rstrip('.')
    m = re.match(r'(Dr|Prof|A/Prof|Mr|Mrs|Ms|Miss|Mx)\.?\s+(.*)$', name, re.I)
    if m:
        title, name = title or m.group(1), m.group(2)
    if ',' in name:
        surname, _, first = (x.strip() for x in name.partition(','))
    else:
        first, _, surname = name.rpartition(' ')
    if not surname:
        raise OruError('Your name could not be read, so nothing was sent.')
    number = re.sub(r'[^0-9A-Z]', '', (getattr(user, 'bpsdb_provider_no', None) or '').upper())
    return number, surname, first, title


# ── The message ───────────────────────────────────────────────────────────────

def build_message(*, patient: dict, title: str, user, payloads: list[Payload], practice: str,
                  document_date: date | None = None, now: datetime | None = None, control_id: str | None = None) -> str:
    """The whole file. Segments end with a carriage return, as HL7 requires."""
    if not payloads:
        raise OruError('There is nothing to send.')
    if len({p.kind for p in payloads}) != len(payloads) or any(p.kind not in _KINDS for p in payloads):
        raise OruError('A message holds one document in each format.')
    if now is None:
        from app.services import practice_time
        now = datetime.now(practice_time.zone())
    surname, first, dob = _patient(patient)
    number, d_surname, d_first, d_title = _person(user)
    name = esc(title, 190)
    if not name:
        raise OruError('Give the document a title first.')
    stamp, day = now.strftime('%Y%m%d%H%M%S%z'), (document_date or now.date()).strftime('%Y%m%d') + now.strftime('%z')
    doc_id = str(uuid.uuid4()).upper()
    control_id = control_id or f'MEDUI{now:%Y%m%d%H%M%S}-{doc_id[:8]}'
    facility = esc(practice, 100) or 'MedUI'
    site = str(uuid.uuid5(uuid.NAMESPACE_URL, f'medui:{practice}')).upper()      # the same for every message from here
    app_id, order = 'MEDUI&MEDUI&L', f'{doc_id}^{facility}^{site}^GUID'
    authority = '^^^AUSHICPR^L^^^UPIN' if number else ''
    doctor = f'{number}^{esc(d_surname)}^{esc(d_first)}^^^{esc(d_title)}{authority}'
    doctor_sub = f'{number}&{esc(d_surname)}&{esc(d_first)}&&&{esc(d_title)}' + ('&&&AUSHICPR' if number else '')

    def seg(name_, fields: dict) -> str:
        return '|'.join([name_] + [fields.get(i, '') for i in range(1, max(fields) + 1)])

    segments = [
        f'FHS|^~\\&|MedUI|{facility}',
        f'BHS|^~\\&|MedUI|{facility}',
        'MSH|^~\\&|' + '|'.join(['MEDUI^MEDUI^L', f'{facility}^{site}^GUID', '', '', stamp, '', 'ORU^R01^ORU_R01', control_id, 'P',
                                 '2.3.1^AUS&&ISO^AS4700.2&&L', '', '', '', '', 'AUS', 'Windows-1252']),
        seg('PID', {1: '1', 5: f'{esc(surname)}^{esc(first)}^^^^^L', 7: dob}),
        seg('PV1', {1: '1', 2: 'O', 8: doctor, 9: doctor}),
        seg('ORC', {1: 'RE', 3: order, 5: 'CM', 12: doctor}),
        seg('OBR', {1: '1', 3: order, 4: f'MEDUI^{name}^L', 7: day, 16: doctor, 20: f'LN={doc_id}', 22: stamp, 24: 'PHY', 25: 'F',
                    27: f'^^^{day}', 32: doctor_sub}),
    ]
    for i, p in enumerate(payloads, 1):
        value_type, code, _ = _KINDS[p.kind]
        segments.append(seg('OBX', {1: str(i), 2: value_type, 3: code, 5: _payload_field(p, app_id), 11: 'F'}))
    return '\r'.join(segments + ['BTS|1', 'FTS|1|Created by MedUI', ''])


# ── The document ──────────────────────────────────────────────────────────────

def render(patient: dict, title: str, html: str, when: date, note: str = '', formats: tuple[str, ...] = ('pdf',)) -> dict[str, bytes | str]:
    """The document in each format, under the patient's name, its title and date. The name is the one in the
    message, from Best Practice, never one that came from the screen."""
    body = docs.clean_html(html)
    if not docs.words(body):
        raise OruError('There is nothing to send.')
    if note:
        body += f'<p><em>{escape(note, quote=False)}</em></p>'
    surname, first, dob = _patient(patient)
    who, born = f'{surname.upper()}, {first}', f'{dob[6:]}/{dob[4:6]}/{dob[:4]}'
    e = lambda s: escape(s, quote=False)      # noqa: E731
    header = f'<h2>{e(who)}</h2><p>Born {born}</p><h1>{e(title)}</h1><p>{when:%d/%m/%Y}</p><hr/>'
    out: dict[str, bytes | str] = {}
    for kind in formats:
        if kind == 'pdf':
            from app.services.document_pdf import make_pdf
            out[kind] = make_pdf(body, header=header, footer=f'{who}, born {born}', title=title)
        elif kind == 'rtf':
            from app.services.document_rtf import make_rtf
            out[kind] = make_rtf(header + body)
        elif kind == 'text':
            from app.services.document_rtf import make_text
            out[kind] = make_text(header + body)
        elif kind == 'html':
            out[kind] = ('<?xml version="1.0" encoding="us-ascii"?><!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
                         '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd"><html xmlns="http://www.w3.org/1999/xhtml"><head>'
                         f'<title>{e(title)}</title><style type="text/css">{docs.CSS}</style></head><body>'
                         f'<div class="patientDemographicHeader">{header}</div><div class="reportDisplay">{body}</div></body></html>')
        else:
            raise OruError('Choose PDF, rich text, plain text or HTML.')
    return out


# ── Delivery ──────────────────────────────────────────────────────────────────

def folder() -> str:
    """Where Best Practice collects the files: this setting, or the PIT folder if it is blank."""
    return ((SystemSetting.get(FOLDER_SETTING, '') or '').strip() or (SystemSetting.get('pit_export_path', '') or '').strip())


def file_stem(patient: dict, kind: str) -> str:
    """What to look for when tracing a file: the patient's initials, their Best Practice ID and the format."""
    def initial(value) -> str:
        plain = unicodedata.normalize('NFKD', str(value or '')).encode('ascii', 'ignore').decode('ascii')
        return next((c.upper() for c in plain if c.isalpha()), 'X')
    number = re.sub(r'[^0-9]', '', str(patient.get('INTERNALID') or '')) or '0'
    return f'{initial(patient.get("FIRSTNAME"))}{initial(patient.get("SURNAME"))}_{number}_{kind.upper()}'


def deliver(message: str, stem: str = '') -> str:
    """Write the file and return its name. It appears under its .oru name only once it is complete, so Best
    Practice never reads half of one. stem: from file_stem; never the patient's name."""
    from app.utils.pit_utils import folder_problem
    directory = folder()
    problem = folder_problem(directory)
    if problem:
        raise OruError(problem)
    name = '_'.join(x for x in ('MEDUI', f'{datetime.now():%Y%m%d%H%M%S}', stem, uuid.uuid4().hex[:8]) if x) + '.oru'
    path, part = os.path.join(directory, name), os.path.join(directory, name + '.part')
    try:
        with open(part, 'xb') as fh:
            fh.write(message.encode(ENCODING))
        os.replace(part, path)
    except OSError as e:
        current_app.logger.error('ORU delivery failed: %s', type(e).__name__)
        try:
            os.unlink(part)
        except OSError:
            pass
        raise OruError("The file couldn't be written to Best Practice's folder. Check it in Setup → Messaging.")
    current_app.logger.info('ORU file written: %s', name)
    return name


def send_document(patient: dict, title: str, user, *, html: str = '', markdown: str = '', text: str = '', pdf: bytes = b'',
                  when: date | None = None, note: str = '', formats: tuple[str, ...] = ('pdf',)) -> str:
    """Send one document: HTML as shown on screen, Markdown, plain text, or a PDF already made. Returns the file name."""
    from app.services import patient_comms_service, practice_time
    title = ' '.join((title or '').split())
    if not title:
        raise OruError('Give the document a title first.')
    now = datetime.now(practice_time.zone())
    if pdf:
        payloads = [Payload('pdf', pdf)]
    else:
        body = html or (docs.markdown_to_html(markdown) if markdown else docs.text_to_html(text))
        try:
            made = render(patient, title, body, when or now.date(), note, formats)
        except OruError:
            raise
        except Exception as e:      # a converter's own fault: say so, and let the user choose another
            current_app.logger.error('document not converted: %s', type(e).__name__)
            raise OruError("The document couldn't be made in that format, so nothing was sent. Try another format.")
        payloads = [Payload(k, v) for k, v in made.items()]
    message = build_message(patient=patient, title=title, user=user, payloads=payloads, document_date=when, now=now,
                            practice=patient_comms_service.practice_name())
    return deliver(message, file_stem(patient, '-'.join(p.kind for p in payloads)))


def send_as(fmt: str | None, patient: dict, title: str, user, body: str, *, plain: bool = False,
            when: date | None = None, note: str = '') -> None:
    """One document in the format the user chose beside BP → (ADR-227); raises OruError with the reason.

    body: Markdown, or words only when plain.
    No format, or 'pit', sends the PIT text report: a page opened before the formats existed asks for that."""
    if not (body or '').strip():
        raise OruError('There is nothing to send.')
    if fmt and fmt != 'pit':
        send_document(patient, title, user, when=when, note=note.strip(), formats=(fmt,), **{'text' if plain else 'markdown': body})
        return
    from app.utils.pit_utils import send_as_pit
    try:
        ok = send_as_pit(patient=patient, pit_label=title, body=body + note, user=user)
    except Exception as e:      # the share boundary
        current_app.logger.error('PIT export failed: %s', type(e).__name__)
        ok = False
    if not ok:
        raise OruError('Sending to Best Practice failed. Check the PIT folder in Setup → Messaging.')
