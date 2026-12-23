"""National Cancer Screening Register alerts, as Best Practice last stored them (ADR-263).

Best Practice checks a patient against the register and keeps the answer: the time of the check, and any alerts
(overdue, a positive FOBT, follow up needed). MedUI only reads that copy, so it can be out of date, and every
wording carries the date of the check. No alert is never "up to date": the patient may not have been checked.

Many Best Practice databases have no such tables (the demo, older versions), or a login that may not read them, or a
practice that doesn't use the register. That is 'absent': nothing is shown and the AI is told nothing. It is kept
apart from 'unknown', a read that failed, which the care plan page does mention.
"""
import re
from datetime import date, datetime

QUERY = 'patient_screening_register'
STATUS_CHECKED = 1                             # PatientNCSRStatus.NCSRStatus; 2 = Best Practice couldn't match the patient
_MISSING_STATES = ('42S02', '42S22')           # no such table, or no such column
_DENIED = re.compile(r'\b(229|230)\b|permission was denied', re.I)

_URGENT = re.compile(r'positive|follow[ -]?up|\brequired\b', re.I)
_OVERDUE = re.compile(r'^\s*(over)?due\b', re.I)
# Only wording known to be the register's own goes to the AI: anything else is "other alert".
_KNOWN = re.compile(r'(?:over)?due for (?:bowel|cervical|lung)(?: cancer)? screening'
                    r'|positive fobt - (?:gp follow up|colonoscopy outcome) required|follow up action required', re.I)


def not_available(exc: Exception) -> bool:
    """This Best Practice has no register tables, or MedUI's login may not read them: a normal case, not a fault."""
    state = str(exc.args[0]) if getattr(exc, 'args', None) else ''
    return state in _MISSING_STATES or (state == '42000' and bool(_DENIED.search(str(exc))))


def _day(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _on(v) -> bool:
    return str(v or '').strip() in ('1', 'True')


def alert(category, text) -> dict:
    category, text = str(category or '').strip(), str(text or '').strip()
    level = 'urgent' if _URGENT.search(text) else 'overdue' if _OVERDUE.match(text) else 'other'
    return {'category': category, 'text': text, 'level': level}


def is_error(category) -> bool:
    """A row Best Practice writes when its own check failed: not an alert about the patient."""
    return str(category or '').strip().lower() == 'error'


def assess(rows: list[dict]) -> dict:
    """{status: checked | failed | not_matched | not_checked | absent, checked_on, alerts, hidden, opted_out}"""
    if not rows or not _on(rows[0].get('InUse')):
        return {'status': 'absent'}            # the tables are there, but nobody has ever been checked
    first = rows[0]
    held = [r for r in rows if str(r.get('DisplayText') or '').strip()]
    found = [(r.get('CategoryText'), r.get('DisplayText')) for r in held if not _on(r.get('Hidden'))]
    hidden = sum(_on(r.get('Hidden')) and not is_error(r.get('CategoryText')) for r in held)
    alerts = []
    for a in (alert(c, t) for c, t in found if not is_error(c)):
        if a not in alerts:
            alerts.append(a)
    alerts.sort(key=lambda a: ('urgent', 'overdue', 'other').index(a['level']))
    state = first.get('NCSRStatus')
    if any(is_error(c) for c, _ in found):
        status = 'failed'
    elif state is None:
        status = 'not_checked'
    else:
        status = 'checked' if str(state).strip() == str(STATUS_CHECKED) else 'not_matched'
    return {'status': status, 'checked_on': _day(first.get('NCSRLastSynchronised')), 'alerts': alerts, 'hidden': hidden,
            'opted_out': [n for n, k in (('bowel', 'NCSRBowelOptOut'), ('cervical', 'NCSRCervicalOptOut')) if _on(first.get(k))]}


def for_patient(read) -> dict:
    """read: query name → rows. Never raises: 'absent' where there is nothing to read, 'unknown' where a read failed."""
    from flask import current_app, has_app_context
    try:
        return assess(read(QUERY))
    except Exception as e:  # BPSDB boundary
        if not_available(e):
            return {'status': 'absent'}
        if has_app_context():
            current_app.logger.warning('screening register unavailable: %s', type(e).__name__)
        return {'status': 'unknown'}


def _has(s: dict | None, category: str, level: str) -> bool:
    return any(a['category'].lower() == category and a['level'] == level for a in (s or {}).get('alerts') or [])


def flags(s: dict | None) -> dict:
    """For the practice protocol's rules. Nothing read, or nothing there, gives no flag."""
    if not s or s.get('status') in ('unknown', 'absent'):
        return {}
    return {'isNCSRBowelFollowUp': int(_has(s, 'bowel', 'urgent')), 'isNCSRBowelOverdue': int(_has(s, 'bowel', 'overdue')),
            'isNCSRCervicalFollowUp': int(_has(s, 'cervical', 'urgent')), 'isNCSRCervicalOverdue': int(_has(s, 'cervical', 'overdue'))}


# ── Wording ───────────────────────────────────────────────────────────────────

def _checked(s: dict) -> str:
    return f"{s['checked_on']:%d %b %Y}".lstrip('0') if s.get('checked_on') else 'date not recorded'


def alert_words(a: dict) -> str:
    """Best Practice's wording, with the category where the wording doesn't show it."""
    named = not a['category'] or a['category'].lower() in a['text'].lower() or 'fobt' in a['text'].lower()
    return a['text'] if named else f"{a['category']}: {a['text']}"


_ON_PROGRAM = 'On a colonoscopy program: the register may not know about it.'


def badges(s: dict | None, colonoscopy: dict | None = None) -> list[dict]:
    """The Disease Profile's badges, one per alert. The date of the check is always in the label."""
    out = []
    program = (colonoscopy or {}).get('status') == 'program'
    for a in (s or {}).get('alerts') or []:
        excused = program and a['level'] == 'overdue' and a['category'].lower() == 'bowel'
        tip = (f"National Cancer Screening Register: {alert_words(a)}.\nAs Best Practice last checked, {_checked(s)}; it may have changed since." +
               (f'\n{_ON_PROGRAM}' if excused else ''))
        out.append({'label': f"{alert_words(a)} · NCSR {_checked(s)}", 'tip': tip, 'level': 'other' if excused else a['level']})
    return out


def for_ai(s: dict) -> dict | None:
    """The patient JSON's entry (demographics → programs → cancer_screening_register); None leaves it out."""
    status = s.get('status')
    if status == 'absent':
        return None
    words = {'unknown': 'could not be read', 'not_checked': 'not checked', 'not_matched': 'patient not matched to the register',
             'failed': 'last check failed', 'checked': 'checked'}
    out = {'status': words[status]}
    if s.get('checked_on') and status != 'unknown':
        out['last_checked'] = f"{s['checked_on']:%m/%Y}"
    alerts = [alert_words(a) if _KNOWN.fullmatch(a['text']) else f"{a['category'].lower() if a['category'].isalpha() else 'other'}: other alert"
              for a in s.get('alerts') or []]
    if s.get('hidden'):
        alerts.append(f"{s['hidden']} hidden by the practice in Best Practice")
    if alerts or status == 'checked':
        out['alerts'] = '; '.join(alerts) or 'none when last checked'
    if s.get('opted_out'):
        out['opted_out_of'] = ', '.join(s['opted_out'])
    return out


def doctor_note(s: dict, colonoscopy: dict | None = None) -> dict | None:
    """What the register says, above the care plan page's screening lines: {'text', 'flag'}. Never printed.
    'flag' marks what needs a decision; the rest is plain information."""
    status = s.get('status')
    if status == 'absent':
        return None
    if status == 'unknown':
        return {'text': "National Cancer Screening Register alerts could not be read from Best Practice.", 'flag': True}
    said = [alert_words(a) for a in s['alerts']]
    parts = []
    if status == 'not_checked' and not said:
        parts.append('Best Practice has not checked this patient.')
    elif status == 'not_matched':
        parts.append('Best Practice could not match this patient.')
    elif status == 'failed':
        parts.append("Best Practice's last check failed: see its NCSR Hub.")
    if said:
        parts.append(f"{'; '.join(said)} (checked {_checked(s)}).")
    elif status == 'checked' and not s['hidden']:
        parts.append(f'No alerts when last checked, {_checked(s)}.')
    if s['hidden']:
        parts.append(f"{s['hidden']} alert{'s' if s['hidden'] > 1 else ''} hidden in Best Practice (checked {_checked(s)}).")
    if _has(s, 'bowel', 'urgent'):
        parts.append('The home bowel test is not offered here: please decide with the patient.')
    if _has(s, 'bowel', 'overdue') and (colonoscopy or {}).get('status') == 'program':
        parts.append(_ON_PROGRAM)
    if s['opted_out']:
        parts.append(f"Opted out of the register's {' and '.join(s['opted_out'])} program.")
    return {'text': 'National Cancer Screening Register: ' + ' '.join(parts), 'flag': any(a['level'] == 'urgent' for a in s['alerts'])}


# ── Results that need action: the Actions card, the actions block and the patient card's triangle ──

SOURCE = 'National Cancer Screening Register'


def action_needed(s: dict | None) -> list[dict]:
    return [a for a in (s or {}).get('alerts') or [] if a['level'] == 'urgent']


def action_rows(s: dict | None) -> list[dict]:
    """For the Actions card, above Best Practice's own actions. The register gives no due date."""
    return [{'DUEDATE': None, 'ACTIONTEXT': f'{alert_words(a)} ({SOURCE}, checked {_checked(s)})', 'PERFCODE': 'false'}
            for a in action_needed(s)]


def actions_for_ai(s: dict | None) -> list[dict]:
    """For the patient JSON's actions block: the register's known wording only, month and year of the check."""
    out = []
    for a in action_needed(s):
        words = alert_words(a) if _KNOWN.fullmatch(a['text']) else 'Alert needing action: see Best Practice'
        when = f", last checked {s['checked_on']:%m/%Y}" if s.get('checked_on') else ''
        out.append({'DUEDATE': None, 'ACTIONTEXT': words, 'PERFCODE': 'false', 'SOURCE': SOURCE + when})
    return out


def card_alert(patient_id: int) -> str:
    """The words behind the red triangle on the patient card; '' for no triangle. Never raises: the card is on
    many pages and must show whatever happens here."""
    from flask import current_app
    from app.services import colonoscopy
    from app.services.clinical_service import ClinicalService
    from app.sql.query_loader import load_query
    try:
        with ClinicalService._session() as session:
            read = lambda q: session.execute(load_query(q), [patient_id])       # noqa: E731
            s = for_patient(read)
            alerts = action_needed(s)
            if not alerts:
                return ''
            lines = [alert_words(a) for a in alerts]
            if _has(s, 'bowel', 'urgent'):
                scope = colonoscopy.for_patient(read)
                lines.append({'program': f"Open colonoscopy reminder in Best Practice, due {scope['due']:%d/%m/%Y}." if scope.get('due') else '',
                              'lapsed': f"Old colonoscopy reminder still open, due {scope['due']:%d/%m/%Y}." if scope.get('due') else '',
                              'none': 'No open colonoscopy reminder in Best Practice.'}.get(scope['status'], 'Colonoscopy reminders could not be read.'))
        return '\n'.join([f'{SOURCE}:', *lines, f'Last checked by Best Practice: {_checked(s)}. It may have been dealt with since.'])
    except Exception as e:  # BPSDB boundary
        current_app.logger.warning('screening alert for the patient card unavailable: %s', type(e).__name__)
        return ''


# ── The practice's list ───────────────────────────────────────────────────────

EMPTY = {'urgent': [], 'overdue': [], 'errors': 0, 'checked': 0, 'latest': None, 'never_checked': 0}


def load() -> dict:
    """Doctor Data → Cancer Screening Alerts: {'state': ok | absent, …}. A read that fails for another reason raises."""
    from flask import current_app
    from app.services import practitioner_names
    from app.sql.query_loader import ReadOnlySession, load_query
    import pyodbc
    with ReadOnlySession(current_app.config['BPSDB_URI']) as session:
        try:
            totals = session.execute(load_query('practice_screening_register_checked'))[0]
            rows = session.execute(load_query('practice_screening_register')) if totals['checked'] else []
        except pyodbc.Error as e:
            if not_available(e):
                return dict(EMPTY, state='absent')
            raise
    if not totals['checked'] and not totals['latest']:
        return dict(EMPTY, state='absent')
    practitioner_names.swap(rows, 'last_doctor_id', 'last_doctor')
    return dict(split(rows), state='ok', checked=totals['checked'], latest=totals['latest'], never_checked=totals['never_checked'])


def split(rows: list[dict]) -> dict:
    """Those needing action (and any wording MedUI doesn't know, so none is missed), those overdue, and failed checks."""
    urgent, overdue, errors = [], [], 0
    for r in rows:
        if is_error(r['category']):
            errors += 1
            continue
        a = alert(r['category'], r['alert'])
        (overdue if a['level'] == 'overdue' else urgent).append(dict(r, words=alert_words(a)))
    order = lambda r: (r['category'] or '', (r.get('patient') or '').lower())      # noqa: E731
    return {'urgent': sorted(urgent, key=order), 'overdue': sorted(overdue, key=order), 'errors': errors}
