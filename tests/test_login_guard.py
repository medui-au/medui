"""The login guard (ADR-257): wrong passwords slowed by name, refused by address, before BP is asked.

Users, passwords and addresses here are invented (addresses from the documentation ranges).
"""
import os
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.services import login_guard_service as guard


@pytest.mark.parametrize('failures, wait', [
    (0, 0), (4, 0), (5, 15), (6, 30), (7, 60), (8, 120), (9, 240), (10, 300), (30, 300),
])
def test_wait_grows_and_stops_at_five_minutes(failures, wait):
    assert guard.name_wait(failures) == wait


def test_messages_say_how_long():
    assert 'Wait 15 seconds' in guard.Verdict(False, 15, 'name').message()
    assert 'Wait 5 minutes' in guard.Verdict(False, 300, 'name').message()
    assert 'this computer' in guard.Verdict(False, 600, 'address').message()
    assert guard.Verdict(True).message() == ''


# ── signing in (needs the throwaway test database) ───────────────────────────

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')

PASSWORD = 'invented-pass-1'
HOME = '192.0.2.10'
AWAY = '198.51.100.7'


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.user import User
    from app.services.auth_service import AuthService
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False,
                      BPSDB_URI='DRIVER={x};SERVER={sql.example};')
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        admin = User(username='localadmin', display_name='Local Admin', security_level=9,
                     is_local_admin=True, password_hash='x')
        admin.set_password(PASSWORD)
        doctor = User(username='7', display_name='Dr Invented', security_level=5, password_hash='x')
        db.session.add_all([admin, doctor])
        db.session.commit()
        # Doctors' passwords are checked against BP: count how often that happens.
        bp_asked = []
        real = AuthService.authenticate

        def fake(username, password):
            if username == '7':
                bp_asked.append(password)
                return doctor if password == 'right-bp-pass' else None
            return real(username, password)
        monkeypatch.setattr(AuthService, 'authenticate', staticmethod(fake))
        yield SimpleNamespace(app=app, db=db, admin=admin, doctor=doctor, bp_asked=bp_asked)
        db.session.remove()
        db.drop_all()


def _try(ctx, username, password, addr=HOME):
    from flask import g
    g.pop('_login_user', None)
    client = ctx.app.test_client()
    r = client.post('/auth/login', data={'username': username, 'password': password},
                    environ_base={'REMOTE_ADDR': addr})
    with client.session_transaction() as s:
        flashes = [m for _, m in s.get('_flashes', [])]
    signed_in = client.get('/me/settings').status_code == 200
    return signed_in, r, ' '.join(flashes)


def _age_all(ctx, seconds):
    from app.models.login_attempt import LoginAttempt
    for row in LoginAttempt.query.all():
        row.at -= timedelta(seconds=seconds)
    ctx.db.session.commit()


@needs_db
def test_five_wrong_tries_then_a_wait_and_bp_is_not_asked(ctx):
    for _ in range(5):
        assert not _try(ctx, '7', 'guess')[0]
    assert len(ctx.bp_asked) == 5
    ok, _, msg = _try(ctx, '7', 'right-bp-pass')
    assert not ok and 'Wait 15 seconds' in msg
    assert len(ctx.bp_asked) == 5                       # refused before BP was asked


@needs_db
def test_refused_tries_do_not_make_the_wait_longer(ctx):
    for _ in range(5):
        _try(ctx, '7', 'guess')
    for _ in range(10):
        _try(ctx, '7', 'guess')
    _age_all(ctx, 16)
    assert _try(ctx, '7', 'right-bp-pass')[0]


@needs_db
def test_the_wait_doubles_after_each_wrong_try(ctx):
    for _ in range(5):
        _try(ctx, '7', 'guess')
    _age_all(ctx, 16)
    assert not _try(ctx, '7', 'guess')[0]               # the sixth wrong try is checked
    _, _, msg = _try(ctx, '7', 'right-bp-pass')
    assert 'Wait 30 seconds' in msg or 'Wait 29 seconds' in msg


@needs_db
def test_a_right_password_starts_the_count_again(ctx):
    for _ in range(4):
        _try(ctx, '7', 'guess')
    assert _try(ctx, '7', 'right-bp-pass')[0]
    for _ in range(4):
        _try(ctx, '7', 'guess')
    assert _try(ctx, '7', 'right-bp-pass')[0]


@needs_db
def test_old_wrong_tries_are_forgotten_after_15_minutes(ctx):
    for _ in range(6):
        _try(ctx, '7', 'guess')
    _age_all(ctx, 15 * 60 + 1)
    assert _try(ctx, '7', 'right-bp-pass')[0]


@needs_db
def test_one_name_slowed_does_not_slow_another(ctx):
    for _ in range(6):
        _try(ctx, '7', 'guess')
    assert _try(ctx, 'localadmin', PASSWORD)[0]


@needs_db
def test_an_unknown_name_gets_the_same_treatment(ctx):
    for _ in range(5):
        _try(ctx, 'nobody', 'guess')
    _, _, unknown = _try(ctx, 'nobody', 'guess')
    for _ in range(5):
        _try(ctx, '7', 'guess', addr=AWAY)
    _, _, known = _try(ctx, '7', 'guess', addr=AWAY)
    assert unknown == known and 'Wait 15 seconds' in known


@needs_db
def test_twenty_wrong_from_one_address_refuses_that_address(ctx):
    for i in range(20):
        _try(ctx, f'name{i}', 'guess')
    ok, _, msg = _try(ctx, 'localadmin', PASSWORD)
    assert not ok and 'this computer' in msg
    assert _try(ctx, 'localadmin', PASSWORD, addr=AWAY)[0]       # another computer is fine
    _age_all(ctx, 3601)
    assert _try(ctx, 'localadmin', PASSWORD)[0]                  # and it clears within the hour


@needs_db
def test_attempts_are_kept_without_passwords(ctx):
    from app.models.login_attempt import LoginAttempt
    _try(ctx, '7', 'guess-text-1')
    _try(ctx, '7', 'right-bp-pass')
    rows = LoginAttempt.query.order_by(LoginAttempt.id).all()
    assert [(r.username, r.ok, r.step, r.address) for r in rows] == [
        ('7', False, 'password', HOME), ('7', True, 'password', HOME)]
    assert rows[1].user_id == ctx.doctor.id
    cols = {c.name for c in LoginAttempt.__table__.columns}
    assert not {'password', 'secret'} & cols


@needs_db
def test_administrator_is_told_after_guessing(ctx):
    assert _try(ctx, 'localadmin', PASSWORD)[0]
    for i in range(6):
        _try(ctx, '7', 'guess', addr=AWAY)
    ok, _, msg = _try(ctx, 'localadmin', PASSWORD)
    assert ok and 'Since you last signed in: 5 wrong sign-ins from 1 computer' in msg
    assert '1 try the login guard refused' in msg
    ok, _, msg = _try(ctx, 'localadmin', PASSWORD)
    assert ok and 'Since you last signed in' not in msg           # only new ones


@needs_db
def test_doctors_are_not_shown_the_notice(ctx):
    assert _try(ctx, '7', 'right-bp-pass')[0]
    for i in range(6):
        _try(ctx, f'n{i}', 'guess', addr=AWAY)
    ok, _, msg = _try(ctx, '7', 'right-bp-pass')
    assert ok and 'Since you last signed in' not in msg


@needs_db
def test_wrong_two_step_codes_are_recorded(ctx):
    from app.models.login_attempt import LoginAttempt
    from app.services import two_step_service as ts
    ctx.admin.two_step_secret = __import__('app.utils.crypto', fromlist=['x']).encrypt_secret(ts.new_secret())
    ctx.admin.two_step_on_at = guard._now()
    ctx.db.session.commit()
    from flask import g
    g.pop('_login_user', None)
    client = ctx.app.test_client()
    client.post('/auth/login', data={'username': 'localadmin', 'password': PASSWORD})
    client.post('/auth/login/code', data={'code': '000000'})
    steps = [(r.step, r.ok) for r in LoginAttempt.query.order_by(LoginAttempt.id)]
    assert steps == [('password', True), ('code', False)]


@needs_db
def test_year_old_rows_are_deleted(ctx, monkeypatch):
    from app.models.login_attempt import LoginAttempt
    _try(ctx, '7', 'guess')
    _age_all(ctx, 366 * 86400)
    monkeypatch.setattr(guard.random, 'random', lambda: 0.0)
    _try(ctx, '7', 'guess')
    assert LoginAttempt.query.count() == 1
