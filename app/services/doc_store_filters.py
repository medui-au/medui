"""Which BP documents the document store reads (ADR-193, plan §5).

Decided from BP's list fields, before anything is fetched:
  - the rules in app/data/doc_store_filters.json (23 rules on BP's
    document fields): 'exclude' (never fetched or stored) or 'block' (stored, never
    summarised, enriched or embedded);
  - routine pathology, by test name (the same file's "pathology" section);
  - the practice's own exclusion signatures (ADR-029, Admin → Mapping Tables →
    doc_exclusion_signatures) on a scan's title (subject and detail) or a report's test name, so
    the practice's own care plans and the like are not read either, wherever they were filed. Signatures on a document's summary apply when bundles are built.

The file's version goes on each stored document, and later into summary fingerprints.
"""
from __future__ import annotations

import json
import re
import time
from functools import lru_cache
from pathlib import Path


_FILE = Path(__file__).resolve().parents[1] / 'data' / 'doc_store_filters.json'
_LAB_TTL_S = 24 * 3600
_lab_cache: dict = {}


@lru_cache(maxsize=1)
def _load() -> dict:
    return json.loads(_FILE.read_text(encoding='utf-8'))


def version() -> str:
    return _load()['version']


def _like(pattern: str) -> re.Pattern:
    """A SQL LIKE pattern ('%' and '_') as a case-insensitive regex over the whole value."""
    body = ''.join('.*' if c == '%' else '.' if c == '_' else re.escape(c) for c in pattern)
    return re.compile(rf'^{body}$', re.I | re.S)


def _spaces(value: str) -> str:
    return r'\s+'.join(re.escape(p) for p in value.split())


@lru_cache(maxsize=1)
def _compiled() -> list[tuple[str, re.Pattern, str, int]]:
    out = []
    for r in _load()['rules']:
        v, mt = r['value'], r['match_type']
        if mt == 'pattern':
            rx = re.compile(v, re.I)
        elif mt == 'exact':
            rx = re.compile(rf'^\s*{_spaces(v)}\s*$', re.I)
        else:
            rx = re.compile(_spaces(v), re.I)
        out.append((r['field'], rx, r['action'], r['id']))
    return out


@lru_cache(maxsize=1)
def _pathology() -> tuple[list[re.Pattern], list[re.Pattern]]:
    p = _load()['pathology']
    return [_like(x) for x in p['lab_providers']], [_like(x) for x in p['keep_testnames']]


def rule_action(field_values: dict[str, str | None]) -> tuple[str | None, int | None]:
    """('exclude' | 'block', rule id) for the first rule that matches, else (None, None)."""
    for field, rx, action, rid in _compiled():
        v = field_values.get(field)
        if v and rx.search(v):
            return action, rid
    return None, None


def _norm(name: str | None) -> str:
    return ' '.join((name or '').split()).casefold()


def lab_testnames_from(pairs: list[dict]) -> frozenset[str]:
    """The excluded test names from (ProviderName, TestName) pairs filed in INVESTIGATIONS."""
    labs, keep = _pathology()
    out = set()
    for p in pairs:
        prov, test = (p.get('ProviderName') or '').strip(), (p.get('TestName') or '').strip()
        if test and any(rx.match(prov) for rx in labs) and not any(rx.match(test) for rx in keep):
            out.add(_norm(test))
    return frozenset(out)


def lab_testnames(fetch) -> frozenset[str]:
    """The excluded test names, read from BP (fetch() → pairs) at most once a day per process."""
    hit = _lab_cache.get('names')
    if hit and time.monotonic() - hit[1] < _LAB_TTL_S:
        return hit[0]
    names = lab_testnames_from(fetch())
    _lab_cache['names'] = (names, time.monotonic())
    return names


def _signature_label(title: str) -> str | None:
    from app.services import patient_json_service
    sigs = patient_json_service._exclusion_signatures()     # ADR-029's own cached reader
    t = (title or '').lower()
    for s in sigs:
        if s['match_in'] in ('title', 'any') and s['signature'] in t:
            return s['label']
    return None


def title_signature(title: str | None) -> str | None:
    """The label of the practice's exclusion signature (ADR-029) on a document's title, or None:
    File Search's "Exclude mapped docs" (ADR-214) on a listing, as the store uses it."""
    return _signature_label(title or '')


def text_signature(text: str | None) -> str | None:
    """The label of a signature matched "in summary" or "any" on a document's text or summary."""
    from app.services import patient_json_service
    t = (text or '').lower()
    if not t:
        return None
    for s in patient_json_service._exclusion_signatures():
        if s['match_in'] in ('summary', 'any') and s['signature'] in t:
            return s['label']
    return None


def scan_action(subject: str | None, contact: str | None, detail: str | None = None) -> str | None:
    """'exclude', 'block' or None for a CORRESPONDENCEIN document."""
    action, _ = rule_action({'subject': subject, 'contact': contact})
    if action:
        return action
    if _signature_label(' '.join(x for x in (subject, detail) if x)):
        return 'exclude'
    return None


def letter_action(subject: str | None) -> str | None:
    """'exclude', 'block' or None for an outgoing letter (CORRESPONDENCEOUT)."""
    action, _ = rule_action({'letter_subject': subject})
    if action:
        return action
    if _signature_label(subject or ''):
        return 'exclude'
    return None


def report_action(testname: str | None, lab_names: frozenset[str]) -> str | None:
    """'exclude', 'block' or None for an INVESTIGATIONS / INCOMINGREPORTS report."""
    if _norm(testname) in lab_names:
        return 'exclude'
    action, _ = rule_action({'testname': testname})
    if action:
        return action
    # The practice's own documents filed as results (its care plans are) — ADR-029 on the title.
    if _signature_label(testname or ''):
        return 'exclude'
    return None


def clear_cache() -> None:
    _lab_cache.clear()
    for f in (_load, _compiled, _pathology):
        f.cache_clear()
