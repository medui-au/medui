"""A doctor's own standing choices (ADR-224, ADR-285): the middle step between the practice protocol and a
patient's targets. For each practice target with a rule the doctor either affirms it or puts their own in
its place, once. The Decisions page then fills that in for a patient whose record it fits, and nothing is
the patient's target until the doctor affirms it there. Without a standing choice nothing is filled in.

A choice is about the target as it read then: if the practice later changes its wording or who it is for,
the choice waits to be made again, and until then nothing is filled in from it.
"""
from datetime import datetime, timezone

from app.extensions import db
from app.models.decisions import DoctorTarget
from app.models.protocol import MeasureScope
from app.services import protocol_service as protocols
from app.services import target_why
from app.services.patient_target_service import FLAG_LABELS, can_set


class DoctorTargetError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc)


def current(user_id: int) -> dict[tuple[int, str], DoctorTarget]:
    """{(measure id, option code): row} of the doctor's defaults in force."""
    rows = DoctorTarget.query.filter_by(user_id=user_id, superseded_at=None).all()
    return {(r.measure_id, r.option_code): r for r in rows}


def in_step(row: DoctorTarget, option, version) -> bool:
    """Does the practice's target still read as it did when the doctor chose, and for the same patients?"""
    if row.practice_label != option.label:
        return False
    if version is None or row.protocol_version_id == version.id:
        return True
    then = next((o for o in (row.protocol_version.options if row.protocol_version else [])
                 if o.measure_id == option.measure_id and o.code == option.code), None)
    return then is not None and (then.default_rule or None) == (option.default_rule or None)


def rows(user) -> list[dict]:
    """The practice options with a rule, each with the doctor's standing choice if made.
    practice_changed: the practice target, or who it is for, has changed since: choose again."""
    version = protocols.live_version()
    by_measure = protocols.options_by_measure(version)
    mine = current(user.id)
    out = []
    for m in protocols.measures():
        if m.scope != MeasureScope.protocol:
            continue
        for o in sorted(by_measure.get(m.id, []), key=lambda o: (o.priority, o.id or 0)):
            if not o.default_rule or o.gp_sets:
                continue
            own = mine.pop((m.id, o.code), None)
            if protocols.is_information(o) and not own:
                continue
            flags = (o.default_rule or {}).get('any') or (o.default_rule or {}).get('all') or []
            out.append({'measure': m, 'option': o, 'own': own, 'orphan': False,
                        'why': ', '.join(FLAG_LABELS.get(f, str(f)) for f in flags),
                        'practice_changed': bool(own and not in_step(own, o, version)),
                        'rule': protocols.rule_text(o.default_rule), 'sources': target_why.sources(o)})
    # A default whose practice option is gone no longer applies; shown so the doctor can clear it.
    for own in mine.values():
        out.append({'measure': own.measure, 'option': None, 'own': own, 'orphan': True, 'practice_changed': False})
    return out


def save(user, measure_id: int, option_code: str, value: str, reason: str, version_id: int | None = None) -> DoctorTarget | None:
    """Affirm the practice's target, set the doctor's own in its place, or (empty value) clear the choice."""
    if not can_set(user):
        raise DoctorTargetError('Only a doctor can set default targets.')
    value, reason = (value or '').strip(), (reason or '').strip()
    cur = (DoctorTarget.query.filter_by(user_id=user.id, measure_id=measure_id, option_code=option_code,
                                        superseded_at=None).with_for_update().first())
    if not value:
        if cur:
            cur.superseded_at = _now()
            db.session.commit()
        return None
    version = _as_read(version_id)
    option = next((o for o in version.options if o.measure_id == measure_id and o.code == option_code and o.default_rule and not o.gp_sets), None)
    if option is None:
        raise DoctorTargetError('That target is not in the practice protocol in use.')
    if not reason and value != option.label:
        raise DoctorTargetError(f'{option.measure.label}: give a short reason for your own default.')
    if len(value) > 300 or len(reason) > 1000:
        raise DoctorTargetError(f'{option.measure.label}: the text is too long.')
    if value == option.label:
        return _affirm(user, option, version, cur)
    if cur and cur.value_text == value and cur.reason == reason and in_step(cur, option, version):
        return cur
    return _store(user, option, version, cur, value, reason)


def _affirm(user, option, version, cur, commit=True) -> DoctorTarget:
    if cur and cur.affirms and in_step(cur, option, version):
        return cur
    return _store(user, option, version, cur, option.label, '', commit)


def _store(user, option, version, cur, value, reason, commit=True) -> DoctorTarget:
    if cur:
        cur.superseded_at = _now()
        db.session.flush()            # one current row per option (partial unique index)
    row = DoctorTarget(user_id=user.id, measure_id=option.measure_id, option_code=option.code, practice_label=option.label,
                       value_text=value, reason=reason, protocol_version_id=version.id, set_at=_now())
    db.session.add(row)
    db.session.flush()
    if cur:
        cur.superseded_by_id = row.id
    if commit:
        db.session.commit()
    return row


def all_current() -> list[DoctorTarget]:
    """Every doctor's defaults in force, for the practice's administrators."""
    return (DoctorTarget.query.filter_by(superseded_at=None)
            .order_by(DoctorTarget.user_id, DoctorTarget.measure_id, DoctorTarget.option_code).all())


def affirm_all(user, version_id: int | None) -> int:
    """Affirm every practice target this doctor hasn't chosen for yet, from the version they were reading.
    The doctor's own targets are never replaced."""
    if not can_set(user):
        raise DoctorTargetError('Only a doctor can set default targets.')
    version, done = _as_read(version_id), 0
    for r in rows(user):
        if r['option'] is None or (r['own'] and not (r['practice_changed'] and r['own'].affirms)):
            continue
        _affirm(user, r['option'], version, r['own'], commit=False)
        done += 1
    db.session.commit()
    return done


def _as_read(version_id: int | None):
    """The version in use, if it is the one the doctor was reading."""
    version = protocols.live_version()
    if version is None or (version_id is not None and version_id != version.id):
        raise DoctorTargetError('The practice protocol has changed since you opened this page. Read the targets again.')
    return version
