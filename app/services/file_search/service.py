"""Full Patient File Search (ADR-212): search one patient's whole record and say what was searched.

    run(patient_id, q) -> SearchResult

Reads BP (read-only) and MedUI's own records for this one patient, matches in Python (BP has no
full-text search, result bodies are zipped and MedUI's text is encrypted), folds repeats of the same
document, ranks, and reports coverage. Nothing is stored; the query and the text are never logged
(the usage record gets counts only).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date

from flask import current_app

from app.services.file_search import matcher
from app.services.file_search.sources import (DEFAULT_CATEGORIES, drop_filtered, LANES, Coverage, Item, bp_items,
                                              medui_items, store_items)

FOLD_ORDER = ('Document in', 'Letter out', 'Result', 'Summary', 'Document listing')   # best first


@dataclass
class Capabilities:
    store: bool
    ocr: bool
    summaries: bool                 # the store's local-AI enrichment is switched on

    @property
    def methods(self) -> list[tuple[str, bool, str]]:
        """Ways of matching: (name, used, why not)."""
        return [('exact', True, ''), ('synonyms', True, ''), ('word starts', True, ''),
                ('close spellings', matcher.close_available(), 'not installed on this server (rapidfuzz)'),
                ('by meaning', False, 'not built yet (phase 3; needs a local AI model)')]


@dataclass
class Hit:
    item: Item
    kind: str                       # how it matched: exact | all_words | synonym | close | some
    term: str
    count: int
    score: float
    parts: list[tuple[str, bool]]   # the snippet
    full: list[tuple[str, bool]]    # the whole text, hits marked (capped)
    also: list[str] = field(default_factory=list)   # other forms of the same thing that matched
    found: int = 1                  # terms found (Any can find some)
    total: int = 1


@dataclass
class SearchResult:
    query: matcher.Query
    hits: list[Hit]
    coverage: Coverage
    caps: Capabilities
    ms: int
    items_searched: int
    categories: frozenset = DEFAULT_CATEGORIES
    exclude_mapped: bool = True

    @property
    def first(self) -> Hit | None:
        dated = [h for h in self.hits if h.item.when]
        return min(dated, key=lambda h: h.item.when) if dated else None

    @property
    def latest(self) -> Hit | None:
        dated = [h for h in self.hits if h.item.when]
        return max(dated, key=lambda h: h.item.when) if dated else None

    @property
    def lanes(self) -> list[tuple[str, str]]:
        return list(LANES.items())

    @property
    def match_count(self) -> int:
        return sum(h.count for h in self.hits)


def capabilities() -> Capabilities:
    from app.services import doc_store_enrich_service, doc_store_service, ocr_service
    store = doc_store_service.enabled()
    try:
        ocr = bool(current_app.config.get('OCR_ENABLED', True)) and ocr_service.is_configured()
    except Exception as exc:       # a settings read failing must not stop the search
        current_app.logger.warning('file_search: OCR check failed (%s)', type(exc).__name__)
        ocr = False
    summaries = store and bool(current_app.config.get('AI_ENABLED', True)) \
        and doc_store_enrich_service.switched_on()
    return Capabilities(store=store, ocr=ocr, summaries=summaries)


def collect(patient_id: int, caps: Capabilities, exclude_mapped: bool = True) -> tuple[list[Item], Coverage]:
    from app.repositories.doc_store_repository import ReaderConnections
    from app.repositories.file_search_repository import BPRecord
    cov = Coverage()
    uri = current_app.config['BPSDB_URI']
    reader = ReaderConnections(uri)
    try:
        items, docs = bp_items(BPRecord(reader.main()), patient_id, cov, exclude=exclude_mapped)
        # Summaries are searched whenever the store has them, even if enrichment is now off.
        items += store_items(patient_id, docs, cov, store_on=caps.store, ocr_on=caps.ocr,
                             ai_on=caps.store, bp_reader=reader, exclude=exclude_mapped)
    finally:
        reader.close()
    items = drop_filtered(items, cov)
    if caps.store and not caps.summaries:
        cov.source('summary', 'Document summaries').note = (
            'New summaries need the document store\'s local AI, which is off; existing ones were searched.')
    items += medui_items(patient_id, cov)
    return items, cov


def _years_ago(d: date | None) -> float | None:
    if not d:
        return None
    return max(0.0, (date.today() - d).days / 365.25)


def match_items(query: matcher.Query, items: list[Item]) -> list[Hit]:
    hits: list[Hit] = []
    for it in items:
        # The text, or the title when that matches better (more of the terms, or only there).
        m, text = matcher.match(query, it.text), it.text
        in_title = matcher.match(query, it.title)
        if in_title is not None and (m is None or in_title.found > m.found):
            m, text = in_title, it.title
        if m is None:
            continue
        hits.append(Hit(
            item=it, kind=m.kind, term=m.term, count=m.count, found=m.found, total=m.total,
            score=matcher.score(m, it.weight, _years_ago(it.when)),
            parts=matcher.snippet(text, m),
            full=_full(text, m),
        ))
    return fold(hits)


def _full(text: str, m: matcher.Match) -> list[tuple[str, bool]]:
    text = text[: 20000]
    out, pos = [], 0
    for s, e in m.spans:
        if s >= len(text):
            break
        if s > pos:
            out.append((text[pos:s], False))
        out.append((text[s:e], True))
        pos = e
    if pos < len(text):
        out.append((text[pos:], False))
    return out


def fold(hits: list[Hit]) -> list[Hit]:
    """One result per document: its text, else its summary, else its listing; the others are
    named under it ("also in the summary")."""
    def rank(h: Hit) -> tuple:
        k = h.item.kind
        return (FOLD_ORDER.index(k) if k in FOLD_ORDER else 0, -h.score)
    groups: dict[str, list[Hit]] = {}
    out: list[Hit] = []
    for h in hits:
        if h.item.group:
            groups.setdefault(h.item.group, []).append(h)
        else:
            out.append(h)
    for members in groups.values():
        members.sort(key=rank)
        best = members[0]
        best.score = max(m.score for m in members)
        best.also = [_also(m.item) for m in members[1:]]
        out.append(best)
    return out


def _also(it: Item) -> str:
    return {'Summary': 'the summary', 'Document listing': 'the listing'}.get(it.kind, it.kind.lower())


def order(hits: list[Hit], view: str) -> list[Hit]:
    if view == 'date':
        return sorted(hits, key=lambda h: (h.item.when or date.min, h.score), reverse=True)
    if view == 'source':
        lane_pos = {k: i for i, k in enumerate(LANES)}
        return sorted(hits, key=lambda h: (lane_pos.get(h.item.lane, 99),
                                           -(h.item.when or date.min).toordinal()))
    return sorted(hits, key=lambda h: (h.score, h.item.when or date.min), reverse=True)


def run(patient_id: int, q: str, mode: str = 'any', synonyms: bool = True,
        categories: frozenset = DEFAULT_CATEGORIES, exclude_mapped: bool = True,
        close: bool = True) -> SearchResult | None:
    query = matcher.parse(q, mode=mode, synonyms=synonyms)
    if query.empty or not categories:
        return None
    t0 = time.perf_counter()
    caps = capabilities()
    items, cov = collect(patient_id, caps, exclude_mapped)
    items = [it for it in items if it.category in categories]
    cov = cov.only(categories)
    if close:                       # the Close spellings switch (ADR-220)
        query = matcher.with_close_spellings(
            query, matcher.vocabulary(t for it in items for t in (it.text, it.title)))
    hits = match_items(query, items)
    ms = int((time.perf_counter() - t0) * 1000)
    current_app.logger.info('file_search: %d items, %d results, %d ms', len(items), len(hits), ms)
    return SearchResult(query=query, hits=hits, coverage=cov, caps=caps, ms=ms, items_searched=len(items),
                        categories=frozenset(categories), exclude_mapped=exclude_mapped)


def read_now(patient_id: int, user_id: int | None) -> int:
    """Queue the patient's documents the store hasn't read (the whole history)."""
    from app.services import doc_store_service
    return doc_store_service.enqueue_patient(patient_id, scope='all', user_id=user_id)
