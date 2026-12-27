"""Reading a starter protocol section by section (ADR-282). An administrator accepts each measure, each condition's
wording, each prevention line, and separately accepts or leaves out each target that is a practice's own choice. The version can be
approved only when all of them are accepted.

Kept in ProtocolVersion.sections_read: {section: {digest, by, name, at}}. None means the version was written by the
practice itself (the wizard, or a copy of its own version), which needs only the sign-off. The digest is of the
section's content, so any later edit leaves the section waiting again.
"""
import hashlib
import json
from datetime import datetime, timezone

from app.extensions import db
from app.models.protocol import ProtocolStatus, ProtocolVersion
from app.services.protocol_service import ProtocolError
from app.services.starter_protocol import OPTIONS, PRACTICE_CHOICES


def _digest(content) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:20]


def _option(o) -> list:
    return [o.code, o.label, o.plan_wording, o.patient_group, o.default_rule, o.priority, o.gp_sets, o.rationale,
            sorted([c.guideline_id, c.section_ref or '', c.quote or ''] for c in o.citations)]


def is_choice(o) -> bool:
    """A target no guideline sets for this group: marked as one, or with no guideline cited."""
    return o.code in PRACTICE_CHOICES or (not o.citations and not o.gp_sets)


def sections(version: ProtocolVersion) -> list[dict]:
    """Every section in reading order: key, tab, anchor, label, digest, choice, and read (who accepted it as it now stands)."""
    out = []

    def add(key, tab, anchor, label, content, choice=False):
        digest = _digest(content)
        mark = (version.sections_read or {}).get(key)
        read = None
        if mark and mark['digest'] == digest:
            read = dict(name=mark['name'], at=datetime.fromisoformat(mark['at']))
        out.append(dict(key=key, tab=tab, anchor=anchor, label=label, digest=digest, choice=choice, read=read,
                        can_leave_out=key.removeprefix('choice:') in PRACTICE_CHOICES))

    by_measure = {}
    for o in version.options:
        by_measure.setdefault(o.measure, []).append(o)
    for m, options in sorted(by_measure.items(), key=lambda kv: (kv[0].display_order, kv[0].id)):
        options.sort(key=lambda o: (o.priority, o.id))
        for o in options:
            if is_choice(o):
                add(f'choice:{o.code}', 'measures', f'opt-{o.id}', f'{m.label}: {o.label}', _option(o), choice=True)
        add(f'measure:{m.key}', 'measures', f'm-{m.id}', m.label, [m.label, m.unit, m.scope.value, [_option(o) for o in options]])
    for m in version.modules:
        add(f'module:{m.condition_key}', 'modules', f'mod-{m.id}', m.label,
            [m.label, m.applies_when, m.goals, m.measures_text, m.monitoring, m.services, m.patient_info, m.safety_netting,
             m.gp_reference, m.source_note])
    for p in version.prevention:
        add(f'prevention:{p.key}', 'prevention', f'prev-{p.id}', p.label, [p.label, p.rule, p.wording, p.source])
    return out


def needed(version: ProtocolVersion | None) -> bool:
    return version is not None and version.sections_read is not None


def unread(version: ProtocolVersion) -> list[dict]:
    return [s for s in sections(version) if not s['read']] if needed(version) else []


def _locked(version_id: int) -> ProtocolVersion:
    version = (ProtocolVersion.query.filter_by(id=version_id).with_for_update().populate_existing().first())
    if version is None or version.status != ProtocolStatus.draft or not needed(version):
        raise ProtocolError('Only a draft of the starter protocol is accepted section by section.')
    return version


def _as_seen(version: ProtocolVersion, key: str, digest: str) -> dict:
    section = next((s for s in sections(version) if s['key'] == key), None)
    if section is None:
        raise ProtocolError('That section is no longer in the draft.')
    if section['digest'] != digest:
        raise ProtocolError(f'{section["label"]} has changed since you opened the page. Read it again first.')
    return section


def _next(everything: list[dict], start: int) -> dict | None:
    return next((s for s in everything[start:] + everything[:start] if not s['read']), None)


def accept(version_id: int, key: str, digest: str, user) -> dict | None:
    """Record that this user accepts the section as they saw it. Returns the next section waiting, or None."""
    version = _locked(version_id)
    _as_seen(version, key, digest)
    version.sections_read = {**version.sections_read, key: dict(
        digest=digest, by=user.id, name=user.display_name or user.username, at=datetime.now(timezone.utc).isoformat())}
    db.session.commit()
    everything = sections(version)
    return _next(everything, next(i for i, s in enumerate(everything) if s['key'] == key) + 1)


def left_out(version: ProtocolVersion) -> dict[str, list[dict]]:
    """The starter's practice choices this draft doesn't have: {measure key: [{code, label}]}."""
    have, out = {o.code for o in version.options}, {}
    for spec in OPTIONS if needed(version) else ():
        if spec[1] in PRACTICE_CHOICES and spec[1] not in have:
            out.setdefault(spec[0], []).append(dict(code=spec[1], label=spec[2]))
    return out


def leave_out(version_id: int, key: str, digest: str) -> dict | None:
    """Take one of the starter's practice choices out of the draft. Its measure then waits to be read again, since the
    other targets may now apply to more patients. Returns the next section waiting, or None."""
    version = _locked(version_id)
    code = key.removeprefix('choice:')
    if code not in PRACTICE_CHOICES:
        raise ProtocolError("Only the starter protocol's practice choices are left out this way.")
    _as_seen(version, key, digest)
    at = next(i for i, s in enumerate(sections(version)) if s['key'] == key)
    version.options.remove(next(o for o in version.options if o.code == code))
    db.session.commit()
    return _next(sections(version), at)


def put_back(version_id: int, code: str) -> dict:
    """A practice choice left out, back in the draft as it came, waiting. Returns its section."""
    from app.models.protocol import ProtocolMeasure
    from app.services import starter_protocol
    from app.services.protocol_wizard import _guidelines
    version = _locked(version_id)
    spec = next((o for o in OPTIONS if o[1] == code and code in PRACTICE_CHOICES), None)
    if spec is None or any(o.code == code for o in version.options):
        raise ProtocolError('That target is not one left out of this draft.')
    starter_protocol.add_option(version, spec, ProtocolMeasure.query.filter_by(key=spec[0]).one(), _guidelines())
    db.session.commit()
    db.session.refresh(version)
    return next(s for s in sections(version) if s['key'] == f'choice:{code}')


def undo(version_id: int, key: str) -> dict | None:
    """Take an acceptance back. Returns the section."""
    version = _locked(version_id)
    version.sections_read = {k: v for k, v in version.sections_read.items() if k != key}
    db.session.commit()
    return next((s for s in sections(version) if s['key'] == key), None)
