"""Signed, per-user reporting selection. Operational routes keep active-term rules."""
from flask import Blueprint, abort, g, redirect, request, session, url_for

from . import db
from .security import current_user, role_required, scoped_branches

bp = Blueprint('report_period', __name__)
_KEY = 'report_period'
_VIEWS = {'dashboard', 'progress_excel', 'pending_progress_excel', 'pending_students',
          'pending_students_pdf', 'pending_students_excel', 'teacher_stats', 'historical',
          'history', 'publication', 'analytics', 'student_complaints', 'student_complaints_export',
          'results', 'result_detail', 'results_category_pdf'}
_PREFIXES = ('teacher_report', 'performance', 'comparison')


def _terms(user):
    ids = [b['id'] for b in scoped_branches(user)]
    if not ids:
        return []
    rows = db.query(f"""SELECT sl.academic_year_id, sl.semester_id, sl.branch_id,
                               ay.name AS year, s.number AS semester, b.code AS department
                          FROM semester_lifecycle sl
                          JOIN academic_years ay ON ay.id=sl.academic_year_id
                          JOIN semesters s ON s.id=sl.semester_id
                          JOIN branches b ON b.id=sl.branch_id
                         WHERE sl.status='archived' AND sl.branch_id IN ({','.join('?' * len(ids))})
                         ORDER BY ay.name DESC, s.number, b.code""", tuple(ids))
    return [dict(row) for row in rows]


@bp.before_app_request
def select_period():
    portal, _, name = (request.endpoint or '').partition('.')
    if portal == 'faculty_directory':
        portal = name.split('_')[0]
    elif name not in _VIEWS and not name.startswith(_PREFIXES):
        return
    if portal not in ('hod', 'dean'):
        return
    user = current_user()
    if not user or user['role'] != portal:
        return
    saved = session.get(_KEY)
    g.report_period = saved[1] if saved and saved[0] == user['id'] else {}
    g.period_picker = name == 'dashboard'


@bp.app_context_processor
def period_options():
    return {'period_terms': lambda: _terms(current_user())}


@bp.post('/report-period')
@role_required('hod', 'dean')
def change():
    user = current_user()
    if request.form.get('period') == 'current':
        session.pop(_KEY, None)
    elif request.form.get('period') == 'previous':
        filters = {}
        for field in ('academic_year_id', 'semester_id', 'branch_id'):
            raw = request.form.get(field)
            if raw:
                if not raw.isascii() or not raw.isdigit() or len(raw) > 18:
                    abort(400)
                filters[field] = int(raw)
        if 'academic_year_id' not in filters or not any(
                all(row[k] == v for k, v in filters.items()) for row in _terms(user)):
            abort(400)
        session[_KEY] = [user['id'], filters]
    else:
        abort(400)
    return redirect(url_for(user['role'] + '.dashboard'))
