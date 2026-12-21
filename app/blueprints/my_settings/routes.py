"""My settings: each user's personal settings (ADR-085)."""
from flask import current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.services import user_settings_service as user_settings
from . import bp


@bp.get('/settings')
@login_required
def index():
    from app.services import sign_in_log_service
    return render_template('my_settings/index.html',
                           sections=user_settings.page_sections(current_user),
                           sign_ins=sign_in_log_service.mine(current_user))


@bp.post('/settings')
@login_required
def save():
    errors = user_settings.save_from_form(current_user, request.form)
    if errors:
        for msg in errors:
            flash(msg, 'danger')
    else:
        flash('Settings saved.', 'success')
    return redirect(url_for('my_settings.index'))


@bp.get('/settings/details-card')
@login_required
def details_card():
    """Your own details from Best Practice, for the card on your name (ADR-125)."""
    from app.services.doctor_profile_service import get_card
    return render_template('my_settings/_details_card.html', card=get_card(current_user),
                           person=current_user, lookup=False)


# ── My usage (ADR-138) ───────────────────────────────────────────────────────
# Your own Application Usage. The person is always the signed-in user: any
# user_id, role, source or names argument in the address is ignored.
_MY_USAGE_DROP = ('user_id', 'role', 'names', 'src_set', 'src_live', 'src_imported', 'src_unattributed')


@bp.get('/settings/usage')
@login_required
def usage():
    import json
    from app.blueprints.doctor.routes import _usage_args, _usage_filters, _usage_view
    from app.services import my_usage_service as mine
    from app.services import usage_report_service as reports

    args = request.args.copy()
    # Opens on Non-AI when this installation has AI switched off, or the user has no AI.
    if 'tab' not in args and not (current_app.config.get('AI_ENABLED') and current_user.can_use_ai):
        args['tab'] = 'nonai'
    filters, period = _usage_filters(args)
    view = mine.own_view(_usage_view(args))
    report = mine.build(current_user.id, view, filters)
    locked = mine.lock(filters, current_user.id)
    current = {k: v for k, v in _usage_args(args, view).items() if k not in _MY_USAGE_DROP}

    def usage_url(**changes):
        merged = dict(current)
        if 'tab' in changes:
            merged = {k: v for k, v in merged.items() if k in ('period', 'date_from', 'date_to', 'group')}
        if 'tab' in changes or 'measure' in changes:
            merged.pop('view', None)
            merged.pop('page', None)
        for k, v in changes.items():
            if v is None or v == '':
                merged.pop(k, None)
            else:
                merged[k] = v
        return url_for('my_settings.usage', **merged)

    chips = [(reports.FILTER_LABELS[n], reports.value_label(n, getattr(filters, n)),
              usage_url(**{n: None, 'page': None}))
             for n in reports.tab_filters(view.tab) if getattr(filters, n)]
    clear_url = usage_url(**{k: None for k in ('page', *reports.tab_filters(view.tab))})
    drills = [usage_url(**mine.drill(view, locked, key)) if key is not None else None
              for key in report['table']['keys']]
    return render_template(
        'my_settings/usage.html', report=report, filters=filters, view=view, period=period,
        start_date=filters.start, end_date=filters.end, chips=chips, clear_url=clear_url,
        drills=drills, usage_url=usage_url, tabs=reports.TABS, measures=reports.MEASURES,
        chart_json=json.dumps({'type': report['chart_type'], 'data': report['chart']}),
    )


# ── Two-step sign-in, for the local administrator (ADR-256) ──────────────────

def _two_step_page(**extra):
    from app.services import two_step_service as two_step
    from flask import abort, make_response
    if not two_step.can_use(current_user):
        abort(404)
    ctx = {'on': current_user.two_step_on, 'left': 0, 'secret': None, 'qr': None, 'codes': None}
    if current_user.two_step_on:
        ctx['left'] = two_step.recovery_left(current_user)
    ctx.update(extra)
    if ctx['secret']:
        ctx['qr'] = two_step.qr_svg(two_step.otpauth_uri(ctx['secret'], current_user.username))
        ctx['secret'] = two_step.grouped(ctx['secret'])
    resp = make_response(render_template('my_settings/two_step.html', **ctx))
    resp.headers['Cache-Control'] = 'no-store'   # the secret and recovery codes are shown once
    return resp


@bp.get('/settings/two-step')
@login_required
def two_step():
    from app.services import two_step_service as svc
    secret = svc.pending_secret(current_user) if svc.can_use(current_user) else None
    return _two_step_page(secret=secret)


@bp.post('/settings/two-step/start')
@login_required
def two_step_start():
    from app.services import two_step_service as svc
    if not svc.can_use(current_user) or current_user.two_step_on:
        return redirect(url_for('my_settings.two_step'))
    return _two_step_page(secret=svc.start(current_user))


@bp.post('/settings/two-step/confirm')
@login_required
def two_step_confirm():
    from app.services import two_step_service as svc
    if not svc.can_use(current_user):
        return redirect(url_for('my_settings.index'))
    codes = svc.confirm(current_user, request.form.get('code', ''))
    if not codes:
        flash('That code didn\'t match. Check the app shows MedUI, and that your phone\'s clock is right.',
              'danger')
        return redirect(url_for('my_settings.two_step'))
    flash('Two-step sign-in is on. You\'ll need a code from your phone each time you sign in.', 'success')
    return _two_step_page(codes=codes)


def _code_ok() -> bool:
    """A fresh code from the app, to change two-step sign-in while signed in."""
    from app.services import two_step_service as svc
    ok, how = svc.check(current_user, request.form.get('code', ''))
    if not ok:
        flash('Too many wrong codes: wait a few minutes.' if how == 'locked'
              else 'That code didn\'t match.', 'danger')
    return ok


@bp.post('/settings/two-step/off')
@login_required
def two_step_off():
    from app.services import two_step_service as svc
    if svc.can_use(current_user) and current_user.two_step_on and _code_ok():
        svc.turn_off(current_user)
        flash('Two-step sign-in is off. Your password alone now signs you in.', 'warning')
    return redirect(url_for('my_settings.two_step'))


@bp.post('/settings/two-step/new-codes')
@login_required
def two_step_new_codes():
    from app.services import two_step_service as svc
    if not (svc.can_use(current_user) and current_user.two_step_on and _code_ok()):
        return redirect(url_for('my_settings.two_step'))
    flash('New recovery codes made. The old ones no longer work.', 'success')
    return _two_step_page(codes=svc.new_recovery_codes(current_user))
