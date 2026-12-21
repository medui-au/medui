import time

from flask import render_template, redirect, url_for, flash, request, session
from flask_login import login_user, logout_user, login_required, current_user
from . import bp


@bp.get('/login')
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    from app.services.auth_service import AuthService
    users = AuthService.get_login_users()
    return render_template('auth/login.html', users=users)


@bp.post('/login')
def login_post():
    from app.services.auth_service import AuthService
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')

    from app.services import login_guard_service as guard
    verdict = guard.check(username)
    if not verdict.allowed:
        # ADR-257: refused before the password is checked, so a guess never reaches BP.
        guard.record(username, False, step='refused')
        flash(verdict.message(), 'error')
        return redirect(url_for('auth.login'))

    user = AuthService.authenticate(username, password)
    guard.record(username, bool(user), user=user)
    if user:
        next_url = AuthService.safe_next(request.args.get('next'))
        if user.two_step_on:
            # ADR-256: the password was right; the code comes next. Nothing is signed in until then.
            session.pop('two_step', None)
            session['two_step'] = {'uid': user.id, 'at': int(time.time()), 'tries': 0,
                                   'next': next_url}
            return redirect(url_for('auth.login_code'))
        return _finish_login(user, next_url)

    flash('Invalid username or password.', 'error')
    return redirect(url_for('auth.login'))


# ADR-256: how long the code screen waits after the password, and wrong codes before starting again.
CODE_WAIT_SECONDS = 300
CODE_TRIES = 5


def _finish_login(user, next_url):
    from app.services.auth_service import AuthService
    from app.services import login_guard_service as guard
    session.pop('two_step', None)
    previous = user.last_login_at
    login_user(user, remember=False)
    AuthService.record_login(user)
    if user.is_admin:
        notice = guard.notice_for_admin(previous)
        if notice:
            flash(notice, 'warning')
    if AuthService.needs_bp_setup(user, next_url, url_for('setup.index')):
        # An administrator, and Best Practice isn't set in .env: open Setup → Database (once,
        # at login only, so it can't loop).
        flash(AuthService.BP_SETUP_MESSAGE, 'warning')
        return redirect(url_for('setup.index', tab='database'))
    return redirect(next_url or url_for('main.index'))


def _pending_user():
    """The user whose password was right and who still owes a code, or None (and start again)."""
    from app.extensions import db
    from app.models.user import User
    pending = session.get('two_step')
    if not pending or time.time() - pending.get('at', 0) > CODE_WAIT_SECONDS:
        session.pop('two_step', None)
        return None
    user = db.session.get(User, pending.get('uid'))
    if not user or not user.is_active or not user.two_step_on:
        session.pop('two_step', None)
        return None
    return user


@bp.get('/login/code')
def login_code():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    if not _pending_user():
        flash('Sign in again: the code wasn\'t entered in time.', 'warning')
        return redirect(url_for('auth.login'))
    return render_template('auth/login_code.html')


@bp.post('/login/code')
def login_code_post():
    from app.services import two_step_service as two_step
    user = _pending_user()
    if not user:
        flash('Sign in again: the code wasn\'t entered in time.', 'warning')
        return redirect(url_for('auth.login'))
    from app.services import login_guard_service as guard
    ok, how = two_step.check(user, request.form.get('code', ''))
    guard.record(user.username, ok, user=user, step='code')
    if ok:
        if how == 'recovery':
            left = two_step.recovery_left(user)
            flash(f'You signed in with a recovery code. {left} left. If your phone is lost, set up '
                  'two-step sign-in again in My settings.', 'warning')
        return _finish_login(user, session['two_step'].get('next'))
    if how == 'locked':
        session.pop('two_step', None)
        flash(f'Too many wrong codes. Try again in {two_step.locked_minutes(user)} minutes.', 'error')
        return redirect(url_for('auth.login'))
    pending = session['two_step']
    pending['tries'] = pending.get('tries', 0) + 1
    if pending['tries'] >= CODE_TRIES:
        session.pop('two_step', None)
        flash('Too many wrong codes. Sign in again.', 'error')
        return redirect(url_for('auth.login'))
    session['two_step'] = pending
    flash('That code didn\'t match. Check your phone\'s clock if it keeps happening.', 'error')
    return redirect(url_for('auth.login_code'))


@bp.post('/theme')
@login_required
def set_theme():
    from app.extensions import db
    theme = request.form.get('theme', 'light')
    if theme not in ('light', 'dark'):
        theme = 'light'
    current_user.theme = theme
    db.session.commit()
    return '', 204


@bp.get('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('auth.login'))
