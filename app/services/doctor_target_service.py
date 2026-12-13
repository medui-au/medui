"""A doctor's own default targets (ADR-224): the middle layer between the practice protocol and a
patient's targets. Only differences from the practice are stored, keyed on the protocol option they
replace, so every later practice change still reaches the doctor's other defaults. A default only
fills in the Decisions page; nothing is a patient's target until a doctor affirms it there.
"""
from datetime import datetime, timezone

from app.extensions import db
from app.models.decisions import DoctorTarget
from app.models.protocol import MeasureScope
from app.services import protocol_service as protocols
from app.services.patient_target_service import FLAG_LABELS, can_set


class DoctorTargetError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc)


def current(user_id: int) -> dict[tuple[int, str], DoctorTarget]:
    """{(measure id, option code): row} of the doctor's defaults in force."""
    rows = DoctorTarget.query.filter_by(user_id=user_id, superseded_at=None).all()
    return {(r.measure_id, r.option_code): r for r in rows}


def rows(user) -> list[dict]:
    """The practice options that can be preselected, each with the doctor's own default if set.
    practice_changed: the practice target has moved since the doctor set theirs."""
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
            flags = (o.default_rule or {}).get('any') or (o.default_rule or {}).get('all') or []
            out.append({'measure': m, 'option': o, 'own': own, 'orphan': False,
                        'why': ', '.join(FLAG_LABELS.get(f, str(f)) for f in flags),
                        'practice_changed': bool(own and own.practice_label != o.label)})
    # A default whose practice option is gone no longer applies; shown so the doctor can clear it.
    for own in mine.values():
        out.append({'measure': own.measure, 'option': None, 'own': own, 'orphan': True, 'practice_changed': False})
    return out


def save(user, measure_id: int, option_code: str, value: str, reason: str) -> DoctorTarget | None:
    """Set, change or (empty value) clear the doctor's default for one practice option."""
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
    version = protocols.live_version()
    option = next((o for o in (version.options if version else [])
                   if o.measure_id == measure_id and o.code == option_code and o.default_rule and not o.gp_sets), None)
    if option is None:
        raise DoctorTargetError('That target is not in the practice protocol in use.')
    if not reason:
        raise DoctorTargetError(f'{option.measure.label}: give a short reason for your own default.')
    if len(value) > 300 or len(reason) > 1000:
        raise DoctorTargetError(f'{option.measure.label}: the text is too long.')
    if value == option.label:
        raise DoctorTargetError(f'{option.measure.label}: that is already the practice target.')
    if cur and cur.value_text == value and cur.reason == reason and cur.practice_label == option.label:
        return cur
    if cur:
        cur.superseded_at = _now()
        db.session.flush()            # one current row per option (partial unique index)
    row = DoctorTarget(user_id=user.id, measure_id=measure_id, option_code=option_code, practice_label=option.label,
                       value_text=value, reason=reason, protocol_version_id=version.id, set_at=_now())
    db.session.add(row)
    db.session.flush()
    if cur:
        cur.superseded_by_id = row.id
    db.session.commit()
    return row


def all_current() -> list[DoctorTarget]:
    """Every doctor's defaults in force, for the practice's administrators."""
    return (DoctorTarget.query.filter_by(superseded_at=None)
            .order_by(DoctorTarget.user_id, DoctorTarget.measure_id, DoctorTarget.option_code).all())
