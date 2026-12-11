"""Full Patient File Search (ADR-212): one patient's record as searchable items, and what was searched.

Each collector returns Items (plain text, ready for the matcher) and adds to a Coverage: how many
items each source has, how many were searched, and why the rest weren't. Nothing here writes to BP
or stores text; text read from BP lives only for the request.

What is left out on purpose (ADR-212): rows BP marks deleted or replaced, confidential records
(BP flag 1: counted, not read), billing, claims, audit and identifier tables.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date, datetime

from flask import current_app

# Lanes: the rows of the timeline and the groups of the Source view, in display order.
LANES = OrderedDict([
    ('notes',   'Progress notes'),
    ('history', 'History'),
    ('meds',    'Medicines'),
    ('results', 'Results'),
    ('letters', 'Letters out'),
    ('scans',   'Documents in'),
    ('summary', 'Summaries'),
    ('other',   'Other records'),
    ('medui',   'MedUI'),
])

# What the user can include (clinical lead, 2026-12-09): Notes and History on by default, AI Generated off.
CATEGORIES = OrderedDict([
    ('notes',   'Notes'),            # progress notes and scribe transcripts
    ('history', 'History'),          # everything else in the file, document summaries included
    ('ai',      'AI Generated'),     # chatbot conversations and AI outputs
])
DEFAULT_CATEGORIES = frozenset({'notes', 'history'})
_SOURCE_CATEGORY = {'notes': 'notes', 'transcripts': 'notes', 'chats': 'ai', 'ai': 'ai'}
_KIND_CATEGORY = {'Progress note': 'notes', 'Scribe transcript': 'notes', 'Chat': 'ai', 'AI output': 'ai'}


def category_of_source(key: str) -> str:
    return _SOURCE_CATEGORY.get(key, 'history')

# Where a match counts for more or less (best-match order).
WEIGHT = {
    'Past history': 1.2, 'Allergy': 1.2, 'Visit reason': 1.2, 'Medicine': 1.1, 'Prescribed': 1.0,
    'Progress note': 1.0, 'Result': 1.0, 'Letter out': 1.0, 'Document in': 1.0,
    'Document listing': 0.9, 'Summary': 0.9, 'Scribe transcript': 0.9, 'Care plan': 0.9,
    'Chat': 0.8, 'AI output': 0.7, 'Appointment': 0.7,
}

# Exclude mapped docs (ADR-214): the coverage reason for a document the practice's exclusion
# signatures (ADR-029, Admin → Mapping Tables → doc_exclusion_signatures) leave out.
FILTERED = 'left out by a practice document signature'

LETTERS_ON_THE_FLY_MAX = 150        # letters read from BP during one search (the rest: not read yet)
FULL_TEXT_MAX = 20000               # characters kept for "Show all" under a result


@dataclass
class Item:
    lane: str
    kind: str                       # what it is, as shown ('Progress note', 'Result', ...)
    key: str                        # unique within the search
    when: date | None
    title: str
    text: str
    who: str = ''                   # author or sender, when known
    chips: tuple[str, ...] = ()     # 'From the summary', 'AI-written', 'Listing only'
    group: str = ''                 # items with the same group are one thing (folded together)
    open: tuple[str, dict] | None = None    # (endpoint, url_for kwargs)
    bp_stored: int | None = None            # letters: BP's STORED (which BPSDocuments database)

    @property
    def weight(self) -> float:
        return WEIGHT.get(self.kind, 1.0)

    @property
    def category(self) -> str:
        return _KIND_CATEGORY.get(self.kind, 'history')


@dataclass
class SourceCount:
    label: str
    total: int = 0
    searched: int = 0
    gaps: dict[str, int] = field(default_factory=dict)      # reason -> count
    note: str = ''

    def gap(self, reason: str, n: int = 1) -> None:
        if n:
            self.gaps[reason] = self.gaps.get(reason, 0) + n


@dataclass
class Coverage:
    sources: OrderedDict = field(default_factory=OrderedDict)   # key -> SourceCount
    unread_documents: int = 0          # documents "Read them now" would queue
    unread_years: dict = field(default_factory=dict)    # year -> unread documents (timeline shading)
    can_read_now: bool = False
    left_out: dict = field(default_factory=dict)        # category label -> items, unticked by the user
    filtered_groups: set = field(default_factory=set)   # documents left out by a signature (ADR-214)

    def source(self, key: str, label: str) -> SourceCount:
        if key not in self.sources:
            self.sources[key] = SourceCount(label)
        return self.sources[key]

    def unread(self, when: date | None) -> None:
        self.unread_documents += 1
        if when:
            self.unread_years[when.year] = self.unread_years.get(when.year, 0) + 1

    def only(self, categories) -> 'Coverage':
        """This coverage for the chosen categories; the rest go in .left_out (label -> items)."""
        out = Coverage(can_read_now=self.can_read_now)
        for key, s in self.sources.items():
            cat = category_of_source(key)
            if cat in categories:
                out.sources[key] = s
            else:
                label = CATEGORIES[cat]
                out.left_out[label] = out.left_out.get(label, 0) + s.total
        if 'history' in categories:          # unread documents are History
            out.unread_documents, out.unread_years = self.unread_documents, self.unread_years
        else:
            out.can_read_now = False
        return out

    @property
    def total(self) -> int:
        return sum(s.total for s in self.sources.values())

    @property
    def not_searched(self) -> int:
        return sum(sum(s.gaps.values()) for s in self.sources.values())

    @property
    def searched(self) -> int:
        return sum(s.searched for s in self.sources.values())


# ── helpers ───────────────────────────────────────────────────────────────────

def _d(v) -> date | None:
    if not v:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        d = date.fromisoformat(str(v)[:10])
    except ValueError:
        return None
    return None if d.year < 1900 else d


def _join(*parts) -> str:
    return '\n'.join(str(p).strip() for p in parts if p and str(p).strip())


def _rtf(raw) -> str:
    if not raw:
        return ''
    if isinstance(raw, (bytes, bytearray, memoryview)):
        raw = bytes(raw).decode('cp1252', errors='replace')
    if not raw.lstrip().startswith('{\\rtf'):
        return raw
    from striprtf.striprtf import rtf_to_text
    try:
        return rtf_to_text(raw)
    except Exception as exc:          # striprtf raises plain exceptions on odd input
        current_app.logger.warning('file_search: RTF not read (%s)', type(exc).__name__)
        return ''


def _report_text(header, body) -> str:
    from app.services import document_service
    header, body = _bytes(header), _bytes(body)
    if not header and not body:
        return ''                       # not the renderer's "empty document" placeholder
    res = document_service.render_path_report(header, body)
    if res is document_service._HTML_EMPTY:
        return ''
    return document_service.extract_text(res) if res.render_type == 'html' else ''


def _bytes(v):
    if v is None:
        return None
    if isinstance(v, memoryview):
        return bytes(v)
    return v


def _user_names(ids) -> dict[int, str]:
    from app.models.user import User
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.id: (u.display_name or u.username) for u in User.query.filter(User.id.in_(ids)).all()}


# ── BP ────────────────────────────────────────────────────────────────────────

NOT_IN_THIS_BP = 'Not searched: this BP database doesn\'t have what it needs.'


def _bp_rows(fetch, patient_id: int, sc) -> list[dict]:
    """One BP source's rows; none, with a note, when this BP database lacks a table or column it
    reads (the demo data). On a full BP this is the plain query: nothing is checked beforehand.
    sc: the SourceCount for the note, or a function giving it (made only when needed)."""
    from app.repositories.file_search_repository import NotInThisBP
    try:
        return fetch(patient_id)
    except NotInThisBP as exc:
        current_app.logger.warning('file_search: %s skipped: not in this BP database (%s)',
                                   exc.args[0], exc.__cause__)
        (sc() if callable(sc) else sc).note = NOT_IN_THIS_BP
        return []


def _structured_rows(bp, patient_id: int, cov: Coverage) -> list[dict]:
    """The rest of the record in one query; where this BP database lacks a table or column some of
    its parts read (the demo data), part by part, naming the parts that couldn't be searched."""
    from app.repositories.file_search_repository import NotInThisBP
    try:
        return bp.structured(patient_id)
    except NotInThisBP as exc:
        rows, missing = bp.structured_by_part(patient_id)
        if missing:
            current_app.logger.warning('file_search: %d structured part(s) skipped: not in this BP database '
                                       '(first: %s)', len(missing), exc.__cause__)
            cov.source('bp:structured', 'Rest of the record').note = (
                'Not searched, as this BP database doesn\'t have what they need: ' + ', '.join(missing) + '.')
        return rows


def bp_items(bp, patient_id: int, cov: Coverage, *, exclude: bool = False) -> tuple[list[Item], dict]:
    """Progress notes, results, the listing of documents in and letters out, and the rest of the
    record. Returns (items, documents) where documents = {'scan': [...], 'letter': [...],
    'investigation': [...], 'inbox': [...]}: what the document store is asked about next.

    exclude: leave out documents the practice's exclusion signatures match (ADR-214), on the
    title as the document store does (a scan's subject and detail, a letter's subject, a result's
    test name) and, for a result BP holds as text, on that text too."""
    from app.services import doc_store_filters as filters
    items: list[Item] = []

    # Progress notes
    sc = cov.source('notes', 'Progress notes')
    for r in _bp_rows(bp.visits, patient_id, sc):
        sc.total += 1
        if r.get('Confidential'):
            sc.gap('confidential in BP')
            continue
        text = _join(r.get('Reason') and f"Reason: {r['Reason']}", _rtf(r.get('History')),
                     _rtf(r.get('VisitNotes')))
        sc.searched += 1
        items.append(Item('notes', 'Progress note', f"visit:{r['VISITID']}", _d(r.get('ItemDate')),
                          r.get('Reason') or 'Progress note', text, who=r.get('DrName') or '',
                          open=('clinical.progress_notes', {'patient_id': patient_id})))

    # Results: the RTF BP holds; reports kept only as a document come from the store.
    sc = cov.source('results', 'Results')
    docs: dict[str, list] = {'scan': [], 'letter': [], 'investigation': [], 'inbox': []}
    for r in _bp_rows(bp.reports, patient_id, sc):
        sc.total += 1
        if r.get('Confidential'):
            sc.gap('confidential in BP')
            continue
        source, rid = r['Source'], int(r['REPORTID'])
        text = _join(r.get('Comment'), _report_text(r.get('ReportHeader'), r.get('ReportBody')))
        if exclude and (filters.title_signature(r.get('TestName')) or filters.text_signature(text)):
            sc.gap(FILTERED)
            continue
        open_ = ('viewer.pathology_viewer', {'patient_id': patient_id, 'report_id': rid,
                                             'inbox': 1 if source == 'inbox' else 0})
        item = Item('results', 'Result', f'{source}:{rid}', _d(r.get('ItemDate')),
                    r.get('TestName') or 'Result', text, who=r.get('ProviderName') or '',
                    group=f'{source}:{rid}', open=open_)
        if text.strip():
            sc.searched += 1
            items.append(item)
        elif r.get('HasPages'):
            docs[source].append(item)           # the store may have its text
        else:
            sc.searched += 1                    # nothing in it to search
            items.append(item)

    # Documents in: BP's listing is always searched; the content comes from the store.
    sc = cov.source('scans', 'Documents in')
    for r in _bp_rows(bp.scans, patient_id, sc):
        sc.total += 1
        did = int(r['DOCUMENTID'])
        if r.get('Confidential'):
            sc.gap('confidential in BP')
            continue
        if exclude and filters.title_signature(' '.join(x for x in (r.get('Subject'), r.get('Detail')) if x)):
            sc.gap(FILTERED)
            continue
        title = r.get('Subject') or r.get('Category') or 'Document'
        item = Item('scans', 'Document listing', f'scanlist:{did}', _d(r.get('ItemDate')), title,
                    _join(r.get('Category'), r.get('Subject'), r.get('Detail'), r.get('Comment')),
                    who=r.get('ContactName') or '', chips=('Listing only',), group=f'scan:{did}',
                    open=('viewer.scans_viewer', {'patient_id': patient_id, 'document_id': did}))
        items.append(item)
        if r.get('ClinicalImage'):
            sc.gap('a photo: listing searched')
            continue
        docs['scan'].append(item)

    # Letters out: listing searched; content from the store, else read from BP now.
    sc = cov.source('letters', 'Letters out')
    for r in _bp_rows(bp.letters, patient_id, sc):
        sc.total += 1
        rid = int(r['RECORDID'])
        if r.get('Confidential'):
            sc.gap('confidential in BP')
            continue
        if exclude and filters.title_signature(r.get('Subject')):
            sc.gap(FILTERED)
            continue
        item = Item('letters', 'Letter out', f'letter:{rid}', _d(r.get('ItemDate')),
                    r.get('Subject') or 'Letter', _join(r.get('Subject'), r.get('Comment')),
                    who=r.get('ContactName') or '', group=f'letter:{rid}',
                    open=('viewer.letters_viewer', {'patient_id': patient_id, 'record_id': rid}),
                    bp_stored=r.get('STORED'))
        items.append(item)                          # its listing is always searched
        docs['letter'].append(item)

    # Everything else; prescribing history is its own query (its tables can be missing).
    rows = _structured_rows(bp, patient_id, cov)
    rows += _bp_rows(bp.prescribing, patient_id, lambda: cov.source('bp:Prescribed', 'Prescribed'))
    for r in rows:
        lane, kind = r['Lane'], r['Kind']
        sc = cov.source(f'bp:{kind}', kind)
        sc.total += 1
        sc.searched += 1
        text = _join(r.get('Title'), r.get('B1'), r.get('B2'), r.get('B3'))
        items.append(Item(lane, kind, f"{kind}:{r['ItemKey']}", _d(r.get('ItemDate')),
                          (r.get('Title') or kind).strip(), text,
                          open=('clinical.patient', {'patient_id': patient_id})))
    return items, docs


# ── The document store ────────────────────────────────────────────────────────

def store_items(patient_id: int, docs: dict, cov: Coverage, *, store_on: bool, ocr_on: bool,
                ai_on: bool, bp_reader=None, exclude: bool = False) -> list[Item]:
    """The stored text (and summary) of each document BP listed; letters not in the store are
    read from BP now (RTF only). Adds the gaps to the coverage.

    exclude: a document whose text or summary an "in summary" or "any" signature matches is left
    out (ADR-214); its group goes in cov.filtered_groups so its listing is dropped too."""
    from app.repositories import doc_store_repository as repo
    from app.services import doc_store_filters as filters
    from app.services.doc_store_summary_view import USABLE

    items: list[Item] = []
    found: dict = {}
    keys = [(src, int(i.group.split(':')[1])) for src in ('scan', 'letter', 'investigation', 'inbox')
            for i in docs[src]]
    if store_on and keys:
        found = repo.documents_with_text(keys)

    summaries: dict = {}
    if store_on and ai_on and found:
        summaries = repo.latest_enrichments([d.id for d, _ in found.values()], USABLE)

    labels = {'scan': ('scans', 'Documents in'), 'letter': ('letters', 'Letters out'),
              'investigation': ('results', 'Results'), 'inbox': ('results', 'Results')}
    kinds = {'scan': 'Document in', 'letter': 'Letter out', 'investigation': 'Result', 'inbox': 'Result'}
    letters_read_now = 0
    for src in ('scan', 'letter', 'investigation', 'inbox'):
        sc = cov.source(*labels[src])
        listing = 'listing only: ' if src in ('scan', 'letter') else ''
        for base in docs[src]:
            bp_id = int(base.group.split(':')[1])
            doc, text = found.get((src, bp_id), (None, None))
            tried_now = False
            if not text and src == 'letter' and bp_reader is not None \
                    and letters_read_now < LETTERS_ON_THE_FLY_MAX:
                letters_read_now += 1
                tried_now = True
                text = _letter_now(bp_reader, bp_id, base.bp_stored)
                if text:
                    sc.note = 'Letters not in the document store were read from BP for this search.'
            summary = _summary_text(summaries[doc.id], doc) \
                if doc is not None and doc.id in summaries else ''
            if exclude and (filters.text_signature(text) or filters.text_signature(summary)):
                sc.gap(FILTERED)
                cov.filtered_groups.add(base.group)
                continue
            if text:
                sc.searched += 1
                items.append(Item(base.lane, kinds[src], f'{src}:{bp_id}', base.when, base.title, text,
                                  who=base.who, group=base.group, open=base.open))
            else:
                if src in ('investigation', 'inbox'):
                    items.append(base)              # its test name and provider are still searched
                has_summary = doc is not None and doc.id in summaries
                if doc is not None and doc.status == 'expired':
                    sc.gap('text removed after the retention window'
                           + ('; summary searched' if has_summary else ''))
                elif doc is not None and doc.status in ('empty', 'unreadable', 'too_large'):
                    sc.gap(listing + {'empty': 'no text in it', 'unreadable': 'unreadable',
                                      'too_large': 'too large to read'}[doc.status])
                elif tried_now and not store_on:
                    sc.gap('listing only: a PDF or image, and the document store is off on this installation')
                elif tried_now:
                    sc.gap('listing only: not read yet (a PDF or image)')
                    cov.unread(base.when)
                elif not store_on:
                    sc.gap('listing only: the document store is off on this installation' if listing
                           else 'kept as a document; the document store is off on this installation')
                elif src == 'scan' and not ocr_on:
                    sc.gap('listing only: OCR is off on this installation')
                else:
                    sc.gap(listing + 'not read yet' if listing else 'kept as a document; not read yet')
                    cov.unread(base.when)
            # The summary, searched whenever there is one (clinical lead, 2026-12-09).
            if summary:
                ss = cov.source('summary', 'Document summaries')
                ss.total += 1
                ss.searched += 1
                items.append(Item('summary', 'Summary', f'sum:{src}:{bp_id}', base.when, base.title,
                                  summary, who=base.who, chips=('From the summary',), group=base.group,
                                  open=base.open))
    if not (store_on and ai_on):
        cov.source('summary', 'Document summaries').note = (
            'Not searched: summaries need the document store and local AI.')
    cov.can_read_now = store_on and cov.unread_documents > 0
    return items


def drop_filtered(items: list[Item], cov: Coverage) -> list[Item]:
    """Drop every item of a document left out on its text or summary (ADR-214): its listing was
    collected before its text was read, and a document is either searched or left out, never half."""
    if not cov.filtered_groups:
        return items
    return [it for it in items if not it.group or it.group not in cov.filtered_groups]


def _summary_text(res, doc) -> str:
    from app.services.doc_store_summary_view import format_result
    if res.text_hash and doc.content_hash and res.text_hash != doc.content_hash:
        return ''
    try:
        data = json.loads(res.result) if res.result else {}
    except ValueError:
        return ''
    if not isinstance(data, dict) or data.get('no_clinical_content'):
        return ''
    return format_result(data, res.status)


def _letter_now(reader, record_id: int, stored) -> str:
    """An outgoing letter's text read from BP now: RTF and text only (a PDF needs OCR: left for
    the store). Nothing is kept."""
    from app.services import document_service
    if not stored:
        return ''
    try:
        binary = reader.letter_binary(record_id, int(stored))
    except Exception as exc:          # pyodbc and friends: a letter we can't read is a gap
        current_app.logger.warning('file_search: letter not read (%s)', type(exc).__name__)
        return ''
    if not binary:
        return ''
    res = document_service.render_letter(binary)
    if res.render_type != 'html':
        return ''
    return document_service.extract_text(res)


# ── MedUI's own records ───────────────────────────────────────────────────────

def medui_items(patient_id: int, cov: Coverage) -> list[Item]:
    """Chats, scribe transcripts, care plans and AI outputs for this patient, every clinician's,
    each labelled with who made it (clinical lead, 2026-12-09)."""
    from app.extensions import db
    from app.models.careplan import Careplan, CareplanRow
    from app.models.chat import ChatMessage, ChatSession
    from app.models.consultation_transcript import ConsultationTranscript
    from app.models.gpccmp import GpccmpSession
    from app.models.pipeline import Pipeline, PipelineRun, RunStatus

    items: list[Item] = []

    sessions = (ChatSession.query.filter_by(patient_id=patient_id, is_deleted=False).all())
    msgs = (ChatMessage.query.filter(ChatMessage.session_id.in_([s.id for s in sessions] or [0]),
                                     ChatMessage.role.in_(('user', 'assistant'))).all())
    names = _user_names({s.user_id for s in sessions})
    by_session = {s.id: s for s in sessions}
    sc = cov.source('chats', 'Chatbot conversations')
    for m in msgs:
        s = by_session[m.session_id]
        sc.total += 1
        sc.searched += 1
        items.append(Item('medui', 'Chat', f'chat:{m.id}', _d(m.created_at),
                          (s.title or 'Chat') + (' (question)' if m.role == 'user' else ' (answer)'),
                          m.content or '', who=names.get(s.user_id, ''),
                          chips=('AI-written',) if m.role == 'assistant' else (),
                          group=f'chat:{s.id}:{m.id}'))

    sc = cov.source('transcripts', 'Scribe transcripts')
    trs = ConsultationTranscript.query.filter_by(patient_id=patient_id).all()
    names.update(_user_names({t.user_id for t in trs} - set(names)))
    for t in trs:
        sc.total += 1
        if not t.transcript_text:
            sc.gap('empty')
            continue
        sc.searched += 1
        items.append(Item('medui', 'Scribe transcript', f'tr:{t.id}', _d(t.created_at), 'Scribe transcript',
                          t.transcript_text, who=names.get(t.user_id, '')))

    sc = cov.source('careplans', 'Care plans')
    plans = Careplan.query.filter_by(patient_id=patient_id).all()
    rows = CareplanRow.query.filter(CareplanRow.careplan_id.in_([p.id for p in plans] or [0])).all()
    names.update(_user_names({p.author_id for p in plans} - set(names)))
    for p in plans:
        sc.total += 1
        sc.searched += 1
        text = _join(p.header_text, *[_join(r.issue_label, r.goals_text, r.management_text, r.providers_text)
                                      for r in rows if r.careplan_id == p.id])
        items.append(Item('medui', 'Care plan', f'cp:{p.id}', _d(p.filed_at or p.created_at),
                          f'Care plan ({p.status.value})', text, who=names.get(p.author_id, '')))
    gs = GpccmpSession.query.filter_by(patient_id=patient_id).all()
    names.update(_user_names({g.user_id for g in gs} - set(names)))
    for g in gs:
        sc.total += 1
        sc.searched += 1
        items.append(Item('medui', 'Care plan', f'gpccmp:{g.id}', _d(g.created_at),
                          f'GPCCMP form ({g.status.value})', _flatten(g.decisions_json),
                          who=names.get(g.user_id, ''),
                          open=('gpccmp.session', {'session_id': g.id})))

    # AI outputs: finished runs for this patient; chat runs are already in the chats above.
    sc = cov.source('ai', 'AI outputs')
    chat_runs = db.session.query(ChatMessage.pipeline_run_id).filter(ChatMessage.pipeline_run_id.isnot(None))
    runs = (db.session.query(PipelineRun, Pipeline.name)
            .join(Pipeline, Pipeline.id == PipelineRun.pipeline_id)
            .filter(PipelineRun.patient_id == patient_id, PipelineRun.status == RunStatus.completed,
                    PipelineRun.output_json.isnot(None), Pipeline.classifier.isnot(None),
                    ~PipelineRun.id.in_(chat_runs))
            .all())
    names.update(_user_names({r.initiated_by_id for r, _ in runs} - set(names)))
    for run, pname in runs:
        try:
            out = (json.loads(run.output_json or '{}') or {}).get('final_output') or ''
        except ValueError:
            out = ''
        if not isinstance(out, str):
            out = json.dumps(out, ensure_ascii=False)
        sc.total += 1
        if not out.strip():
            sc.gap('no output')
            continue
        sc.searched += 1
        items.append(Item('medui', 'AI output', f'run:{run.id}', _d(run.finished_at or run.started_at),
                          pname, out, who=names.get(run.initiated_by_id, ''), chips=('AI-written',)))
    return items


def _flatten(raw) -> str:
    """The words in a JSON form, one value per line."""
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return str(raw or '')
    out: list[str] = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str) and v.strip():
            out.append(v.strip())
    walk(data)
    return '\n'.join(out)
