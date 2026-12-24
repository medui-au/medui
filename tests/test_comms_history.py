"""The Message History beside Comms: the whole message on mouseover, and Copy. Invented people throughout."""
import re
from html import unescape

from tests.test_bp_formats import PID, _email, bp  # noqa: F401
from tests.test_practice_protocols import _client, ctx, needs_db  # noqa: F401


def _full(page):
    return [unescape(t).strip() for t in re.findall(r'<div class="cmsg-full" hidden>(.*?)</div>', page, re.S)]


@needs_db
def test_each_row_holds_the_whole_message_as_it_is_copied(bp):   # noqa: F811
    from app.models.patient_message import MessageStatus
    body = 'Dear Pat,\n\n<b>Not bold</b> & ' + 'long ' * 60 + 'end'
    mail = _email(bp, body=body)
    mail.to_address = 'pat@example.com'
    sms = _email(bp, channel='sms', body='See you at 9', subject=None)
    sms.to_address, sms.status = '0400 000 000', MessageStatus.failed
    bp.db.session.commit()
    page = _client(bp, bp.doc).get(f'/clinical/comms/api/patient/{PID}/history').get_data(as_text=True)
    # Sent at 20:00 UTC on 30 November: 6 am the next day at the practice.
    assert sorted(_full(page)) == [
        f'EMAIL, 01 Dec 2026 06:00, to pat@example.com\nSubject: Your results\n\n{body}',
        'SMS (failed), 01 Dec 2026 06:00, to 0400 000 000\n\nSee you at 9']
    assert '<b>Not bold' not in page and page.count('data-cmsg-copy') == 2
    assert page.count('01 Dec 26 06:00') == 2


@needs_db
def test_a_filed_message_can_be_filed_again_in_another_format(bp):   # noqa: F811
    m, doc = _email(bp), _client(bp, bp.doc)
    page = lambda: doc.get(f'/clinical/comms/api/patient/{PID}/history').get_data(as_text=True)   # noqa: E731
    assert 'Last filed' not in page() and 'another copy' not in page()
    for fmt in ('rtf', 'pdf'):
        assert doc.post(f'/clinical/comms/api/patient/{PID}/{m.id}/export-pit', json={'format': fmt}).get_json() == {'ok': True}
        assert bp.newest()
        now = page()
        assert 'Last filed to Best Practice' in now and 'commsPit(' in now and 'data-bp-format' in now and 'another copy' in now


@needs_db
def test_outward_comms_goes_by_the_practices_day(bp):   # noqa: F811
    """Stored in UTC: 6 am on 1 December at the practice is still 30 November there."""
    from datetime import datetime
    times = {'Night before': (30, 13, 59), 'Midnight': (30, 14, 0), 'Early': (30, 20, 0), 'Last': (31, 13, 59), 'Next day': (31, 14, 0)}
    for subject, (day, hour, minute) in times.items():
        m = _email(bp, subject=subject)
        m.created_at = m.sent_at = datetime(2026, 11, 30, hour, minute) if day == 30 else datetime(2026, 12, 1, hour, minute)
    bp.db.session.commit()
    page = _client(bp, bp.doc).get('/doctor/comms?period=custom&date_from=2026-12-01&date_to=2026-12-01').get_data(as_text=True)
    assert [s for s in times if f'>{s}</span>' in page] == ['Midnight', 'Early', 'Last']
    assert '01 Dec 2026 · 06:00' in page and '01 Dec 2026 · 23:59' in page and '30 Nov 2026 ·' not in page
