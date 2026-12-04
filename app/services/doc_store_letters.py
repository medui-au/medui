"""The doctor's part of a letter the practice sent (ADR-196).

A sent letter (CORRESPONDENCEOUT) is mostly template: the practice letterhead, then the doctor's
few paragraphs, then the health summary the letter template adds (past history, allergies,
medications, immunisations), the sign-off, and sometimes reports pasted after it. The health
summary repeats what BP's own tables give a pipeline, and the pasted reports are mostly in BP as
received documents and results already. So what a sent letter adds is the doctor's part, and only
that goes to a model: the letter blocks and the summarising model both get `body()`. The store
keeps the whole letter; the cut is made each time, so the rule can change without reading again.

Pure functions: no Flask, no database.

  body(text) -> Body(text, cut, kind)
    kind 'health_summary'  the letter is a Patient Health Summary printout: nothing of the
                           doctor's, text ''
    kind 'cut'             from the 'Dear …' or 'Re: …' line up to the template's health
                           summary or the sign-off, whichever comes first, plus the sign-off and
                           the name lines under it
    kind 'whole'           the rule can't place the doctor's part (no opening line, or nothing
                           to cut): the whole letter
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# The first line of BP's Patient Health Summary printout.
_HEALTH_SUMMARY = re.compile(r'\A\s*Patient Health Summary\s*$', re.I | re.M)
# The opening of the letter proper; the letterhead before it is left out.
_OPENING = re.compile(r'^[ \t|]*(Dear\b|Re:)', re.I | re.M)
# The headings of the health summary the letter template adds.
_SUMMARY_HEADING = re.compile(
    # A bare 'History' is left out: doctors use it for their own section of the letter.
    r'^[ \t|*]*(Active |Inactive )?(Past (Medical )?History|Allergies|'
    r'(Current |Relevant )?Medications|Immunisations)\b[^\n]{0,40}$', re.I | re.M)
_SIGN_OFF = re.compile(r'^[ \t]*(Yours sincerely|Yours faithfully|Kind regards|Regards)\b[^\n]*$',
                       re.I | re.M)
SIGNATURE_MAX_LINES = 4       # name, qualifications, provider number, role
SIGNATURE_MAX_CHARS = 200


@dataclass(frozen=True)
class Body:
    text: str
    cut: bool            # True when anything was left out
    kind: str            # 'cut' | 'whole' | 'health_summary'


def is_health_summary(text: str) -> bool:
    return bool(_HEALTH_SUMMARY.search(text or ''))


def _template_start(text: str, start: int, end: int) -> int | None:
    """Where the template's health summary starts: the first summary heading followed by at least
    one more before `end`. One heading alone may be the doctor's own (a 'Medications:' paragraph
    of changes), so it doesn't count."""
    headings = list(_SUMMARY_HEADING.finditer(text, start, end))
    if len(headings) >= 2:
        return headings[0].start()
    return None


def _signature(text: str, sign_off: re.Match) -> str:
    """The sign-off line and the name lines under it, up to the first blank line after them."""
    lines, chars = [sign_off.group(0).strip()], 0
    named = 0
    for line in text[sign_off.end():].splitlines():
        s = line.strip()
        if not s:
            if named:
                break
            continue
        if named >= SIGNATURE_MAX_LINES or chars + len(s) > SIGNATURE_MAX_CHARS:
            break
        lines.append(s)
        named += 1
        chars += len(s)
    return '\n'.join(lines)


def body(text: str) -> Body:
    text = text or ''
    if is_health_summary(text):
        return Body('', True, 'health_summary')
    opening = _OPENING.search(text)
    if not opening:
        return Body(text, False, 'whole')
    start = opening.start()
    sign_off = _SIGN_OFF.search(text, start)
    limit = sign_off.start() if sign_off else len(text)
    template = _template_start(text, start, limit)
    end = template if template is not None else limit
    part = text[start:end].rstrip()
    if sign_off:
        part += '\n\n' + _signature(text, sign_off)
    if len(part) >= len(text.strip()):
        return Body(text, False, 'whole')
    return Body(part, True, 'cut')


NOTE_CUT = ("Letter body only: the letterhead, the template's health summary and anything after "
            "the signature were left out.")
NOTE_HEALTH_SUMMARY = 'Patient Health Summary printout: listed only, not the doctor\'s writing.'
