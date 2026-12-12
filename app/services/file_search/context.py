"""File Search as AI context, phase 1: measure (ADR-213, plans/file_search_ai_context_scope.md).

A search's results rolled up as one JSON document, as an AI query could be given them, and how
big that is at several token budgets, in two text styles, before and after redaction, with the
pre-send check's verdict. Nothing is sent to any AI, stored, or logged except counts and timings.

The document:
    deid_demographics  age and sex only
    vitals             latest height (m), weight (kg), blood pressure, each with its date
    key_results        latest eGFR (as the laboratory wrote it) and HbA1c, with dates
    history            every Active and Inactive past-history item, with its year
    searched           what was searched for, and what couldn't be searched
    first_match, last_match
    best_match         chosen by rank until the budget is used, listed by date

The fixed nodes are counted first; best_match gets what is left. An item is included whole or
not at all. Missing values are null.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

from flask import current_app

from app.services.doc_store_bundle import CHARS_PER_TOKEN

BUDGETS = (5000, 10000, 20000, None)        # tokens; None = no limit (clinical lead, 2026-12-10)
STYLES = ('passages', 'whole')
PASSAGE_SIDE = 160                          # characters either side of each match
EGFR_UNIT = 'mL/min/1.73m2'
_WORDS = re.compile(r'\S+')


def tokens(text: str) -> int:
    """Estimated tokens, as the document store's bundle counts them (cautious)."""
    return int(len(text) / CHARS_PER_TOKEN) + 1 if text else 0


def dumps(doc) -> str:
    """The document as it would be sent: compact JSON, non-ASCII kept."""
    return json.dumps(doc, ensure_ascii=False, separators=(',', ':'), default=str)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def size(doc) -> dict:
    """chars, words and estimated tokens of the serialised document; 'overhead' is the share of
    characters that are JSON (keys, quotes, punctuation) rather than values."""
    text = dumps(doc)
    values = sum(len(s) for s in _strings(doc))
    return {'chars': len(text), 'words': sum(len(_WORDS.findall(s)) for s in _strings(doc)),
            'tokens': tokens(text), 'value_chars': values,
            'overhead_pct': round(100 * (len(text) - values) / len(text)) if text else 0}


# ── The fixed nodes ───────────────────────────────────────────────────────────

def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def _blank(v):
    v = str(v).strip() if v is not None else ''
    return v or None


def fixed_nodes(demo: dict | None, history_rows: list | None, hba1c_latest: dict | None) -> dict:
    """The small nodes every rollup starts with, from the de-identified demographics block, the
    history block and the HbA1c badge's latest result."""
    demo = demo or {}
    sex = {'Female': 'F', 'Male': 'M'}.get(demo.get('GENDER'))
    bp = _blank(demo.get('BP'))
    history = {'active': [], 'inactive': []}
    for r in history_rows or []:
        name = _blank(r.get('ItemText'))
        if not name:
            continue
        year = _num(r.get('YR'))
        history['inactive' if r.get('Status') == 'Inactive' else 'active'].append(
            {'diagnosis': name, 'year': year if year else None})
    a1c = hba1c_latest or {}
    return {
        'deid_demographics': {'age_years': _num(demo.get('AGE')), 'sex': sex},
        'vitals': {
            'height_m': _num(demo.get('HEIGHTVALUE')), 'height_date': _blank(demo.get('HEIGHT_DATE')),
            'weight_kg': _num(demo.get('WEIGHTVALUE')), 'weight_date': _blank(demo.get('WEIGHT_DATE')),
            'bp': bp, 'bp_unit': 'mmHg' if bp else None, 'bp_date': _blank(demo.get('BP_DATE')) if bp else None,
        },
        'key_results': {
            'egfr': _blank(demo.get('LAST_eGFR')),
            'egfr_unit': EGFR_UNIT if _blank(demo.get('LAST_eGFR')) else None,
            'egfr_date': _blank(demo.get('LAST_eGFR_DATE')),
            'last_hba1c': _blank(a1c.get('value')),
            'last_hba1c_unit': a1c.get('unit') if a1c.get('value') else None,
            'last_hba1c_date': str(a1c['date']) if a1c.get('date') else None,
        },
        'history': history,
    }


def load_fixed(patient_id: int) -> dict:
    """fixed_nodes for a patient from BP (read-only). A block that fails is left as nulls."""
    from app.services import hba1c_criterion
    from app.services.patient_json_service import PatientJsonService
    svc = PatientJsonService()
    demo = history = a1c = None
    try:
        demo = svc.get_atomic_block('demographics', patient_id, deidentify=True)
    except Exception as exc:        # one block failing must not stop the measurement
        current_app.logger.warning('file_search context: demographics failed (%s)', type(exc).__name__)
    try:
        history = svc.get_atomic_block('history', patient_id)
    except Exception as exc:
        current_app.logger.warning('file_search context: history failed (%s)', type(exc).__name__)
    try:
        a1c = hba1c_criterion.evaluate_last(svc._get_repo().get_hba1c_series(patient_id))['latest']
    except Exception as exc:
        current_app.logger.warning('file_search context: HbA1c failed (%s)', type(exc).__name__)
    return fixed_nodes(demo if isinstance(demo, dict) and 'error' not in demo else None,
                       history if isinstance(history, list) else None, a1c)


# ── The matches ───────────────────────────────────────────────────────────────

def passages(full: list[tuple[str, bool]], side: int = PASSAGE_SIDE) -> str:
    """The text around every match, overlapping windows joined, gaps shown as ' … '."""
    text = ''.join(p for p, _ in full)
    spans, pos = [], 0
    for p, hit in full:
        if hit:
            spans.append((pos, pos + len(p)))
        pos += len(p)
    if not spans:
        return ' '.join(text[: 2 * side].split())
    windows: list[list[int]] = []
    for s, e in spans:
        a, b = max(0, s - side), min(len(text), e + side)
        if windows and a <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], b)
        else:
            windows.append([a, b])
    out = []
    for a, b in windows:
        # Out to whole words, but not through a very long token (as matcher.snippet).
        floor, ceil = max(0, a - 20), min(len(text), b + 20)
        while a > floor and text[a - 1].isalnum():
            a -= 1
        while b < ceil and text[b].isalnum():
            b += 1
        out.append(' '.join(text[a:b].split()))
    lead = '… ' if windows[0][0] > 0 else ''
    tail = ' …' if windows[-1][1] < len(text) else ''
    return lead + ' … '.join(out) + tail


def entry(hit, style: str, rank: int | None = None) -> dict:
    it = hit.item
    text = passages(hit.full) if style == 'passages' else ''.join(p for p, _ in hit.full)
    out = {'date': it.when.isoformat() if it.when else None, 'kind': it.kind,
           'title': it.title or None, 'match': hit.kind, 'text': text}
    if rank is not None:
        out = {'rank': rank, **out}
    return out


def searched_node(result) -> dict:
    q, cov = result.query, result.coverage
    gaps: dict[str, int] = {}
    for s in cov.sources.values():
        for reason, n in s.gaps.items():
            gaps[reason] = gaps.get(reason, 0) + n
    missing = [s.label for s in cov.sources.values() if s.note and s.note.startswith('Not searched')]
    out = {
        'terms': [g.label for g in q.groups],
        'synonyms': q.synonyms if q.use_synonyms else [],
        'close_spellings': [w for _, words in q.close_spellings for w in words],
        'mode': q.mode,
        'categories': sorted(result.categories),
        'items_searched': cov.searched,
        'not_searched': {'by_reason': gaps, 'documents_not_read': cov.unread_documents,
                         'sources_not_in_this_bp': missing},
    }
    from app.services.file_search import matcher
    if q.ignored:       # past the term limit: the AI is told they were not searched (ADR-218)
        out['terms_ignored'] = {'terms': list(q.ignored),
                                'note': f'Not searched: only the first {matcher.MAX_TERMS} terms are used.'}
    return out


@dataclass
class Rollup:
    doc: dict
    included: int
    total: int
    over_budget: bool = False       # the fixed nodes and first/last match alone exceed the budget


def pack(fixed: dict, searched: dict, first: dict | None, last: dict | None,
         ranked: list[dict], budget: int | None, only: set | None = None) -> Rollup:
    """The document for one budget. ranked: best-match entries in rank order, first and last
    already left out. Taken in rank order until the next one would not fit, then listed by date.
    only: take exactly these ranks instead (the unredacted twin of a redacted document)."""
    best = {'order': 'date (chosen by rank)', 'included': {}, 'total': {}, 'truncated_at': None,
            'items': []}
    doc = {**fixed, 'searched': searched, 'first_match': first, 'last_match': last,
           'best_match': best}
    base = tokens(dumps(doc))
    costs = [tokens(dumps(e)) + 1 for e in ranked]          # + the comma between items
    total_tokens = base + sum(costs)
    chosen, used = [], base
    for e, c in zip(ranked, costs):
        if only is not None:
            if e['rank'] not in only:
                continue
        elif budget is not None and used + c > budget:
            break
        chosen.append(e)
        used += c
    chosen.sort(key=lambda e: (e['date'] or '', e['rank']))
    best['items'] = chosen
    best['included'] = {'items': len(chosen), 'tokens_est': used}
    best['total'] = {'items': len(ranked), 'tokens_est': total_tokens}
    if len(chosen) < len(ranked):
        best['truncated_at'] = f'{used:,} tokens out of {total_tokens:,} tokens'.replace(',', ' ')
    return Rollup(doc=doc, included=len(chosen), total=len(ranked),
                  over_budget=budget is not None and base > budget)


def parts(result, hits_ranked: list, style: str) -> tuple[dict | None, dict | None, list[dict]]:
    """first, last and the ranked best-match entries (first and last not repeated)."""
    first, last = result.first, result.latest
    skip = {id(h) for h in (first, last) if h is not None}
    ranked = [entry(h, style, rank=i) for i, h in enumerate(hits_ranked, 1) if id(h) not in skip]
    return (entry(first, style) if first else None,
            entry(last, style) if last and last is not first else None,
            ranked)


# ── The AI context tab (ADR-213; redact on request, ADR-217) ────────────────

def estimates(patient_id: int, result, hits_ranked: list, fixed: dict | None = None) -> list[dict]:
    """Every style × budget, sized on the unredacted text: quick, and nothing is redacted. One row
    each: style, budget, included, total, tokens, over_budget. Redacted text runs a little longer
    (up to about 15% in phase 1), so these are estimates."""
    fixed = fixed if fixed is not None else load_fixed(patient_id)
    searched = searched_node(result)
    rows = []
    for style in STYLES:
        first, last, ranked = parts(result, hits_ranked, style)
        for budget in BUDGETS:
            r = pack(fixed, searched, first, last, ranked, budget)
            rows.append({'style': style, 'budget': budget, 'included': r.included, 'total': r.total,
                         'tokens': tokens(dumps(r.doc)), 'over_budget': r.over_budget})
    return rows


def redact(data, patient_id: int):
    """The pipeline's redact_all passes over each value (never the serialised JSON: ADR-073).
    Returns (redacted, identifiers_loaded)."""
    fn, seen = redactor(patient_id)
    return fn(data), seen['ok']


def redactor(patient_id: int):
    """A redact function with one token vault for every call, so a name gets the same token in
    every batch, as in a run. Returns (fn, seen); seen['ok'] is False if any call couldn't load
    the patient's identifiers."""
    from bps_redaction.escapes import mask, unmask
    from app.services.pipeline.nodes.data_assembly import redact_all
    from app.utils.token_vault import TokenVault
    from uuid import uuid4
    vault = TokenVault(f'file-search-context-{uuid4()}')
    seen = {'ok': True}

    def fn(data):
        redacted, identifiers, _ = redact_all(mask(data), patient_id, vault)
        seen['ok'] = seen['ok'] and bool(identifiers)
        return unmask(redacted)
    return fn, seen


def _check(text: str, patient_id: int) -> dict:
    from app.services.checker.scan import scan
    v = scan(text, patient_id)
    by_tier: dict[int, int] = {}
    for h in v.get('hits') or []:
        by_tier[h.get('tier')] = by_tier.get(h.get('tier'), 0) + 1
    return {'top_tier': v.get('top_tier'), 'hits': len(v.get('hits') or []), 'by_tier': by_tier,
            'identifiers': v.get('patient_identifiers')}


@dataclass
class Preview:
    built: RunContext
    style: str
    redacted_ok: bool
    tokens_redacted: int
    check: dict
    check_ms: int
    shown: dict                     # {'full': str, 'redacted': str}

    def as_detail(self) -> dict:
        """Numbers only, for the usage record."""
        return {'built': True, 'style': self.style, 'budget': self.built.budget,
                'included': self.built.included, 'total': self.built.total,
                'tokens_redacted': self.tokens_redacted, 'build_ms': self.built.build_ms,
                'redact_calls': self.built.redact_calls, 'redacted_ok': self.redacted_ok,
                'check_ms': self.check_ms,
                'check': {'top_tier': self.check.get('top_tier'), 'hits': self.check.get('hits')}}


def preview(patient_id: int, result, style: str, budget: int | None,
            fixed: dict | None = None) -> Preview:
    """What a run with these settings would be given, redacted as a run redacts it: only the
    matches that fit the budget are redacted (ADR-217). Then the pre-send check on it."""
    fn, seen = redactor(patient_id)
    built = roll_up(patient_id, result, style, budget, fn, fixed=fixed)
    text = dumps(built.doc)
    t0 = time.perf_counter()
    check = _check(text, patient_id)
    return Preview(built=built, style=style, redacted_ok=seen['ok'], tokens_redacted=tokens(text),
                   check=check, check_ms=int((time.perf_counter() - t0) * 1000),
                   shown={'full': json.dumps(built.full_doc, ensure_ascii=False, indent=1, default=str),
                          'redacted': json.dumps(built.doc, ensure_ascii=False, indent=1, default=str)})


# ── For an AI run (ADR-215, phase 2 step B) ──────────────────────────────────

SPEC_DEFAULTS = {'any': True, 'synonyms': True, 'close': True, 'categories': ['notes', 'history'],
                 'exclude_mapped': True, 'style': 'passages', 'budget': 10000}
TERMS_MAX = 400                     # as matcher.MAX_CHARS (ADR-218)


class SpecError(ValueError):
    """A search spec the run can't use (no terms, wrong types)."""


def clean_spec(raw, defaults: dict | None = None) -> dict:
    """A search spec from a run's input (§2), checked and filled from the workflow's defaults and
    then the built-in ones. budget None means the model's limit."""
    from app.services.file_search.sources import CATEGORIES
    if not isinstance(raw, dict):
        raise SpecError('The search settings are missing.')
    base = {**SPEC_DEFAULTS, **{k: v for k, v in (defaults or {}).items() if v not in (None, '')}}
    if base['budget'] == 'none':           # the workflow's default: the model's limit
        base['budget'] = None
    elif isinstance(base['budget'], str) and base['budget'].isdigit():
        base['budget'] = int(base['budget'])
    if base['budget'] not in BUDGETS:
        base['budget'] = SPEC_DEFAULTS['budget']
    if base['style'] not in STYLES:
        base['style'] = SPEC_DEFAULTS['style']
    terms = raw.get('terms')
    if not isinstance(terms, str) or not terms.strip():
        raise SpecError('Type the words to search for.')
    terms = terms.strip()[:TERMS_MAX]
    label = raw.get('label') if isinstance(raw.get('label'), str) else ''
    cats = raw.get('categories', base['categories'])
    cats = [c for c in cats if c in CATEGORIES] if isinstance(cats, list) else base['categories']
    if not cats:
        raise SpecError('Tick at least one of Notes, History or AI Generated.')
    style = raw.get('style') if raw.get('style') in STYLES else base['style']
    budget = raw.get('budget', base['budget'])
    if budget in ('none', '', None):
        budget = None
    else:
        try:
            budget = int(budget)
        except (TypeError, ValueError):
            budget = base['budget']
        if budget not in BUDGETS:
            budget = base['budget']

    def flag(k):
        v = raw.get(k, base[k])
        return v if isinstance(v, bool) else bool(base[k])
    return {'label': label.strip()[:120] or terms, 'terms': terms, 'any': flag('any'),
            'synonyms': flag('synonyms'), 'close': flag('close'), 'categories': sorted(cats),
            'exclude_mapped': flag('exclude_mapped'), 'style': style, 'budget': budget}


def model_limit(context_tokens: int | None) -> int:
    """Tokens of search context a run's model can take: its context size over the headroom the
    document store allows for the prompt and the reply (ADR-193); 20,000 when unknown."""
    from app.services.doc_store_bundle import DEFAULT_CAP, HEADROOM
    return max(1000, int(context_tokens / HEADROOM)) if context_tokens else DEFAULT_CAP


@dataclass
class RunContext:
    doc: dict | None                # the document as it goes in the prompt (redacted per policy)
    full_doc: dict | None           # the same items, unredacted (the run's Debug snapshot)
    budget: int | None
    included: int = 0
    total: int = 0
    results: int = 0
    redact_calls: int = 0
    search_ms: int = 0
    build_ms: int = 0
    terms_ignored: int = 0          # past the term limit (ADR-218)


def build_for_run(patient_id: int, spec: dict, context_tokens: int | None, redact_fn) -> RunContext:
    """Search, roll up and pack for one run. redact_fn(data) -> redacted data, the run's own
    policy and token vault (so De-redaction restores names in the reply)."""
    from app.services.file_search import service
    limit = model_limit(context_tokens)
    budget = min(spec['budget'], limit) if spec['budget'] else limit
    t0 = time.perf_counter()
    result = service.run(patient_id, spec['terms'], mode='any' if spec['any'] else 'all',
                         synonyms=spec['synonyms'], categories=frozenset(spec['categories']),
                         exclude_mapped=spec['exclude_mapped'], close=spec['close'])
    search_ms = int((time.perf_counter() - t0) * 1000)
    if result is None:
        raise SpecError('Nothing to search for in those words.')
    if not result.hits:
        raise SpecError('The search found nothing in this patient\'s file for those words, so '
                        'nothing was sent. Try other words, or tick Synonyms, Close spellings or Any.')
    out = roll_up(patient_id, result, spec['style'], budget, redact_fn, label=spec['label'])
    out.search_ms = search_ms
    out.terms_ignored = result.query.dropped
    return out


def roll_up(patient_id: int, result, style: str, budget: int | None, redact_fn,
            label: str | None = None, fixed: dict | None = None) -> RunContext:
    """Roll a search's results up and pack them for a budget (None: everything). redact_fn is
    called on the fixed parts once, then on batches of ranked items, only as many as can fit
    (§10). Packed on the redacted size, as sent."""
    from app.services.file_search import service
    t1 = time.perf_counter()
    fixed = fixed if fixed is not None else load_fixed(patient_id)
    searched = searched_node(result)
    if label is not None:
        searched['label'] = label
    first, last, ranked = parts(result, service.order(result.hits, 'best'), style)
    calls = 1
    red = redact_fn({'fixed': fixed, 'searched': searched, 'first': first, 'last': last})
    r_fixed, r_searched, r_first, r_last = red['fixed'], red['searched'], red['first'], red['last']

    # Ranked items, redacted in batches until the next one can't fit. A batch is what fits by the
    # unredacted size plus a fifth (redaction grew text by up to 15% in phase 1), at least 5 items.
    # With no budget, everything goes in one batch.
    base = tokens(dumps(pack(r_fixed, r_searched, r_first, r_last, [], None).doc))
    r_ranked: list[dict] = []
    used, i = base, 0
    while i < len(ranked) and (budget is None or used < budget):
        if budget is None:
            j = len(ranked)
        else:
            room, j, est = budget - used, i, 0
            while j < len(ranked) and (j - i < 5 or est < room * 1.2):
                est += tokens(dumps(ranked[j])) + 1
                j += 1
        batch = redact_fn(ranked[i:j])
        calls += 1
        r_ranked += batch
        used += sum(tokens(dumps(e)) + 1 for e in batch)
        i = j
    rolled = pack(r_fixed, r_searched, r_first, r_last, r_ranked, budget)
    # The total is every match, not only the ones redacted (their size isn't known).
    best = rolled.doc['best_match']
    best['total'] = {'items': len(ranked)}
    best['truncated_at'] = (f'the budget of {budget} tokens: {len(ranked) - rolled.included} more '
                            'matches left out') if rolled.included < len(ranked) else None
    full = pack(fixed, searched, first, last, ranked, budget,
                only={e['rank'] for e in best['items']})
    return RunContext(doc=rolled.doc, full_doc=full.doc, budget=budget, included=rolled.included,
                      total=len(ranked), results=len(result.hits), redact_calls=calls,
                      build_ms=int((time.perf_counter() - t1) * 1000))
