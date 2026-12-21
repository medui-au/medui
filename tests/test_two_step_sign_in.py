"""Two-step sign-in for the local administrator (ADR-256).

Users, passwords and secrets here are invented.
"""
import base64
import os
import re
import time
from types import SimpleNamespace

import pytest

from app.services import two_step_service as ts


# ── the codes follow the standard (RFC 6238 test values, SHA-1, last 6 digits) ─

RFC_SECRET = base64.b32encode(b'12345678901234567890').decode()


@pytest.mark.parametrize('at, code', [
    (59, '287082'), (1111111109, '081804'), (1111111111, '050471'),
    (1234567890, '005924'), (2000000000, '279037'),
])
def test_rfc_6238_values(at, code):
    assert ts.code_at(RFC_SECRET, ts.current_step(at)) == code


def test_a_code_is_accepted_one_step_either_side_only():
    at = 1234567890
    now = ts.current_step(at)
    for step in (now - 1, now, now + 1):
        assert ts.matching_step(RFC_SECRET, ts.code_at(RFC_SECRET, step), at) == step
    for step in (now - 2, now + 2):
        assert ts.matching_step(RFC_SECRET, ts.code_at(RFC_SECRET, step), at) is None


@pytest.mark.parametrize('typed', ['005 924', '005-924', ' 005924 '])
def test_spaces_and_dashes_are_ignored(typed):
    assert ts.matching_step(RFC_SECRET, typed, 1234567890) is not None


@pytest.mark.parametrize('typed', ['', '12345', '1234567', 'abcdef', None])
def test_wrong_shapes_never_match(typed):
    assert ts.matching_step(RFC_SECRET, typed, 1234567890) is None


def test_new_secret_is_160_bits_and_works_in_apps():
    secret = ts.new_secret()
    assert re.fullmatch(r'[A-Z2-7]{32}', secret)
    assert len(ts._key(secret)) == 20
    uri = ts.otpauth_uri(secret, 'localadmin')
    assert uri.startswith('otpauth://totp/MedUI%3Alocaladmin?secret=' + secret)
    assert 'period=30' in uri and 'digits=6' in uri


def test_qr_is_inline_svg():
    svg = ts.qr_svg(ts.otpauth_uri(ts.new_secret(), 'localadmin'))
    assert svg.startswith('<svg') and '</svg>' in svg


def test_recovery_codes_are_told_apart_from_phone_codes():
    assert ts.looks_like_recovery('ABCDE-FGH23')
    assert not ts.looks_like_recovery('123 456')


def test_only_the_local_administrator_can_use_it():
    assert ts.can_use(SimpleNamespace(is_local_admin=True))
    assert not ts.can_use(SimpleNamespace(is_local_admin=False, security_level=9))


# ── signing in (needs the throwaway test database) ───────────────────────────

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')

PASSWORD = 'invented-pass-1'


@pytest.fixture
def ctx(monkeypatch):
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.user import User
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
        db.session.add(admin)
        db.session.commit()
        yield SimpleNamespace(app=app, db=db, admin=admin)
        db.session.remove()
        db.drop_all()


def _client(ctx):
    from flask import g
    g.pop('_login_user', None)
    return ctx.app.test_client()


def _password(client):
    return client.post('/auth/login', data={'username': 'localadmin', 'password': PASSWORD})


def _signed_in(client):
    return client.get('/me/settings').status_code == 200


def _turn_on(ctx):
    """Set it up through the pages, as the administrator would. Returns (secret, recovery codes)."""
    client = _client(ctx)
    _password(client)
    page = client.post('/me/settings/two-step/start').get_data(as_text=True)
    assert '<svg' in page
    secret = ts.pending_secret(ctx.admin)
    assert secret and secret.replace(' ', '') in page.replace(' ', '')
    done = client.post('/me/settings/two-step/confirm',
                       data={'code': ts.code_at(secret, ts.current_step() - 1)})
    assert done.headers.get('Cache-Control') == 'no-store'
    codes = re.findall(r'<li>([A-Z2-9]{5}-[A-Z2-9]{5})</li>', done.get_data(as_text=True))
    assert len(codes) == 10
    assert ctx.admin.two_step_on
    return secret, codes


@needs_db
def test_setup_needs_a_matching_code(ctx):
    client = _client(ctx)
    _password(client)
    client.post('/me/settings/two-step/start')
    r = client.post('/me/settings/two-step/confirm', data={'code': '000000'})
    assert r.status_code == 302
    assert not ctx.admin.two_step_on
    # Not on yet, so the password alone still signs in.
    other = _client(ctx)
    assert _password(other).headers['Location'] == '/'


@needs_db
def test_the_secret_is_stored_encrypted(ctx):
    secret, _ = _turn_on(ctx)
    assert secret not in ctx.admin.two_step_secret
    from app.models.user import RecoveryCode
    assert RecoveryCode.query.count() == 10


@needs_db
def test_password_then_code_signs_in(ctx):
    secret, _ = _turn_on(ctx)
    client = _client(ctx)
    r = _password(client)
    assert r.headers['Location'].endswith('/auth/login/code')
    assert not _signed_in(client)                      # the password alone isn't enough
    r = client.post('/auth/login/code', data={'code': ts.code_at(secret, ts.current_step())})
    assert r.headers['Location'] == '/'
    assert _signed_in(client)


@needs_db
def test_a_code_is_not_accepted_twice(ctx):
    secret, _ = _turn_on(ctx)
    code = ts.code_at(secret, ts.current_step() + 1)
    first = _client(ctx)
    _password(first)
    first.post('/auth/login/code', data={'code': code})
    assert _signed_in(first)
    second = _client(ctx)
    _password(second)
    second.post('/auth/login/code', data={'code': code})
    assert not _signed_in(second)


@needs_db
def test_code_screen_without_password_goes_back(ctx):
    _turn_on(ctx)
    client = _client(ctx)
    r = client.post('/auth/login/code', data={'code': '123456'})
    assert r.headers['Location'].endswith('/auth/login')


@needs_db
def test_code_screen_expires(ctx, monkeypatch):
    secret, _ = _turn_on(ctx)
    client = _client(ctx)
    _password(client)
    real = time.time
    monkeypatch.setattr(time, 'time', lambda: real() + 301)
    from app.blueprints.auth import routes
    monkeypatch.setattr(routes.time, 'time', lambda: real() + 301)
    r = client.post('/auth/login/code', data={'code': ts.code_at(secret, ts.current_step())})
    assert r.headers['Location'].endswith('/auth/login')
    assert not _signed_in(client)


@needs_db
def test_five_wrong_codes_start_again(ctx):
    secret, _ = _turn_on(ctx)
    client = _client(ctx)
    _password(client)
    for _ in range(5):
        r = client.post('/auth/login/code', data={'code': '000000'})
    assert r.headers['Location'].endswith('/auth/login')
    # The right code is no use now without the password again.
    client.post('/auth/login/code', data={'code': ts.code_at(secret, ts.current_step())})
    assert not _signed_in(client)


@needs_db
def test_ten_wrong_codes_lock_for_a_while(ctx):
    secret, _ = _turn_on(ctx)
    from app.models.login_attempt import LoginAttempt
    for _ in range(2):
        LoginAttempt.query.delete()        # the login guard (ADR-257) would slow the second round
        ctx.db.session.commit()
        client = _client(ctx)
        _password(client)
        for _ in range(5):
            client.post('/auth/login/code', data={'code': '000000'})
    assert ts.locked_minutes(ctx.admin) > 0
    LoginAttempt.query.delete()
    ctx.db.session.commit()
    client = _client(ctx)
    _password(client)
    client.post('/auth/login/code', data={'code': ts.code_at(secret, ts.current_step())})
    assert not _signed_in(client)                      # even the right code waits out the lock


@needs_db
def test_a_recovery_code_works_once(ctx):
    _, codes = _turn_on(ctx)
    client = _client(ctx)
    _password(client)
    r = client.post('/auth/login/code', data={'code': codes[3].lower()})
    assert r.headers['Location'] == '/'
    assert _signed_in(client)
    assert ts.recovery_left(ctx.admin) == 9
    again = _client(ctx)
    _password(again)
    again.post('/auth/login/code', data={'code': codes[3]})
    assert not _signed_in(again)


@needs_db
def test_turning_off_needs_a_code(ctx):
    secret, _ = _turn_on(ctx)
    client = _client(ctx)
    _password(client)
    client.post('/auth/login/code', data={'code': ts.code_at(secret, ts.current_step())})
    client.post('/me/settings/two-step/off', data={'code': '000000'})
    assert ctx.admin.two_step_on
    client.post('/me/settings/two-step/off', data={'code': ts.code_at(secret, ts.current_step() + 1)})
    assert not ctx.admin.two_step_on
    from app.models.user import RecoveryCode
    assert RecoveryCode.query.count() == 0
    assert _password(_client(ctx)).headers['Location'] == '/'


@needs_db
def test_new_recovery_codes_replace_the_old(ctx):
    secret, old = _turn_on(ctx)
    client = _client(ctx)
    _password(client)
    client.post('/auth/login/code', data={'code': ts.code_at(secret, ts.current_step())})
    page = client.post('/me/settings/two-step/new-codes',
                       data={'code': ts.code_at(secret, ts.current_step() + 1)}).get_data(as_text=True)
    new = re.findall(r'<li>([A-Z2-9]{5}-[A-Z2-9]{5})</li>', page)
    assert len(new) == 10 and not set(new) & set(old)
    later = _client(ctx)
    _password(later)
    later.post('/auth/login/code', data={'code': old[0]})
    assert not _signed_in(later)


@needs_db
def test_server_command_turns_it_off(ctx):
    _turn_on(ctx)
    result = ctx.app.test_cli_runner().invoke(args=['data', 'two-step-off', 'localadmin'])
    assert result.exit_code == 0, result.output
    assert not ctx.admin.two_step_on
    assert _password(_client(ctx)).headers['Location'] == '/'


@needs_db
def test_not_offered_to_other_users(ctx, monkeypatch):
    from app.models.user import User
    from app.services.auth_service import AuthService
    doctor = User(username='7', display_name='Dr Invented', security_level=9, password_hash='x')
    ctx.db.session.add(doctor)
    ctx.db.session.commit()
    monkeypatch.setattr(AuthService, 'authenticate', staticmethod(lambda u, p: doctor))
    client = _client(ctx)
    client.post('/auth/login', data={'username': '7', 'password': 'x'})
    assert client.get('/me/settings/two-step').status_code == 404
    assert 'Two-step sign-in' not in client.get('/me/settings').get_data(as_text=True)
