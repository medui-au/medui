"""Each sign-in attempt, right or wrong (ADR-257): the login guard counts from it.

Kept for a year. Never the password. `username` is what was chosen or typed, cut to 80 characters.
"""
from datetime import datetime, timezone

from app.extensions import db


class LoginAttempt(db.Model):
    __tablename__ = 'login_attempts'

    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, nullable=False, index=True,
                   default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    username = db.Column(db.String(80), nullable=False, default='', index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    address = db.Column(db.String(45), nullable=False, default='', index=True)
    ok = db.Column(db.Boolean, nullable=False, default=False)
    # password, code (two-step), refused (the guard said wait; the password wasn't checked)
    step = db.Column(db.String(12), nullable=False, default='password')
