"""The sign-in log (ADR-258): Admin → Sign-in Log, and your own recent sign-ins in My settings.

Users, passwords and addresses here are invented (addresses from the documentation ranges).
"""
import os
from types import SimpleNamespace

import pytest

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
pytestmark = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                                reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')

PASSWORD = 'invented-pass-1'
HOME = '192.0.2.10'
AWAY = '198.51.100.7'
TYPED_SECRET = 'Sunflower-Invented-42'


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
        manager = User(username='8', display_name='Pat Level-Seven', security_level=7, password_hash='x')
        db.session.add_all([admin, doctor, manager])
        db.session.commit()
        real = AuthService.authenticate
        bp_users = {'7': doctor, '8': manager}

        def fake(username, password):
            if username in bp_users:
                return bp_users[username] if password == 'right-bp-pass' else None
            return real(username, password)
        monkeypatch.setattr(AuthService, 'authenticate', staticmethod(fake))
        yield SimpleNamespace(app=app, db=db, admin=admin, doctor=doctor, manager=manager)
        db.session.remove()
        db.drop_all()


def _client(ctx):
    from flask import g
    g.pop('_login_user', None)
    return ctx.app.test_client()


def _try(ctx, username, password, addr=HOME, client=None):
    client = client or _client(ctx)
    client.post('/auth/login', data={'username': username, 'password': password},
                environ_base={'REMOTE_ADDR': addr})
    return client


def _admin(ctx, addr=HOME):
    return _try(ctx, 'localadmin', PASSWORD, addr)


def test_an_unknown_name_is_never_kept_as_typed(ctx):
    from app.models.login_attempt import LoginAttempt
    _try(ctx, TYPED_SECRET, 'x')
    _try(ctx, TYPED_SECRET, 'y')
    _try(ctx, '7', 'wrong')
    names = [r.username for r in LoginAttempt.query.order_by(LoginAttempt.id)]
    assert TYPED_SECRET not in ' '.join(names)
    assert names[0].startswith('unknown:') and names[0] == names[1]     # still counted together
    assert names[2] == '7'


def test_page_lists_attempts_without_what_was_typed(ctx):
    _try(ctx, TYPED_SECRET, 'x', addr=AWAY)
    _try(ctx, '7', 'wrong', addr=AWAY)
    _try(ctx, '7', 'right-bp-pass')
    page = _admin(ctx).get('/admin/sign-ins').get_data(as_text=True)
    assert 'Sign-in log' in page
    assert TYPED_SECRET not in page
    assert 'an unknown name' in page and 'Dr Invented' in page and AWAY in page
    assert 'href="/admin/sign-ins"' in page or '/admin/sign-ins' in page      # menu link


def test_only_full_administrators(ctx):
    for user in ('7', '8'):
        client = _try(ctx, user, 'right-bp-pass')
        assert client.get('/admin/sign-ins').status_code == 403
        assert 'Sign-in Log' not in client.get('/').get_data(as_text=True)


def test_totals_and_filters(ctx):
    for _ in range(3):
        _try(ctx, '7', 'wrong', addr=AWAY)
    _try(ctx, '7', 'right-bp-pass')
    from app.services import sign_in_log_service as svc
    log = svc.load(svc.Filters())
    assert (log.right, log.wrong, log.refused) == (1, 3, 0)
    assert log.top_addresses[0] == (AWAY, 3)
    wrong = svc.load(svc.Filters(result='wrong'))
    assert len(wrong.rows) == 3 and all(not r['ok'] for r in wrong.rows)
    away = svc.load(svc.Filters(address=AWAY))
    assert {r['address'] for r in away.rows} == {AWAY}
    mine = svc.load(svc.Filters(user_id=ctx.doctor.id))
    assert len(mine.rows) == 4


def test_new_computer_is_marked_once(ctx):
    _try(ctx, '7', 'right-bp-pass', addr=HOME)
    _try(ctx, '7', 'right-bp-pass', addr=HOME)
    _try(ctx, '7', 'right-bp-pass', addr=AWAY)
    from app.services import sign_in_log_service as svc
    rows = [r for r in svc.load(svc.Filters(user_id=ctx.doctor.id)).rows]   # newest first
    assert [('New computer' in r['flags']) for r in rows] == [True, False, True]


def test_refused_tries_are_shown_as_refused(ctx):
    for _ in range(6):
        _try(ctx, '7', 'wrong')
    from app.services import sign_in_log_service as svc
    log = svc.load(svc.Filters())
    assert log.refused == 1 and log.rows[0]['refused']


def test_my_settings_shows_only_my_own(ctx):
    _try(ctx, '7', 'wrong', addr=AWAY)
    _try(ctx, '8', 'wrong', addr='203.0.113.9')
    client = _try(ctx, '7', 'right-bp-pass')
    page = client.get('/me/settings').get_data(as_text=True)
    assert 'Your recent sign-ins' in page
    assert AWAY in page and HOME in page
    assert '203.0.113.9' not in page


def test_admin_notice_points_to_the_log(ctx):
    _admin(ctx)
    for _ in range(5):
        _try(ctx, '7', 'wrong', addr=AWAY)
    client = _client(ctx)
    client.post('/auth/login', data={'username': 'localadmin', 'password': PASSWORD})
    with client.session_transaction() as s:
        flashes = ' '.join(m for _, m in s.get('_flashes', []))
    assert 'Admin → Sign-in Log has each one' in flashes
