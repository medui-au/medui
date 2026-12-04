"""Checks on a local model's per-document enrichment reply (document store phase 2, plan §5).

Pure functions: no Flask, no database, no model calls. The worker (phase 2 step 2) sends one document
to the enrichment pipeline's model and passes the reply here together with the text that was sent.
What comes back is what may be stored, with a status and counts of what the checks removed.

The checks, in order (plan §5, C1-C9):
  C1 cap_text      a long document is cut at a character limit set by the model's context, and the
                   result says so (status 'truncated', note in the summary)
  C2 parse         strip any thinking and code fences, take the first JSON object, require its keys
  C3 normalise     a summary given as a list becomes one string; near-miss labels are mapped
                   (ceased -> stopped, held -> withheld ...); unknown labels become the neutral value
  C4 quotes        every item's evidence must be found in the text (case and spacing ignored); an
                   item whose quote isn't found is dropped. A one-word quote counts only when it is
                   the item's own name as a whole word; a quote shortened with '...' counts when its
                   parts are found in order
  C5 hospital      medicine items labelled in_hospital are dropped (only discharge or ongoing
                   changes are kept)
  C6 duplicates    medicine changes count once per (first word of the drug, change); other lists
                   drop exact repeats
  C7 numbers       every figure in the summary must be in the text; 2 or more unsupported and at
                   least half of them -> retry once, then the summary is withheld (the items stay);
                   any unsupported figure otherwise -> 'review'
  C8 no content    no_clinical_content true is a valid result, status 'no_content'
  C9 runaway       a reply cut off by the output limit is a failed attempt

Statuses: ok, review, withheld, truncated, no_content, failed. A failed or 'unreliable' first attempt
asks for one retry (Outcome.retry); the caller passes final=True on the second.
Results report what the document states, never anything about the patient (ADR-102 wording).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

SCHEMA_VERSION = 1

PROMPT_TOKENS = 1_600          # the v0.5 system + user template, about 5.9k characters
CHARS_PER_TOKEN = 3.5
CAP_SAFETY = 0.85

KEYS = ('no_clinical_content', 'document_type', 'author_role', 'summary', 'clinical_score',
        'administrative', 'medication_changes', 'diagnoses_stated', 'problems', 'procedures_stated',
        'follow_up_stated', 'negatives_stated')
LISTS = ('medication_changes', 'diagnoses_stated', 'problems', 'procedures_stated',
         'follow_up_stated', 'negatives_stated')

CHANGES = ('started', 'stopped', 'dose_changed', 'withheld', 'restarted', 'continued', 'not_taking', 'other')
SETTINGS = ('in_hospital', 'on_discharge_or_ongoing')
PROBLEM_STATUSES = ('ongoing', 'resolved', 'remission', 'as_stated')
WHEN = ('done', 'booked', 'recommended')

# Near-miss labels seen or expected from local models -> the schema's value (C3).
_CHANGE_MAP = {
    'ceased': 'stopped', 'cease': 'stopped', 'discontinued': 'stopped', 'stop': 'stopped',
    'held': 'withheld', 'withhold': 'withheld', 'suspended': 'withheld', 'paused': 'withheld',
    'increased': 'dose_changed', 'decreased': 'dose_changed', 'reduced': 'dose_changed',
    'dose_increased': 'dose_changed', 'dose_decreased': 'dose_changed', 'dose_reduced': 'dose_changed',
    'dose_change': 'dose_changed', 'titrated': 'dose_changed', 'changed': 'dose_changed',
    'commenced': 'started', 'start': 'started', 'initiated': 'started', 'new': 'started',
    'recommenced': 'restarted', 'resumed': 'restarted', 'restart': 'restarted',
    'continue': 'continued', 'unchanged': 'continued', 'not taking': 'not_taking',
}
_SETTING_MAP = {'in hospital': 'in_hospital', 'inpatient': 'in_hospital', 'hospital': 'in_hospital'}
_STATUS_MAP = {'active': 'ongoing', 'current': 'ongoing', 'remains': 'ongoing', 'in remission': 'remission',
               'in_remission': 'remission', 'resolving': 'as_stated', 'stable': 'as_stated'}
_WHEN_MAP = {'completed': 'done', 'performed': 'done', 'planned': 'booked', 'scheduled': 'booked',
             'arranged': 'booked', 'suggested': 'recommended', 'advised': 'recommended',
             'considered': 'recommended'}

_PLACEHOLDER = re.compile(r'\{(?:as written|name as written|type as stated|role only|exact words|'
                          r'one string|dose, condition|date or year|what the document)', re.I)
_NUMBER = re.compile(r'\d+(?:\.\d+)?')
_MIN_QUOTE_WORDS = 2

STATUS_ORDER = ('failed', 'withheld', 'no_content', 'review', 'truncated', 'ok')


@dataclass
class Outcome:
    status: str                                  # one of STATUS_ORDER
    result: dict | None = None                   # the checked JSON to store (None when failed)
    checks: dict = field(default_factory=dict)   # counts only, never text
    retry: bool = False                          # ask the model once more (first attempt only)
    reason: str = ''                             # short reason for failed / withheld, never text


# ---- C1: the length cap ------------------------------------------------------------------------

def text_cap(context_length: int, max_tokens: int = 3000) -> int:
    """The most characters of document text that fit the model's context with the prompt and reply."""
    room = int(context_length) - PROMPT_TOKENS - int(max_tokens)
    return max(0, int(room * CHARS_PER_TOKEN * CAP_SAFETY))


def cap_text(text: str, context_length: int, max_tokens: int = 3000) -> tuple[str, bool]:
    """(text to send, truncated?). A cut falls on whitespace where one is near."""
    cap = text_cap(context_length, max_tokens)
    if len(text) <= cap:
        return text, False
    cut = text.rfind(' ', int(cap * 0.98), cap)
    return text[:cut if cut > 0 else cap], True


def truncation_note(sent_chars: int) -> str:
    return f'(Only the first {sent_chars:,} characters of this document were read.)'


# ---- C2: parsing -------------------------------------------------------------------------------

def parse(reply: str | None) -> dict | None:
    """The first complete JSON object in the reply, after removing thinking and code fences."""
    s = re.sub(r'<think>.*?</think>', '', reply or '', flags=re.S).strip()
    s = re.sub(r'^```(?:json)?\s*|\s*```$', '', s).strip()
    start = s.find('{')
    while start >= 0:
        depth, in_str, esc = 0, False, False
        for k in range(start, len(s)):
            ch = s[k]
            if in_str:
                if esc:
                    esc = False
                elif ch == '\\':
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(s[start:k + 1])
                    except ValueError:
                        break
                    return obj if isinstance(obj, dict) else None
        start = s.find('{', start + 1)
    return None


# ---- helpers -----------------------------------------------------------------------------------

_QUOTE_CHARS = str.maketrans({'‘': "'", '’': "'", '“': '"', '”': '"',
                              '–': '-', '—': '-', ' ': ' '})


def _norm(s) -> str:
    return re.sub(r'\s+', ' ', str(s or '').translate(_QUOTE_CHARS)).strip().lower()


def _str(v) -> str:
    if v is None:
        return ''
    if isinstance(v, (list, tuple)):
        return '\n'.join(_str(x) for x in v if x is not None).strip()
    return str(v).strip()


def _bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.strip().lower() in ('true', 'false'):
        return v.strip().lower() == 'true'
    return None


def _label(v, allowed, mapping, fallback):
    s = _norm(v).replace('-', '_')
    if s in allowed:
        return s, False
    s2 = s.replace('_', ' ')
    for key in (s, s2):
        if key in mapping:
            return mapping[key], True
    return fallback, True


def _numbers(s: str) -> list[float]:
    return [float(n) for n in _NUMBER.findall(s or '')]


def _has_placeholder(obj) -> bool:
    if isinstance(obj, str):
        return bool(_PLACEHOLDER.search(obj))
    if isinstance(obj, dict):
        return any(_has_placeholder(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_placeholder(v) for v in obj)
    return False


def _quote_found(ev: str, name: str, doc_norm: str) -> bool:
    """C4. The quote is in the document, after case, spacing and typographic quotes are evened out.
    - A quote of one word counts only when it is the item's own name and stands as a whole word in
      the document (a list entry such as a past-history line).
    - A quote the model shortened with '...' counts when each part is found, in order."""
    if not ev:
        return False
    parts = [p.strip(' .,;:') for p in re.split(r'\.\.\.|…', ev)]
    parts = [p for p in parts if p]
    if not parts:
        return False
    if sum(len(p.split()) for p in parts) < _MIN_QUOTE_WORDS:
        word = parts[0]
        return word == name.strip(' .,;:') and re.search(rf'(?<!\w){re.escape(word)}(?!\w)', doc_norm) is not None
    pos = 0
    for p in parts:
        at = doc_norm.find(p, pos)
        if at < 0:
            return False
        pos = at + len(p)
    return True


# ---- C3-C6: items ------------------------------------------------------------------------------

def _clean_items(j: dict, doc_norm: str, counts: dict) -> None:
    for key in LISTS:
        raw = j.get(key)
        if not isinstance(raw, list):
            counts['lists_not_list'] += raw not in (None, '', [])
            raw = []
        kept, seen = [], set()
        for item in raw:
            if not isinstance(item, dict):
                counts['items_malformed'] += 1
                continue
            item = {k: (_str(v) if k not in ('new',) else v) for k, v in item.items()}
            # C3: labels
            if key == 'medication_changes':
                item['change'], m1 = _label(item.get('change'), CHANGES, _CHANGE_MAP, 'other')
                if item.get('setting'):
                    item['setting'], m2 = _label(item['setting'], SETTINGS, _SETTING_MAP,
                                                 'on_discharge_or_ongoing')
                else:
                    item['setting'], m2 = 'on_discharge_or_ongoing', False
                counts['labels_mapped'] += m1 + m2
            elif key == 'problems':
                item['status'], m = _label(item.get('status'), PROBLEM_STATUSES, _STATUS_MAP, 'as_stated')
                counts['labels_mapped'] += m
            elif key == 'procedures_stated':
                when, m = _label(item.get('when'), WHEN, _WHEN_MAP, '')
                item['when'] = when
                counts['labels_mapped'] += m
            elif key == 'diagnoses_stated':
                item['new'] = _bool(item.get('new'))
            # C4: the quote
            name = _norm(item.get('drug') or item.get('term') or item.get('what'))
            if not _quote_found(_norm(item.get('evidence')), name, doc_norm):
                counts['dropped_quote'] += 1
                continue
            # C5: hospital-only medicines
            if key == 'medication_changes' and item['setting'] == 'in_hospital':
                counts['dropped_in_hospital'] += 1
                continue
            # C6: duplicates
            if key == 'medication_changes':
                drug = _norm(item.get('drug'))
                dkey = (drug.split()[0] if drug else '', item['change'])
            else:
                name = 'what' if key == 'follow_up_stated' else 'term'
                dkey = (_norm(item.get(name)), _norm(item.get('when') or item.get('status') or ''))
            if dkey in seen:
                counts['dropped_duplicate'] += 1
                continue
            seen.add(dkey)
            kept.append(item)
        j[key] = kept
        counts['items_kept'] += len(kept)


# ---- the whole check ---------------------------------------------------------------------------

def check(reply: str | None, sent_text: str, *, truncated: bool = False,
          finish_reason: str | None = None, final: bool = False) -> Outcome:
    """Check one reply against the text that was sent. final=True on the retry."""
    counts = {k: 0 for k in ('items_kept', 'dropped_quote', 'dropped_in_hospital', 'dropped_duplicate',
                             'labels_mapped', 'items_malformed', 'lists_not_list',
                             'summary_figures', 'summary_figures_unsupported')}
    counts['truncated'] = bool(truncated)

    # C9: cut off by the output limit
    if (finish_reason or '').lower() == 'length':
        return Outcome('failed', None, counts, retry=not final, reason='output_limit')
    # C2: parse
    j = parse(reply)
    if j is None:
        return Outcome('failed', None, counts, retry=not final, reason='not_json')
    missing = [k for k in KEYS if k not in j]
    if missing:
        counts['keys_missing'] = len(missing)
        return Outcome('failed', None, counts, retry=not final, reason='keys_missing')
    if _has_placeholder(j):
        return Outcome('failed', None, counts, retry=not final, reason='placeholder_copied')

    # C3: scalars
    j = {k: j[k] for k in KEYS}
    j['summary'] = _str(j['summary'])
    j['document_type'] = _str(j['document_type'])
    j['author_role'] = _str(j['author_role'])
    j['no_clinical_content'] = _bool(j['no_clinical_content']) is True
    j['administrative'] = _bool(j['administrative']) is True
    try:
        score = int(j['clinical_score'])
        j['clinical_score'] = score if 1 <= score <= 5 else None
    except (TypeError, ValueError):
        j['clinical_score'] = None
    counts['score_missing'] = j['clinical_score'] is None

    # C8: no clinical content
    if j['no_clinical_content']:
        for key in LISTS:
            j[key] = []
        return Outcome('no_content', j, counts)

    # C4-C6: items
    doc_norm = _norm(sent_text)
    _clean_items(j, doc_norm, counts)

    # C7: figures in the summary
    doc_numbers = set(_numbers(sent_text))
    figures = _numbers(j['summary'])
    unsupported = [n for n in figures if n not in doc_numbers]
    counts['summary_figures'] = len(figures)
    counts['summary_figures_unsupported'] = len(unsupported)
    status, reason = 'ok', ''
    if len(unsupported) >= 2 and len(unsupported) * 2 >= len(figures):
        if not final:
            return Outcome('withheld', None, counts, retry=True, reason='summary_figures_unreliable')
        j['summary'] = ''
        status, reason = 'withheld', 'summary_figures_unreliable'
    elif unsupported:
        status = 'review'

    # C1: the truncation note
    if truncated:
        j['summary'] = (j['summary'] + '\n' if j['summary'] else '') + truncation_note(len(sent_text))
        if status == 'ok':
            status = 'truncated'
    return Outcome(status, j, counts, reason=reason)
