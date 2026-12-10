"""Full Patient File Search (ADR-212): one patient's whole record, BP and MedUI. For doctors
(level 5+) and administrators (clinical lead, 2026-12-09)."""
from __future__ import annotations

from collections import Counter

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from . import bp
from app.services import usage_service

VIEWS = ('best', 'date', 'source')
MODES = ('any', 'all')


def _categories() -> frozenset:
    """The form sends inc=_ always plus one inc= per ticked box; links without inc get the
    default (Notes and History)."""
    from app.services.file_search.sources import CATEGORIES, DEFAULT_CATEGORIES
    if 'inc' not in request.args:
        return DEFAULT_CATEGORIES
    return frozenset(c for c in request.args.getlist('inc') if c in CATEGORIES)


def _doctors_only():
    if not (current_user.is_admin or current_user.has_level(5)):
        abort(403)


def _patient(patient_id: int) -> dict:
    from app.services.clinical_service import ClinicalService
    try:
        p = ClinicalService.get_patient_demographics(patient_id)
    except Exception as exc:       # BP unreachable: the page says so via 404 like the other screens
        current_app.logger.error('file_search: demographics failed for a patient (%s)', type(exc).__name__)
        p = None
    if not p:
        abort(404)
    return p



def _labels():
    from app.services.file_search.sources import CATEGORIES
    return list(CATEGORIES.items())


@bp.get('/patient/<int:patient_id>')
@login_required
def page(patient_id: int):
    _doctors_only()
    from app.services.file_search import service
    patient = _patient(patient_id)
    q = (request.args.get('q') or '').strip()[:200]
    view = request.args.get('view') if request.args.get('view') in VIEWS else 'best'
    mode = request.args.get('mode') if request.args.get('mode') in MODES else 'any'
    # The form sends syn=0 always and syn=1 when ticked; links send one of them. With neither,
    # Any starts with synonyms on and All with them off (clinical lead, 2026-12-09).
    synonyms = '1' in request.args.getlist('syn') if 'syn' in request.args else mode == 'any'
    categories = _categories()
    result = hits = None
    timeline = {}
    if q:
        result = service.run(patient_id, q, mode=mode, synonyms=synonyms,
                             categories=categories)
        if result is not None:
            hits = service.order(result.hits, view)
            years = [h.item.when.year for h in result.hits if h.item.when]
            unread = result.coverage.unread_years
            all_years = years + list(unread)
            if all_years:
                timeline = {
                    'y0': min(all_years), 'y1': max(all_years),
                    'dots': [{'lane': h.item.lane, 'y': h.item.when.year + (h.item.when.timetuple().tm_yday - 1) / 366,
                              'exact': h.kind == 'exact', 'i': i}
                             for i, h in enumerate(hits) if h.item.when],
                    'unread': unread,
                    'counts': dict(Counter(years)),
                }
            usage_service.record_task(
                'file_search.search', 'patient', user_id=current_user.id, patient_linked=True,
                duration_ms=result.ms, workstation=request.remote_addr,
                detail={'results': len(result.hits), 'items': result.items_searched,
                        'not_searched': result.coverage.not_searched, 'view': view,
                        'mode': mode, 'synonyms': synonyms, 'include': sorted(categories),
                        'terms': len(result.query.groups)})
    return render_template('file_search/page.html', patient=patient, q=q, view=view,
                           mode=mode, synonyms=synonyms, categories=categories,
                           category_labels=_labels(), result=result, hits=hits, timeline=timeline,
                           views=VIEWS)


@bp.post('/patient/<int:patient_id>/read-now')
@login_required
def read_now(patient_id: int):
    _doctors_only()
    from app.services.file_search import service
    _patient(patient_id)
    n = service.read_now(patient_id, current_user.id)
    usage_service.record_task('file_search.read_now', 'patient', user_id=current_user.id,
                              patient_linked=True, workstation=request.remote_addr,
                              detail={'queued': n})
    flash(f'{n} document{"s" if n != 1 else ""} queued for reading. Search again in a few minutes '
          'to include them.' if n else 'Nothing to queue: the documents are already queued or read.',
          'info')
    return redirect(url_for('file_search.page', patient_id=patient_id, q=request.form.get('q', ''),
                            view=request.form.get('view', 'best'),
                            mode=request.form.get('mode', 'any'),
                            syn=request.form.get('syn', '1'),
                            inc=['_'] + request.form.getlist('inc')))
