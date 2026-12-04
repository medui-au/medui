"""[SUM] from the document store (ADR-199): a document's stored summary, shown instead of running
the [SUM] pipeline again. The summary and the listed items are what the local model noted from the
document overnight, with the items checked against its text (doc_store_enrichment); the doctor can
still run the full AI summary.

stored_summary(source, bp_id) -> dict | None
    None when the store is off, the document has no usable summary, or the summary was made from
    a different version of the document. Otherwise {'text', 'made', 'model', 'status'}: 'text' is
    the summary paragraph, then each list as a 'Label: item; item' line.

The caller has already checked, live in BP, that the document belongs to the patient.
"""
from __future__ import annotations

import json
from datetime import timezone

USABLE = ('ok', 'review', 'truncated', 'withheld')     # withheld: the items stay, the summary doesn't

LIST_LINES = (
    ('medication_changes', 'Medication changes'),
    ('diagnoses_stated', 'Diagnoses'),
    ('problems', 'Problems'),
    ('procedures_stated', 'Procedures'),
    ('follow_up_stated', 'Follow-up'),
    ('negatives_stated', 'Stated as not present'),
)


def _clean(v) -> str:
    return ' '.join(str(v or '').split())


def _item(name: str, it) -> str:
    if not isinstance(it, dict):
        return _clean(it)
    if name == 'medication_changes':
        change = _clean(it.get('change')).replace('_', ' ')
        s = ' '.join(p for p in (_clean(it.get('drug')), change) if p)
        if _clean(it.get('detail')):
            s += f" ({_clean(it['detail'])})"
    elif name == 'diagnoses_stated':
        s = _clean(it.get('term')) + (' (new)' if it.get('new') is True else '')
    elif name == 'problems':
        status = _clean(it.get('status'))
        s = _clean(it.get('term')) + (f' ({status})' if status and status != 'as_stated' else '')
    elif name == 'procedures_stated':
        when = _clean(it.get('when'))
        s = _clean(it.get('term')) + (f' ({when})' if when else '')
    elif name == 'follow_up_stated':
        when = _clean(it.get('when'))
        s = _clean(it.get('what') or it.get('term')) + (f' ({when})' if when else '')
    else:
        s = _clean(it.get('term'))
    date = _clean(it.get('date_stated'))
    if s and date and name != 'procedures_stated':
        s += f', {date}'
    return s


def format_result(data: dict, status: str) -> str:
    """The summary paragraph, then one 'Label: item; item' line per list with items."""
    lines = []
    summary = _clean(data.get('summary'))
    if status == 'withheld':
        lines.append('(The summary was held back: it gave figures not found in the document. '
                     'The items below were each found in its text.)')
    elif summary:
        lines.append(summary)
    meta = []
    if _clean(data.get('document_type')):
        meta.append(f"Document type: {_clean(data['document_type'])}")
    if _clean(data.get('author_role')):
        meta.append(f"Author: {_clean(data['author_role'])}")
    if meta:
        lines.append('\n'.join(meta))
    items = []
    for name, label in LIST_LINES:
        got = [s for s in (_item(name, it) for it in (data.get(name) or [])) if s]
        if got:
            items.append(f"{label}: {'; '.join(got)}")
    if items:
        lines.append('\n'.join(items))
    return '\n\n'.join(lines)


def stored_summary(source: str, bp_id: int) -> dict | None:
    from app.models.doc_store import DocStoreDocument, DocStoreResult
    from app.services import doc_store_service as svc
    if not svc.enabled():
        return None
    doc = DocStoreDocument.query.filter_by(source=source, bp_id=bp_id).first()
    if doc is None or doc.status not in ('ok', 'expired'):
        return None
    res = (DocStoreResult.query
           .filter(DocStoreResult.document_id == doc.id, DocStoreResult.kind == 'enrichment',
                   DocStoreResult.status.in_(USABLE))
           .order_by(DocStoreResult.created_at.desc()).first())
    if res is None or (res.text_hash and doc.content_hash and res.text_hash != doc.content_hash):
        return None
    try:
        data = json.loads(res.result) if res.result else {}
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get('no_clinical_content'):
        return None
    text = format_result(data, res.status)
    if not text:
        return None
    made = res.created_at.replace(tzinfo=timezone.utc).astimezone(svc._local_now().tzinfo)
    return {'text': text, 'made': made.strftime('%-d %b %Y'), 'model': res.model or '',
            'status': res.status}
