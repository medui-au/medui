"""The Decisions step (ADR-224): pages a doctor completes before a workflow's AI runs.

decision_pages holds the page designs (JSON, versioned, approved by an administrator).
decision_records holds each completed page: what was shown and answered, who filled it in, who
affirmed it, when, and the exact sentence affirmed. An affirmed record is never changed. A run
points to its record (pipeline_runs.decision_record_id), so purging runs leaves the records.
"""
from datetime import datetime, timezone

from app.extensions import db
from app.utils.encrypted_type import EncryptedText


def _now():
    return datetime.now(timezone.utc)


class DecisionPage(db.Model):
    """One version of a page design. An approved version is never edited."""
    __tablename__ = 'decision_pages'

    id             = db.Column(db.Integer, primary_key=True)
    key            = db.Column(db.String(60), nullable=False, index=True)
    version        = db.Column(db.Integer, nullable=False)
    title          = db.Column(db.String(200), nullable=False)
    status         = db.Column(db.String(20), nullable=False, default='draft')   # draft | approved | retired
    definition     = db.Column(db.JSON, nullable=False)
    change_note    = db.Column(db.Text)
    approved_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    approved_at    = db.Column(db.DateTime)
    created_by_id  = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at     = db.Column(db.DateTime, nullable=False, default=_now)

    __table_args__ = (db.UniqueConstraint('key', 'version', name='uq_decision_page_version'),)


class DecisionRecord(db.Model):
    """One completed page for one patient. status: open → affirmed, or abandoned."""
    __tablename__ = 'decision_records'

    id              = db.Column(db.Integer, primary_key=True)
    page_id         = db.Column(db.Integer, db.ForeignKey('decision_pages.id'), nullable=False)
    pipeline_id     = db.Column(db.Integer, db.ForeignKey('pipelines.id', ondelete='SET NULL'))
    patient_id      = db.Column(db.Integer, nullable=False)
    status          = db.Column(db.String(20), nullable=False, default='open')
    completed_json  = db.Column(EncryptedText())       # answers while open; the completed page once affirmed
    statement       = db.Column(EncryptedText())       # the sentence affirmed, exactly as shown
    basis           = db.Column(db.String(20))         # discussions with: patient | carer | both
    protocol_version_id = db.Column(db.Integer, db.ForeignKey('protocol_versions.id'))
    prepared_by_id  = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    affirmed_by_id  = db.Column(db.Integer, db.ForeignKey('users.id'))
    affirmed_at     = db.Column(db.DateTime)
    created_at      = db.Column(db.DateTime, nullable=False, default=_now)
    updated_at      = db.Column(db.DateTime, nullable=False, default=_now, onupdate=_now)

    page             = db.relationship('DecisionPage')
    prepared_by      = db.relationship('User', foreign_keys=[prepared_by_id])
    affirmed_by      = db.relationship('User', foreign_keys=[affirmed_by_id])
    protocol_version = db.relationship('ProtocolVersion')

    __table_args__ = (db.Index('ix_decision_records_patient', 'patient_id', 'status', 'affirmed_at'),)


class DoctorTarget(db.Model):
    """A doctor's own standing choice for one practice protocol option (ADR-224, ADR-285): the practice's
    target affirmed (value_text is the practice's label), or their own in its place, with a reason. No
    row means they haven't chosen, and nothing is filled in. Append-only, as patient_targets. The option
    is kept by code because codes carry over when a protocol version is copied."""
    __tablename__ = 'doctor_targets'

    id                  = db.Column(db.Integer, primary_key=True)
    user_id             = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    measure_id          = db.Column(db.Integer, db.ForeignKey('protocol_measures.id'), nullable=False)
    option_code         = db.Column(db.String(60), nullable=False)
    practice_label      = db.Column(db.String(200), nullable=False)    # the practice target it replaced, then
    value_text          = db.Column(db.String(300), nullable=False)
    reason              = db.Column(db.Text, nullable=False)
    protocol_version_id = db.Column(db.Integer, db.ForeignKey('protocol_versions.id'))
    set_at              = db.Column(db.DateTime, nullable=False, default=_now)
    superseded_at       = db.Column(db.DateTime)
    superseded_by_id    = db.Column(db.Integer, db.ForeignKey('doctor_targets.id'))

    user             = db.relationship('User')
    measure          = db.relationship('ProtocolMeasure')
    protocol_version = db.relationship('ProtocolVersion')

    @property
    def affirms(self) -> bool:
        """The practice's own target, affirmed; not one of the doctor's in its place."""
        return self.value_text == self.practice_label

    # One current row per doctor and option, whatever two requests do at once.
    __table_args__ = (db.Index('uq_doctor_targets_current', 'user_id', 'measure_id', 'option_code', unique=True,
                               postgresql_where=db.text('superseded_at IS NULL')),)


class CarePlanWordingChange(db.Model):
    """One change to the care plan wording (ADR-244): a condition name, phrase or medicine added, edited,
    approved, unapproved or removed. before and after hold the whole row, so old wording can be read."""
    __tablename__ = 'care_plan_wording_changes'

    id      = db.Column(db.Integer, primary_key=True)
    kind    = db.Column(db.String(20), nullable=False, index=True)      # names | phrases | medicines
    row_id  = db.Column(db.Integer, nullable=False, index=True)
    subject = db.Column(db.Text, nullable=False)                        # the name's key, the phrase or the generic
    action  = db.Column(db.String(20), nullable=False)                  # added | edited | approved | unapproved | removed
    before  = db.Column(db.JSON)
    after   = db.Column(db.JSON)
    by_id   = db.Column(db.Integer, db.ForeignKey('users.id'))
    at      = db.Column(db.DateTime, nullable=False, default=_now)

    by = db.relationship('User')
