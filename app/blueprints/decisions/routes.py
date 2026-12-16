"""The Decisions step's page (ADR-224): the doctor completes it before a workflow's AI runs."""
from functools import wraps

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from . import bp
from app.blueprints.gpccmp.routes import _flags, _patient
from app.services import decision_page_service as pages
from app.services import patient_target_service as targets
from app.utils.access import ai_required


def _doctor(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not targets.can_set(current_user):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def _pipeline(pipeline_id: int):
    from app.extensions import db
    from app.models.pipeline import Pipeline, PipelineStatus
    pl = db.session.get(Pipeline, pipeline_id)
    if pl is None or pl.status != PipelineStatus.active:
        abort(404)
    return pl


@bp.get('/patient/<int:patient_id>/workflow/<int:pipeline_id>')
@login_required
@ai_required
@_doctor
def page(patient_id: int, pipeline_id: int):
    patient, pl = _patient(patient_id), _pipeline(pipeline_id)
    try:
        rec = pages.open_record(pl, patient_id, current_user)
    except pages.DecisionError as e:
        flash(str(e), 'error')
        return redirect(url_for('clinical.ai_panel', patient_id=patient_id))
    flags = _flags(patient_id)
    data = pages.build(rec, current_user, flags)
    return render_template('decisions/page.html', patient=patient, patient_id=patient_id, pipeline=pl, rec=rec,
                           page=rec.page.definition, title=rec.page.title, statuses=pages.STATUSES, bases=pages.BASES,
                           max_own=pages.MAX_OWN, coded=targets.coded_labels(flags), measured=targets.measured_labels(flags), **data)


@bp.post('/patient/<int:patient_id>/workflow/<int:pipeline_id>')
@login_required
@ai_required
@_doctor
def page_submit(patient_id: int, pipeline_id: int):
    _patient(patient_id)
    pl = _pipeline(pipeline_id)
    here = redirect(url_for('decisions.page', patient_id=patient_id, pipeline_id=pipeline_id))
    try:
        rec = pages.owned(request.form.get('record', type=int), pl, patient_id, current_user)
        action = request.form.get('action')
        if action == 'discard':
            pages.abandon(rec.id, current_user)
            flash('Nothing was run and no target was changed.', 'success')
            return redirect(url_for('clinical.ai_panel', patient_id=patient_id))
        if action == 'affirm':
            rec = pages.affirm(rec.id, current_user, _flags(patient_id), request.form)
            return redirect(url_for('clinical.ai_panel', patient_id=patient_id, run_pipeline=pl.id, decision=rec.id))
        pages.save(rec.id, current_user, _flags(patient_id), request.form)
        flash('Saved. Nothing has been affirmed or sent to the AI.', 'success')
    except pages.DecisionError as e:
        flash(str(e), 'error')
    return here
