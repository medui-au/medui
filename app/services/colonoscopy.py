"""Is the patient on a colonoscopy program, and why (ADR-262)?

The reminder says whether; the record says why. A patient is on a program when Best Practice holds an open
colonoscopy reminder due in the future or in the last year. An open one older than that has lapsed: the doctor
decides. No reminder never means "not on a program": a specialist may send the recalls.

The reasons come from past history in any status (a removed polyp is often marked inactive) and from cancer in a
parent, brother, sister or child. Family history is often typed into the past history ("family history colon
cancer"), so an item worded as family history never counts as the patient's own.
"""
import re
from datetime import date, datetime

LAPSED_AFTER_YEARS = 1
QUERIES = ('patient_colonoscopy_reminders', 'patient_colonoscopy_history', 'patient_family_brief')

# In order: the first that applies is the indication.
REASONS = {
    'cancer': 'past bowel cancer', 'polyps': 'past colonic polyps', 'genetic': 'inherited bowel cancer syndrome',
    'ibd': 'inflammatory bowel disease', 'family': 'bowel cancer in a parent, sibling or child',
}
PERSONAL = ('cancer', 'polyps', 'genetic')        # without a current reminder, the doctor is asked to decide
FIRST_DEGREE = frozenset({'father', 'mother', 'brother', 'sister', 'son', 'daughter', 'twin brother', 'twin sister'})

COLONOSCOPY = re.compile(r'\bcolon\w*sc\w*|\bcolosc\w*', re.I)
COLONOSCOPY_CODE = 817
_NOT_DONE = re.compile(r'\b(declin\w+|refus\w+|cancel\w*|not (required|needed|done)|no longer)\b', re.I)
_FAMILY = re.compile(r"\b(family|familial(?! (?:adenomatous )?polyposis)|fhx?|f/h|fam|relatives?|parents?|siblings?|father|dad|mother|mum|brothers?|sisters?|sons?|daughters?"
                     r"|uncles?|aunts?|cousins?|nephews?|nieces?|grand\w+|step\W?\w+|half\W?(?:bro|sis)\w+|maternal|paternal)\b", re.I)
_CLOSE_FAMILY = re.compile(r'\b(parents?|siblings?|father|dad|mother|mum|brothers?|sisters?|sons?|daughters?)\b', re.I)
_WIDER = re.compile(r'\b(grand\w+|uncles?|aunts?|cousins?|nephews?|nieces?|maternal|paternal|step\W?\w+|half\W?\w+|in\W?law)\b', re.I)
_NEGATIVE = re.compile(r'\?|\b(no|nil|not|normal|negative|clear|exclude\w*|screen\w*|risk|query|suspected|possible)\b', re.I)
_SITE = r'\b(?:colon|colonic|colorectal|colo-rectal|(?<!small )(?<!small-)bowel|rectal|rectum|rectosigmoid|sigmoid|ca?ecum|ca?ecal)\b'
_GAP = r'(?:\W+\w+){0,3}?\W+'


def _near(word: str) -> re.Pattern:
    """The word within three words of a part of the large bowel, either way round."""
    return re.compile(rf'{_SITE}{_GAP}\b{word}\b|\b{word}\b{_GAP}{_SITE}', re.I)


_CANCER = _near(r'(?:cancer|carcinoma|adenocarcinoma|ca|malignancy)')
_POLYP = _near(r'(?:polyps?|polypectomy|adenomas?)')
_GENETIC = re.compile(r'\b(lynch|hnpcc|polyposis)\b', re.I)
_IBD = re.compile(r'\b(crohn\w*|ulcerative colitis|inflammatory bowel disease)\b', re.I)


def _day(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _years_before(day: date, n: int) -> date:
    try:
        return day.replace(year=day.year - n)
    except ValueError:                          # 29 February
        return day.replace(year=day.year - n, day=28)


def history_reasons(items: list[dict], table: dict) -> set[str]:
    """The reasons in the patient's past history. Codes first (condition_codes); wording for the rest."""
    cancer, genetic, ibd = (table.get(k, frozenset()) for k in ('colon_cancer', 'colon_genetic', 'ibd'))
    polyps = table.get('colon_ca_polyps', frozenset()) - cancer - genetic
    out = set()
    for i in items:
        code, text = _int(i.get('ITEMCODE')), str(i.get('ITEMTEXT') or '')
        if _FAMILY.search(text):                # but "familial polyposis" is the patient's own
            if _CLOSE_FAMILY.search(text) and not _WIDER.search(text) and _CANCER.search(text) and not _NEGATIVE.search(text):
                out.add('family')
            continue
        if _int(i.get('PROVISIONAL')):
            continue
        coded = [k for k, codes in (('cancer', cancer), ('polyps', polyps), ('genetic', genetic), ('ibd', ibd)) if code in codes]
        if coded:
            out.update(coded)
        elif not _NEGATIVE.search(text):
            out.update(k for k, rx in (('cancer', _CANCER), ('polyps', _POLYP), ('genetic', _GENETIC), ('ibd', _IBD)) if rx.search(text))
    return out


def family_reason(rows: list[dict]) -> bool:
    return any(str(r.get('Relation') or '').strip().lower() in FIRST_DEGREE and _CANCER.search(str(r.get('Condition') or ''))
               and not _NEGATIVE.search(str(r.get('Condition') or '')) for r in rows)


def reminder(rows: list[dict], today: date) -> tuple[str, date | None]:
    """('program' | 'lapsed' | 'none', due). The next one due if there is one ahead, else the latest past one."""
    due = []
    for r in rows:
        text, day = str(r.get('REASONTEXT') or ''), _day(r.get('REMINDERDUE'))
        if day and COLONOSCOPY.search(text) and not _NOT_DONE.search(text):
            due.append(day)
    if not due:
        return 'none', None
    ahead = [d for d in due if d >= today]
    day = min(ahead) if ahead else max(due)
    return ('program' if day >= _years_before(today, LAPSED_AFTER_YEARS) else 'lapsed'), day


def assess(reminders: list[dict], history: list[dict], family: list[dict], table: dict, today: date | None = None) -> dict:
    today = today or date.today()
    status, due = reminder(reminders, today)
    found = history_reasons(history, table)
    if family_reason(family):
        found.add('family')
    reasons = [k for k in REASONS if k in found]
    years = [_int(i.get('YEAR')) for i in history if (_int(i.get('ITEMCODE')) == COLONOSCOPY_CODE or COLONOSCOPY.search(str(i.get('ITEMTEXT') or '')))
             and not _NOT_DONE.search(str(i.get('ITEMTEXT') or '')) and not _FAMILY.search(str(i.get('ITEMTEXT') or ''))]
    return {
        'status': status, 'due': due, 'overdue': bool(status == 'program' and due < today),
        'reasons': reasons, 'indication': reasons[0] if reasons else None,
        'last_year': max((y for y in years if 1900 < y <= today.year), default=None),
        # A lapsed reminder, or the patient's own cancer, polyps or syndrome with no current reminder.
        'review': status == 'lapsed' or (status == 'none' and any(k in PERSONAL for k in reasons)),
    }


def for_patient(read) -> dict:
    """read: query name → rows. {'status': 'unknown'} when Best Practice can't be read: never taken as "none"."""
    from flask import current_app, has_app_context
    from app.services import condition_codes
    try:
        reminders, history, family = (read(q) for q in QUERIES)
        return assess(reminders, history, family, condition_codes.codes())
    except Exception as e:  # BPSDB boundary
        if has_app_context():
            current_app.logger.warning('colonoscopy status unavailable: %s', type(e).__name__)
        return {'status': 'unknown'}


def flags(c: dict | None) -> dict:
    """For the practice protocol's rules. Nothing read gives no flag."""
    if not c or c.get('status') == 'unknown':
        return {}
    return {'isColonoscopyProgram': int(c['status'] == 'program'), 'isColonoscopyReview': int(c['review'])}


# ── Wording ───────────────────────────────────────────────────────────────────

def reason_words(c: dict) -> str:
    return '; '.join(REASONS[k] for k in c.get('reasons') or []) or 'not recorded'


def badge(c: dict | None) -> dict | None:
    """The Disease Profile's badge: on a program (solid) or a lapsed reminder (outlined)."""
    if not c or c.get('status') not in ('program', 'lapsed'):
        return None
    when = f"{c['due']:%b %Y}"
    label = {True: f'Colonoscopy was due {when}', False: f'Colonoscopy due {when}'}[c['overdue']] if c['status'] == 'program' \
        else f'Colonoscopy reminder lapsed, {when}'
    tip = (f"Open colonoscopy reminder in Best Practice, due {c['due']:%d/%m/%Y}." +
           (' Its date passed more than a year ago, so MedUI does not count the patient as on a program.' if c['status'] == 'lapsed' else '') +
           f"\nReason in the record: {reason_words(c)}." +
           (f"\nLast colonoscopy in the past history: {c['last_year']}." if c['last_year'] else ''))
    return {'label': label, 'tip': tip, 'lapsed': c['status'] == 'lapsed'}


def for_ai(c: dict) -> dict:
    """The patient JSON's entry (demographics → programs → colonoscopy)."""
    if c.get('status') == 'unknown':
        return {'status': 'could not be read'}
    words = {'program': 'on program, due date passed' if c['overdue'] else 'on program', 'lapsed': 'reminder lapsed over a year ago',
             'none': 'no reminder found'}
    out = {'status': words[c['status']]}
    if c['due']:
        out['next_due' if c['status'] == 'program' and not c['overdue'] else 'was_due'] = f"{c['due']:%m/%Y}"
    if c['status'] != 'none' or c['reasons']:
        out['indication'] = reason_words(c)
    if c['last_year']:
        out['last_recorded'] = str(c['last_year'])
    return out


KEY = 'colonoscopy'


def plan_line(c: dict) -> dict | None:
    """The line offered to the doctor for the plan, in the patient's words; never ticked by MedUI."""
    if c.get('status') != 'program':
        return None
    when = f"{c['due']:%B %Y}"
    text = f'Your colonoscopy was due in {when}. Please talk to us about booking it.' if c['overdue'] else f'Your next colonoscopy is due in {when}.'
    return {'key': KEY, 'label': f'Bowel cancer screening: {text}', 'ticked': False,
            'note': f'Colonoscopy reminder in Best Practice. Reason in the record: {reason_words(c)}.'}


def doctor_note(c: dict) -> str:
    """What the doctor has to decide, shown above the screening lines and never printed; '' for nothing."""
    home = 'The home bowel test is not offered here: please decide with the patient.'
    if c.get('status') == 'unknown':
        return "Colonoscopy reminders could not be read from Best Practice. Check them before ticking a bowel screening line."
    if c['status'] == 'lapsed':
        return f"The colonoscopy reminder was due in {c['due']:%B %Y} and is still open. Reason in the record: {reason_words(c)}. {home}"
    if c['review']:
        return f"The record has {reason_words(c)}, with no open colonoscopy reminder. {home}"
    return ''
