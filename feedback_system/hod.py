"""HOD portal — department-scoped form management and results."""
import json
import os
from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)

from . import category_forms, db, dean_requests, form_open_mail, hod_release, services
from . import semester_lifecycle as lifecycle
from . import department_years
from . import unarchive_requests
from .feedback_categories import ScopeError
from .security import (audit, current_user, role_required, require_branch_access,
                       scoped_branch_ids_or_none, scoped_branches, csrf_token,
                       scoped_timetable_ids, pick_department, student_college_email,
                       hod_working_department_id, select_hod_department,
                       timetable_scope_sql)

bp = Blueprint('hod', __name__, url_prefix='/hod')


_GATED = ('result', 'teacher_report', 'performance', 'comparison', 'history')
# Switches the HOD controls but shows no results, so they stay open before the Dean publishes.
_GATE_EXEMPT = ('teacher_reports_access', 'pending_access')


@bp.before_request
def _require_dean_release():
    name = (request.endpoint or '').split('.')[-1]
    user = current_user()
    if not (user and user['role'] == 'hod' and name.startswith(_GATED)) or name in _GATE_EXEMPT:
        return
    if name == 'comparison':
        # Save picker options before limit_scope narrows the request cache.
        released = hod_release.released_ids()
        g.comparison_departments = [b for b in scoped_branches(user, all_departments=True)
                                    if b['id'] in released]
        if 'branch_id' in request.args:
            raw = request.args.get('branch_id')
            if raw and pick_department(g.comparison_departments, raw) is None:
                abort(403)
            select_hod_department(user, raw)
    if name.startswith(('teacher_report', 'comparison_')) and 'branch_id' in request.args:
        # A report opened before a department switch must not download the new scope.
        requested = request.args.get('branch_id', type=int)
        if requested is None or requested != hod_working_department_id(user):
            abort(403)
    mine = {str(b['id']) for b in scoped_branches(user)}
    published = {str(b['id']) for b in hod_release.limit_scope(user)}
    body = request.get_json(silent=True)
    asked = [request.args.get('branch_id'), request.form.get('branch_id'),
             body.get('branch_id') if isinstance(body, dict) else None]
    if (mine and not published) or any(str(a) in mine - published for a in asked if a):
        return render_template('hod_not_published.html'), 403
    phase = request.args.get('phase')
    branch_id = request.args.get('branch_id', type=int)
    if (phase in ('phase1', 'phase2') and branch_id in mine
            and not hod_release.is_phase_released(branch_id, phase)):
        return render_template('hod_not_published.html'), 403


def _hod_branches(user):
    # One query (was: scope-ids query + branches query).
    return scoped_branches(user)


def _selected_branch(user):
    """(branches, selected_id, scope_ids) for the Department selector on the HOD overview.

    ``branches``     the working department or all departments in scope.
    ``selected_id``  the department picked with ``?branch_id=``, or None for "all".
                     The HOD feedback pages (feedback_system/hod_feedback.py) use the same
                     ``security.pick_department`` check, so both read one shared value.
                     The id is re-checked against the HOD's own departments here, so a
                     hand-edited URL can never open another department's data.
    ``scope_ids``    the branch ids the Recent Forms / Pending / Score Band / Results
                     queries must use: just the picked department, else all of them.
    """
    branches = _hod_branches(user)
    ids = [b['id'] for b in branches]
    selected = pick_department(branches, hod_working_department_id(user) or request.args.get('branch_id'))
    return branches, selected, ([selected] if selected else ids)


def _semesters_with_data(branch_ids):
    """Semesters where a teacher was actually selected for feedback, i.e. a
    feedback form exists in these departments. The semester filters list only
    these (not a fixed Sem 1-8, and not semesters that only have a timetable)."""
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    return db.query(
        f"""SELECT s.id, s.number, s.label FROM semesters s
            WHERE s.id IN (SELECT f.semester_id FROM feedback_forms f
                            WHERE f.branch_id IN ({ph}) AND f.is_deleted=0
                              AND NOT {lifecycle.archived_form_clause('f')}
                              AND semester_id IS NOT NULL)
               OR s.number IN (SELECT f.snapshot_semester FROM feedback_forms f
                                WHERE f.branch_id IN ({ph}) AND f.is_deleted=0
                                  AND NOT {lifecycle.archived_form_clause('f')}
                                  AND snapshot_semester IS NOT NULL)
            ORDER BY s.number""", tuple(branch_ids) * 2)


def _overview_semesters(branch_ids):
    """Overview filter: semesters with forms, plus imported semesters not yet archived
    (so a new import is listed before its first form is created)."""
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    found = {s['id']: s for s in _semesters_with_data(branch_ids)}
    for s in db.query(
            f"""SELECT DISTINCT s.id, s.number, s.label FROM timetables t
                JOIN semesters s ON s.id=t.semester_id
                WHERE t.branch_id IN ({ph}) AND t.is_deleted=0
                  AND NOT {lifecycle.archived_term_clause('t')}""", tuple(branch_ids)):
        found[s['id']] = s
    return sorted(found.values(), key=lambda s: s['number'])


_PROGRESS_PHASES = {'all': 'All phases', **services.PHASE_LABELS}


def _progress_axis(peak):
    """(top, ticks) for the progress chart: a tidy step so there are at most 5 gridlines."""
    step = 10000
    for nice in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000):
        if peak / nice <= 5:
            step = nice
            break
    top = step * (-(-peak // step))
    return top, [top - i * step for i in range(int(top // step) + 1)]


def _department_progress(user, branches, sem_id, form_id, timetable_id=None, phase=None, *, pending_groups=None, options_only=False,
                         form_scope=None, timetable_scope=None, split_phases=False, reminder_dates=None):
    """Department-wise feedback progress for the HOD Overview chart.

    Same counting rules as the Dean dashboard chart: only published forms (open /
    closed / archived-by-status), each student is counted ONCE per bar however many
    forms they are eligible for, and "submitted" means the student has submitted at
    least one in-scope form they are eligible for.  Completion only: answers are
    never read, so anonymity is untouched.  Scope follows the HOD's own departments
    and timetables (the same scope the Overview cards use).
    """
    branch_ids = [b['id'] for b in branches]
    out = {'rows': [], 'chart': [], 'chart_ticks': [], 'phase': phase, 'phases': _PROGRESS_PHASES,
           'semester_options': [], 'timetables': {}, 'detail': []}
    out['semester_options'] = _semesters_with_data(branch_ids)
    if not branch_ids:
        return out

    ph = ','.join('?' * len(branch_ids))
    tts = scoped_timetable_ids(user)
    if timetable_scope is not None:
        tts = timetable_scope if tts is None else set(tts).intersection(timetable_scope)
    if tts is None:
        tt_clause, tt_args = '', ()
    else:
        tt_clause = f" AND tt.id IN ({','.join('?' * len(tts)) or 'NULL'})"
        tt_args = tuple(tts)
    sql = f"""SELECT DISTINCT tt.id AS tid, tt.code AS tt_code, ff.id, ff.title, ff.phase, ff.branch_id,
                     ff.semester_id, ff.snapshot_semester, ff.deadline_at
              FROM feedback_forms ff
              JOIN form_sessions fs ON fs.form_id=ff.id
              JOIN class_sessions cs ON cs.id=fs.session_id
              JOIN timetables tt ON tt.id=cs.timetable_id AND tt.branch_id=ff.branch_id AND tt.is_deleted=0
              WHERE ff.branch_id IN ({ph}) AND ff.is_deleted=0
                AND NOT {lifecycle.archived_form_clause('ff')}
                AND ff.status IN ('open','closed','archived'){tt_clause}"""
    args = list(branch_ids) + list(tt_args)
    if sem_id:
        sql += ' AND ff.semester_id=?'
        args.append(sem_id)
    scope_forms = db.query(sql + ' ORDER BY ff.title, ff.id', tuple(args))

    if form_scope is not None:
        scope_forms = [f for f in scope_forms if f['id'] in form_scope]
    out['timetables'] = dict(sorted(
        {f['tid']: f['tt_code'] for f in scope_forms}.items(), key=lambda item: item[1]))
    if options_only:
        return out
    compare = timetable_id == 'compare'
    if timetable_id and not compare:
        scope_forms = [f for f in scope_forms if f['tid'] == timetable_id]
    allowed = {(f['id'], f['tid']) for f in scope_forms}
    scope_forms = list({f['id']: f for f in scope_forms}.values())

    # Old form links select the whole phase, within the authorized scope.
    phases = {f['id']: f['phase'] or services.phase_from_title(f['title']) for f in scope_forms}
    if phase not in _PROGRESS_PHASES:
        phase = phases.get(form_id)
    if phase not in _PROGRESS_PHASES:
        phase = 'phase2' if 'phase2' in phases.values() else 'phase1'
    out['phase'] = phase
    forms = [f for f in scope_forms if phase == 'all' or phases[f['id']] == phase]
    if split_phases and phase == 'all':
        out['panels'] = [dict(out, phase=key) for key in services.PHASE_LABELS]
    if not forms:
        return out

    fids = [f['id'] for f in forms]
    fph = ','.join('?' * len(fids))
    elig_pairs, sub_pairs, sessions = set(), set(), []
    for r in db.query(
            f"""SELECT DISTINCT fs.form_id, cs.timetable_id AS tid, ss.student_user_id AS sid
                FROM form_sessions fs
                JOIN class_sessions cs ON cs.id=fs.session_id
                {services.FORM_STUDENT_JOIN}
                JOIN users u ON u.id=ss.student_user_id AND u.is_active=1
                WHERE fs.form_id IN ({fph})""", tuple(fids)):
        if (r['form_id'], r['tid']) in allowed:
            sessions.append((r['form_id'], r['sid'], r['tid']))
            elig_pairs.add((r['form_id'], r['sid']))
    # Completion only - answers are never read.
    for r in db.query(
            f"SELECT form_id, student_user_id AS sid FROM submissions WHERE form_id IN ({fph})",
            tuple(fids)):
        if (r['form_id'], r['sid']) in elig_pairs:       # only students eligible for that form
            sub_pairs.add((r['form_id'], r['sid']))

    sem_no = {x['id']: x['number'] for x in db.query('SELECT id, number FROM semesters')}
    code_of = {b['id']: b['code'] for b in branches}
    group_of = {}                                        # form id -> (branch id, semester no)
    for f in forms:
        group_of[f['id']] = (f['branch_id'], sem_no.get(f['semester_id'], f['snapshot_semester']))
    deadlines = {f['id']: f['deadline_at'] for f in forms}
    # Keep per-student dates separate from the section totals used in Dean exports.
    if reminder_dates is not None:
        for fid, sid in elig_pairs - sub_pairs:
            if deadlines[fid]:
                reminder_dates.setdefault(sid, set()).add(deadlines[fid])
    # Reuse one scoped query result. A submission counts only in its own phase.
    panels = out.get('panels', [out])
    for panel in panels:
        members = (row for row in sessions
                   if panel['phase'] == 'all' or phases[row[0]] == panel['phase'])
        _progress_rows(panel, members, sub_pairs, group_of, code_of, compare, deadlines, pending_groups)
    peak = max((row['eligible'] for panel in panels for row in panel['rows']), default=0)
    if peak:
        top, ticks = _progress_axis(peak)
        for panel in panels:
            panel['chart_ticks'] = ticks
            panel['chart'] = [dict(r, code=r['label'],
                                   pct=round(100.0 * r['submitted'] / r['eligible'], 1),
                                   h_e=round(100.0 * r['eligible'] / top, 1),
                                   h_s=round(100.0 * r['submitted'] / top, 1),
                                   h_p=round(100.0 * r['pending'] / top, 1)) for r in panel['rows']]
    return out


def _progress_rows(out, sessions, sub_pairs, group_of, code_of, compare, deadlines, pending_groups):
    groups, details, sections = {}, {}, {}
    for fid, sid, tid in sessions:
        bid, sem = group_of[fid]
        dept, tt = code_of[bid], out['timetables'][tid]
        if pending_groups is not None:
            by_section = sections.setdefault((dept, sem, tt if compare else ''), {})
            members, dates = by_section.setdefault(tid, (set(), set()))
            members.add(sid)
            dates.add(deadlines[fid])
        # One student can attend multiple sessions or timetables.
        for target, key in ((groups, (dept, sem, tt if compare else '')),
                            (details, (sem, dept, tt))):
            eligible, submitted = target.setdefault(key, (set(), set()))
            eligible.add(sid)
            if (fid, sid) in sub_pairs:
                submitted.add(sid)
    out['detail'] = [(sem, dept, tt, len(sub), len(elig))
                     for (sem, dept, tt), (elig, sub) in details.items()]

    semesters = {}
    for dept, sem, _ in groups:
        semesters.setdefault(dept, set()).add(sem)
    rows = []
    for dept, sem, tt in sorted(groups, key=lambda k: (k[0], k[1] or 0, k[2])):
        label = dept
        if len(semesters[dept]) > 1 and sem:
            label += f' · Sem {sem}'
        if tt:
            label += f' · {tt}'
        eligible, submitted = groups[dept, sem, tt]
        if pending_groups is not None:
            pending_groups[label] = []
            for tid, (members, dates) in sections[dept, sem, tt].items():
                deadline = services.format_deadline(next(iter(dates))) if len(dates) == 1 else 'Multiple deadlines'
                pending_groups[label].append((dept, sem, out['timetables'][tid], deadline, members - submitted))
        elig, subm = len(eligible), len(submitted)
        rows.append({'label': label, 'eligible': elig, 'submitted': subm,
                     'pending': elig - subm})
    out['rows'] = rows


@bp.route('/pending-forms/later', methods=['POST'])
@role_required('hod')
def pending_later():
    rows = dean_requests.hod_pending(current_user()['id'])
    session['pending_forms_later'] = dean_requests.pending_state(rows)
    return '', 204


@bp.route('/')
@role_required('hod')
def dashboard():
    user = current_user()
    if 'branch_id' in request.args and request.args.get('panel') != 'recent':
        select_hod_department(user, request.args.get('branch_id'))
    branches, branch_id, branch_ids = _selected_branch(user)
    all_branches = (scoped_branches(user, all_departments=True)
                    if hod_working_department_id(user) is not None else branches)
    semester_id = request.args.get('semester_id', type=int)
    # Recent Forms can narrow an all-department view, never override a selection.
    recent_branch_id = branch_id or pick_department(branches, request.args.get('recent_branch_id'))
    recent_ids = [recent_branch_id] if recent_branch_id else branch_ids
    recent_semester_id = (request.args.get('recent_semester_id', type=int)
                          if 'recent_semester_id' in request.args else semester_id)

    stats = {
        'branches': branches,
        'student_count': 0,
        'faculty_count': 0,
        'forms_draft': 0,
        'forms_open': 0,
        'forms_closed': 0,
        'sfa_confirmed': 0,
        'sfa_unresolved': 0,
        'recent_forms': [],
    }
    if recent_ids:
        tt_f, tt_a = timetable_scope_sql(user, 'f.timetable_id')
        recent_sem_sql = ''
        recent_sem_args = ()
        if recent_semester_id:
            recent_sem_sql = """ AND (f.semester_id=? OR (f.semester_id IS NULL AND
                                f.snapshot_semester=(SELECT number FROM semesters WHERE id=?)))"""
            recent_sem_args = (recent_semester_id, recent_semester_id)
        stats['recent_forms'] = db.query(
            f"""SELECT f.id, f.title, f.status, f.category, f.snapshot_subject_code,
                       f.snapshot_subject_name, f.snapshot_branch, f.snapshot_timetable,
                       f.published_at, f.closed_at, f.created_at, f.deadline_at, f.phase, f.created_by, f.academic_year_id, f.semester_id,
                       COALESCE((SELECT s.number FROM semesters s WHERE s.id=f.semester_id),
                                f.snapshot_semester) AS semester,
                       COALESCE(ftt.code, f.snapshot_timetable) AS timetable,
                       (SELECT COUNT(*) FROM form_sessions fs
                         WHERE fs.form_id=f.id) AS sections,
                       (SELECT COUNT(*) FROM form_eligible_students fes
                         WHERE fes.form_id=f.id) AS students
                FROM feedback_forms f
                LEFT JOIN timetables ftt ON ftt.id=f.timetable_id
                WHERE f.branch_id IN ({','.join('?' * len(recent_ids))}) AND f.is_deleted=0
                  AND NOT {lifecycle.archived_form_clause('f')}{tt_f}{recent_sem_sql}
                ORDER BY f.created_at DESC, f.id DESC""",
            tuple(recent_ids) + tt_a + recent_sem_args)
        _tm = services.form_teachers_map([f['id'] for f in stats['recent_forms']])
        locked = dean_requests.locked_forms(user['id'], stats['recent_forms'])
        stats['recent_forms'] = [dict(f, deadline_locked=f['id'] in locked, teachers=_tm.get(f['id'], []),
                                      deadline_passed=services.deadline_passed(f))
                                 for f in stats['recent_forms']]

    if request.args.get('panel') == 'recent':
        return render_template(
            '_hod_recent_panel.html', stats=stats, all_branches=all_branches,
            branch_id=branch_id, semester_id=semester_id, recent_branch_id=recent_branch_id,
            recent_semester_id=recent_semester_id, recent_semesters=_overview_semesters(recent_ids))

    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        _tts = scoped_timetable_ids(user)
        if _tts is None:
            tt_t = tt_c = tt_f = ''
            tt_a = ()
        else:
            _tph = ','.join('?' * len(_tts)) or 'NULL'
            tt_t = f' AND t.id IN ({_tph})'
            tt_c = f' AND timetable_id IN ({_tph})'
            tt_f = f' AND f.timetable_id IN ({_tph})'
            tt_a = tuple(_tts)
        # All seven counters in ONE round trip (was seven separate queries).
        # Students are counted once per roll number and faculty once per employee ID
        # (not per account row), however many sections or semesters they appear in.
        r = db.query(
            f"""SELECT
                  (SELECT COUNT(DISTINCT UPPER(TRIM(COALESCE(NULLIF(TRIM(su.roll), ''), su.username))))
                     FROM enrollments e
                     JOIN users su ON su.id=e.student_user_id
                     JOIN timetables t ON t.id=e.timetable_id
                    WHERE t.branch_id IN ({ph}) AND e.is_deleted=0
                      AND NOT {lifecycle.archived_term_clause('t')}{tt_t}) AS student_count,
                  (SELECT COUNT(DISTINCT UPPER(TRIM(COALESCE(NULLIF(TRIM(tu.emp_code), ''), tu.username))))
                     FROM class_sessions cs
                     JOIN users tu ON tu.id=cs.teacher_user_id
                     JOIN timetables t ON t.id=cs.timetable_id
                    WHERE t.branch_id IN ({ph}) AND cs.is_deleted=0
                      AND cs.teacher_user_id IS NOT NULL
                      AND NOT {lifecycle.archived_term_clause('t')}{tt_t}) AS faculty_count,
                  (SELECT COUNT(*) FROM feedback_forms f
                    WHERE f.branch_id IN ({ph}) AND f.status='draft' AND f.is_deleted=0
                      AND NOT {lifecycle.archived_form_clause('f')}{tt_f}) AS forms_draft,
                  (SELECT COUNT(*) FROM feedback_forms f
                    WHERE f.branch_id IN ({ph}) AND f.status='open' AND f.is_deleted=0
                      AND NOT {lifecycle.archived_form_clause('f')}{tt_f}) AS forms_open,
                  (SELECT COUNT(*) FROM feedback_forms f
                    WHERE f.branch_id IN ({ph}) AND f.status='closed' AND f.is_deleted=0
                      AND NOT {lifecycle.archived_form_clause('f')}{tt_f}) AS forms_closed,
                  (SELECT COUNT(*) FROM second_faculty_assignments sfa
                    JOIN timetables t ON t.id=sfa.timetable_id
                    WHERE sfa.branch_id IN ({ph}) AND sfa.status='confirmed'
                      AND NOT {lifecycle.archived_term_clause('t')}{tt_c}) AS sfa_confirmed,
                  (SELECT COUNT(*) FROM second_faculty_assignments sfa
                    JOIN timetables t ON t.id=sfa.timetable_id
                    WHERE sfa.branch_id IN ({ph}) AND sfa.status='unresolved'
                      AND NOT {lifecycle.archived_term_clause('t')}{tt_c}) AS sfa_unresolved""",
            (tuple(branch_ids) + tt_a) * 7, one=True)
        for key in ('student_count', 'faculty_count', 'forms_draft', 'forms_open',
                    'forms_closed', 'sfa_confirmed', 'sfa_unresolved'):
            stats[key] = r[key]
        # Overview counts per feedback category (main / second / lab).
        stats['category_overview'] = _category_overview(
            branch_ids, _overview_timetable_ids(user, branch_ids, semester_id))
        stats['overview_semester_id'] = semester_id

    pending_forms = dean_requests.hod_pending(user['id'])
    # "Remind me later" lasts for this login, until the pending list changes.
    if session.get('pending_forms_later') == dean_requests.pending_state(pending_forms):
        pending_forms = []

    # Score bands and results cover only the departments the Dean has published.
    phase_releases = hod_release.released_phase_map()
    done = set(phase_releases)
    result_ids = [i for i in branch_ids if i in done]
    released = bool(result_ids)
    available_phases = {}
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        for row in db.query(
                f"""SELECT DISTINCT f.branch_id, f.phase FROM feedback_forms f
                    WHERE f.branch_id IN ({ph}) AND f.phase IN ('phase1','phase2')
                      AND f.is_deleted=0 AND f.status IN ('open','closed','archived')
                      AND NOT {lifecycle.archived_form_clause('f')}""",
                tuple(branch_ids)):
            available_phases.setdefault(row['branch_id'], set()).add(row['phase'])
    unpublished = []
    for branch in branches:
        phases = sorted(available_phases.get(branch['id'], ()))
        pending = [p for p in phases
                   if not hod_release.phase_published(phase_releases.get(branch['id'], ()), p)]
        if pending:
            labels = ', '.join('Phase 1' if p == 'phase1' else 'Phase 2' for p in pending)
            unpublished.append(f"{branch['code']} ({labels})")
        elif not phases and branch['id'] not in done:
            unpublished.append(branch['code'])
    # "Teachers by Score Band" panel (same data as /hod/performance/bands).
    from . import mailer
    category = (request.args.get('category') or '').strip().lower()
    if category not in ('main', 'second', 'lab'):
        category = ''
    # Time Table filter (Time Table-1, 2, 3 ... exactly as imported from the Excel sheet).
    timetable_codes = _timetable_code_options(result_ids, semester_id)
    timetable = (request.args.get('timetable') or '').strip()
    if timetable not in timetable_codes:
        timetable = ''
    # Form name filter (Phase 1, Phase 2 ...): the name the feedback form was created with.
    form_names = _form_name_options(result_ids, semester_id, category or None)
    form_name = (request.args.get('form_name') or '').strip()
    if form_name not in form_names:
        form_name = ''
    bands = _band_data(result_ids, None, None, semester_id, None, category=category or None,
                       timetable_code=timetable or None,
                       form_name=form_name or None,
                       phase_releases=phase_releases,
                       phase=_band_phase(request.args)) if result_ids else []
    # The Semester filter also narrows the overview cards, which cover every selected department,
    # so it lists semesters of those departments (not only the ones the Dean has published).
    semesters = _overview_semesters(branch_ids)
    recent_semesters = semesters if recent_ids == branch_ids else _overview_semesters(recent_ids)
    progress, progress_filters = _progress_request(user, branches, branch_id, split_phases=True)
    band_default = next((b['key'] for b in bands if b['count']),
                        bands[0]['key'] if bands else None)
    return render_template(
        'hod_dashboard.html', pending_forms=pending_forms, released=released, unpublished=unpublished, stats=stats, user=user, bands=bands, category=category,
        all_branches=all_branches, branch_id=branch_id,
        recent_branch_id=recent_branch_id, recent_semester_id=recent_semester_id,
        recent_semesters=recent_semesters,
        progress=progress, progress_filters=progress_filters,
        semester_id=semester_id, semesters=semesters,
        timetable=timetable, timetable_codes=timetable_codes,
        form_name=form_name, phase=_band_phase(request.args),
        band_default=band_default, default_subject=DEFAULT_BAND_SUBJECT,
        band_messages={b['key']: _default_message_for(b['key']) for b in bands},
        mail_ready=mailer.is_configured())


def _overview_timetable_ids(user, branch_ids, semester_id):
    """Timetables the Overview counts: the HOD's scope, narrowed to one semester if chosen."""
    ids = scoped_timetable_ids(user)
    if not semester_id:
        return ids
    if ids is None:                     # no allocations: the whole department scope
        ph = ','.join('?' * len(branch_ids)) or 'NULL'
        rows = db.query(f'SELECT id FROM timetables WHERE is_deleted=0 AND semester_id=? '
                        f'AND branch_id IN ({ph})', (semester_id, *branch_ids))
    else:
        ph = ','.join('?' * len(ids)) or 'NULL'
        rows = db.query(f'SELECT id FROM timetables WHERE is_deleted=0 AND semester_id=? '
                        f'AND id IN ({ph})', (semester_id, *ids))
    return [r['id'] for r in rows]


def _category_overview(branch_ids, timetable_ids=None):
    """Assignments, published forms, eligible, submitted, pending per category.

    ``timetable_ids`` (the HOD's claimed timetables) narrows every count to those
    timetables; ``None`` means the whole branch scope (legacy / no allocations).
    """
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    if timetable_ids is None:
        tt_t = tt_sfa = tt_f = tt_form = ''
        tt_args = ()
    else:
        tph = ','.join('?' * len(timetable_ids)) or 'NULL'
        tt_t = f' AND t.id IN ({tph})'
        tt_sfa = f' AND sfa.timetable_id IN ({tph})'
        tt_f = f' AND f.timetable_id IN ({tph})'
        tt_form = f' AND feedback_forms.timetable_id IN ({tph})'
        tt_args = tuple(timetable_ids)
    # Match the selectable Theory sessions in hod_feedback._list_main_sessions.
    main_assign = db.query(
        f"""SELECT COUNT(*) c FROM class_sessions cs
            JOIN timetables t ON t.id=cs.timetable_id
            JOIN users u ON u.id=cs.teacher_user_id AND u.is_active=1
            WHERE t.branch_id IN ({ph}) AND cs.is_deleted=0 AND t.is_deleted=0
              AND COALESCE(cs.course_type, '') <> 'L'
              AND NOT {lifecycle.archived_term_clause('t')}{tt_t}""",
        tuple(branch_ids) + tt_args, one=True)['c']
    second_assign = db.query(
        f"""SELECT COUNT(*) c FROM second_faculty_assignments sfa
            JOIN timetables t ON t.id=sfa.timetable_id
            WHERE sfa.branch_id IN ({ph}) AND sfa.status='confirmed'
          AND NOT {lifecycle.archived_term_clause('t')}{tt_sfa}""",
        tuple(branch_ids) + tt_args, one=True)['c']
    lab_assign = db.query(
        f"""SELECT COUNT(*) c FROM class_sessions cs
            JOIN timetables t ON t.id=cs.timetable_id
            JOIN teacher_subject_settings s ON s.session_id=cs.id AND s.lab_status='available'
            WHERE t.branch_id IN ({ph}) AND cs.is_deleted=0
              AND NOT {lifecycle.archived_term_clause('t')}{tt_t}""",
        tuple(branch_ids) + tt_args, one=True)['c']

    def form_stats(category):
        row = db.query(
            f"""SELECT
                  SUM(CASE WHEN status='open' THEN 1 ELSE 0 END) AS published,
                  SUM(CASE WHEN status='draft' THEN 1 ELSE 0 END) AS draft
                FROM feedback_forms
                WHERE branch_id IN ({ph}) AND is_deleted=0 AND category=?
                  AND NOT {lifecycle.archived_form_clause('feedback_forms')}
                  {tt_form}""",
            tuple(branch_ids) + (category,) + tt_args, one=True)
        published = int(row['published'] or 0)
        # Eligible / submitted on open forms via form_eligible_students + submissions
        elig = db.query(
            f"""SELECT COUNT(*) c FROM form_eligible_students fes
                JOIN feedback_forms f ON f.id=fes.form_id
                WHERE f.branch_id IN ({ph}) AND f.is_deleted=0 AND f.category=?
                  AND f.status='open' AND NOT {lifecycle.archived_form_clause('f')}{tt_f}""",
            tuple(branch_ids) + (category,) + tt_args, one=True)['c']
        sub = db.query(
            f"""SELECT COUNT(*) c FROM submissions s
                JOIN feedback_forms f ON f.id=s.form_id
                WHERE f.branch_id IN ({ph}) AND f.is_deleted=0 AND f.category=?
                  AND f.status='open' AND NOT {lifecycle.archived_form_clause('f')}{tt_f}""",
            tuple(branch_ids) + (category,) + tt_args, one=True)['c']
        pending = max(0, int(elig or 0) - int(sub or 0))
        return {
            'published': published,
            'draft': int(row['draft'] or 0),
            'eligible': int(elig or 0),
            'submitted': int(sub or 0),
            'pending': pending,
        }

    out = []
    for key, label, assign in (
        ('main', 'Theory Faculty', main_assign),
        ('lab', 'Lab Faculty', lab_assign),
        ('second', 'Second Faculty', second_assign),
    ):
        fs = form_stats(key)
        out.append({
            'key': key, 'label': label, 'assignments': assign,
            **fs,
        })
    return out


@bp.route('/forms')
@role_required('hod')
def forms():
    """Keep old bookmarks and emailed links working."""
    return redirect(url_for('hod.dashboard', _anchor='sec-recent'))


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _hod_session_in_scope(user, session_id):
    """Return the session row (as dict) if it belongs to an HOD-scoped branch; else None."""
    if not session_id:
        return None
    session = services.session(session_id)
    if not session:
        return None
    session = dict(session)
    branch_id = session.get('branch_id')
    if branch_id is None:
        return None
    allowed = scoped_branch_ids_or_none(user) or []
    if branch_id not in allowed:
        return None
    return session


def category_is_not_second(data):
    return (data.get('category') or 'main').strip().lower() != 'second'


def _hod_validate_form_payload(user, data):
    """Server-side permission checks for HOD form creation.

    Returns (payload, questions, session_ids, errors).
    Never trusts client-supplied branch/teacher/role without validation against
    the authenticated HOD's department scope and confirmed second-faculty rules.
    """
    from flask import abort
    errors = []
    questions = data.get('questions') or []
    if isinstance(questions, str):
        import json
        try:
            questions = json.loads(questions)
        except Exception:
            questions = []

    scope = (data.get('scope') or 'session').strip().lower()
    if scope not in ('session', 'subject'):
        scope = 'session'

    category = (data.get('category') or 'main').strip().lower()
    if category not in ('main', 'second', 'lab'):
        category = 'main'

    # Form name: pick list (Phase 1 / Phase 2) or a custom name typed by the HOD.
    phase_choice = (data.get('phase') or '').strip().lower()
    title_in = (data.get('title') or '').strip()
    if phase_choice in services.PHASE_LABELS:
        phase = phase_choice
        title_in = services.PHASE_LABELS[phase]
    else:
        # Custom name. Typing "Phase 1" by hand still counts as that phase.
        phase = services.phase_from_title(title_in)
        if phase:
            title_in = services.PHASE_LABELS[phase]
    if not title_in and (data.get('category') or 'main').strip().lower() not in ('second', 'lab'):
        errors.append('Choose Phase 1, Phase 2, or type a custom form name.')

    payload = {
        'title': title_in,
        'phase': phase,
        'instructions': data.get('instructions'),
        'academic_year_id': _int(data.get('academic_year_id')),
        'semester_id': _int(data.get('semester_id')),
        'branch_id': _int(data.get('branch_id')),
        'timetable_id': _int(data.get('timetable_id')),
        'session_id': _int(data.get('session_id')),
        'scope': scope,
        'category': category,
        'second_faculty_assignment_id': _int(data.get('second_faculty_assignment_id')),
    }

    # Timetables ticked in the multi-select (none = "No Preference / all timetables").
    raw_tt = data.get('timetable_ids')
    if isinstance(raw_tt, str):
        raw_tt = [x for x in raw_tt.split(',') if x.strip()]
    tt_ids = []
    for x in (raw_tt or []):
        v = _int(x)
        if v and v not in tt_ids:
            tt_ids.append(v)
    if not tt_ids and payload['timetable_id']:
        tt_ids = [payload['timetable_id']]

    allowed_branches = scoped_branch_ids_or_none(user) or []
    if not allowed_branches:
        return None, None, None, ['No department scope assigned. Contact Admin.']

    existing_id = _int(data.get('form_id'))
    if existing_id:
        form = services.get_form(existing_id, include_deleted=True)
        if not form:
            return None, None, None, ['Form not found.']
        form = dict(form)
        if form.get('branch_id') not in allowed_branches:
            return None, None, None, ['You do not have permission to edit this form.']
        if services.form_has_submissions(existing_id):
            return None, None, None, [
                'This form already has student responses, so its questions and target '
                'cannot be changed. Create a new form instead.']

    session_ids = []
    if scope == 'subject' and category in ('second', 'lab'):
        return None, None, None, [
            'Lab and Second Faculty feedback apply to one subject / teacher / period. '
            'Use Normal mode (not Subject only) for these categories.']
    if scope == 'subject':
        subject_code = (data.get('subject_code') or '').strip()
        if not payload['academic_year_id']:
            errors.append('Select an academic year.')
        if not payload['semester_id']:
            errors.append('Select a semester.')
        if not payload['branch_id']:
            errors.append('Select a branch.')
        if not subject_code:
            errors.append('Select a subject.')
        if payload['branch_id'] and payload['branch_id'] not in allowed_branches:
            errors.append('You are not authorised for that department.')
        if errors:
            return None, None, None, errors
        if tt_ids:
            # every ticked timetable must exist and belong to the chosen department,
            # year and semester (and therefore to this HOD's scope)
            ph = ','.join('?' * len(tt_ids))
            ok_rows = db.query(
                f'SELECT id FROM timetables WHERE is_deleted=0 AND branch_id=? '
                f'AND academic_year_id=? AND semester_id=? AND id IN ({ph})',
                (payload['branch_id'], payload['academic_year_id'],
                 payload['semester_id'], *tt_ids))
            if len(ok_rows) != len(tt_ids):
                return None, None, None, [
                    'One or more selected timetables do not belong to that department, '
                    'academic year and semester.']
        # One ticked timetable keeps the old single-timetable behaviour; several
        # (or none) are stored without a single timetable_id.  The form_sessions
        # rows are the source of truth for who receives the form.
        payload['timetable_id'] = tt_ids[0] if len(tt_ids) == 1 else None
        filters = services.subject_scope_filters(
            payload['academic_year_id'], payload['semester_id'], payload['branch_id'],
            payload['timetable_id'], subject_code,
            timetable_ids=tt_ids if len(tt_ids) > 1 else None)
        sessions = [dict(r) for r in services.sessions_for_bulk(filters)]
        if not sessions:
            return None, None, None, [
                'No teaching sessions match that year, semester, branch, timetable and '
                'subject.']
        # Teacher picker: optionally restrict the subject to the ticked teachers.
        raw_teachers = data.get('teacher_ids')
        if isinstance(raw_teachers, str):
            raw_teachers = [x for x in raw_teachers.split(',') if x.strip()]
        picked_teachers = {v for v in (_int(x) for x in (raw_teachers or [])) if v}
        if picked_teachers and not existing_id:
            sessions = [x for x in sessions if x.get('teacher_user_id') in picked_teachers]
            if not sessions:
                return None, None, None, [
                    'None of the selected teachers teach this subject in the chosen '
                    'timetables.']
        # Ensure every session is inside HOD scope (subject_scope_filters already
        # filtered by branch, but re-validate).
        for s in sessions:
            if s.get('branch_id') not in allowed_branches:
                return None, None, None, ['Session outside your department scope.']
        _dup_title = (payload.get('title') or '').strip() or 'Untitled feedback form'
        # One form PER TEACHER: a subject taught by several teachers gets a
        # separate form (and form ID) for each of them.  Editing an existing
        # form keeps its own sessions untouched.
        if existing_id:
            groups = [{'teacher_user_id': None, 'teacher_name': None, 'teacher_emp': None,
                       'session_ids': [x['id'] for x in sessions]}]
        else:
            by_teacher = {}
            for x in sessions:
                g = by_teacher.setdefault(x.get('teacher_user_id'), {
                    'teacher_user_id': x.get('teacher_user_id'),
                    'teacher_name': x.get('teacher_name') or 'Unassigned teacher',
                    'teacher_emp': x.get('teacher_emp'),
                    'session_ids': []})
                g['session_ids'].append(x['id'])
            groups = list(by_teacher.values())
        for g in groups:
            dup = services.find_duplicate_subject_form_for_sessions(
                payload['academic_year_id'], payload['semester_id'], payload['branch_id'],
                subject_code, g['session_ids'], title=_dup_title)
            if dup and dup['id'] != existing_id:
                who = f" for {g['teacher_name']}" if g['teacher_name'] else ''
                return None, None, None, [
                    f'A feedback form{who} for this exact configuration already exists '
                    f'(#{dup["id"]}: {dup["title"]}).']
        payload['_groups'] = groups
        payload.update(
            session_id=sessions[0]['id'],
            subject_code=subject_code,
            subject_name=sessions[0].get('subject_name'),
        )
        session_ids = [s['id'] for s in sessions]
    else:
        # Session-scoped: one teacher + period
        if not payload['session_id']:
            return None, None, None, [
                'Select a subject, teacher and period for this form.']
        session = _hod_session_in_scope(user, payload['session_id'])
        if not session:
            return None, None, None, [
                'The selected teaching session is outside your authorised department '
                'or does not exist.']
        payload.update(
            academic_year_id=session.get('year_id') or session.get('academic_year_id'),
            semester_id=session.get('semester_id'),
            branch_id=session.get('branch_id'),
            timetable_id=session.get('tt_id') or session.get('timetable_id'),
            subject_code=session.get('subject_code'),
            subject_name=session.get('subject_name'),
        )
        session_ids = [session['id']]

        # Phase 5B: Lab (Theory Faculty's lab teaching) and Second Faculty (lab
        # assistance) forms are validated against the database, never the browser.
        if category in ('second', 'lab'):
            from . import feedback_categories as fc
            from .category_forms import default_title
            try:
                if category == 'lab':
                    targets = [fc.resolve_scope(fc.LAB, session['id'])]
                else:
                    explicit = _int(data.get('second_faculty_assignment_id'))
                    ids = [explicit] if explicit else fc.expected_categories(
                        session['id'])['second']
                    if not ids:
                        return None, None, None, [
                            'No confirmed Second Faculty is assigned to this session '
                            '(or the session has no lab). Resolve the assignment first.']
                    targets = [fc.resolve_scope(fc.SECOND, i) for i in ids]
                    if any(t['session_id'] != session['id'] for t in targets):
                        return None, None, None, [
                            'That Second Faculty assignment belongs to a different session.']
            except fc.ScopeError as exc:
                return None, None, None, [exc.message]
            if not existing_id:
                for t in targets:
                    dup = fc.conflicting_forms(category, t['assignment_id'],
                                               phase=payload.get('phase'))
                    if dup:
                        return None, None, None, [
                            f'A {dup[0]["status"]} {category} form (#{dup[0]["id"]}) already '
                            'exists for this assignment.']
            payload['lab_faculty_assignment_id'] = None
            payload['category_basis'] = 'declared'
            payload['second_faculty_assignment_id'] = (
                targets[0]['assignment_id'] if category == 'second' else None)
            if category == 'second' and len(targets) > 1 and not existing_id:
                payload['_second_targets'] = [t['assignment_id'] for t in targets]
            if not (payload.get('title') or '').strip():
                payload['title'] = default_title(targets[0])

    key = (payload['academic_year_id'], payload['semester_id'], phase)
    if existing_id:
        if form['status'] != 'draft' or key != (form['academic_year_id'], form['semester_id'], form['phase']):
            errors.append('Only drafts in the original semester and phase may be edited.')
        if data.get('deadline_at') and services.parse_deadline_input(data['deadline_at']) != form['deadline_at']:
            errors.append('Only the Dean can change an existing deadline.')
    else:
        cutoff = dean_requests.deadlines(user['id']).get(key)
        deadline_at, deadline_err = services.resolve_deadline_for_save(
            services.deadline_input_value(cutoff) if cutoff else data.get('deadline_at'))
        if deadline_err:
            errors.append(deadline_err)
        payload['deadline_at'] = deadline_at

    not_from_sets = services.questions_not_from_sets(user['id'], questions)
    if not_from_sets:
        errors.append('Questions must come from a question set, or be added as an extra question. Not valid: '
                      + '; '.join(not_from_sets[:3]) + ('…' if len(not_from_sets) > 3 else ''))
    if payload.get('_groups'):
        for g in payload['_groups']:
            for e in services.phase_rule_errors(
                    payload.get('phase'), g['session_ids'], exclude_form_id=existing_id,
                    category=category):
                errors.append(f"{g['teacher_name']}: {e}" if g['teacher_name'] else e)
    else:
        errors.extend(services.phase_rule_errors(
            payload.get('phase'), session_ids, exclude_form_id=existing_id,
            category=category, second_assignment_id=payload.get('second_faculty_assignment_id')))
    check_ids = list(session_ids) + [sid for g in (payload.get('_groups') or [])
                                     for sid in g['session_ids']]
    if lifecycle.sessions_in_archived_terms(db.get_db(), check_ids):
        errors.append(lifecycle.ARCHIVED_MESSAGE)
    if errors:
        return None, None, None, errors

    return payload, questions, session_ids, errors


def _save_hod_forms(user, payload, questions, session_ids, form_id):
    """Save the form(s). A subject form is split into one form per teacher.

    Returns a list of {form_id, teacher_name, teacher_emp, sessions}.
    """
    groups = payload.pop('_groups', None)
    targets = payload.pop('_second_targets', None)
    if targets and not form_id:                 # several Second Faculty: one form each
        out = []
        for aid in targets:
            from . import feedback_categories as fc
            from .category_forms import default_title
            p = dict(payload, second_faculty_assignment_id=aid,
                     title=default_title(fc.resolve_scope(fc.SECOND, aid)))
            fid = services.save_form(p, questions or [], user['id'], form_id=None,
                                     session_ids=session_ids)
            audit('hod.form.save', 'feedback_forms', fid,
                  f'HOD saved second-faculty form for assignment {aid}')
            out.append({'form_id': fid, 'teacher_name': None, 'teacher_emp': None,
                        'sessions': len(session_ids)})
        return out
    if form_id or not groups:
        fid = services.save_form(payload, questions or [], user['id'],
                                 form_id=form_id, session_ids=session_ids)
        return [{'form_id': fid, 'teacher_name': None, 'teacher_emp': None,
                 'sessions': len(session_ids)}]
    out = []
    for g in groups:
        p = dict(payload)
        p['session_id'] = g['session_ids'][0]
        fid = services.save_form(p, questions or [], user['id'],
                                 form_id=None, session_ids=g['session_ids'])
        audit('hod.form.save', 'feedback_forms', fid,
              f"HOD saved form for teacher {g['teacher_name']} "
              f"({len(g['session_ids'])} session(s))")
        out.append({'form_id': fid, 'teacher_name': g['teacher_name'],
                    'teacher_emp': g['teacher_emp'], 'sessions': len(g['session_ids'])})
    return out


def _forms_message(forms):
    parts = [f"Form #{f['form_id']}" + (f" for {f['teacher_name']}" if f['teacher_name'] else '')
             for f in forms]
    return ('Form created: ' if len(parts) == 1 else f'{len(parts)} forms created: ') + '; '.join(parts)


@bp.route('/forms/new', methods=['GET', 'POST'])
@role_required('hod')
def form_new():
    """HOD form creation page (UI is minimal; full builder is admin-side).

    POST accepts the same JSON/form payload shape as admin form_save and
    enforces department + second-faculty permission checks server-side.
    """
    user = current_user()
    branches = _hod_branches(user)
    if not branches:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))

    if request.method == 'POST':
        data = request.get_json(silent=True) or request.form.to_dict(flat=True)
        payload, questions, session_ids, errors = _hod_validate_form_payload(user, data)
        if errors:
            if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                from flask import jsonify
                return jsonify(ok=False, errors=errors), 400
            for e in errors:
                flash(e, 'error')
            return redirect(url_for('hod.form_new'))
        forms = _save_hod_forms(user, payload, questions, session_ids, _int(data.get('form_id')))
        if len(forms) == 1:
            audit('hod.form.save', 'feedback_forms', forms[0]['form_id'],
                  f'HOD saved form (category={payload.get("category")}, '
                  f'{len(session_ids)} session(s))')
        msg = _forms_message(forms)
        if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            from flask import jsonify
            return jsonify(ok=True, form_id=forms[0]['form_id'],
                           form_ids=[f['form_id'] for f in forms], forms=forms, message=msg,
                           scope=payload.get('scope'),
                           category=payload.get('category'),
                           sessions=len(session_ids))
        flash(msg + ' (saved as draft).', 'success')
        return redirect(url_for('hod.dashboard', _anchor='sec-recent'))

    years = db.query('SELECT id, name FROM academic_years ORDER BY name DESC')
    semesters = db.query('SELECT id, number, label FROM semesters ORDER BY number')
    preset_category = (request.args.get('category') or '').strip().lower()
    if preset_category not in ('main', 'lab', 'second'):
        preset_category = ''
    preset_scope = (request.args.get('scope') or '').strip().lower()
    if preset_scope not in ('session', 'subject'):
        preset_scope = 'subject' if preset_category == 'main' else 'session'
    return render_template('hod_form_new.html', branches=branches,
                           dean_deadlines=dean_requests.local_deadlines(user['id']),
                           years=years, semesters=semesters,
                           preset_category=preset_category,
                           preset_scope=preset_scope,
                           default_instructions=services.DEFAULT_INSTRUCTIONS,
                           question_sets_json=json.dumps(
                               [x for x in services.question_sets_for(user['id'])
                                if not x.get('base_key')]
                               + services.effective_shared_sets(user['id'])))


@bp.route('/forms/save', methods=['POST'])
@role_required('hod')
def form_save():
    """JSON API mirroring admin.form_save with HOD department isolation.

    Clients must not supply a branch/teacher outside the authenticated HOD's
    scope; all checks are performed server-side against session and
    hod_allocations / user_department_scopes.
    """
    from flask import jsonify
    user = current_user()
    data = request.get_json(silent=True) or request.form.to_dict(flat=True)
    payload, questions, session_ids, errors = _hod_validate_form_payload(user, data)
    if errors:
        return jsonify(ok=False, errors=errors), 400
    forms = _save_hod_forms(user, payload, questions, session_ids, _int(data.get('form_id')))
    if len(forms) == 1:
        audit('hod.form.save', 'feedback_forms', forms[0]['form_id'],
              f'HOD saved form (category={payload.get("category")}, '
              f'{len(session_ids)} session(s))')
    return jsonify(ok=True, form_id=forms[0]['form_id'],
                   form_ids=[f['form_id'] for f in forms], forms=forms,
                   message=_forms_message(forms),
                   scope=payload.get('scope'),
                   category=payload.get('category'),
                   sessions=len(session_ids))


@bp.route('/forms/<int:fid>/status', methods=['POST'])
@role_required('hod')
def form_status(fid):
    """HODs can only publish drafts within their department."""
    from flask import jsonify
    user = current_user()
    form = services.get_form(fid)
    if not form:
        abort(404)
    form = dict(form)
    allowed = scoped_branch_ids_or_none(user) or []
    if form.get('branch_id') not in allowed:
        abort(403)
    status = request.form.get('status') or (request.get_json(silent=True) or {}).get('status')
    if status != 'open' or form['status'] != 'draft':
        abort(403)
    errors = services.validate_form_for_publish(fid)
    if errors:
        if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify(ok=False, errors=errors), 400
        for e in errors:
            flash(e, 'error')
        return redirect(url_for('hod.form_new'))
    ajax = request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    try:
        category_forms.change_status(user, fid, status)
    except ScopeError as exc:
        msgs = getattr(exc, 'errors', None) or [exc.message]
        if ajax:
            return jsonify(ok=False, errors=msgs), exc.status
        for e in msgs:
            flash(e, 'error')
        return redirect(request.form.get('next') or url_for('hod.dashboard', _anchor='sec-recent'))
    audit('hod.form.status', 'feedback_forms', fid, f'Status -> {status}')
    # Only a FIRST opening (draft -> open) tells students; reopening a closed form does not.
    mail = form_open_mail.notify_opened([fid])
    if ajax:
        return jsonify(ok=True, form_id=fid, status=status, mail=mail)
    flash(f'Form status updated to {status}.', 'success')
    return redirect(request.form.get('next') or url_for('hod.dashboard', _anchor='sec-recent'))


@bp.post('/forms/close-phase')
@bp.post('/forms/reopen-phase')
@bp.post('/forms/deadline-phase')
@bp.post('/forms/<int:fid>/deadline')
@role_required('hod')
def restricted_form_action(fid=None):
    abort(403)


@bp.route('/forms/publish-selected', methods=['POST'])
@role_required('hod')
def forms_publish_selected():
    """Bulk-publish draft forms in the HOD's department (partial success).

    Accepts JSON ``{"form_ids": [1,2,...]}`` or form field ``form_ids``.
    Each form is authorized and validated independently; one failure does not
    undo earlier successful publishes. Uses request-scoped scope/eligibility
    caches inside ``category_forms.publish_many``.
    """
    from flask import jsonify
    user = current_user()
    data = request.get_json(silent=True) or {}
    raw_ids = data.get('form_ids')
    if raw_ids is None:
        raw_ids = request.form.getlist('form_ids')
    if not isinstance(raw_ids, list):
        raw_ids = [raw_ids] if raw_ids is not None else []

    # Normalize ids; branch authorization is enforced inside publish_many via
    # actor_may_manage / _require_actor, and again here with one bulk query so
    # out-of-scope forms are reported as forbidden (not generic failures).
    allowed = set(scoped_branch_ids_or_none(user) or [])
    want, seen = [], set()
    for raw in raw_ids:
        try:
            fid = int(raw)
        except (TypeError, ValueError):
            continue
        if fid <= 0 or fid in seen:
            continue
        seen.add(fid)
        want.append(fid)

    forbidden, ids = [], []
    if want:
        ph = ','.join('?' * len(want))
        by_id = {r['id']: dict(r) for r in db.query(
            f'SELECT id, branch_id FROM feedback_forms WHERE id IN ({ph}) AND is_deleted=0',
            tuple(want))}
        for fid in want:
            row = by_id.get(fid)
            if not row:
                forbidden.append({'form_id': fid, 'errors': ['Form not found.'],
                                  'code': 'form_not_found'})
            elif row['branch_id'] not in allowed:
                forbidden.append({'form_id': fid, 'errors': ['Outside your department scope.'],
                                  'code': 'forbidden'})
            else:
                ids.append(fid)

    try:
        result = category_forms.publish_many(user, ids)
    except ScopeError as exc:
        return jsonify(ok=False, errors=[exc.message], code=exc.code), exc.status

    result['failed'] = forbidden + list(result.get('failed') or [])
    published_n = len(result['published'])
    failed_n = len(result['failed'])
    skipped_n = len(result.get('skipped') or [])
    audit('hod.forms.bulk_publish', 'feedback_forms', None,
          f'Bulk publish published={published_n} failed={failed_n} skipped={skipped_n}')
    mail = form_open_mail.notify_opened([p['form_id'] for p in result['published']])

    # 200 if anything published or only skips; 207 multi-status if mix; 422 if all failed
    if published_n and (failed_n or skipped_n):
        status = 207
    elif published_n:
        status = 200
    elif skipped_n and not failed_n:
        status = 200
    else:
        status = 422
    return jsonify(ok=bool(published_n), **result, mail=mail,
                   counts={'published': published_n, 'failed': failed_n, 'skipped': skipped_n}
                   ), status


# --------------------------------------------------------------------------- #
# Question sets (private to the logged-in HOD)
# --------------------------------------------------------------------------- #
@bp.route('/question-sets')
@role_required('hod')
def question_sets():
    user = current_user()
    return render_template(
        'hod_question_sets.html',
        sets_json=json.dumps(services.question_sets_for(user['id'])),
        shared_json=json.dumps(services.shared_question_sets()),
        presets_json=json.dumps(services.SCALE_PRESETS))


def _qs_json_error(msg, code=400):
    from flask import jsonify
    return jsonify(ok=False, errors=[msg]), code


@bp.route('/api/question-sets', methods=['POST'])
@role_required('hod')
def api_question_set_create():
    from flask import jsonify
    user = current_user()
    data = request.get_json(silent=True) or {}
    sid, err = services.create_question_set(user['id'], data.get('name'))
    if err:
        return _qs_json_error(err)
    audit('hod.qset.create', 'question_sets', sid, 'HOD created a question set')
    return jsonify(ok=True, id=sid)


@bp.route('/api/question-sets/copy-shared', methods=['POST'])
@role_required('hod')
def api_question_set_copy_shared():
    from flask import jsonify
    user = current_user()
    sid, err = services.copy_shared_set(
        user['id'], (request.get_json(silent=True) or {}).get('key'))
    if err:
        return _qs_json_error(err)
    audit('hod.qset.copy', 'question_sets', sid, 'HOD copied a shared question set')
    return jsonify(ok=True, id=sid)


@bp.route('/api/question-sets/customise-shared', methods=['POST'])
@role_required('hod')
def api_question_set_customise_shared():
    """HOD starts editing one of the phase sets (Phase 1, Phase 2, Lab, CRT)."""
    from flask import jsonify
    user = current_user()
    sid, err = services.customise_shared_set(
        user['id'], (request.get_json(silent=True) or {}).get('key'))
    if err:
        return _qs_json_error(err)
    audit('hod.qset.customise', 'question_sets', sid, 'HOD started editing a phase question set')
    return jsonify(ok=True, id=sid)


@bp.route('/api/question-sets/reset-shared', methods=['POST'])
@role_required('hod')
def api_question_set_reset_shared():
    """HOD discards their edits and returns to the default questions."""
    from flask import jsonify
    user = current_user()
    if not services.reset_shared_set(
            user['id'], (request.get_json(silent=True) or {}).get('key')):
        return _qs_json_error('Nothing to reset.', 404)
    audit('hod.qset.reset', 'question_sets', 0, 'HOD reset a phase question set to default')
    return jsonify(ok=True)


@bp.route('/api/question-sets/<int:sid>/rename', methods=['POST'])
@role_required('hod')
def api_question_set_rename(sid):
    from flask import jsonify
    err = services.rename_question_set(
        current_user()['id'], sid, (request.get_json(silent=True) or {}).get('name'))
    return _qs_json_error(err) if err else jsonify(ok=True)


@bp.route('/api/question-sets/<int:sid>/delete', methods=['POST'])
@role_required('hod')
def api_question_set_delete(sid):
    from flask import jsonify
    if not services.delete_question_set(current_user()['id'], sid):
        return _qs_json_error('Set not found.', 404)
    audit('hod.qset.delete', 'question_sets', sid, 'HOD deleted a question set')
    return jsonify(ok=True)


@bp.route('/api/question-sets/<int:sid>/questions', methods=['POST'])
@role_required('hod')
def api_question_set_save(sid):
    """Auto-save: replaces the questions of one of the HOD's own sets."""
    from flask import jsonify
    data = request.get_json(silent=True) or {}
    if not services.save_set_questions(current_user()['id'], sid, data.get('questions')):
        return _qs_json_error('Set not found.', 404)
    return jsonify(ok=True)


@bp.route('/api/timetables')
@role_required('hod')
def api_timetables():
    from flask import jsonify
    user = current_user()
    allowed = scoped_branch_ids_or_none(user) or []
    year_id = request.args.get('year_id', type=int)
    semester_id = request.args.get('semester_id', type=int)
    branch_id = request.args.get('branch_id', type=int)
    # Timetables of an archived semester are history: never offered for new forms.
    where, args = ['t.is_deleted=0', 'NOT ' + lifecycle.archived_term_clause('t')], []
    if allowed:
        ph = ','.join('?' * len(allowed))
        where.append(f't.branch_id IN ({ph})')
        args.extend(allowed)
    else:
        return jsonify(timetables=[])
    if year_id:
        where.append('t.academic_year_id=?'); args.append(year_id)
    if semester_id:
        where.append('t.semester_id=?'); args.append(semester_id)
    if branch_id:
        if branch_id not in allowed:
            return jsonify(timetables=[])
        where.append('t.branch_id=?'); args.append(branch_id)
    rows = db.query(
        f"""SELECT t.id, t.code, t.name, b.code AS branch
            FROM timetables t JOIN department_labels b ON b.id=t.branch_id
            WHERE {' AND '.join(where)} ORDER BY b.code, t.code""",
        tuple(args))
    return jsonify(timetables=[dict(r) for r in rows])


@bp.route('/api/sessions')
@role_required('hod')
def api_sessions():
    from flask import jsonify
    user = current_user()
    allowed = scoped_branch_ids_or_none(user) or []
    # One or several timetables (?timetable_id=1&timetable_id=2).
    tt_ids = list(dict.fromkeys(request.args.getlist('timetable_id', type=int)))
    if not tt_ids:
        return jsonify(sessions=[])
    out = []
    for timetable_id in tt_ids:
        tt = db.query(
            'SELECT id, code, branch_id, academic_year_id, semester_id FROM timetables '
            'WHERE id=? AND is_deleted=0', (timetable_id,), one=True)
        if not tt or tt['branch_id'] not in allowed:
            continue
        if lifecycle.is_term_archived(db.get_db(), tt['academic_year_id'],
                                      tt['semester_id'], tt['branch_id']):
            continue        # archived semester: history only
        prefix = f"{tt['code']} Â· " if len(tt_ids) > 1 else ''
        for r in services.sessions_for_timetable(timetable_id):
            out.append({
                'id': r['id'], 'subject_code': r['subject_code'],
                'subject_name': r['subject_name'],
                'teacher_name': r['teacher_name'] or 'Unassigned',
                'period_no': r['period_no'], 'timetable_id': timetable_id,
                'label': f"{prefix}Period {r['period_no']}: {r['subject_name']} "
                         f"({r['subject_code']}) - {r['teacher_name'] or 'Unassigned'}"})
    return jsonify(sessions=out)


@bp.route('/api/subjects')
@role_required('hod')
def api_subjects():
    from flask import jsonify
    user = current_user()
    allowed = scoped_branch_ids_or_none(user) or []
    branch_id = request.args.get('branch_id', type=int)
    if branch_id and branch_id not in allowed:
        return jsonify(subjects=[])
    tt_ids = list(dict.fromkeys(request.args.getlist('timetable_id', type=int)))
    filters = services.subject_scope_filters(
        request.args.get('academic_year_id', type=int),
        request.args.get('semester_id', type=int),
        branch_id,
        tt_ids[0] if len(tt_ids) == 1 else None,
        request.args.get('subject_code') or None,
        timetable_ids=tt_ids if len(tt_ids) > 1 else None)
    # Extra guard: if no branch filter, limit to HOD branches via post-filter of subjects
    subjects = services.subjects_for_scope(filters, require_students=True)
    if branch_id is None and allowed:
        # subjects_for_scope may span all branches when branch unset; filter via sessions
        # Prefer requiring branch selection in UI; return empty if no branch.
        return jsonify(subjects=[])
    return jsonify(subjects=subjects)


@bp.route('/forms/pick-teachers')
@role_required('hod')
def pick_teachers():
    """Full-page, subject-wise teacher picker (multi-select + search).

    Used for Main, Lab and Second Faculty forms.  The page is filled by
    ``api_teacher_picker``; the selection is handed back to the form page in the
    browser, and every ID is re-validated on save.
    """
    user = current_user()
    if not _hod_branches(user):
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    category = (request.args.get('category') or 'main').strip().lower()
    if category not in ('main', 'lab', 'second'):
        category = 'main'
    scope = (request.args.get('scope') or 'subject').strip().lower()
    if scope not in ('session', 'subject') or category != 'main':
        scope = 'session' if category != 'main' else (scope if scope in ('session', 'subject') else 'subject')
    return render_template('hod_pick_teachers.html', scope=scope, category=category,
                           api_url=url_for('hod.api_teacher_picker'),
                           back_url=url_for('hod.form_new', category=category,
                                            scope=scope, restore=1))


def _session_student_counts(session_ids):
    counts = {}
    for i in range(0, len(session_ids), 500):
        chunk = session_ids[i:i + 500]
        ph = ','.join('?' * len(chunk))
        for c in db.query(
                f"""SELECT ss.session_id AS sid, COUNT(*) AS n FROM session_students ss
                    JOIN users stu ON stu.id = ss.student_user_id AND stu.is_active = 1
                    WHERE ss.session_id IN ({ph}) GROUP BY ss.session_id""", tuple(chunk)):
            counts[c['sid']] = c['n']
    return counts


@bp.route('/api/teacher-picker')
@role_required('hod')
def api_teacher_picker():
    """Subjects -> teachers -> sessions for the selected year/semester/department.

    category=main   every teaching session with eligible students
    category=lab    only sessions whose lab is set to Lab Available
    category=second one row per confirmed Second Faculty assignment (Lab Available)
    """
    from flask import jsonify
    user = current_user()
    allowed = scoped_branch_ids_or_none(user) or []
    branch_id = request.args.get('branch_id', type=int)
    if not branch_id or branch_id not in allowed:
        return jsonify(ok=True, subjects=[])
    category = (request.args.get('category') or 'main').strip().lower()
    if category not in ('main', 'lab', 'second'):
        category = 'main'
    year_id = request.args.get('academic_year_id', type=int)
    sem_id = request.args.get('semester_id', type=int)
    tt_ids = list(dict.fromkeys(request.args.getlist('timetable_id', type=int)))
    entries = []      # {code,name,tid,tname,temp,session_id,aid,timetable,period,main}
    if category == 'second':
        where = ['t.branch_id = ?', "sfa.status = 'confirmed'", 'sfa.removed_at IS NULL',
                 'sfa.second_teacher_user_id IS NOT NULL', 'cs.is_deleted = 0',
                 "ts.lab_status = 'available'",
                 'NOT ' + lifecycle.archived_term_clause('t')]
        args = [branch_id]
        if year_id:
            where.append('t.academic_year_id = ?'); args.append(year_id)
        if sem_id:
            where.append('t.semester_id = ?'); args.append(sem_id)
        if tt_ids:
            where.append('t.id IN (' + ','.join('?' * len(tt_ids)) + ')'); args.extend(tt_ids)
        rows = [dict(r) for r in db.query(
            f"""SELECT sfa.id AS aid, sfa.session_id, sfa.second_teacher_user_id AS tid,
                       su.name AS tname, su.emp_code AS temp, cs.subject_code, cs.subject_name,
                       cs.period_no, t.code AS timetable, mu.name AS main_name
                FROM second_faculty_assignments sfa
                JOIN class_sessions cs ON cs.id = sfa.session_id
                JOIN timetables t ON t.id = cs.timetable_id
                JOIN users mu ON mu.id = cs.teacher_user_id
                JOIN teacher_subject_settings ts ON ts.session_id = cs.id
                LEFT JOIN users su ON su.id = sfa.second_teacher_user_id
                WHERE {' AND '.join(where)}
                ORDER BY LOWER(cs.subject_code), sfa.id""", tuple(args))]
        counts = _session_student_counts(list({r['session_id'] for r in rows}))
        for r in rows:
            entries.append({'code': r['subject_code'] or '', 'name': r['subject_name'],
                            'tid': r['tid'], 'tname': r['tname'] or 'Unassigned',
                            'temp': r['temp'] or '', 'session_id': r['session_id'],
                            'aid': r['aid'], 'timetable': r['timetable'],
                            'period': r['period_no'], 'main': r['main_name'],
                            'n': counts.get(r['session_id'], 0)})
    else:
        filters = services.subject_scope_filters(
            year_id, sem_id, branch_id,
            tt_ids[0] if len(tt_ids) == 1 else None, None,
            timetable_ids=tt_ids if len(tt_ids) > 1 else None)
        rows = [dict(r) for r in services.sessions_for_bulk(filters)
                if r['teacher_user_id'] and r['branch_id'] in allowed]
        ids = [r['id'] for r in rows]
        if category == 'lab' and ids:
            lab_ok = set()
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                ph = ','.join('?' * len(chunk))
                lab_ok |= {x['session_id'] for x in db.query(
                    f"SELECT session_id FROM teacher_subject_settings "
                    f"WHERE lab_status='available' AND session_id IN ({ph})", tuple(chunk))}
            rows = [r for r in rows if r['id'] in lab_ok]
        counts = _session_student_counts([r['id'] for r in rows])
        for r in rows:
            entries.append({'code': r['subject_code'] or '', 'name': r['subject_name'],
                            'tid': r['teacher_user_id'], 'tname': r['teacher_name'] or 'Unassigned',
                            'temp': r.get('teacher_emp') or '', 'session_id': r['id'],
                            'aid': None, 'timetable': r['timetable'], 'period': r['period_no'],
                            'main': None, 'n': counts.get(r['id'], 0)})
    subjects = {}
    for e in entries:
        if not e['n']:      # no eligible students, no form (same rule as the subject list)
            continue
        sub = subjects.setdefault(e['code'], {
            'code': e['code'], 'name': e['name'] or e['code'], 'teachers': {}})
        t = sub['teachers'].setdefault(e['tid'], {
            'id': e['tid'], 'name': e['tname'], 'emp': e['temp'], 'students': 0, 'sessions': []})
        t['students'] += e['n']
        t['sessions'].append({'id': e['session_id'], 'assignment_id': e['aid'],
                              'timetable': e['timetable'], 'period': e['period'],
                              'students': e['n'], 'main': e['main']})
    out = []
    for sub in sorted(subjects.values(), key=lambda x: (x['code'] or '').lower()):
        sub['teachers'] = sorted(sub['teachers'].values(),
                                 key=lambda x: (x['name'] or '').lower())
        out.append(sub)
    return jsonify(ok=True, subjects=out)


@bp.route('/api/subject/preview')
@role_required('hod')
def api_subject_preview():
    from flask import jsonify
    user = current_user()
    allowed = scoped_branch_ids_or_none(user) or []
    branch_id = request.args.get('branch_id', type=int)
    if not branch_id or branch_id not in allowed:
        return jsonify(eligible=0, sessions=0, timetables=0, teachers=0,
                       subject_code=None, subject_name=None)
    tt_ids = list(dict.fromkeys(request.args.getlist('timetable_id', type=int)))
    filters = services.subject_scope_filters(
        request.args.get('academic_year_id', type=int),
        request.args.get('semester_id', type=int),
        branch_id,
        tt_ids[0] if len(tt_ids) == 1 else None,
        request.args.get('subject_code') or None,
        timetable_ids=tt_ids if len(tt_ids) > 1 else None)
    return jsonify(services.subject_scope_preview(filters))

def _semester_number(semester_id):
    row = db.query('SELECT number FROM semesters WHERE id=?', (semester_id,), one=True)
    return row['number'] if row else None


def _form_semester_number(form):
    """Semester number of a form row (live semester, else the saved snapshot)."""
    number = _semester_number(form['semester_id']) if form['semester_id'] else None
    return number if number is not None else form['snapshot_semester']


def _hod_form_or_403(fid):
    """Return the form if it belongs to one of this HOD's branches, else 403/404."""
    user = current_user()
    form = services.get_form(fid)
    if not form:
        abort(404)
    allowed = scoped_branch_ids_or_none(user) or []
    if form['branch_id'] not in allowed:
        abort(403)
    if lifecycle.form_is_archived(db.get_db(), fid):
        abort(404)
    return form


def _hod_active_score_rows(rows):
    """Keep archived-term scores out of active HOD result and performance views."""
    if not rows:
        return []
    form_ids = list(dict.fromkeys(row.get('form_id') for row in rows if row.get('form_id')))
    if not form_ids:
        return []
    ph = ','.join('?' * len(form_ids))
    active_ids = {
        row['id'] for row in db.query(
            f"""SELECT f.id FROM feedback_forms f
                WHERE f.id IN ({ph})
                  AND NOT {lifecycle.archived_form_clause('f')}""",
            tuple(form_ids))
    }
    return [row for row in rows if row.get('form_id') in active_ids]


def _hod_active_scores(*args, **kwargs):
    from . import scoring
    return _hod_active_score_rows(scoring.faculty_scores_for_branches(*args, **kwargs))


# --------------------------------------------------------------------------- #
# Pending submissions per teacher (read-only); teachers open their own list via
# the public /teacher-pending link with Emp ID + default access code
# --------------------------------------------------------------------------- #
_PENDING_GROUPS = (('main', 'Theory Faculty Feedback'),
                   ('lab', 'Lab Faculty Feedback'),
                   ('second', 'Second Faculty Feedback'))


def _deadline_text(form):
    return services.format_deadline(form['deadline_at']) if form['deadline_at'] else None


def _teacher_pending_sections(branch_ids):
    """``{teacher_user_id: [section, ...]}`` for every OPEN form of these branches.

    A teacher who is Theory faculty, Lab faculty and/or Second faculty appears once,
    with one section per form where students are still pending, so that they can
    be sent ONE e-mail instead of one per form.  A section is
    ``{'form', 'category', 'label', 'entry'}`` where ``entry`` comes from
    ``services.pending_by_teacher`` (roll numbers only, no names).
    """
    if branch_ids is not None and not branch_ids:
        return {}
    if branch_ids is None:
        forms = db.query(
            """SELECT id, title, category, deadline_at FROM feedback_forms
                WHERE is_deleted=0 AND status='open' ORDER BY id""")
    else:
        ph = ','.join('?' * len(branch_ids))
        forms = db.query(
            f"""SELECT id, title, category, deadline_at FROM feedback_forms
                WHERE branch_id IN ({ph}) AND is_deleted=0 AND status='open'
                ORDER BY id""", tuple(branch_ids))
    labels = dict(_PENDING_GROUPS)
    order = {k: i for i, (k, _label) in enumerate(_PENDING_GROUPS)}
    by_teacher = {}
    for f in forms:
        f = dict(f)
        if services.deadline_passed(f):     # deadline over: no reminder is needed
            continue
        cat = f.get('category') or 'main'
        for e in services.pending_by_teacher(f['id']):
            if not e['pending']:
                continue
            by_teacher.setdefault(e['teacher_user_id'], []).append(
                {'form': f, 'category': cat, 'label': labels.get(cat, 'Feedback form'),
                 'entry': e})
    for secs in by_teacher.values():
        secs.sort(key=lambda s: (order.get(s['category'], 99), s['form']['id']))
    return by_teacher


def _pending_pdf(sections, hod_name):
    """ONE PDF for a teacher: the single-form layout for one form, a combined
    one (a section per form) when the teacher has pending students in several."""
    from datetime import datetime
    from . import reports
    stamp = datetime.now(services._local_tz()).strftime('%d %b %Y, %I:%M %p')
    first = sections[0]['entry']
    if len(sections) == 1:
        f = sections[0]['form']
        return reports.build_pending_rolls_pdf(
            first['teacher_name'], first['emp_code'], f['title'],
            first['subjects'], first['sections'],
            _deadline_text(f) or 'No deadline', first['pending_rolls'],
            generated_at=stamp, hod_name=hod_name)
    blocks = [{'form_title': s['form']['title'], 'category_label': s['label'],
               'subjects': s['entry']['subjects'], 'sections': s['entry']['sections'],
               'deadline_text': _deadline_text(s['form']) or 'No deadline',
               'rolls': s['entry']['pending_rolls']} for s in sections]
    return reports.build_pending_rolls_pdf_combined(
        first['teacher_name'], first['emp_code'], blocks,
        generated_at=stamp, hod_name=hod_name)


@bp.route('/pending')
@role_required('hod')
def pending():
    user = current_user()
    branches, branch_id, _ = _selected_branch(user)
    progress, filters = _progress_request(user, branches, branch_id, split_phases=True)
    return render_template('hod_pending.html', user=user, branch_id=branch_id,
                           all_branches=branches, progress=progress, progress_filters=filters)


def _progress_request(user, branches, branch_id=None, *, split_phases=False, pending_groups=None, form_scope=None, timetable_scope=None,
                      reminder_dates=None):
    if branch_id:
        branches = [b for b in branches if b['id'] == branch_id]
    # Missing or cleared filters default to all. Reject malformed selections.
    def selection(name, choices):
        raw = request.args.get(name) or 'all'
        if raw in choices:
            return raw
        value = request.args.get(name, type=int)
        return value if value and value > 0 else None

    department = branch_id or ('all' if request.args.get('branch_id') in (None, '', 'all') else None)
    semester = selection('pg_sem', ('all',))
    timetable = selection('pg_tt', ('all', 'compare'))
    phase = request.args.get('pg_phase') or 'all'
    if phase not in _PROGRESS_PHASES:
        phase = None
    ready = bool(department and semester and timetable and phase)
    progress = _department_progress(
        user, branches, None if semester == 'all' else semester, None,
        None if timetable == 'all' else timetable, phase,
        pending_groups=pending_groups, options_only=not ready, split_phases=split_phases,
        form_scope=form_scope, timetable_scope=timetable_scope, reminder_dates=reminder_dates)
    filters = dict(department=department, semester=semester, timetable=timetable, ready=ready)
    return progress, filters


@bp.route('/pending/progress.xlsx')
@role_required('hod')
def pending_progress_excel():
    from flask import send_file
    from .progress_excel import workbook
    user = current_user()
    branches, branch_id, _ = _selected_branch(user)
    progress, _ = _progress_request(user, branches, branch_id)
    if not progress['detail']:
        abort(404)
    return send_file(workbook(progress['detail']), as_attachment=True,
                     download_name=('feedback-progress.xlsx' if progress['phase'] == 'all'
                                    else f"feedback-progress-{progress['phase']}.xlsx"))


# One click stops sending after this long, counted from the start of the request, so it
# ends before the server's request timeout (gunicorn's default is 30 s). If students are
# left over, the next click continues after the last one.
_REMIND_SECONDS = 20


def _open_form_ids(branch_ids):
    """Forms of these departments that students can still submit."""
    if not branch_ids:
        return set()
    ph = ','.join('?' * len(branch_ids))
    return {f['id'] for f in db.query(
        f"""SELECT id, deadline_at FROM feedback_forms
            WHERE branch_id IN ({ph}) AND is_deleted=0 AND status='open'""",
        tuple(branch_ids)) if not services.deadline_passed(f)}


@bp.context_processor
def _remind_context():
    def remindable_phases():
        user = current_user()
        branches, branch_id, scope_ids = _selected_branch(user)
        open_ids = _open_form_ids(scope_ids)
        if not open_ids:
            return set()
        progress, _ = _progress_request(user, branches, branch_id, split_phases=True,
                                        form_scope=open_ids)
        return {panel['phase'] for panel in progress.get('panels', [progress])
                if any(row['pending'] for row in panel['rows'])}
    return {'remindable_phases': remindable_phases}


@bp.post('/pending/remind')
@role_required('hod')
def pending_remind():
    """E-mail the students behind the Pending bar who can still submit.

    Uses the chart's own scope and counting, limited to open forms whose deadline
    has not passed. The HOD only ever sees counts, never who the students are.
    """
    import time
    started = time.monotonic()
    from flask import session
    from . import mailer
    if not mailer.student_mails_enabled():
        flash('E-mails to students are switched off, so no reminder was sent.', 'warning')
        return redirect(request.referrer or url_for('hod.dashboard'))
    user = current_user()
    branches, branch_id, scope_ids = _selected_branch(user)
    if branch_id and not mailer.branch_mail_ok(branch_id):
        flash('E-mails are not enabled for this department, so no reminder was sent.', 'warning')
        return redirect(request.referrer or url_for('hod.dashboard'))
    args = {k: request.args[k] for k in ('branch_id', 'pg_sem', 'pg_tt', 'pg_phase')
            if k in request.args}
    if request.form.get('from') == 'pending':
        back = url_for('hod.pending', _anchor='progress', **args)
    else:
        back = url_for('hod.dashboard', _anchor='pending', **args)
    if not current_app.testing and os.environ.get('VERCEL') and not mailer.is_configured():
        flash('E-mail is not set up yet. Ask the administrator to configure it.', 'error')
        return redirect(back)

    open_ids = _open_form_ids(scope_ids)
    groups = {}
    reminder_dates = {}
    _, filters = _progress_request(user, branches, branch_id,
                                   pending_groups=groups, form_scope=open_ids,
                                   reminder_dates=reminder_dates)
    if not filters['ready']:
        abort(400)
    ids = sorted({sid for rows in groups.values() for row in rows for sid in row[4]})
    if not ids:
        flash('No students to remind: nobody is pending on a feedback form that is still open.',
              'warning')
        return redirect(back)

    key = '|'.join([str(user['id'])] + [args.get(k) or 'all'
                   for k in ('branch_id', 'pg_sem', 'pg_tt', 'pg_phase')])
    cursors = dict(session.get('remind_after') or {})
    after = cursors.pop(key, 0)
    todo = [i for i in ids if i > after] or ids
    people = db.query(
        f"SELECT id, name, roll, email FROM users WHERE id IN ({','.join('?' * len(todo))}) ORDER BY id",
        tuple(todo))

    link = url_for('auth.landing', _external=True)
    sent = failed = no_email = done = streak = 0
    with mailer.import_sender() as send:
        for person in people:
            # Always try at least one student, so repeated clicks keep moving forward.
            if (done and time.monotonic() - started > _REMIND_SECONDS) or streak >= 5:
                break
            # A student's college address is their roll number; the stored
            # address is only used when there is no roll number.
            to = (mailer.clean_email(student_college_email(person['roll']))
                  or mailer.clean_email(person['email']))
            if not to:
                no_email += 1
            elif send(to, *mailer.pending_feedback_email(
                    person['name'], link,
                    [services.format_deadline(d) for d in sorted(reminder_dates.get(person['id'], ()))])):
                sent += 1
                streak = 0
            else:
                failed += 1
                streak += 1
            done += 1
            after = person['id']
    left = len(people) - done
    if left and streak < 5:
        cursors[key] = after
    session['remind_after'] = cursors
    audit('hod.pending.remind', 'branches', branch_id,
          f'Feedback reminders: sent {sent}, failed {failed}, no email {no_email}, left {left}')
    if sent:
        flash(f'Reminder e-mail sent to {sent} student(s).', 'success')
    if no_email:
        flash(f'{no_email} student(s) have no valid e-mail address on file and were skipped.', 'warning')
    if failed:
        flash(f'{failed} e-mail(s) could not be sent. Check the mail settings.', 'error')
    if left and streak < 5:
        flash(f'{left} student(s) are left. Click the button again to continue.', 'warning')
    return redirect(back)


@bp.get('/pending/students.xlsx')
@bp.get('/pending/students.pdf')
@bp.get('/pending/<int:fid>/teacher/<int:tid>.pdf')
@role_required('hod')
def retired_pending_download(fid=None, tid=None):
    # Old bookmarks must not disclose student identities.
    abort(403)


def _access_code_teachers(user):
    """Faculty of this HOD's open forms with the code for the public pending page.

    One entry per teacher (not per form).  Teachers without an Emp ID have no
    code and are left out."""
    from . import teacher_report
    branch_ids = [b['id'] for b in _hod_branches(user)]      # codes are bound to all of these
    if not branch_ids:
        return []
    # Department selector: only the picked department's forms (default: all).
    scope_ids = _selected_branch(user)[2]
    ph = ','.join('?' * len(scope_ids))
    forms = [dict(f) for f in db.query(
        f"""SELECT id, deadline_at FROM feedback_forms
            WHERE branch_id IN ({ph}) AND is_deleted=0 AND status='open'
            ORDER BY id""", tuple(scope_ids))]
    found = {}
    for f in forms:
        if services.deadline_passed(f):
            continue
        for e in services.pending_by_teacher(f['id']):
            if not e['emp_code']:
                continue
            t = found.setdefault(e['teacher_user_id'], {
                'name': e['teacher_name'], 'emp_code': e['emp_code'],
                'code': teacher_report.teacher_code(e['teacher_user_id'], e['emp_code'], branch_ids),
                'subjects': set()})
            t['subjects'].update(e['subjects'])
    out = [dict(t, subjects=sorted(t['subjects'])) for t in found.values()]
    out.sort(key=lambda t: ((t['name'] or '').lower(), str(t['emp_code'])))
    return out


@bp.route('/pending/access-codes.pdf')
@role_required('hod')
def pending_access_codes_pdf():
    """One PDF of cut-out slips, several teachers per page: name, Emp ID, access code."""
    from datetime import datetime
    from flask import Response
    from . import reports
    user = current_user()
    stamp = datetime.now(services._local_tz()).strftime('%d %b %Y, %I:%M %p')
    pdf = reports.build_access_code_sheet_pdf(
        _access_code_teachers(user), url_for('teacher_report.pending', _external=True),
        hod_name=dict(user).get('name') or 'HOD', generated_at=stamp)
    return Response(pdf, mimetype='application/pdf', headers={
        'Content-Disposition': 'inline; filename=faculty_access_codes.pdf',
        'Cache-Control': 'no-store'})


@bp.route('/pending/access-codes.zip')
@role_required('hod')
def pending_access_codes_zip():
    """The same slips as separate one-page PDFs (one per teacher) in a ZIP, so each
    file can be sent to that teacher alone."""
    import re
    import zipfile
    from datetime import datetime
    from io import BytesIO
    from flask import Response
    from . import reports
    user = current_user()
    stamp = datetime.now(services._local_tz()).strftime('%d %b %Y, %I:%M %p')
    link = url_for('teacher_report.pending', _external=True)
    hod = dict(user).get('name') or 'HOD'
    buffer, used = BytesIO(), set()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        for t in _access_code_teachers(user):
            base = re.sub(r'[^A-Za-z0-9_-]+', '_', f"{t['emp_code']}_{t['name'] or ''}").strip('_')
            name, n = base, 1
            while name in used:
                n += 1
                name = f'{base}_{n}'
            used.add(name)
            z.writestr(f'{name}.pdf', reports.build_access_code_pdf(
                [t], link, hod_name=hod, generated_at=stamp))
    return Response(buffer.getvalue(), mimetype='application/zip', headers={
        'Content-Disposition': 'attachment; filename=faculty_access_codes.zip',
        'Cache-Control': 'no-store'})


def _hod_results_filters(request_args, tab):
    return {
        'year_id': request_args.get('year_id') or '',
        'semester_id': request_args.get('semester_id') or '',
        'branch_id': request_args.get('branch_id') or '',
        'section': (request_args.get('section') or '').strip(),
        'subject': (request_args.get('subject') or '').strip(),
        'faculty': (request_args.get('faculty') or '').strip(),
        'category': tab,
    }


def _hod_results_rows(user, tab, filters):
    """Return enriched form rows for one category within HOD scope (shared by UI + PDF)."""
    from . import scoring
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    forms_list = []
    if not branch_ids:
        return forms_list, branches, [], []
    ph = ','.join('?' * len(branch_ids))
    args = list(branch_ids)
    where = [
        f'f.branch_id IN ({ph})',
        'f.is_deleted=0',
        "f.status IN ('open','closed','archived')",
        'f.category = ?',
        'NOT ' + lifecycle.archived_form_clause('f'),
    ]
    args.append(tab)
    phase_sql, phase_args = hod_release.phase_predicate('f', branch_ids)
    where.append(phase_sql)
    args.extend(phase_args)
    if filters.get('year_id'):
        where.append('f.academic_year_id = ?')
        args.append(int(filters['year_id']))
    if filters.get('semester_id'):
        where.append('f.semester_id = ?')
        args.append(int(filters['semester_id']))
    if filters.get('branch_id'):
        bid = int(filters['branch_id'])
        if bid in branch_ids:
            where.append('f.branch_id = ?')
            args.append(bid)
    if filters.get('subject'):
        where.append('(f.subject_code LIKE ? OR f.subject_name LIKE ? OR f.snapshot_subject_code LIKE ?)')
        like = f"%{filters['subject']}%"
        args.extend([like, like, like])
    if filters.get('section'):
        where.append(
            'f.timetable_id IN (SELECT id FROM timetables WHERE code LIKE ? OR name LIKE ?)')
        like = f"%{filters['section']}%"
        args.extend([like, like])
    if filters.get('faculty'):
        where.append(
            """(f.snapshot_teacher LIKE ? OR EXISTS (
                  SELECT 1 FROM users u WHERE u.id IN (
                    SELECT teacher_user_id FROM class_sessions WHERE id=f.session_id
                    UNION
                    SELECT second_teacher_user_id FROM second_faculty_assignments
                     WHERE id=f.second_faculty_assignment_id)
                  AND (u.name LIKE ? OR u.emp_code LIKE ?)))""")
        like = f"%{filters['faculty']}%"
        args.extend([like, like, like])

    forms_list = [dict(r) for r in db.query(
        f"""SELECT f.id, f.title, f.status, f.category, f.session_id,
                   f.second_faculty_assignment_id, f.subject_code, f.subject_name,
                   f.snapshot_subject_code, f.snapshot_teacher, f.snapshot_branch,
                   f.timetable_id, f.branch_id, f.academic_year_id, f.semester_id,
                   (SELECT COUNT(*) FROM submissions s WHERE s.form_id=f.id) AS responses,
                   COALESCE(rp.is_published, 0) AS is_published,
                   rp.published_at AS results_published_at
            FROM feedback_forms f
            LEFT JOIN result_publications rp
                   ON rp.form_id=f.id AND rp.session_id=f.session_id
            WHERE {' AND '.join(where)}
            ORDER BY f.published_at DESC, f.id DESC""",
        tuple(args))]

    fids = [f['id'] for f in forms_list]
    elig_map = services.eligible_counts_for_forms(fids) if fids else {}
    for f in forms_list:
        eligible = int(elig_map.get(f['id'], 0) or 0)
        submitted = int(f['responses'] or 0)
        f['eligible'] = eligible
        f['submitted'] = submitted
        f['pending'] = max(0, eligible - submitted)
        f['completion_pct'] = (
            round(100.0 * submitted / eligible, 2) if eligible > 0 else 0.0)
        marks = scoring.form_marks(f['id'], eligible)
        f['obtained'] = marks.get('obtained', 0)
        f['maximum'] = marks.get('maximum', 0)
        f['answer_count'] = marks.get('answer_count', 0)
        f['students_count'] = marks.get('students', submitted)
        f['rating_breakdown'] = marks.get('rating_breakdown') or []
        f['question_stats'] = services.question_stats(f['id'])
        sess = services.session(f['session_id']) if f.get('session_id') else None
        sess = dict(sess) if sess else {}
        f['section_code'] = sess.get('timetable') or ''
        room_row = None
        if f.get('session_id'):
            room_row = db.query(
                'SELECT room FROM teacher_subject_settings WHERE session_id=?',
                (f['session_id'],), one=True)
        f['room'] = (dict(room_row).get('room') if room_row else None)
        f['faculty_name'] = f.get('snapshot_teacher') or ''
        f['faculty_emp'] = ''
        if tab == 'second' and f.get('second_faculty_assignment_id'):
            sfa = db.query(
                """SELECT sfa.second_emp_code, u.name FROM second_faculty_assignments sfa
                   LEFT JOIN users u ON u.id=sfa.second_teacher_user_id
                   WHERE sfa.id=?""",
                (f['second_faculty_assignment_id'],), one=True)
            if sfa:
                sfa = dict(sfa)
                f['faculty_emp'] = sfa.get('second_emp_code') or ''
                f['faculty_name'] = sfa.get('name') or f['faculty_name']
        elif sess:
            f['faculty_emp'] = sess.get('teacher_emp') or ''
            f['faculty_name'] = sess.get('teacher_name') or f['faculty_name']
        f['subject_display'] = (
            f.get('subject_name') or f.get('snapshot_subject_code') or f.get('subject_code') or '')
        f['subject_code_display'] = f.get('subject_code') or f.get('snapshot_subject_code') or ''

    years = db.query('SELECT id, name FROM academic_years ORDER BY name DESC')
    semesters = _semesters_with_data(branch_ids)
    return forms_list, branches, years, semesters


@bp.route('/results')
@role_required('hod')
def results():
    """HOD results with independent Main / Second / Lab tabs and scoring stats."""
    user = current_user()
    tab = (request.args.get('tab') or 'main').strip().lower()
    if tab not in ('main', 'second', 'lab'):
        tab = 'main'
    filters = _hod_results_filters(request.args, tab)
    forms_list, branches, years, semesters = _hod_results_rows(user, tab, filters)
    # The Department selector on the overview replaces the old Branch box: show which
    # department is applied (checked against this HOD's own departments).
    picked = next((b for b in branches if str(b['id']) == str(filters.get('branch_id'))), None)
    filters['branch_id'] = str(picked['id']) if picked else ''
    return render_template(
        'hod_results.html',
        branch_label=(picked['code'] if picked else ''),
        forms=forms_list,
        tab=tab,
        filters=filters,
        branches=branches,
        years=years,
        semesters=semesters,
    )


@bp.route('/results/<int:fid>/detail')
@role_required('hod')
def result_detail(fid):
    """Per-form question stats and anonymous text answers (HOD scope)."""
    from . import scoring
    form = _hod_form_or_403(fid)
    if not hod_release.is_phase_released(
            form['branch_id'], form['phase'], _form_semester_number(form)):
        abort(403)
    elig = services.eligible_counts_for_forms([fid]).get(fid, 0)
    marks = scoring.form_marks(fid, elig)
    scores = scoring.compute_form_scores(fid)
    qstats = services.question_stats(fid)
    return render_template(
        'hod_result_detail.html',
        form=form,
        marks=marks,
        scores=scores,
        question_stats=qstats,
        eligible=elig,
        completion_pct=(round(100.0 * marks['students'] / elig, 2) if elig else 0.0),
    )


@bp.route('/results/<category>.pdf')
@role_required('hod')
def results_category_pdf(category):
    """Download a PDF report for one category (main / second / lab) within HOD scope."""
    from flask import Response

    category = (category or '').strip().lower()
    if category not in ('main', 'second', 'lab'):
        abort(404)
    from werkzeug.exceptions import HTTPException
    from . import teacher_report
    user = current_user()
    filters = _hod_results_filters(request.args, category)
    rows, _branches, _years, _sems = _hod_results_rows(user, category, filters)

    # Same layout as the "View result" popup / teacher report: logo, the bordered
    # Faculty / Subject / Branch-Sem-Section / Feedback table, then the rating grid.
    # One page per form (one teacher x one subject x one section), in on-screen order.
    reports_list = []
    for f in rows:
        try:
            rep = _result_report(f['id'])
        except HTTPException:
            continue                         # form without scoreable data: nothing to print
        if rep['entries']:
            reports_list.append({'name': rep['teacher_name'], 'emp_code': rep['emp_code'],
                                 'entries': rep['entries']})
    data = teacher_report.build_pdf(reports_list)
    audit('hod.results.pdf', 'feedback_forms', 0,
          f'{category} results PDF: {len(reports_list)} form(s)')
    return Response(data, mimetype='application/pdf', headers={
        'Content-Disposition': f'attachment; filename={category}_feedback_results.pdf',
        'Content-Length': str(len(data)),
        'Cache-Control': 'no-store',
    })


def _report_teachers(user):
    """Teachers with a closed form in this HOD's departments, each with an access
    code limited to those departments."""
    from . import teacher_report
    branch_ids = [b['id'] for b in _hod_branches(user)]
    phase_releases = hod_release.released_phase_map()
    teachers = teacher_report.teachers_with_reports(
        branch_ids, phase_releases, exclude_archived=True)
    for t in teachers:
        t['branch_ids'] = branch_ids
        t['phase_releases'] = phase_releases
        t['access_code'] = (
            teacher_report.teacher_code(t['id'], t['emp_code'], branch_ids)
            if t['emp_code'] else None)
    return teachers


def _report_types():
    """Feedback types ticked in the filter, in Main / Second / Lab order.
    Returns (types, error): no ``types`` at all means every type (plain links keep
    working); the filter form always sends ``filtered=1``, so ticking nothing is an error."""
    from . import teacher_report
    picked = {(v or '').strip().lower() for v in request.args.getlist('types')}
    types = [k for k in teacher_report.CATEGORY_KEYS if k in picked]
    if request.args.get('filtered') == '1' and not types:
        return None, 'Tick at least one of Theory, Second or Lab before downloading.'
    return (types or list(teacher_report.CATEGORY_KEYS)), None


def _types_label(types):
    from . import teacher_report
    phases, _err = teacher_report.request_phases(request.args)
    # _filtered_reports() has already worked out which semesters apply to this request.
    semesters = g.get('_report_semesters')
    codes = ''.join('_' + c for c in g.get('_report_branch_codes') or ())
    return (('all' if len(types) == 3 else '_'.join(types))
            + teacher_report.phases_label(phases) + teacher_report.semesters_label(semesters)
            + codes)


def _report_for(teacher, categories=None, phases=None, semesters=None, branches=None):
    from . import teacher_report
    branch_ids = ([b for b in teacher['branch_ids'] if b in branches]
                  if branches else teacher['branch_ids'])
    return {'name': teacher['name'], 'emp_code': teacher['emp_code'] or '—',
            'entries': teacher_report.report_entries(
                teacher['id'], branch_ids, categories, phases,
                teacher['phase_releases'], exclude_archived=True, semesters=semesters)}


def _report_branch_options(user, teachers):
    """This HOD's departments that have a closed form in the reports, for the
    Department filter.  Only worth showing when the HOD handles more than one."""
    with_forms = {b for t in teachers for b in t['branches']}
    return [b for b in _hod_branches(user) if b['id'] in with_forms]


def _report_semester_options(teachers):
    """Semester numbers that have a closed form among these teachers' reports."""
    return sorted({n for t in teachers for n in t['semesters']})


@bp.route('/teacher-reports')
@role_required('hod')
def teacher_reports():
    from flask import make_response
    from . import teacher_report
    user = current_user()
    working = hod_working_department_id(user)
    departments = _hod_branches(user)
    mine = {b['id'] for b in departments}
    teachers = _report_teachers(user)
    branch_options = _report_branch_options(user, teachers)
    response = make_response(render_template(
        'hod_teacher_reports.html', teachers=teachers, embed=request.args.get('embed') == '1',
        working_branch=next((b for b in departments if b['id'] == working), None),
        semester_options=_report_semester_options(teachers),
        branch_options=branch_options if len(branch_options) > 1 else [],
        public_url=url_for('teacher_report.download', _external=True),
        download_open=bool(mine & teacher_report.enabled_branch_ids()),
        public_pages_enabled=teacher_report.PUBLIC_PAGES_ENABLED))
    response.headers['Cache-Control'] = 'no-store'
    if request.args.get('embed') == '1':
        # Only this page, only from our own site (the Overview card); the site default is DENY.
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    return response


@bp.route('/teacher-reports/access', methods=['POST'])
@role_required('hod')
def teacher_reports_access():
    """HOD switch: allow / stop teachers downloading their own report at the public link.
    Off stops the link for every teacher of the HOD's department(s)."""
    from . import teacher_report
    user = current_user()
    branch_ids = [b['id'] for b in _hod_branches(user)]
    allow = (request.form.get('enabled') or '') == '1'
    teacher_report.set_download_enabled(branch_ids, allow, user['id'])
    audit('hod.teacher_report.access', 'branches', None,
          'Public teacher-report link ' + ('enabled' if allow else 'disabled'))
    flash('Teachers can now download their reports at the public link.' if allow
          else 'The public link is switched off. Teachers can no longer download their reports.',
          'success')
    return redirect(url_for('hod.teacher_reports'))


@bp.route('/pending/access', methods=['POST'])
@role_required('hod')
def pending_access():
    """HOD switch for the public pending-students link only."""
    from . import teacher_report
    user = current_user()
    branch_ids = [b['id'] for b in _hod_branches(user)]
    allow = (request.form.get('enabled') or '') == '1'
    teacher_report.set_pending_enabled(branch_ids, allow, user['id'])
    audit('hod.teacher_pending.access', 'branches', None,
          'Public pending-students link ' + ('enabled' if allow else 'disabled'))
    flash('Teachers can now see their pending students at the public link.' if allow
          else 'The pending students link is switched off.', 'success')
    return redirect(url_for('hod.dashboard') + '#pending')


@bp.route('/teacher-reports/<int:teacher_id>.pdf')
@role_required('hod')
def teacher_report_pdf(teacher_id):
    from . import teacher_report
    teacher = next((t for t in _report_teachers(current_user())
                    if t['id'] == teacher_id), None)
    if not teacher:
        abort(404)
    data = teacher_report.build_pdf([_report_for(teacher)])
    audit('hod.teacher_report.download', 'users', teacher_id, 'HOD downloaded teacher report')
    return teacher_report.pdf_response(data, teacher['emp_code'] or str(teacher_id))


@bp.route('/teacher-reports/<int:teacher_id>/average.pdf')
@role_required('hod')
def teacher_report_average(teacher_id):
    """Overall average summary: ``?view=1`` shows it in the browser, else it downloads."""
    from . import teacher_report
    teacher = next((t for t in _report_teachers(current_user())
                    if t['id'] == teacher_id), None)
    if not teacher:
        abort(404)
    data = teacher_report.build_average_pdf(_report_for(teacher))
    view = request.args.get('view') == '1'
    audit('hod.teacher_report.average', 'users', teacher_id,
          f"HOD {'viewed' if view else 'downloaded'} teacher average summary")
    response = teacher_report.pdf_response(data, f"average_{teacher['emp_code'] or teacher_id}")
    if view:
        response.headers['Content-Disposition'] = response.headers[
            'Content-Disposition'].replace('attachment', 'inline', 1)
    return response


def _filtered_reports():
    """(reports, types, redirect) for the three "all teachers" downloads: only the
    ticked feedback types, and only teachers who have at least one such form."""
    from . import teacher_report
    types, error = _report_types()
    phases, phase_error = teacher_report.request_phases(request.args)
    teachers = _report_teachers(current_user())
    semesters, semester_error = teacher_report.request_semesters(
        request.args, _report_semester_options(teachers))
    g._report_semesters = semesters
    options = _report_branch_options(current_user(), teachers)
    branches, branch_error = teacher_report.request_branches(
        request.args, [b['id'] for b in options])
    g._report_branch_codes = [b['code'] for b in options if branches and b['id'] in branches]
    if error or phase_error or semester_error or branch_error:
        flash(error or phase_error or semester_error or branch_error, 'error')
        return None, None, redirect(url_for('hod.teacher_reports'))
    reports = [r for r in (_report_for(t, types, phases, semesters, branches) for t in teachers)
               if r['entries']]
    if not reports:
        names = ', '.join(t.title() for t in types)
        where = (' for ' + ' / '.join(teacher_report.PHASE_NAMES[k] for k in phases)
                 if phases else '')
        if semesters:
            where += ' in Semester ' + ' / '.join(str(n) for n in semesters)
        if branches:
            where += ' in ' + ' / '.join(g._report_branch_codes)
        flash(f'No closed {names} feedback forms{where} to download.', 'error')
        return None, None, redirect(url_for('hod.teacher_reports'))
    return reports, types, None


@bp.route('/teacher-reports/all-averages.pdf')
@role_required('hod')
def teacher_report_averages_all():
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    data = teacher_report.build_average_pdf(*reports)
    audit('hod.teacher_report.average_all', 'users', None,
          f'HOD downloaded average summaries of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'all_teachers_average_{_types_label(types)}')


@bp.route('/teacher-reports/all-with-average.pdf')
@role_required('hod')
def teacher_reports_all_with_average():
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    data = teacher_report.build_pdf(reports, with_average=True)
    audit('hod.teacher_report.download_all_with_average', 'users', None,
          f'HOD downloaded reports with averages of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'all_teachers_with_average_{_types_label(types)}')


@bp.route('/teacher-reports/all.pdf')
@role_required('hod')
def teacher_reports_all():
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    data = teacher_report.build_pdf(reports)
    audit('hod.teacher_report.download_all', 'users', None,
          f'HOD downloaded reports of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'all_teachers_{_types_label(types)}')


@bp.route('/teacher-reports/all.xlsx')
@role_required('hod')
def teacher_reports_all_xlsx():
    from . import teacher_report_excel
    reports, types, back = _filtered_reports()
    if back:
        return back
    audit('hod.teacher_report.download_all_xlsx', 'users', None,
          f'HOD downloaded Excel reports of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report_excel.xlsx_response(
        teacher_report_excel.build_reports_xlsx(reports),
        f'all_teachers_{_types_label(types)}')


@bp.route('/teacher-reports/all-averages.xlsx')
@role_required('hod')
def teacher_report_averages_all_xlsx():
    from . import teacher_report_excel
    reports, types, back = _filtered_reports()
    if back:
        return back
    audit('hod.teacher_report.average_all_xlsx', 'users', None,
          f'HOD downloaded Excel average summaries of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report_excel.xlsx_response(
        teacher_report_excel.build_average_xlsx(*reports),
        f'all_teachers_average_{_types_label(types)}')


@bp.route('/teacher-reports/all-with-average.xlsx')
@role_required('hod')
def teacher_reports_all_with_average_xlsx():
    from . import teacher_report_excel
    reports, types, back = _filtered_reports()
    if back:
        return back
    audit('hod.teacher_report.download_all_with_average_xlsx', 'users', None,
          f'HOD downloaded Excel reports with averages of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report_excel.xlsx_response(
        teacher_report_excel.build_reports_xlsx(reports, with_average=True),
        f'all_teachers_with_average_{_types_label(types)}')


@bp.route('/teacher-reports/all-comments.pdf')
@role_required('hod')
def teacher_reports_all_comments():
    """Written comments only, every teacher of the department, ticked types only."""
    from . import teacher_report
    reports, types, back = _filtered_reports()
    if back:
        return back
    reports = [r for r in reports if any(e['comments'] for e in r['entries'])]
    if not reports:
        names = ', '.join(t.title() for t in types)
        flash(f'No written comments in the closed {names} feedback forms.', 'error')
        return redirect(url_for('hod.teacher_reports'))
    from . import management_suggestions
    data = management_suggestions.build_from_reports(reports)
    audit('hod.teacher_report.comments_all', 'users', None,
          f'HOD downloaded comments of {len(reports)} teacher(s) [{_types_label(types)}]')
    return teacher_report.pdf_response(data, f'suggestions_to_management_{_types_label(types)}')


def _suggestions_branches():
    """(branches, types, error_response) for the Suggestions-to-Management Excel."""
    from . import management_suggestions
    reports, types, back = _filtered_reports()
    if back:
        return None, None, back
    reports = [r for r in reports if any(e['comments'] for e in r['entries'])]
    if not reports:
        names = ', '.join(t.title() for t in types)
        flash(f'No written comments in the closed {names} feedback forms.', 'error')
        return None, None, redirect(url_for('hod.teacher_reports'))
    return management_suggestions.branches_from_reports(reports), types, None


@bp.route('/teacher-reports/suggestions-preview')
@role_required('hod')
def teacher_reports_suggestions_preview():
    """JSON for the column-picker dialog: the same rows the Excel will hold."""
    from . import management_suggestions
    branches, _types, back = _suggestions_branches()
    if back:
        return jsonify({'error': 'No written comments for the ticked feedback types.'}), 404
    cols = management_suggestions.pick_columns(request.args.get('cols'))
    return jsonify(management_suggestions.preview_data(branches, cols))


@bp.route('/teacher-reports/suggestions.xlsx')
@role_required('hod')
def teacher_reports_suggestions_xlsx():
    """Suggestions to Management as Excel: ticked columns, one sheet per branch."""
    from . import management_suggestions
    branches, types, back = _suggestions_branches()
    if back:
        return back
    cols = management_suggestions.pick_columns(request.args.get('cols'))
    audit('hod.teacher_report.suggestions_xlsx', 'users', None,
          f'HOD downloaded Suggestions to Management Excel [{_types_label(types)}]')
    return management_suggestions.xlsx_response(
        management_suggestions.build_xlsx(branches, cols),
        f'suggestions_to_management_{_types_label(types)}')


@bp.route('/results/<int:fid>/publish', methods=['POST'])
@role_required('hod')
def result_publish(fid):
    user = current_user()
    form = _hod_form_or_403(fid)
    if form['status'] == 'draft':
        flash('Publish the form before publishing its results.', 'error')
    elif form['status'] == 'open':
        flash('Close the form before publishing its results.', 'error')
    elif services.publish_results(fid, user['id']):
        audit('hod.results.publish', 'feedback_forms', fid, 'HOD published results to teacher')
        flash('Results published to the teacher.', 'success')
    else:
        flash('This form has no class session linked, so results cannot be published.', 'error')
    return redirect(url_for('hod.results'))


@bp.route('/results/<int:fid>/unpublish', methods=['POST'])
@role_required('hod')
def result_unpublish(fid):
    user = current_user()
    _hod_form_or_403(fid)
    services.unpublish_results(fid, user['id'])
    audit('hod.results.unpublish', 'feedback_forms', fid, 'HOD unpublished results')
    flash('Results unpublished. The teacher can no longer see them.', 'success')
    return redirect(url_for('hod.results'))


@bp.route('/results/publish-selected', methods=['POST'])
@role_required('hod')
def results_publish_selected():
    user = current_user()
    skip_zero = request.form.get('skip_zero') == '1'
    include_open = request.form.get('include_open') == '1'
    published = skipped = 0
    for raw in request.form.getlist('form_ids'):
        try:
            fid = int(raw)
        except (TypeError, ValueError):
            continue
        form = services.get_form(fid)
        allowed = scoped_branch_ids_or_none(user) or []
        if (not form or form['branch_id'] not in allowed or form['status'] == 'draft'
                or lifecycle.form_is_archived(db.get_db(), fid)):
            skipped += 1
            continue
        if form['status'] == 'open' and not include_open:
            skipped += 1
            continue
        if skip_zero:
            cnt = db.query('SELECT COUNT(*) c FROM submissions WHERE form_id=?',
                           (fid,), one=True)['c']
            if cnt == 0:
                skipped += 1
                continue
        if services.publish_results(fid, user['id']):
            audit('hod.results.publish', 'feedback_forms', fid,
                  'HOD published results to teacher')
            published += 1
        else:
            skipped += 1
    flash(f'Published {published} result(s). Skipped {skipped}.', 'success')
    return redirect(url_for('hod.results'))

# --------------------------------------------------------------------------- #
# My Actions: improvement actions between this HOD and the Dean
#
#   "Assigned to me by Dean"  owner_user_id = me and raised_by_role is NULL/'dean'
#   "Raised by me for Dean"   created_by = me and raised_by_role = 'hod'
#
# The existing statuses are reused: planned = Open, in_progress, completed.
# 'completed' with closed_at NULL is "Resolved, awaiting confirmation"; only the Dean
# closes (sets closed_at).  'cancelled' is shown as Closed.
# --------------------------------------------------------------------------- #
_HOD_ACTION_STATUSES = ('planned', 'in_progress', 'completed')
_ACTION_PRIORITIES = ('low', 'medium', 'high', 'critical')
_ACTION_STAGES = ('open', 'in_progress', 'resolved', 'closed')
_ACTION_STAGE_LABELS = {'open': 'Open', 'in_progress': 'In progress',
                        'resolved': 'Resolved', 'closed': 'Closed'}
_ACTION_TABS = ('assigned', 'raised')
_REPLY_MAX = 2000
_GENERIC_NOTES = ('Started working', 'Marked as resolved', 'Status changed',
                  'Raised for the Dean', 'Unassigned from HOD')


def _utc_now():
    from datetime import datetime
    return datetime.utcnow().isoformat(timespec='seconds')


def _action_stage(a):
    """open / in_progress / resolved (awaiting the Dean) / closed."""
    st = a['status']
    if st == 'cancelled':
        return 'closed'
    if st == 'completed':
        return 'closed' if a['closed_at'] else 'resolved'
    return 'in_progress' if st == 'in_progress' else 'open'


def _action_direction(a, user):
    """'assigned' / 'raised' when this HOD is a party to the action, else None."""
    role = a['raised_by_role'] or 'dean'
    if role == 'dean' and a['owner_user_id'] == user['id']:
        return 'assigned'
    if role == 'hod' and a['created_by'] == user['id']:
        return 'raised'
    return None


def _initials(name):
    words = [w for w in str(name or '').replace('(', ' ').replace(')', ' ').split() if w]
    return ''.join(w[0] for w in words[:2]).upper() or '?'


def _fmt_action_date(value):
    from datetime import date
    try:
        return date.fromisoformat(str(value)[:10]).strftime('%d %b %Y')
    except ValueError:
        return str(value or '')


def _thread_entries(log_rows, me_id):
    """Discussion messages and activity lines of one action, oldest first.

    Rows written before migration 29 have no ``kind``: a 'HOD reply: ' note is a
    message, anything else is an activity line.
    """
    out = []
    for l in log_rows:
        note = (l['note'] or '').strip()
        kind = l['kind']
        if note.startswith('HOD reply: '):
            note = note[len('HOD reply: '):]
            kind = kind or 'reply'
        kind = 'reply' if kind == 'reply' else 'status'
        old, new = l['old_status'], l['new_status']
        mine = l['actor_user_id'] == me_id
        name = l['actor_name'] or 'Unknown'
        e = {'kind': kind, 'mine': mine, 'at': l['created_at'], 'note': note,
             'author': name + (' (you)' if mine else ''), 'initials': _initials(name),
             'is_dean': l['actor_role'] == 'dean', 'text': note, 'is_message': kind == 'reply'}
        if kind == 'status':
            who = name + (' (you)' if mine else '')
            if new == 'in_progress' and old in ('planned', None):
                e['text'] = f'{who} started working on this'
            elif new == 'completed' and old != 'completed':
                e['text'] = (f'{who} closed this' if l['actor_role'] == 'dean'
                             else f'{who} marked this as resolved')
            elif new in ('planned', 'in_progress') and old == 'completed':
                e['text'] = f'{who} reopened this'
                e['is_message'] = True      # the other party is waiting on a response
            elif new == 'cancelled' and old != 'cancelled':
                e['text'] = f'{who} cancelled this'
            elif old is None and new == 'planned' and note.startswith('Raised'):
                e['text'] = f'{who} raised this action'
            else:
                e['text'] = note or f'{who} updated this'
            # A typed note on a status change (older rows) stays visible.
            if (note and e['text'] != note and note not in _GENERIC_NOTES
                    and not note.startswith(('Updated by ', 'Created', 'Assigned to '))):
                e['text'] += f' — “{note}”'
        out.append(e)
    return out


def _action_in_department(user, action):
    if hod_working_department_id(user) is None:
        return True
    return action['branch_id'] in scoped_branch_ids_or_none(user)


def _load_my_actions(user):
    """Both tabs' actions for this HOD, decorated for the template."""
    base = """SELECT ia.*, b.code AS branch_code, b.name AS branch_name,
                     cu.name AS creator_name, tu.name AS teacher_name,
                     tu.emp_code AS teacher_emp_code
              FROM improvement_actions ia
              LEFT JOIN department_labels b ON b.id = ia.branch_id
              LEFT JOIN users cu ON cu.id = ia.created_by
              LEFT JOIN users tu ON tu.id = ia.teacher_user_id
              WHERE """
    assigned = db.query(
        base + "ia.owner_user_id=? AND COALESCE(ia.raised_by_role,'dean')='dean'",
        (user['id'],))
    raised = db.query(
        base + "ia.created_by=? AND ia.raised_by_role='hod'", (user['id'],))
    rows = [dict(r, direction='assigned') for r in assigned] + \
           [dict(r, direction='raised') for r in raised]
    rows = [row for row in rows if _action_in_department(user, row)]
    logs = {}
    if rows:
        ph = ','.join('?' * len(rows))
        for l in db.query(
                f"""SELECT l.*, u.name AS actor_name, u.role AS actor_role
                    FROM improvement_action_log l
                    LEFT JOIN users u ON u.id = l.actor_user_id
                    WHERE l.action_id IN ({ph})
                    ORDER BY l.created_at, l.id""", tuple(r['id'] for r in rows)):
            logs.setdefault(l['action_id'], []).append(l)
    from datetime import date
    today = date.today().isoformat()
    for a in rows:
        a['stage'] = _action_stage(a)
        a['stage_label'] = ('Cancelled' if a['status'] == 'cancelled'
                            else _ACTION_STAGE_LABELS[a['stage']])
        a['thread'] = _thread_entries(logs.get(a['id'], []), user['id'])
        last_msg = next((e for e in reversed(a['thread']) if e['is_message']), None)
        if a['stage'] not in ('open', 'in_progress'):
            a['needs_response'] = False
        elif last_msg is None:
            a['needs_response'] = a['created_by'] != user['id']   # only the opening text
        else:
            a['needs_response'] = not last_msg['mine']
        a['overdue'] = bool(a['due_date'] and a['stage'] in ('open', 'in_progress')
                            and str(a['due_date'])[:10] < today)
        a['due_text'] = _fmt_action_date(a['due_date']) if a['due_date'] else None
        a['can_start'] = a['direction'] == 'assigned' and a['stage'] == 'open'
        a['can_resolve'] = a['stage'] in ('open', 'in_progress')
        a['can_reply'] = a['stage'] != 'closed'
    rank = {s: i for i, s in enumerate(_ACTION_STAGES)}
    rows.sort(key=lambda a: (rank[a['stage']], a['due_date'] is None,
                             str(a['due_date'] or ''), -a['id']))
    return rows


@bp.route('/actions')
@role_required('hod')
def my_actions():
    user = current_user()
    rows = _load_my_actions(user)
    tab = request.args.get('tab') if request.args.get('tab') in _ACTION_TABS else 'assigned'
    flt = request.args.get('status')
    flt = flt if flt in _ACTION_STAGES else 'all'
    stats = {
        'waiting': sum(1 for a in rows if a['needs_response']),
        'active': sum(1 for a in rows if a['stage'] in ('open', 'in_progress')),
        'resolved': sum(1 for a in rows if a['stage'] == 'resolved'),
        'closed': sum(1 for a in rows if a['stage'] == 'closed'),
    }
    tab_counts = {t: sum(1 for a in rows if a['direction'] == t) for t in _ACTION_TABS}
    in_tab = [a for a in rows if a['direction'] == tab]
    chips = [('all', 'All', len(in_tab))] + [
        (s, _ACTION_STAGE_LABELS[s], sum(1 for a in in_tab if a['stage'] == s))
        for s in _ACTION_STAGES]
    shown = [a for a in in_tab if flt == 'all' or a['stage'] == flt]
    return render_template('hod_actions.html', user=user, rows=shown, stats=stats,
                           tab=tab, flt=flt, tab_counts=tab_counts, chips=chips)


def _int_or_none(value):
    value = (value or '').strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        abort(400)


def _scope_teachers(branch_ids):
    """{teacher_id: {name, emp_code, branches}} for teachers in the HOD's departments."""
    out = {}
    if not branch_ids:
        return out
    ph = ','.join('?' * len(branch_ids))
    for r in db.query(
            f"""SELECT DISTINCT u.id, u.name, u.emp_code, t.branch_id
                FROM class_sessions cs
                JOIN timetables t ON t.id = cs.timetable_id
                JOIN users u ON u.id = cs.teacher_user_id
                WHERE t.branch_id IN ({ph}) AND t.is_deleted=0 AND cs.is_deleted=0
                  AND u.is_active=1 AND u.role='teacher'
                ORDER BY u.name""", tuple(branch_ids)):
        t = out.setdefault(r['id'], {'id': r['id'], 'name': r['name'],
                                     'emp_code': r['emp_code'], 'branches': []})
        t['branches'].append(r['branch_id'])
    return out


_SCOPE_FORM_SQL = """SELECT ff.id, ff.title, ff.status, ff.branch_id,
           ff.snapshot_subject_code AS subject_code,
           CASE WHEN ff.category='second' THEN sfa.second_teacher_user_id
                ELSE cs.teacher_user_id END AS teacher_user_id
    FROM feedback_forms ff
    LEFT JOIN class_sessions cs ON cs.id = ff.session_id
    LEFT JOIN second_faculty_assignments sfa
           ON sfa.id = ff.second_faculty_assignment_id AND ff.category='second'
    WHERE ff.is_deleted=0 AND ff.branch_id IN ({ph})"""


def _scope_forms(branch_ids, form_id=None):
    if not branch_ids:
        return []
    sql = _SCOPE_FORM_SQL.format(ph=','.join('?' * len(branch_ids)))
    args = list(branch_ids)
    if form_id is not None:
        sql += ' AND ff.id=?'
        args.append(form_id)
    else:
        sql += ' ORDER BY ff.created_at DESC, ff.id DESC LIMIT 300'
    return db.query(sql, tuple(args))


@bp.route('/actions/new', methods=['GET', 'POST'])
@role_required('hod')
def my_action_new():
    """HOD raises an improvement action for the Dean (teacher/form optional, own dept only)."""
    from datetime import date
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    if not branch_ids:
        abort(403)
    teachers = _scope_teachers(branch_ids)
    values = {'priority': 'medium'}
    if request.method == 'POST':
        f = request.form
        values = {k: (f.get(k) or '').strip() for k in
                  ('title', 'description', 'teacher_id', 'form_id', 'priority',
                   'due_date', 'branch_id')}
        teacher_id = _int_or_none(values['teacher_id'])
        form_id = _int_or_none(values['form_id'])
        posted_branch = _int_or_none(values['branch_id'])
        # Never trust a posted id: everything is re-resolved inside this HOD's departments.
        if teacher_id is not None and teacher_id not in teachers:
            abort(403)
        if posted_branch is not None and posted_branch not in branch_ids:
            abort(403)
        form_row = None
        if form_id is not None:
            found = _scope_forms(branch_ids, form_id)
            if not found:
                abort(403)
            form_row = found[0]
        error = None
        title = values['title'][:200]
        due = values['due_date'] or None
        if not title:
            error = 'Title is required.'
        elif values['priority'] not in _ACTION_PRIORITIES:
            error = 'Choose a valid priority.'
        elif due:
            try:
                date.fromisoformat(due)
            except ValueError:
                error = 'Enter a valid due date.'
        if not error and form_row and teacher_id and form_row['teacher_user_id'] not in (None, teacher_id):
            error = 'That form belongs to a different teacher.'
        branch_id = None
        if not error:
            if form_row:
                branch_id = form_row['branch_id']
            else:
                pool = teachers[teacher_id]['branches'] if teacher_id else branch_ids
                if posted_branch is not None:
                    branch_id = posted_branch if posted_branch in pool else None
                elif len(set(pool)) == 1:
                    branch_id = pool[0]
                if branch_id is None:
                    error = 'Choose the department this action is about.'
        if error:
            flash(error, 'error')
        else:
            now = _utc_now()
            aid = db.insert_id(
                """INSERT INTO improvement_actions
                   (branch_id, title, description, status, priority, owner_user_id,
                    owner_name, due_date, created_by, created_at, updated_at,
                    teacher_user_id, form_id, raised_by_role)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (branch_id, title, values['description'][:2000], 'planned',
                 values['priority'], None, None, due, user['id'], now, now,
                 teacher_id, form_id, 'hod'))
            conn = db.get_db()
            conn.execute(
                """INSERT INTO improvement_action_log
                   (action_id, actor_user_id, note, old_status, new_status, kind)
                   VALUES(?,?,?,?,?,?)""",
                (aid, user['id'], 'Raised for the Dean', None, 'planned', 'status'))
            conn.commit()
            audit('hod.action_raise', 'improvement_actions', aid,
                  f'branch={branch_id} teacher={teacher_id} form={form_id}')
            flash('Action raised. The Dean can see it under Actions.', 'success')
            return redirect(url_for('hod.my_actions', tab='raised'))
    return render_template('hod_action_form.html', user=user, branches=branches,
                           teachers=sorted(teachers.values(), key=lambda t: (t['name'] or '')),
                           forms=_scope_forms(branch_ids), values=values)


def _my_action_or_403(aid, user):
    """The action when this HOD is a party to it; 403 otherwise (never reveals other ids)."""
    a = db.query('SELECT * FROM improvement_actions WHERE id=?', (aid,), one=True)
    a = dict(a) if a else None
    direction = _action_direction(a, user) if a else None
    if direction is None or not _action_in_department(user, a):
        abort(403)
    return a, direction


def _action_text():
    return (request.form.get('reply') or '').strip()[:_REPLY_MAX]


def _log_action(conn, aid, user_id, note, old, new, kind):
    conn.execute(
        """INSERT INTO improvement_action_log
           (action_id, actor_user_id, note, old_status, new_status, kind)
           VALUES(?,?,?,?,?,?)""", (aid, user_id, note, old, new, kind))


def _back(direction):
    return redirect(url_for('hod.my_actions', tab=direction))


@bp.post('/actions/<int:aid>/reply')
@role_required('hod')
def my_action_reply(aid):
    user = current_user()
    a, direction = _my_action_or_403(aid, user)
    text = _action_text()
    if _action_stage(a) == 'closed':
        flash('This action is closed.', 'error')
        return _back(direction)
    if not text:
        flash('Write a reply before sending.', 'error')
        return _back(direction)
    now = _utc_now()
    conn = db.get_db()
    _log_action(conn, aid, user['id'], text, a['status'], a['status'], 'reply')
    if direction == 'assigned':     # keeps the Dean's "HOD replied" view in step
        conn.execute(
            'UPDATE improvement_actions SET hod_reply=?, hod_replied_at=?, updated_at=? WHERE id=?',
            (text, now, now, aid))
    else:
        conn.execute('UPDATE improvement_actions SET updated_at=? WHERE id=?', (now, aid))
    conn.commit()
    audit('hod.action_reply', 'improvement_actions', aid, direction)
    flash('Reply sent.', 'success')
    return _back(direction)


@bp.post('/actions/<int:aid>/start')
@role_required('hod')
def my_action_start(aid):
    """Open -> In progress (only on an action the Dean assigned to this HOD)."""
    user = current_user()
    a, direction = _my_action_or_403(aid, user)
    if direction != 'assigned' or _action_stage(a) != 'open':
        flash('Only an open action assigned to you can be started.', 'error')
        return _back(direction)
    text = _action_text()
    now = _utc_now()
    conn = db.get_db()
    conn.execute(
        'UPDATE improvement_actions SET status=?, updated_at=?, completed_at=NULL WHERE id=?',
        ('in_progress', now, aid))
    _log_action(conn, aid, user['id'], 'Started working', a['status'], 'in_progress', 'status')
    if text:
        _log_action(conn, aid, user['id'], text, 'in_progress', 'in_progress', 'reply')
    conn.commit()
    audit('hod.action_status', 'improvement_actions', aid, f"{a['status']}->in_progress")
    flash('Marked as in progress.', 'success')
    return _back(direction)


@bp.post('/actions/<int:aid>/resolve')
@role_required('hod')
def my_action_resolve(aid):
    """Mark resolved; the other party confirms (the Dean closes)."""
    user = current_user()
    a, direction = _my_action_or_403(aid, user)
    if _action_stage(a) not in ('open', 'in_progress'):
        flash('This action is already resolved or closed.', 'error')
        return _back(direction)
    text = _action_text()
    now = _utc_now()
    conn = db.get_db()
    conn.execute(
        'UPDATE improvement_actions SET status=?, updated_at=?, completed_at=?, closed_at=NULL WHERE id=?',
        ('completed', now, now, aid))
    _log_action(conn, aid, user['id'], 'Marked as resolved', a['status'], 'completed', 'status')
    if text:
        _log_action(conn, aid, user['id'], text, 'completed', 'completed', 'reply')
    conn.commit()
    audit('hod.action_status', 'improvement_actions', aid, f"{a['status']}->completed")
    flash('Marked as resolved. Waiting for the Dean to confirm.', 'success')
    return _back(direction)


# Older bulk-reply / status endpoints (kept working for the Dean-assigned actions).
@bp.route('/actions/reply', methods=['POST'])
@role_required('hod')
def my_actions_reply():
    """Reply to the Dean on one or several actions at once (improvement taken / planned)."""
    from datetime import datetime
    from . import mailer
    from html import escape
    user = current_user()
    reply = (request.form.get('reply') or '').strip()[:3000]
    new_status = request.form.get('status') or ''
    ids = []
    for v in request.form.getlist('action_id'):
        try:
            ids.append(int(v))
        except ValueError:
            pass
    if not ids:
        flash('Tick at least one action to reply to.', 'error')
        return redirect(url_for('hod.my_actions'))
    if not reply:
        flash('Write your reply (what improvement you will make) before sending.', 'error')
        return redirect(url_for('hod.my_actions'))
    now = datetime.utcnow().isoformat(timespec='seconds')
    conn = db.get_db()
    done, by_dean = 0, {}
    for aid in ids:
        a = db.query('SELECT * FROM improvement_actions WHERE id=?', (aid,), one=True)
        if (not a or not _action_in_department(user, a)
                or a['owner_user_id'] != user['id'] or a['status'] == 'cancelled'
                or a['closed_at'] or (a['raised_by_role'] or 'dean') != 'dean'):
            continue
        old = a['status']
        st = new_status if new_status in _HOD_ACTION_STATUSES else (
            'in_progress' if old == 'planned' else old)
        completed_at = now if (st == 'completed' and old != 'completed') else (
            a['completed_at'] if st == 'completed' else None)
        conn.execute(
            """UPDATE improvement_actions SET hod_reply=?, hod_replied_at=?, status=?,
               updated_at=?, completed_at=? WHERE id=?""",
            (reply, now, st, now, completed_at, aid))
        conn.execute(
            """INSERT INTO improvement_action_log
               (action_id, actor_user_id, note, old_status, new_status, kind)
               VALUES(?,?,?,?,?,?)""",
            (aid, user['id'], ('HOD reply: ' + reply)[:500], old, st, 'reply'))
        by_dean.setdefault(a['created_by'], []).append(a['title'])
        done += 1
    conn.commit()
    audit('hod.action_reply', 'improvement_actions', 0, f'{done} action(s)')
    for dean_id, titles in by_dean.items():
        d = db.query('SELECT name, email FROM users WHERE id=?', (dean_id,), one=True) if dean_id else None
        to = ((d['email'] if d else '') or '').strip()
        if not mailer.is_valid_email(to):
            continue
        body = (f"Dear {d['name'] or 'Dean'},\n\n{dict(user).get('name') or 'The HOD'} replied on "
                f"{len(titles)} action(s):\n" + '\n'.join(f'  - {t}' for t in titles) +
                f"\n\nReply:\n{reply}\n\nOpen: {url_for('dean.actions', _external=True)}")
        try:
            mailer.send_email(to, 'HOD reply on feedback review', body,
                              mailer.notice_html('HOD reply on feedback review', body))
        except Exception:
            pass
    flash(f'Reply sent to the Dean on {done} action(s).' if done else
          'No matching actions were updated.', 'success' if done else 'error')
    return redirect(url_for('hod.my_actions'))


@bp.route('/actions/<int:aid>/status', methods=['POST'])
@role_required('hod')
def my_action_status(aid):
    from datetime import datetime
    user = current_user()
    action = db.query('SELECT * FROM improvement_actions WHERE id=?', (aid,), one=True)
    # A HOD can only touch actions the Dean assigned to them.
    if (not action or not _action_in_department(user, action)
            or action['owner_user_id'] != user['id']
            or (action['raised_by_role'] or 'dean') != 'dean'):
        abort(403)
    new_status = request.form.get('status') or ''
    if (new_status not in _HOD_ACTION_STATUSES or action['status'] == 'cancelled'
            or action['closed_at']):
        flash('That status change is not allowed.', 'error')
        return redirect(url_for('hod.my_actions'))
    old_status = action['status']
    note = (request.form.get('note') or '').strip()[:500]
    if new_status == old_status and not note:
        return redirect(url_for('hod.my_actions'))
    now = datetime.utcnow().isoformat(timespec='seconds')
    completed_at = action['completed_at']
    if new_status == 'completed' and old_status != 'completed':
        completed_at = now
    elif new_status != 'completed':
        completed_at = None
    conn = db.get_db()
    conn.execute(
        'UPDATE improvement_actions SET status=?, updated_at=?, completed_at=? WHERE id=?',
        (new_status, now, completed_at, aid))
    conn.execute(
        """INSERT INTO improvement_action_log
           (action_id, actor_user_id, note, old_status, new_status, kind)
           VALUES(?,?,?,?,?,?)""",
        (aid, user['id'], note or f'Updated by {user["name"]} (HOD)', old_status, new_status,
         'status'))
    conn.commit()
    audit('hod.action_status', 'improvement_actions', aid, f'{old_status}->{new_status}')
    flash('Action updated. The Dean can see your update.', 'success')
    return redirect(url_for('hod.my_actions'))


@bp.route('/second-faculty')
@role_required('hod')
def second_faculty():
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    rows = []
    summary = {'confirmed': 0, 'unresolved': 0, 'conflict': 0, 'rejected': 0}
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        rows = db.query(
            f"""SELECT sfa.*, b.code AS branch_code, b.name AS branch_name
                FROM second_faculty_assignments sfa
                LEFT JOIN department_labels b ON b.id=sfa.branch_id
                WHERE sfa.branch_id IN ({ph})
                ORDER BY sfa.status, sfa.subject_code
                LIMIT 500""",
            tuple(branch_ids))
        for st in summary:
            summary[st] = db.query(
                f"""SELECT COUNT(*) c FROM second_faculty_assignments
                    WHERE branch_id IN ({ph}) AND status=?""",
                tuple(branch_ids) + (st,), one=True)['c']
    return render_template('hod_second_faculty.html', rows=rows, summary=summary,
                           branches=branches)


# --------------------------------------------------------------------------- #
# HOD edits their own name and e-mail (Profile page pop-up)
# --------------------------------------------------------------------------- #
CHANGE_OLD = 'change_email_old'   # code sent to the e-mail the HOD has now
CHANGE_NEW = 'change_email_new'   # code sent to the new e-mail


def _drop_email_change(user_id):
    from . import verification
    verification.discard(user_id, CHANGE_OLD)
    verification.discard(user_id, CHANGE_NEW)


@bp.route('/profile/details', methods=['POST'])
@role_required('hod')
def profile_details():
    """Save the name now.  A new e-mail needs a code from the current address AND a code
    from the new address; nothing is asked when the e-mail is not being changed."""
    import re
    from . import mailer, verification
    user = current_user()
    back = url_for('photos.profile')
    name = (request.form.get('full_name') or '').strip()
    email = (request.form.get('official_email') or '').strip().lower()
    if not name:
        flash('Enter your name. Nothing was changed.', 'error')
        return redirect(back)
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        flash('Enter a valid email. Nothing was changed.', 'error')
        return redirect(back)
    current_email = (user['email'] or '').strip().lower()
    changed = email != current_email
    if changed and db.query('SELECT 1 FROM users WHERE id<>? AND LOWER(TRIM(email))=?',
                            (user['id'], email), one=True):
        flash('Another account already uses that email. Nothing was changed.', 'error')
        return redirect(back)
    if name != (user['name'] or ''):
        db.execute('UPDATE users SET name=? WHERE id=?', (name, user['id']))
        audit('hod.name_changed', 'users', user['id'], 'Edited by HOD')
    if not changed:
        _drop_email_change(user['id'])
        flash('Your details were saved.', 'success')
        return redirect(back)
    try:
        sends = []
        if current_email:
            sends.append((current_email, verification.issue(user['id'], CHANGE_OLD, current_email),
                          CHANGE_OLD))
        else:
            verification.discard(user['id'], CHANGE_OLD)
        sends.append((email, verification.issue(user['id'], CHANGE_NEW, email), CHANGE_NEW))
        for to, code, purpose in sends:
            subject, body, html = mailer.code_email(code, purpose, 10)
            mailer.send_email(to, subject, body, html)
        flash('Name saved. We sent a code to your current email and another to the new one. '
              'Enter both to switch.' if current_email else
              f'Name saved. We sent a code to {email}. Enter it to switch.', 'success')
    except verification.Cooldown as cd:
        _drop_email_change(user['id'])
        flash(f'Name saved. Please wait {cd.seconds}s before asking for new codes.', 'error')
    except Exception:
        _drop_email_change(user['id'])
        flash('Name saved, but the codes could not be sent. Try again later.', 'error')
    return redirect(back)


@bp.route('/profile/email/verify', methods=['POST'])
@role_required('hod')
def profile_email_verify():
    from . import verification
    user = current_user()
    need_old = verification.pending(user['id'], CHANGE_OLD) is not None
    new_email = verification.check(user['id'], CHANGE_NEW,
                                   request.form.get('code_new') or '', consume=False)
    old_ok = True
    if need_old:
        old_ok = bool(verification.check(user['id'], CHANGE_OLD,
                                         request.form.get('code_old') or '', consume=False))
    if not new_email or not old_ok:
        flash('One of the codes is wrong or has expired. Your email has not been changed.',
              'error')
    elif db.query('SELECT 1 FROM users WHERE id<>? AND LOWER(TRIM(email))=?',
                  (user['id'], new_email.lower()), one=True):
        _drop_email_change(user['id'])
        flash('Another account already uses that email.', 'error')
    else:
        db.execute('UPDATE users SET email=?, email_verified=1 WHERE id=?',
                   (new_email, user['id']))
        _drop_email_change(user['id'])
        audit('hod.email_changed', 'users', user['id'], 'Verified by codes')
        flash('Your email was changed.', 'success')
    return redirect(url_for('photos.profile'))


@bp.route('/profile/email/cancel', methods=['POST'])
@role_required('hod')
def profile_email_cancel():
    _drop_email_change(current_user()['id'])
    flash('The email change was cancelled. Your email stays as it was.', 'success')
    return redirect(url_for('photos.profile'))


# --------------------------------------------------------------------------- #
# First-login onboarding wizard
# --------------------------------------------------------------------------- #
@bp.route('/onboarding', methods=['GET', 'POST'])
@role_required('hod')
def onboarding():
    """Multi-step HOD onboarding: email verify â†’ claim exclusive allocations."""
    from . import verification, mailer
    from .security import allocation_owner, hod_allocation_keys

    user = current_user()
    row = db.query(
        'SELECT email, email_verified, onboarding_complete FROM users WHERE id=?',
        (user['id'],), one=True)
    if row and row['onboarding_complete']:
        return redirect(url_for('hod.dashboard'))
    # One-time order for HOD and Dean: verify the e-mail here first; the new password follows.
    email_verified = bool(row and row['email_verified'])
    if email_verified:
        # Timetables come from the HOD's own Import page, which claims them automatically,
        # so onboarding ends once the e-mail is verified (no manual timetable selection).
        db.execute('UPDATE users SET onboarding_complete=1 WHERE id=?', (user['id'],))
        audit('hod.onboarding_complete', 'users', user['id'], 'Email verified; timetables via Import')
        return redirect(url_for('hod.dashboard'))
    step = request.args.get('step', 'email')

    years = db.query('SELECT id, name, is_active FROM academic_years ORDER BY name DESC')
    branches = db.query(
        """SELECT b.id, b.code, b.name FROM branches b
           JOIN user_department_scopes uds ON uds.branch_id=b.id
           WHERE uds.user_id=? ORDER BY b.code""",
        (user['id'],))
    semesters = db.query('SELECT id, number, label FROM semesters ORDER BY number')
    # Timetables filtered by allowed branches
    branch_ids = [b['id'] for b in branches]
    timetables = []
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        timetables = db.query(
            f"""SELECT t.id, t.code, t.name, t.branch_id, t.semester_id,
                       t.academic_year_id, b.code AS branch_code
                FROM timetables t
                JOIN department_labels b ON b.id=t.branch_id
                WHERE t.branch_id IN ({ph}) AND t.is_deleted=0
                ORDER BY b.code, t.code""",
            tuple(branch_ids))

    selected = []  # list of claimed keys from session staging
    from flask import session as _session
    staging = _session.get('hod_onboard_staging') or []

    preview = None
    conflicts = []

    if request.method == 'POST':
        action = request.form.get('action') or ''
        if action == 'send_code':
            # The address on record is fixed; it can only be typed when none is on file.
            email = ((user.get('email') or '').strip() or request.form.get('email') or '').strip().lower()
            if not email or '@' not in email:
                flash('Enter a valid official email address.', 'error')
            else:
                # Rate limit via verification module
                try:
                    code = verification.issue(user['id'], 'verify_email', email)
                    subj, body, html = mailer.code_email(code, 'verify_email', 10)
                    mailer.send_email(email, subj, body, html)
                    flash('Verification code sent. Check your inbox.', 'success')
                    step = 'verify'
                    _session['hod_onboard_email'] = email
                except verification.Cooldown as cd:
                    flash(f'Please wait {cd.seconds}s before requesting another code.', 'error')
                except Exception:
                    flash('Could not send code. Try again later.', 'error')
        elif action == 'verify_code':
            code = (request.form.get('code') or '').strip()
            verified_email = verification.check(user['id'], 'verify_email', code)
            if verified_email:
                db.execute(
                    'UPDATE users SET email_verified=1, email=? WHERE id=?',
                    (verified_email, user['id']))
                audit('hod.email_verified', 'users', user['id'])
                db.execute('UPDATE users SET onboarding_complete=1 WHERE id=?', (user['id'],))
                audit('hod.onboarding_complete', 'users', user['id'], 'Email verified; timetables via Import')
                flash('Email verified. Import your timetable from the Import page.', 'success')
                return redirect(url_for('hod.dashboard'))
            else:
                flash('Invalid or expired code.', 'error')
                step = 'verify'
        elif action == 'add_scope':
            ay = request.form.get('academic_year_id', type=int)
            br = request.form.get('branch_id', type=int)
            sem = request.form.get('semester_id', type=int)
            tt = request.form.get('timetable_id', type=int)
            if not all([ay, br, sem, tt]):
                flash('Select academic year, department, semester and timetable.', 'error')
            elif br not in branch_ids:
                flash('Department not in your authorised list.', 'error')
            else:
                # Validate timetable belongs to branch/semester/year
                tt_row = db.query(
                    """SELECT id FROM timetables
                       WHERE id=? AND branch_id=? AND semester_id=?
                         AND academic_year_id=? AND is_deleted=0""",
                    (tt, br, sem, ay), one=True)
                if not tt_row:
                    flash('Invalid timetable combination.', 'error')
                else:
                    owner = allocation_owner(ay, br, sem, tt)
                    key = {'academic_year_id': ay, 'branch_id': br,
                           'semester_id': sem, 'timetable_id': tt}
                    if owner and owner != user['id']:
                        conflicts.append(key)
                        flash('That allocation is already owned by another HOD.', 'error')
                    elif key not in staging:
                        staging.append(key)
                        _session['hod_onboard_staging'] = staging
                        flash('Allocation added to selection.', 'success')
            step = 'scopes'
        elif action == 'add_scopes':
            # Add several timetable allocations in one go. Year / department /
            # semester come from each timetable itself, so every ticked row is
            # already a valid combination.
            ids = list(dict.fromkeys(request.form.getlist('timetable_ids', type=int)))
            if not ids:
                flash('Tick at least one timetable to add.', 'error')
            else:
                tt_by_id = {t['id']: t for t in timetables}
                staged_ids = {x['timetable_id'] for x in staging}
                added = taken = invalid = 0
                for tid in ids:
                    t = tt_by_id.get(tid)
                    if not t or not t['academic_year_id']:
                        invalid += 1
                        continue
                    key = {'academic_year_id': t['academic_year_id'],
                           'branch_id': t['branch_id'],
                           'semester_id': t['semester_id'],
                           'timetable_id': t['id']}
                    owner = allocation_owner(key['academic_year_id'], key['branch_id'],
                                             key['semester_id'], key['timetable_id'])
                    if owner and owner != user['id']:
                        taken += 1
                    elif tid not in staged_ids:
                        staging.append(key)
                        staged_ids.add(tid)
                        added += 1
                _session['hod_onboard_staging'] = staging
                if added:
                    flash(f'{added} allocation(s) added to your selection.', 'success')
                if taken:
                    flash(f'{taken} allocation(s) skipped: already owned by another HOD.', 'error')
                if invalid:
                    flash(f'{invalid} timetable(s) skipped: not valid for onboarding.', 'error')
            step = 'scopes'
        elif action == 'remove_scope':
            idx = request.form.get('index', type=int)
            if staging and idx is not None and 0 <= idx < len(staging):
                staging.pop(idx)
                _session['hod_onboard_staging'] = staging
            step = 'scopes'
        elif action == 'preview':
            step = 'preview'
            # Build preview counts for staged allocations
            preview = _build_hod_preview(staging)
        elif action == 'confirm':
            # Final transactional claim
            if not staging:
                flash('Add at least one allocation.', 'error')
                step = 'scopes'
            else:
                ok, err = _claim_allocations(user['id'], staging)
                if ok:
                    db.execute(
                        'UPDATE users SET onboarding_complete=1 WHERE id=?',
                        (user['id'],))
                    _session.pop('hod_onboard_staging', None)
                    audit('hod.onboarding_complete', 'users', user['id'],
                          f'{len(staging)} allocations')
                    flash('Onboarding complete. Welcome!', 'success')
                    return redirect(url_for('hod.dashboard'))
                else:
                    flash(err or 'Could not claim allocations (conflict or error).', 'error')
                    step = 'scopes'

    # Rows for the multi-select list (one per timetable, with a status).
    claimed = {}
    if timetables:
        _ids = [t['id'] for t in timetables]
        _ph = ','.join('?' * len(_ids))
        for r in db.query(
                f'SELECT timetable_id, hod_user_id FROM hod_allocations '
                f'WHERE timetable_id IN ({_ph})', tuple(_ids)):
            claimed[r['timetable_id']] = r['hod_user_id']
    year_name = {y['id']: y['name'] for y in years}
    sem_label = {m['id']: (m['label'] or m['number']) for m in semesters}
    staged_ids = {x['timetable_id'] for x in staging}
    options = []
    for t in timetables:
        owner = claimed.get(t['id'])
        if not t['academic_year_id']:
            status = 'noyear'
        elif owner and owner != user['id']:
            status = 'taken'
        elif t['id'] in staged_ids:
            status = 'added'
        else:
            status = 'available'
        options.append({
            'id': t['id'], 'status': status,
            'year': year_name.get(t['academic_year_id'], '—'),
            'branch': t['branch_code'],
            'semester': sem_label.get(t['semester_id'], '?'),
            'code': t['code'], 'name': t['name'],
        })

    # Enrich staging for display
    display_scopes = []
    for s in staging:
        ay = next((y for y in years if y['id'] == s['academic_year_id']), None)
        br = next((b for b in branches if b['id'] == s['branch_id']), None)
        sem = next((m for m in semesters if m['id'] == s['semester_id']), None)
        tt = next((t for t in timetables if t['id'] == s['timetable_id']), None)
        display_scopes.append({
            **s,
            'academic_year': ay['name'] if ay else '?',
            'branch_code': br['code'] if br else '?',
            'semester_label': sem['label'] if sem else '?',
            'timetable_code': tt['code'] if tt else '?',
        })

    if step not in ('scopes', 'preview'):
        sent_to = (_session.get('hod_onboard_email') or user.get('email') or '').strip()
        return render_template('dean_onboarding.html', step='verify' if step == 'verify' else 'email',
                               user=user, sent_to=sent_to, role_label='HOD',
                               ob_url=url_for('hod.onboarding'))

    if step == 'preview' and preview is None:
        preview = _build_hod_preview(staging)

    return render_template(
        'hod_onboarding.html',
        step=step, email_verified=email_verified, user=user,
        years=years, branches=branches, semesters=semesters,
        timetables=timetables, options=options, display_scopes=display_scopes,
        preview=preview, conflicts=conflicts)


def _build_hod_preview(staging):
    """Read-only preview of sessions/students/teachers/forms for staged keys."""
    if not staging:
        return {'sessions': 0, 'students': 0, 'teachers': 0, 'forms': 0, 'items': []}
    items = []
    total_sessions = total_students = total_teachers = total_forms = 0
    for s in staging:
        sess = db.query(
            """SELECT COUNT(*) c FROM class_sessions
               WHERE timetable_id=? AND is_deleted=0""",
            (s['timetable_id'],), one=True)['c']
        stud = db.query(
            """SELECT COUNT(DISTINCT student_user_id) c FROM enrollments
               WHERE timetable_id=? AND is_deleted=0""",
            (s['timetable_id'],), one=True)['c']
        teach = db.query(
            """SELECT COUNT(DISTINCT teacher_user_id) c FROM class_sessions
               WHERE timetable_id=? AND is_deleted=0 AND teacher_user_id IS NOT NULL""",
            (s['timetable_id'],), one=True)['c']
        forms = db.query(
            """SELECT COUNT(*) c FROM feedback_forms
               WHERE timetable_id=? AND is_deleted=0""",
            (s['timetable_id'],), one=True)['c']
        total_sessions += sess
        total_students += stud
        total_teachers += teach
        total_forms += forms
        items.append({**s, 'sessions': sess, 'students': stud,
                      'teachers': teach, 'forms': forms})
    return {
        'sessions': total_sessions, 'students': total_students,
        'teachers': total_teachers, 'forms': total_forms, 'items': items,
    }


def _claim_allocations(hod_user_id, staging):
    """Claim exclusive allocations transactionally. Returns (ok, error_msg)."""
    from .security import allocation_owner
    conn = db.get_db()
    try:
        for s in staging:
            owner = allocation_owner(
                s['academic_year_id'], s['branch_id'],
                s['semester_id'], s['timetable_id'])
            if owner and owner != hod_user_id:
                conn.rollback()
                return False, 'Allocation already owned by another HOD.'
            # Validate timetable still exists and matches
            tt = conn.execute(
                """SELECT id FROM timetables
                   WHERE id=? AND branch_id=? AND semester_id=?
                     AND academic_year_id=? AND is_deleted=0""",
                (s['timetable_id'], s['branch_id'], s['semester_id'],
                 s['academic_year_id'])).fetchone()
            if not tt:
                conn.rollback()
                return False, 'Invalid timetable combination.'
            try:
                conn.execute(
                    """INSERT INTO hod_allocations
                       (hod_user_id, academic_year_id, branch_id, semester_id,
                        timetable_id, created_by)
                       VALUES(?,?,?,?,?,?)""",
                    (hod_user_id, s['academic_year_id'], s['branch_id'],
                     s['semester_id'], s['timetable_id'], hod_user_id))
            except Exception:
                # Unique constraint violation = concurrent claim
                conn.rollback()
                return False, 'Allocation claimed concurrently by another HOD.'
            key = f"{s['academic_year_id']}:{s['branch_id']}:{s['semester_id']}:{s['timetable_id']}"
            conn.execute(
                """INSERT INTO allocation_history
                   (allocation_key, academic_year_id, branch_id, semester_id,
                    timetable_id, previous_hod_user_id, new_hod_user_id, action,
                    actor_user_id)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (key, s['academic_year_id'], s['branch_id'], s['semester_id'],
                 s['timetable_id'], None, hod_user_id, 'claim', hod_user_id))
        conn.commit()
        return True, None
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        return False, str(exc)


# ---------------------------------------------------------------------------
# Change 11: Faculty Performance marks & historical comparison
# ---------------------------------------------------------------------------

@bp.route('/performance')
@role_required('hod')
def performance():
    """Marks-sheet for the HOD's own department(s)."""
    from . import scoring
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]

    academic_year_id = request.args.get('academic_year_id', type=int)
    semester_id = request.args.get('semester_id', type=int)
    branch_id = request.args.get('branch_id', type=int)
    # Several timetables can be ticked at once (?timetable_id=1&timetable_id=2).
    timetable_ids = list(dict.fromkeys(request.args.getlist('timetable_id', type=int)))
    timetable_id = timetable_ids[0] if len(timetable_ids) == 1 else None
    # Several subjects can be ticked at once (?subject_code=A&subject_code=B).
    subject_codes = list(dict.fromkeys(
        c.strip() for c in request.args.getlist('subject_code') if c and c.strip()))
    subject_code = subject_codes[0] if len(subject_codes) == 1 else None
    # Several teachers can be ticked at once (?teacher_user_id=1&teacher_user_id=2).
    teacher_user_ids = list(dict.fromkeys(request.args.getlist('teacher_user_id', type=int)))
    teacher_user_id = teacher_user_ids[0] if len(teacher_user_ids) == 1 else None
    form_id = request.args.get('form_id', type=int)
    mode = (request.args.get('mode') or 'timetable').strip().lower()
    q = (request.args.get('q') or '').strip().lower()

    # Restrict branch filter to HOD scope
    if branch_id and branch_id not in branch_ids:
        branch_id = None
    scope_ids = [branch_id] if branch_id else branch_ids

    rows = []
    if scope_ids:
        rows = _hod_active_scores(
            scope_ids,
            academic_year_id=academic_year_id,
            semester_id=semester_id,
            subject_codes=subject_codes or None,
            teacher_user_ids=teacher_user_ids or None,
            form_id=form_id,
            timetable_ids=timetable_ids or None,
            min_responses=1,
            phase_releases=hod_release.released_phase_map(),
        )
        if q:
            rows = [r for r in rows
                    if q in (r.get('teacher_name') or '').lower()
                    or q in (r.get('teacher_emp_code') or '').lower()
                    or q in (r.get('subject_code') or '').lower()
                    or q in (r.get('subject_name') or '').lower()]

    # Enrich rows with obtained / max marks from the 10-marks-per-student rule
    # Eligible counts and marks for ALL forms in a handful of queries
    # (was ~30 queries per row, one row after another).
    _fids = [r['form_id'] for r in rows]
    _elig_map = services.eligible_counts_for_forms(_fids)
    _fm_map = scoring.form_marks_bulk(_fids, _elig_map)
    enriched = []
    for r in rows:
        r = dict(r)
        resp = r.get('valid_responses') or r.get('response_count') or 0
        eligible = _elig_map.get(r['form_id'], 0)
        fm = _fm_map[r['form_id']]
        r['eligible'] = eligible
        r['max_marks'] = fm['maximum']
        r['obtained_marks'] = fm['obtained']
        r['responses'] = resp
        r['marks_per_question'] = fm['marks_per_question']
        r['question_count'] = fm['question_count']
        r['answer_count'] = fm['answer_count']
        r['students'] = fm['students']
        r['form_marks'] = fm
        enriched.append(r)
    rows = enriched
    _ri = services.round_info([r['form_id'] for r in rows])
    for r in rows:
        r['round_label'] = (_ri.get(r['form_id']) or {}).get('label')

    # Aggregate tiles
    teachers = {r.get('teacher_user_id') for r in rows if r.get('teacher_user_id')}
    subjects = {r.get('subject_code') for r in rows if r.get('subject_code')}
    total_resp = sum(r.get('responses') or 0 for r in rows)
    scores = [r['overall_score'] for r in rows if r.get('overall_score') is not None]
    avg_score = round(sum(scores) / len(scores), 2) if scores else None

    # Rating Marks Summary from form_marks per-rating breakdown (answer counts, not students)
    dist_buckets = {}
    dist_marks_total = 0.0
    total_students_for_dist = 0
    for r in rows:
        fm = r.get('form_marks')
        if not fm:
            continue
        total_students_for_dist += fm.get('students') or 0
        for b in fm.get('rating_breakdown') or []:
            lab = (b.get('label') or 'Option').strip()
            if lab not in dist_buckets:
                dist_buckets[lab] = {
                    'label': lab,
                    'count': 0,
                    'marks': b.get('marks_each'),
                    'total_marks': 0.0,
                }
            dist_buckets[lab]['count'] += b.get('count') or 0
            dist_buckets[lab]['total_marks'] = round(
                dist_buckets[lab]['total_marks'] + (b.get('total_marks') or 0), 2)
            if dist_buckets[lab].get('marks') is None and b.get('marks_each') is not None:
                dist_buckets[lab]['marks'] = b['marks_each']
    distribution = list(dist_buckets.values())
    from .scoring import rating_rank
    distribution.sort(key=lambda it: rating_rank(it['label']))
    dist_total = sum(d['count'] for d in distribution) or 0
    for d in distribution:
        d['pct'] = round(d['count'] * 100.0 / dist_total, 1) if dist_total else 0.0
        d['total_marks'] = round(d.get('total_marks') or 0, 2)
    dist_marks_total = round(sum(d.get('total_marks') or 0 for d in distribution), 2)
    dist_students_total = total_students_for_dist

    years = db.query('SELECT id, name FROM academic_years ORDER BY name DESC')
    # Active semesters only (archived ones have no forms to show).
    semesters = _semesters_with_data(branch_ids)
    archived_semester = bool(semester_id and semester_id not in {s['id'] for s in semesters})
    # Filter dropdown data scoped to HOD branches
    timetables = []
    teachers_list = []
    subjects_list = []
    forms_list = []
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        tt_sql = f"""SELECT t.id, t.code, t.name, b.code AS branch
            FROM timetables t JOIN department_labels b ON b.id=t.branch_id
            WHERE t.branch_id IN ({ph}) AND t.is_deleted=0"""
        tt_args = list(branch_ids)
        if academic_year_id:
            tt_sql += ' AND t.academic_year_id=?'; tt_args.append(academic_year_id)
        if semester_id:
            tt_sql += ' AND t.semester_id=?'; tt_args.append(semester_id)
        if branch_id:
            tt_sql += ' AND t.branch_id=?'; tt_args.append(branch_id)
        tt_sql += ' ORDER BY b.code, t.code'
        timetables = db.query(tt_sql, tuple(tt_args))
        teach_sql = f"""SELECT DISTINCT u.id, u.name, u.emp_code
            FROM users u
            JOIN class_sessions cs ON cs.teacher_user_id=u.id
            JOIN timetables t ON t.id=cs.timetable_id
            WHERE t.branch_id IN ({ph}) AND cs.is_deleted=0 AND t.is_deleted=0"""
        teach_args = list(branch_ids)
        if academic_year_id:
            teach_sql += ' AND t.academic_year_id=?'; teach_args.append(academic_year_id)
        if semester_id:
            teach_sql += ' AND t.semester_id=?'; teach_args.append(semester_id)
        if branch_id:
            teach_sql += ' AND t.branch_id=?'; teach_args.append(branch_id)
        if timetable_ids:
            teach_sql += (' AND t.id IN (' + ','.join('?' * len(timetable_ids)) + ')')
            teach_args.extend(timetable_ids)
        teach_sql += ' ORDER BY u.name'
        teachers_list = db.query(teach_sql, tuple(teach_args))
        # Subjects come from the class timetable, so they are available before any
        # feedback form exists. They follow the year / semester / branch / timetable
        # filters above.
        sub_sql = f"""SELECT cs.subject_code AS code, MIN(cs.subject_name) AS name
            FROM class_sessions cs JOIN timetables t ON t.id=cs.timetable_id
            WHERE t.branch_id IN ({ph}) AND t.is_deleted=0 AND cs.is_deleted=0
              AND cs.subject_code IS NOT NULL AND cs.subject_code <> ''"""
        sub_args = list(branch_ids)
        if academic_year_id:
            sub_sql += ' AND t.academic_year_id=?'; sub_args.append(academic_year_id)
        if semester_id:
            sub_sql += ' AND t.semester_id=?'; sub_args.append(semester_id)
        if branch_id:
            sub_sql += ' AND t.branch_id=?'; sub_args.append(branch_id)
        if timetable_ids:
            sub_sql += (' AND t.id IN (' + ','.join('?' * len(timetable_ids)) + ')')
            sub_args.extend(timetable_ids)
        sub_sql += ' GROUP BY cs.subject_code ORDER BY cs.subject_code'
        subjects_list = db.query(sub_sql, tuple(sub_args))
        forms_list = db.query(
            f"""SELECT id, title, status FROM feedback_forms
                WHERE branch_id IN ({ph}) AND is_deleted=0
                  AND status IN ('open','closed','archived')
                ORDER BY id DESC LIMIT 100""", tuple(branch_ids))

    dept_label = ', '.join(f"{b['code']}" for b in branches) if branches else '—'

    return render_template(
        'hod_performance.html',
        user=user, branches=branches, rows=rows,
        years=years, semesters=semesters, archived_semester=archived_semester,
        timetables=timetables, teachers_list=teachers_list,
        subjects_list=subjects_list, forms_list=forms_list,
        distribution=distribution, dist_total=dist_total,
        dist_students_total=dist_students_total,
        dept_label=dept_label, mode=mode,
        summary={
            'teachers': len(teachers),
            'subjects': len(subjects),
            'responses': total_resp,
            'avg_score': avg_score,
        },
        dist_marks_total=dist_marks_total,
        filters={
            'academic_year_id': academic_year_id,
            'semester_id': semester_id,
            'branch_id': branch_id,
            'timetable_id': timetable_id,
            'timetable_ids': timetable_ids,
            'subject_code': subject_code or '',
            'subject_codes': subject_codes,
            'teacher_user_id': teacher_user_id,
            'teacher_user_ids': teacher_user_ids,
            'form_id': form_id,
            'q': q,
            'mode': mode,
        })


# Score bands used by the "Performance by score band" page.
# (key, label, lower bound exclusive, upper bound inclusive)
# Three bands: 0 – 74.5, 74.6 – 89.5 and 89.6 – 100 (a score is in a band when
# lower < score <= upper, so 74.5 is still "below 75" and 89.5 is still "below 90").
SCORE_BANDS = [
    ('low',  'Below 75% (0 – 74.5%)',     None, 74.5),
    ('mid',  'Below 90% (74.6 – 89.5%)',  74.5, 89.5),
    ('high', 'Above 90% (89.6 – 100%)',   89.5, None),
]


DEFAULT_BAND_SUBJECT = 'Your student feedback result - {score}%'
DEFAULT_BAND_MESSAGES = {
    'low': ("Dear {name},\n\nYour student feedback score for {subject} is {score}%. "
            "This is below the expected level of 75%. Please review the feedback and "
            "plan improvements for the coming classes. I am happy to meet and discuss "
            "how I can support you.\n\nRegards,\n{hod}\nHead of Department"),
    'mid': ("Dear {name},\n\nYour student feedback score for {subject} is {score}%. "
            "This is a good result. Please look at the comments and keep improving "
            "further.\n\nRegards,\n{hod}\nHead of Department"),
    'high': ("Dear {name},\n\nCongratulations. Your student feedback score for {subject} "
             "is {score}%. Excellent work. Please keep it up.\n\n"
             "Regards,\n{hod}\nHead of Department"),
}


def _default_message_for(band_key):
    if band_key == 'low':
        return DEFAULT_BAND_MESSAGES['low']
    if band_key == 'mid':
        return DEFAULT_BAND_MESSAGES['mid']
    return DEFAULT_BAND_MESSAGES['high']


def _natural_key(text):
    """Sort key so 'Time Table-2' comes before 'Time Table-10'."""
    import re
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r'(\d+)', text or '')]


def _timetable_code_options(branch_ids, semester_id=None, *, allowed_ids=None):
    """Distinct timetable names (Time Table-1, Time Table-2 ...) imported from the
    Excel sheet, for the HOD's departments (and the chosen semester, if any)."""
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    sql = (f"SELECT DISTINCT t.code FROM timetables t WHERE t.is_deleted=0 "
           f"AND t.branch_id IN ({ph}) "
           f"AND NOT {lifecycle.archived_term_clause('t')}")
    args = list(branch_ids)
    scope_sql, scope_args = timetable_scope_sql(g.get('user'))
    sql += scope_sql
    args.extend(scope_args)
    if semester_id:
        sql += ' AND semester_id=?'
        args.append(semester_id)
    if allowed_ids is not None:
        if not allowed_ids:
            return []
        sql += " AND t.id IN (" + ','.join('?' * len(allowed_ids)) + ")"
        args.extend(allowed_ids)
    return sorted({r['code'] for r in db.query(sql, tuple(args)) if r['code']},
                  key=_natural_key)


def _form_name_options(branch_ids, semester_id=None, category=None):
    """Distinct form names (Phase 1, Phase 2, custom names) that have a result in the
    HOD's departments, for the "Form name" filter of the score bands.  Limited to the
    chosen semester / category so the list never offers a name that shows nothing."""
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    sql = (f"SELECT DISTINCT f.title FROM feedback_forms f WHERE f.is_deleted=0 "
           f"AND f.status IN ('open','closed','archived') AND f.branch_id IN ({ph}) "
           f"AND NOT {lifecycle.archived_form_clause('f')}")
    args = list(branch_ids)
    if semester_id:
        sql += ' AND semester_id=?'
        args.append(semester_id)
    if category:
        sql += ' AND category=?'
        args.append(category)
    return sorted({(r['title'] or '').strip() for r in db.query(sql, tuple(args))
                   if (r['title'] or '').strip()}, key=_natural_key)


def _timetable_ids_for_code(branch_ids, semester_id, code):
    if not branch_ids or not code:
        return set()
    ph = ','.join('?' * len(branch_ids))
    sql = (f"SELECT t.id FROM timetables t WHERE t.is_deleted=0 AND t.code=? "
           f"AND t.branch_id IN ({ph}) "
           f"AND NOT {lifecycle.archived_term_clause('t')}")
    args = [code] + list(branch_ids)
    scope_sql, scope_args = timetable_scope_sql(g.get('user'))
    sql += scope_sql
    args.extend(scope_args)
    if semester_id:
        sql += ' AND semester_id=?'
        args.append(semester_id)
    return {r['id'] for r in db.query(sql, tuple(args))}


def _restrict_rows_to_timetable(rows, timetable_ids):
    """Keep only the part of each form that belongs to the chosen timetable(s).

    A subject form can cover several sections. For the Time Table filter each row's
    score / response count is recomputed from that section's sessions only, so the
    band shows the teacher's result for the chosen Time Table, not for every section.
    """
    from . import scoring
    out = []
    for r in rows:
        tid = r.get('teacher_user_id')
        sids = services.teacher_form_session_ids(tid, r['form_id']) if tid else []
        sections = [sec for sec in services.sessions_by_section(sids)
                    if sec['timetable_id'] in timetable_ids]
        keep = [i for sec in sections for i in sec['session_ids']]
        if not keep:
            continue
        sc = scoring.compute_form_scores(r['form_id'], min_responses=1, session_ids=keep)
        if sc.get('overall_score') is None:
            continue
        out.append(dict(r, timetable_id=sections[0]['timetable_id'], class_code=sections[0]['timetable'],
                        overall_score=sc['overall_score'],
                        valid_responses=sc['valid_responses'],
                        response_count=sc['valid_responses'],
                        criteria=sc['criteria'], hidden=False))
    return out


def _overall_rows(rows):
    """One row per teacher + subject + class + category, scored as the overall
    (average) of all that teacher's phases, instead of one row per phase form.

    The row keeps the latest phase's form data (so links and e-mails still work) and
    gains ``phase_count``.  Different subjects, classes and categories stay separate.
    """
    groups = {}
    for r in rows:
        key = (r.get('teacher_user_id'), r.get('subject_code') or '',
               r.get('timetable_id'), r.get('category') or '')
        groups.setdefault(key, []).append(r)
    out = []
    for forms in groups.values():
        forms.sort(key=lambda f: (str(f.get('published_at') or ''), f['form_id']))
        row = dict(forms[-1])
        row['overall_score'] = round(
            sum(float(f['overall_score']) for f in forms) / len(forms), 2)
        row['valid_responses'] = sum(
            (f.get('valid_responses') or f.get('response_count') or 0) for f in forms)
        row['phase_count'] = len(forms)
        out.append(row)
    return out


_BAND_PHASES = {'phase1': 'Phase 1', 'phase2': 'Phase 2', 'both': 'Both phases'}


def _band_phase(source):
    """The score bands' "Form phase" choice; '' shows every phase form separately."""
    value = (source.get('phase') or '').strip().lower()
    return value if value in _BAND_PHASES else ''


def _band_data(branch_ids, branch_id, academic_year_id, semester_id, form_id,
               timetable_id=None, subject_code=None, category=None, timetable_code=None,
               form_name=None, phase_releases=None, overall=False, phase=None):
    """All score bands with their rows (each row carries the teacher's email).

    With ``overall=True`` each teacher + subject + class + category is one row scored
    on the overall percentage across phases (used by the Comparison page)."""
    scope_ids = [branch_id] if branch_id else branch_ids
    rows = []
    if scope_ids:
        rows = _hod_active_scores(
            scope_ids, academic_year_id=academic_year_id,
            semester_id=semester_id, form_id=form_id, min_responses=1,
            timetable_ids=[timetable_id] if timetable_id else None,
            subject_codes=[subject_code] if subject_code else None,
            phase_releases=phase_releases)
    rows = [dict(r) for r in rows if r.get('overall_score') is not None]
    if category:
        rows = [r for r in rows if r.get('category') == category]
    if form_name:
        rows = [r for r in rows if (r.get('title') or '').strip() == form_name]
    if phase in ('phase1', 'phase2'):
        rows = [r for r in rows if r.get('phase') == phase]
    elif phase == 'both':       # one result per teacher and subject across the two phases
        rows = [r for r in rows if r.get('phase') in ('phase1', 'phase2')]
        overall = True
    if timetable_code:
        rows = _restrict_rows_to_timetable(
            rows, _timetable_ids_for_code(scope_ids, semester_id, timetable_code))
    if overall:
        rows = _overall_rows(rows)
    ids = sorted({r['teacher_user_id'] for r in rows if r.get('teacher_user_id')})
    emails = {}
    if ids:
        ph = ','.join('?' * len(ids))
        for u in db.query(f'SELECT id, email FROM users WHERE id IN ({ph})', tuple(ids)):
            emails[u['id']] = (u['email'] or '').strip()
    for r in rows:
        r['teacher_email'] = emails.get(r.get('teacher_user_id'), '')
    bands = []
    for key, label, lo, hi in SCORE_BANDS:
        members = [r for r in rows
                   if (lo is None or r['overall_score'] > lo)
                   and (hi is None or r['overall_score'] <= hi)]
        members.sort(key=lambda r: r['overall_score'])
        bands.append({'key': key, 'label': label, 'rows': members,
                      'count': len(members)})
    return bands


def _band_filter_options(branch_ids, semester_id=None):
    """Timetable and subject choices for the score-band filters (HOD scope only)."""
    if not branch_ids:
        return [], []
    ph = ','.join('?' * len(branch_ids))
    tts = db.query(
        f"""SELECT t.id, t.code, t.name, t.branch_id, t.semester_id
            FROM timetables t WHERE t.is_deleted=0 AND t.branch_id IN ({ph})
              AND NOT {lifecycle.archived_term_clause('t')}
            ORDER BY t.code""", tuple(branch_ids))
    if semester_id:
        tts = [t for t in tts if t['semester_id'] == semester_id]
    subs = db.query(
        f"""SELECT DISTINCT cs.subject_code, cs.subject_name
            FROM class_sessions cs JOIN timetables t ON t.id=cs.timetable_id
            WHERE cs.is_deleted=0 AND t.is_deleted=0 AND t.branch_id IN ({ph})
              AND NOT {lifecycle.archived_term_clause('t')}
            ORDER BY cs.subject_name""", tuple(branch_ids))
    return tts, subs


@bp.route('/performance/bands')
@role_required('hod')
def performance_bands():
    """Teachers grouped by feedback-score band (<=74.5, 74.6-89.5, 89.6-100)."""
    from . import mailer
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]

    academic_year_id = request.args.get('academic_year_id', type=int)
    semester_id = request.args.get('semester_id', type=int)
    branch_id = request.args.get('branch_id', type=int)
    form_id = request.args.get('form_id', type=int)
    timetable_id = request.args.get('timetable_id', type=int)
    subject_code = (request.args.get('subject_code') or '').strip()[:40] or None
    category = (request.args.get('category') or '').strip().lower()
    if category not in ('main', 'second', 'lab'):
        category = ''
    band_key = (request.args.get('band') or '').strip()
    if branch_id and branch_id not in branch_ids:
        branch_id = None

    timetables, subjects = _band_filter_options(branch_ids, semester_id)
    if timetable_id and timetable_id not in {t['id'] for t in timetables}:
        timetable_id = None
    if subject_code and subject_code not in {x['subject_code'] for x in subjects}:
        subject_code = None

    phase_releases = hod_release.released_phase_map()
    bands = _band_data(branch_ids, branch_id, academic_year_id, semester_id, form_id,
                       timetable_id=timetable_id, subject_code=subject_code,
                       category=category or None, phase_releases=phase_releases)
    active = next((b for b in bands if b['key'] == band_key), None)
    if active is None:
        band_key = ''

    def _teacher_count(bs):
        # Distinct teachers: one teacher with several forms counts once.
        return len({r['teacher_user_id'] for b in bs for r in b['rows']
                    if r.get('teacher_user_id')})

    shown_total = _teacher_count(bands)
    any_filter = any([academic_year_id, semester_id, branch_id, form_id,
                      timetable_id, subject_code, category])
    if any_filter:
        all_total = _teacher_count(_band_data(
            branch_ids, None, None, None, None, category=category or None,
            phase_releases=phase_releases))
    else:
        all_total = shown_total

    return render_template(
        'hod_performance_bands.html', user=user, branches=branches,
        bands=bands, active=active, band_key=band_key,
        default_subject=DEFAULT_BAND_SUBJECT,
        default_message=_default_message_for(band_key) if active else '',
        mail_ready=mailer.is_configured(),
        semesters=_semesters_with_data(branch_ids),
        timetables=timetables, subjects=subjects,
        shown_total=shown_total, all_total=all_total, category=category,
        filters={'academic_year_id': academic_year_id,
                 'semester_id': semester_id, 'branch_id': branch_id,
                 'form_id': form_id, 'timetable_id': timetable_id,
                 'subject_code': subject_code, 'category': category})


@bp.route('/performance/bands/scope', defaults={'fmt': 'scope'})
@bp.route('/performance/bands/preview', defaults={'fmt': 'preview'})
@bp.route('/performance/bands/download.<fmt>', methods=['GET', 'POST'])
@bp.route('/performance/bands/letters', defaults={'fmt': 'letters'})
@bp.route('/performance/bands/letters.pdf', defaults={'fmt': 'letterspdf'}, methods=['GET', 'POST'])
@role_required('hod')
def performance_bands_download(fmt):
    """Download the teachers of one score band (or all bands) as Excel or PDF.

    Uses the same filters and the same ``_band_data`` as the on-screen lists,
    so the file always matches what the HOD sees. HOD branch scope is enforced
    by ``_band_data``; no student identity or answer text is included.
    """
    from datetime import datetime
    from flask import Response
    from . import reports

    fmt = (fmt or '').lower()
    if fmt not in ('xlsx', 'pdf', 'preview', 'scope', 'docx', 'letters', 'letterspdf'):
        abort(404)
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]

    academic_year_id = request.args.get('academic_year_id', type=int)
    semester_id = request.args.get('semester_id', type=int)
    branch_id = request.args.get('branch_id', type=int)
    form_id = request.args.get('form_id', type=int)
    timetable_id = request.args.get('timetable_id', type=int)
    subject_code = (request.args.get('subject_code') or '').strip()[:40] or None
    category = (request.args.get('category') or '').strip().lower()
    if category not in ('main', 'second', 'lab'):
        category = ''
    if branch_id and branch_id not in branch_ids:
        branch_id = None
    # Several departments ticked in the download dialog: only ids inside this HOD's own scope.
    picked = [int(x) for x in (request.args.get('branch_ids') or '').split(',') if x.strip().isdigit()]
    picked = [b for b in branch_ids if b in picked] if not branch_id else []
    band_scope = picked or branch_ids
    timetables, subjects = _band_filter_options(branch_ids, semester_id)
    if timetable_id and timetable_id not in {t['id'] for t in timetables}:
        timetable_id = None
    if subject_code and subject_code not in {x['subject_code'] for x in subjects}:
        subject_code = None
    timetable = (request.args.get('timetable') or '').strip()
    if timetable and timetable not in _timetable_code_options(branch_ids, semester_id):
        if request.args.get('overall') == '1':
            abort(400)
        timetable = ''
    form_name = (request.args.get('form_name') or '').strip()
    if form_name not in _form_name_options(branch_ids, semester_id, category or None):
        form_name = ''
    overall = request.args.get('overall') == '1'     # Comparison page: overall % per subject

    bands = _band_data(band_scope, branch_id, academic_year_id, semester_id, form_id,
                       timetable_id=timetable_id, subject_code=subject_code,
                       category=category or None,
                       timetable_code=timetable or None,
                       form_name=form_name or None,
                       phase_releases=hod_release.released_phase_map(),
                       overall=overall,
                       phase=_band_phase(request.args)) if branch_ids else []
    if fmt == 'scope':
        # What the "what do you want to download?" dialog offers: the bands, and the
        # departments inside this person's scope.  Nothing about teachers or students.
        from flask import jsonify
        resp = jsonify({
            'bands': [{'key': b['key'], 'label': b['label']} for b in bands],
            'departments': [{'id': b['id'], 'code': b['code'] or '', 'name': b['name'] or ''}
                            for b in branches],
            'selected_branch': branch_id or 0})
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    # ``band`` is "all", one key, or several keys separated by commas.
    all_bands = bands                     # what the band filter below hides still fills a missing phase
    wanted = [k.strip() for k in (request.args.get('band') or 'all').split(',') if k.strip()]
    if not wanted or 'all' in wanted:
        band_key, band_name = 'all', 'All score bands'
    else:
        bands = [b for b in bands if b['key'] in wanted]
        if not bands:
            abort(404)
        band_key = '_'.join(b['key'] for b in bands)
        band_name = ' / '.join(b['label'] for b in bands)

    if fmt in ('docx', 'letters', 'letterspdf'):     # need-improvement letters ("Below 75%")
        from . import appreciation
        return appreciation.respond(fmt, bands, _band_phase(request.args), '', 'hod',
                                    '.performance_bands', all_bands=all_bands)

    sem_label = None
    if semester_id:
        sem = db.query('SELECT number, label FROM semesters WHERE id=?', (semester_id,), one=True)
        if sem:
            sem_label = sem['label'] or f"Semester {sem['number']}"
    scope = ', '.join(b['code'] for b in branches) or 'none'
    filter_lines = [
        f'HOD scope: {scope}',
        f"Score band: {band_name}",
        f"Department: {next((b['code'] for b in branches if b['id'] == branch_id), None) or (', '.join(b['code'] for b in branches if b['id'] in picked) if picked else 'All departments')}",
        f"Category: {BAND_CATEGORY_LABELS.get(category, 'All')}",
        f"Semester: {sem_label or 'All semesters'}",
    ]
    if subject_code:
        filter_lines.append(f'Subject code: {subject_code}')
    if timetable:
        filter_lines.append(f'Time Table: {timetable}')
    if form_name:
        filter_lines.append(f'Form name: {form_name}')
    if _band_phase(request.args):
        filter_lines.append(f'Form phase: {_BAND_PHASES[_band_phase(request.args)]}')
    title = f'Teachers by Score Band — {band_name}'
    # Optional notice from the HOD, printed in the PDF only (plain text, max 1000 chars).
    notice = ''.join(ch for ch in (request.args.get('notice') or '')
                     if ch == '\n' or ch >= ' ').strip()[:1000] if fmt == 'pdf' else ''
    if fmt == 'preview':
        # Same filters, scope and rows as the Excel download; JSON for the column picker.
        from flask import jsonify
        from .band_excel import preview_payload
        resp = jsonify(preview_payload(bands, title, request.args.getlist('cols'), context=all_bands))
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    stamp = datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')

    if fmt == 'xlsx':
        from .band_excel import enrich_band_rows
        data = reports.build_band_list_xlsx(
            enrich_band_rows(bands), title, filter_lines + [f'Generated: {stamp}'],
            columns=request.args.getlist('cols'), context=all_bands)
        mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    elif request.args.getlist('cols'):
        # Column picker used for the PDF: the same table as the Excel's "All bands" sheet.
        from .band_excel import build_band_summary_pdf, enrich_band_rows
        data = build_band_summary_pdf(
            enrich_band_rows(bands), title, filter_lines, request.args.getlist('cols'), notice,
            stamp, 'Faculty Feedback System — score band list (HOD scope only; no student identities)', context=all_bands)
        mime = 'application/pdf'
    else:
        data = reports.build_band_list_pdf(
            bands, title, subtitle=f'Prepared for {(user.get("name") or "HOD")}',
            generated_at=stamp, filter_lines=filter_lines, notice=notice,
            footer='Faculty Feedback System — score band list (HOD scope only; no student identities)')
        mime = 'application/pdf'
    from .band_excel import download_disposition
    audit('hod.band.download', 'users', 0, f'Band {band_key}: {fmt}, {sum(len(b["rows"]) for b in bands)} row(s)')
    return Response(data, mimetype=mime, headers={
        'Content-Disposition': download_disposition(bands, title, fmt, all_bands),
        'Content-Length': str(len(data)),
        'Cache-Control': 'no-store',
    })


BAND_CATEGORY_LABELS = {'main': 'Theory Faculty', 'second': 'Second Faculty', 'lab': 'Lab Faculty'}


def _band_email_html(body, score, subject_label='', category_label='', title=None):
    """Score-band e-mail in the shared themed card (see mailer.card)."""
    from html import escape
    from . import mailer
    try:
        s = float(score)
    except (TypeError, ValueError):
        s = 0.0
    colour = '#15803d' if s > 85 else ('#a16207' if s > 75 else '#b91c1c')
    paragraphs = [p.strip() for p in (body or '').split('\n\n') if p.strip()]
    body_html = ''.join(mailer.para(escape(p).replace('\n', '<br>')) for p in paragraphs)
    cat = (f'<br><span style="font-size:12px;color:#04529C;font-weight:700">{escape(category_label)} '
           'feedback</span>') if category_label else ''
    score_box = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 18px">'
        '<tr><td bgcolor="#EEF3FB" style="background:#EEF3FB;border-radius:12px;padding:14px 18px;'
        'border-right:6px solid #FFF9F4;font-size:13px;color:#4A5A72">Subject<br>'
        f'<strong style="font-size:14px;color:#0A1F3D">{escape(subject_label or "")}</strong>{cat}</td>'
        '<td align="right" bgcolor="#EEF3FB" style="background:#EEF3FB;border-radius:12px;'
        'padding:14px 18px;font-size:13px;color:#4A5A72">Feedback score<br>'
        f'<strong style="font-size:24px;color:{colour}">{s:.2f}%</strong></td></tr></table>')
    note = mailer.para('This message is from the Aditya University Faculty Feedback system. '
                       'Student responses are anonymous.').replace('font-size:15px', 'font-size:13px') \
        .replace('#4A5A72', '#6B7A90')
    return mailer.card(title or 'Your feedback score', body_html + score_box + note)


@bp.route('/performance/bands/send', methods=['POST'])
@role_required('hod')
def performance_bands_send():
    """E-mail the selected teachers of one score band (HOD's own text or default)."""
    from . import mailer
    from html import escape
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    f = request.form

    def _int(k):
        try:
            return int(f.get(k)) if f.get(k) else None
        except ValueError:
            return None
    academic_year_id, semester_id = _int('academic_year_id'), _int('semester_id')
    branch_id, form_id = _int('branch_id'), _int('form_id')
    timetable_id = _int('timetable_id')
    subject_code = (f.get('subject_code') or '').strip()[:40] or None
    # Dashboard filters: Time Table code (e.g. 'Time Table-1') and category.
    timetable = (f.get('timetable') or '').strip()
    if timetable and timetable not in _timetable_code_options(branch_ids, semester_id):
        if f.get('overall') == '1':
            abort(400)
        timetable = ''
    category = (f.get('category') or '').strip().lower()
    if category not in ('main', 'second', 'lab'):
        category = ''
    form_name = (f.get('form_name') or '').strip()
    if form_name not in _form_name_options(branch_ids, semester_id, category or None):
        form_name = ''
    if branch_id and branch_id not in branch_ids:
        branch_id = None
    band_key = (f.get('band') or '').strip()
    back = url_for('hod.performance_bands', band=band_key,
                   academic_year_id=academic_year_id, semester_id=semester_id,
                   branch_id=branch_id, form_id=form_id,
                   timetable_id=timetable_id, subject_code=subject_code)

    subject_tpl = ' '.join((f.get('subject') or '').split())[:150] or DEFAULT_BAND_SUBJECT
    message_tpl = (f.get('message') or '').strip()[:5000] or _default_message_for(band_key)
    try:
        selected = {int(x) for x in f.getlist('form_id')}
    except ValueError:
        selected = set()
    if not selected:
        flash('Tick at least one teacher to send the email.', 'error')
        return redirect(back)

    bands = _band_data(branch_ids, branch_id, academic_year_id, semester_id, form_id,
                       timetable_id=timetable_id, subject_code=subject_code,
                       category=category or None, timetable_code=timetable or None,
                       form_name=form_name or None,
                       phase_releases=hod_release.released_phase_map(),
                       overall=f.get('overall') == '1',
                       phase=_band_phase(f))
    band = next((b for b in bands if b['key'] == band_key), None)
    if not band:
        flash('Unknown score band.', 'error')
        return redirect(back)

    # One e-mail per ticked card. A card is one teacher's result for ONE subject,
    # so every teacher gets a mail that names only that subject and only its score.
    chosen = [r for r in band['rows'] if r.get('form_id') in selected]
    if len(chosen) > 100:
        flash('Please send at most 100 e-mails at a time.', 'error')
        return redirect(back)
    hod_name = dict(user).get('name') or 'HOD'
    sent = failed = no_email = 0
    for r in chosen:
        to = (r.get('teacher_email') or '').strip()
        if not mailer.is_valid_email(to):
            no_email += 1
            continue
        score = round(float(r['overall_score']), 2)
        subject_label = (r.get('subject_name') or r.get('subject_code') or 'your subject').strip()
        values = {'{name}': r.get('teacher_name') or 'Faculty',
                  '{score}': f'{score:.2f}',
                  '{subject}': subject_label,
                  '{hod}': hod_name}

        def _fill(t):
            for k, v in values.items():
                t = t.replace(k, str(v))
            return t
        subj = _fill(subject_tpl)
        body = _fill(message_tpl)
        html = _band_email_html(body, score, subject_label, BAND_CATEGORY_LABELS.get(r.get('category'), ''), title=subj)
        if mailer.send_email(to, subj, body, html):
            sent += 1
        else:
            failed += 1
    audit('hod.band.email', 'users', 0,
          f'Band {band_key}: sent {sent}, failed {failed}, no email {no_email}')
    if sent:
        flash(f'Email sent to {sent} teacher(s).', 'success')
    if no_email:
        flash(f'{no_email} teacher(s) have no email address on file and were skipped.', 'warning')
    if failed:
        flash(f'{failed} email(s) could not be sent. Check the mail settings.', 'error')
    return redirect(back)


@bp.route('/performance/faculty/<int:teacher_id>')
@role_required('hod')
def performance_detail(teacher_id):
    from . import scoring
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    if not branch_ids:
        abort(403)
    rows = _hod_active_scores(
        branch_ids, teacher_user_id=teacher_id,
        phase_releases=hod_release.released_phase_map())
    teacher = db.query(
        'SELECT id, name, emp_code FROM users WHERE id=? AND role IN (\'teacher\',\'hod\')',
        (teacher_id,), one=True)
    if not teacher:
        abort(404)
    from .dean import _detail_cards
    profile = db.query(
        'SELECT id, name, emp_code, designation, email FROM users WHERE id=?',
        (teacher_id,), one=True)
    return render_template(
        'hod_performance_detail.html',
        user=user, teacher=teacher, profile=profile, rows=rows,
        cards=_detail_cards(rows, teacher_id), branches=branches)


def _result_report(form_id, timetable_code=None, branch_ids=None):
    """Everything the result popup / PDF needs for ONE form, in the same layout as the
    teacher feedback report PDF: one block per section (Time Table) with the
    Excellent / Good / Average / Below average / Poor counts per question.

    ``branch_ids`` is the caller's own scope.  The HOD pages leave it out (their own
    departments are used); the Dean pages pass the Dean's departments so both roles
    share this one report builder.  A form outside that scope is a 404.
    """
    from . import scoring, teacher_report
    hod_request = branch_ids is None
    if branch_ids is None:
        user = current_user()
        branch_ids = [b['id'] for b in _hod_branches(user)]
    if not branch_ids:
        abort(403)
    phase_releases = hod_release.released_phase_map() if hod_request else None
    score_rows = scoring.faculty_scores_for_branches(
        branch_ids, form_id=form_id, min_responses=1,
        phase_releases=phase_releases)
    if phase_releases is not None:
        score_rows = _hod_active_score_rows(score_rows)
    rows = [dict(r) for r in score_rows]
    if not rows:
        abort(404)
    row = rows[0]
    form = db.query(
        """SELECT id, category, subject_code, subject_name, snapshot_subject_code,
                  title, phase, branch_id, semester_id, snapshot_semester
             FROM feedback_forms WHERE id=?""",
        (form_id,), one=True)
    if (phase_releases is not None and form
            and not hod_release.form_released(
                phase_releases.get(form['branch_id'], ()), form['phase'],
                _form_semester_number(form))):
        abort(403)
    teacher_id = row.get('teacher_user_id')
    session_ids = services.teacher_form_session_ids(teacher_id, form_id) if teacher_id else []
    entries, kept_sessions = [], []
    for sec in services.sessions_by_section(session_ids):
        if timetable_code and sec['timetable'] != timetable_code:
            continue
        label = teacher_report._section_label(sec['session_ids'][0], form['phase'])
        entries.append(teacher_report._form_entry(form, label, sec['session_ids']))
        kept_sessions += sec['session_ids']
    return {'row': row, 'entries': entries, 'session_ids': kept_sessions,
            'teacher_name': row.get('teacher_name') or 'Faculty',
            'emp_code': row.get('teacher_emp_code') or ''}


def _result_comments(form_id, session_ids):
    """Anonymous comments of one form for the result popup: text, stars and a tag
    (pos = 4-5 stars, neu = 3, needs = 1-2, none = not rated).  Shared by HOD and Dean."""
    out = []
    if session_ids:
        for cm in services.comments_with_stars(form_id, session_ids):
            st = cm.get('stars')
            tag = 'none' if st is None else ('pos' if st >= 4 else ('neu' if st == 3 else 'needs'))
            out.append({'text': cm.get('text') or '', 'stars': st, 'tag': tag})
    return out


@bp.route('/performance/result/<int:form_id>')
@role_required('hod')
def performance_result(form_id):
    """One teacher's result for ONE subject (one form), as a popup fragment.

    Laid out like the teacher feedback report PDF (counts per rating + percentage per
    question, No. of Students / Average, Suggestions). ``?tt=Time Table-1`` limits it to
    that Time Table (used by the Time Table filter on the dashboard).
    """
    timetable_code = (request.args.get('tt') or '').strip() or None
    rep = _result_report(form_id, timetable_code)
    comments = _result_comments(form_id, rep['session_ids'])
    return render_template(
        'hod_result_modal.html', entries=rep['entries'], comments=comments,
        teacher_name=rep['teacher_name'], emp_code=rep['emp_code'],
        pdf_url=url_for('hod.performance_result_pdf', form_id=form_id, tt=timetable_code))


@bp.route('/performance/result/<int:form_id>/pdf')
@role_required('hod')
def performance_result_pdf(form_id):
    """The popup's "Download PDF": the same one-page report format as the teacher report."""
    from . import teacher_report
    timetable_code = (request.args.get('tt') or '').strip() or None
    rep = _result_report(form_id, timetable_code)
    if not rep['entries']:
        abort(404)
    data = teacher_report.build_pdf([{
        'name': rep['teacher_name'], 'emp_code': rep['emp_code'],
        'entries': rep['entries']}])
    audit('hod.result.pdf', 'feedback_forms', form_id, 'Result PDF downloaded')
    return teacher_report.pdf_response(data, rep['emp_code'] or rep['teacher_name'])


@bp.route('/performance/compare')
@role_required('hod')
def performance_compare():
    from . import scoring
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    teacher_id = request.args.get('teacher_id', type=int)
    form_a = request.args.get('form_a', type=int)
    form_b = request.args.get('form_b', type=int)
    comparison = None
    error = None
    teacher_forms = []
    if teacher_id and branch_ids:
        teacher_forms = _hod_active_scores(
            branch_ids, teacher_user_id=teacher_id,
            phase_releases=hod_release.released_phase_map())
    if teacher_id and form_a and form_b:
        if form_a == form_b:
            error = 'Select two different periods.'
        elif {r['form_id'] for r in teacher_forms} & {form_a, form_b} != {form_a, form_b}:
            error = 'Select results published to your department.'
        else:
            comparison = scoring.compare_periods(teacher_id, form_a, form_b)
            if not comparison.get('ok'):
                error = comparison.get('error', 'Comparison failed')
                comparison = None
    teachers = []
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        teachers = db.query(
            f"""SELECT DISTINCT u.id, u.name, u.emp_code
                FROM users u
                JOIN class_sessions cs ON cs.teacher_user_id = u.id
                JOIN timetables t ON t.id = cs.timetable_id
                WHERE t.branch_id IN ({ph}) AND cs.is_deleted=0
                ORDER BY u.name""",
            tuple(branch_ids))
    return render_template(
        'hod_performance_compare.html',
        user=user, branches=branches, teachers=teachers,
        teacher_id=teacher_id, form_a=form_a, form_b=form_b,
        teacher_forms=teacher_forms, comparison=comparison, error=error)


@bp.route('/history')
@role_required('hod')
def history():
    """Faculty results term by term for the HOD's departments (archived semesters are hidden)."""
    from . import analytics
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    args = analytics.history_args(request.args)
    args['term_status'] = 'active'      # archived semesters never reach the HOD
    branch_id = request.args.get('branch_id', type=int)
    scope_ids = [branch_id] if branch_id in branch_ids else branch_ids
    profiles = analytics.term_history(
        scope_ids, **args, phase_releases=hod_release.released_phase_map())
    return render_template(
        'hod_history.html', user=user, branches=branches, profiles=profiles,
        years=db.query('SELECT id, name FROM academic_years ORDER BY name DESC'),
        semesters=db.query('SELECT id, number FROM semesters ORDER BY number'),
        options=analytics.history_filter_options(scope_ids), args=args,
        branch_id=branch_id if branch_id in branch_ids else None)


# --------------------------------------------------------------------------- #
# Subject-wise multi-round teacher feedback comparison
# --------------------------------------------------------------------------- #
def _comparison_timetable(branch_ids, semester_id):
    codes = _timetable_code_options(branch_ids, semester_id)
    code = (request.args.get('timetable') or '').strip()
    if code and code not in codes:
        abort(400, 'Choose a timetable in the selected department and semester.')
    return codes, code


def _comparison_category():
    category = (request.args.get('category') or '').strip().lower()
    return category if category in ('main', 'second', 'lab') else ''


def _comparison_args():
    return (request.args.get('academic_year_id', type=int),
            request.args.get('semester_id', type=int),
            (request.args.get('q') or '').strip())


COMPARISON_ROLE_ORDER = {'main': 0, 'lab': 1, 'second': 2}


def _attach_phase_scores(profiles):
    """Group each subject's rounds by phase and set the phase-to-phase change.

    Keeps every score when several forms share a phase. Legacy titles may lack a phase.
    Returns the phase columns (phase key -> label)."""
    from . import analytics
    phase_columns = dict(services.PHASE_LABELS)
    for profile in profiles:
        for subject in profile['subjects']:
            grouped = {}
            for row in subject['rounds']:
                phase = row['phase'] or services.phase_from_title(row['title'])
                if phase not in services.PHASE_LABELS:
                    phase = 'other'
                    phase_columns[phase] = 'Other forms'
                grouped.setdefault(phase, []).append(row)
            subject['phase_scores'] = grouped
            # Multiple scores from the same phase do not measure a change across phases.
            if 'phase1' in grouped and 'phase2' in grouped:
                change = round(grouped['phase2'][-1]['score'] - grouped['phase1'][-1]['score'], 2)
                subject['net_change'] = change
                subject['net_trend'] = analytics.trend_label(change)
            elif 'phase1' in grouped or 'phase2' in grouped:
                subject['net_change'] = None
    return phase_columns


@bp.route('/comparison')
@role_required('hod')
def comparison():
    """Every teacher with closed rounds, with subject-wise round-to-round change."""
    from . import analytics
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    branch_id = hod_working_department_id(user)
    ay, sem, q = _comparison_args()
    category = _comparison_category()
    codes, timetable = _comparison_timetable(branch_ids, sem)
    years = db.query('SELECT id, name FROM academic_years ORDER BY name DESC')
    semesters = _semesters_with_data(branch_ids)
    # A department remembered from another page is not a comparison selection.
    show_results = bool((request.args.get('branch_id') and branch_id) or timetable
                        or any(y['id'] == ay for y in years)
                        or any(s['id'] == sem for s in semesters))
    profiles = analytics.build_teacher_profiles(
        branch_ids, academic_year_id=ay, semester_id=sem, q=q,
        phase_releases=hod_release.released_phase_map(), exclude_archived=True,
        timetable_code=timetable, comparison_category=category, separate_classes=True) if show_results else []
    phase_columns = _attach_phase_scores(profiles)
    from . import mailer
    phase_releases = hod_release.released_phase_map() if show_results else None
    bands = _band_data(branch_ids, None, ay, sem, None, category=category or None,
                       timetable_code=timetable, phase_releases=phase_releases, overall=True) if branch_ids and show_results else []
    for band in bands:
        # Count people once per band, retaining each assignment for mail and exports.
        teachers = {}
        for row in band['rows']:
            teachers.setdefault(row.get('teacher_user_id') or ('form', row['form_id']), []).append(row)
        band['teacher_count'] = len(teachers)
        if not category:
            band['teacher_groups'] = list(teachers.values())
    band_default = next((b['key'] for b in bands if b['count']),
                        bands[0]['key'] if bands else None)
    return render_template(
        'hod_comparison.html', user=user, all_branches=g.comparison_departments, show_results=show_results,
        branch_id=branch_id, profiles=profiles, phase_columns=phase_columns,
        years=years, semesters=semesters, timetable_codes=codes, timetable=timetable,
        filters={'academic_year_id': ay, 'semester_id': sem, 'q': q},
        filters_args={'academic_year_id': ay, 'semester_id': sem, 'q': q, 'branch_id': branch_id,
                      'timetable': timetable or None},
        bands=bands, band_default=band_default, category=category,
        default_subject=DEFAULT_BAND_SUBJECT,
        band_messages={b['key']: _default_message_for(b['key']) for b in bands},
        mail_ready=mailer.is_configured())



def _round_rows(branch_ids, academic_year_id=None, semester_id=None):
    """Every scored form in scope, with its class (timetable) id, for the round comparison."""
    rows = [dict(r) for r in _hod_active_scores(
        branch_ids, academic_year_id=academic_year_id, semester_id=semester_id, min_responses=1,
        phase_releases=hod_release.released_phase_map())]
    ids = [r['form_id'] for r in rows]
    if ids:
        ph = ','.join('?' * len(ids))
        tt = {x['id']: x['timetable_id'] for x in db.query(
            f'SELECT id, timetable_id FROM feedback_forms WHERE id IN ({ph})', tuple(ids))}
        for r in rows:
            r['timetable_id'] = tt.get(r['form_id'])
    return rows


def _chart_geometry(series):
    """SVG coordinates for one series: teacher line, department-average line, round dots."""
    import math
    rounds = series['rounds']
    dept = series['dept_average']
    values = [r['score'] for r in rounds] + list(dept.values())
    lo = max(0, math.floor(min(values) / 5) * 5 - 5)
    hi = min(100, math.ceil(max(values) / 5) * 5 + 5)
    if hi <= lo:
        hi = lo + 10
    width, height, pad_l, pad_r, pad_t, pad_b = series.get('width', 640), 260, 48, 24, 20, 40
    n = len(rounds)

    def x_at(i):
        if n == 1:
            return (pad_l + width - pad_r) / 2
        return pad_l + i * (width - pad_l - pad_r) / (n - 1)

    def y_at(v):
        return pad_t + (hi - v) / (hi - lo) * (height - pad_t - pad_b)

    teacher_pts = [(x_at(i), y_at(r['score']), r) for i, r in enumerate(rounds)]
    dept_pts = [(x_at(i), y_at(dept[r['round_no']]))
                for i, r in enumerate(rounds) if r['round_no'] in dept]
    ticks = []
    step = 5 if hi - lo <= 40 else 10
    for v in range(lo, hi + 1, step):
        ticks.append({'value': v, 'y': round(y_at(v), 1)})
    return {
        'width': width, 'height': height, 'pad_l': pad_l, 'pad_r': pad_r,
        'baseline': round(height - pad_b, 1),
        'ticks': ticks,
        'teacher_line': ' '.join(f'{x:.1f},{y:.1f}' for x, y, _ in teacher_pts),
        'dept_line': ' '.join(f'{x:.1f},{y:.1f}' for x, y in dept_pts),
        'dots': [{'x': round(x, 1), 'y': round(y, 1), 'label': f"Phase {r['round_no']}",
                  'score': r['score']} for x, y, r in teacher_pts],
        'dept_dots': [{'x': round(x, 1), 'y': round(y, 1)} for x, y in dept_pts],
    }


@bp.route('/comparison/rounds/<int:teacher_id>')
@role_required('hod')
def comparison_rounds(teacher_id):
    """Round-by-round comparison: one card per teacher + subject + class + category."""
    from . import round_comparison as rc
    user = current_user()
    branches = _hod_branches(user)
    branch_ids = [b['id'] for b in branches]
    if not branch_ids:
        abort(403)
    ay, sem, _q = _comparison_args()
    category = _comparison_category()
    _, timetable = _comparison_timetable(branch_ids, sem)
    rows = _round_rows(branch_ids, ay, sem)
    if timetable:
        rows = _restrict_rows_to_timetable(rows, _timetable_ids_for_code(branch_ids, sem, timetable))
    if category:
        rows = [row for row in rows if row.get('category') == category]
    all_series = rc.build_series(rows)
    mine = [s for s in all_series if s['teacher_user_id'] == teacher_id]
    teacher = db.query('SELECT id, name, emp_code FROM users WHERE id=?', (teacher_id,), one=True)
    if not teacher:
        abort(404)
    cards = []
    for s in mine:
        s['dept_average'] = rc.department_average_by_round(all_series, s)
        cards.append({
            'series': s,
            'headline': rc.headline(s),
            'rank': rc.department_rank(all_series, s),
            'questions': rc.question_comparison(s),
            'chart': _chart_geometry(s),
        })
    return render_template(
        'hod_round_comparison.html', user=user, teacher=teacher, cards=cards,
        filters={'academic_year_id': ay, 'semester_id': sem},
        comparison_args={'academic_year_id': ay, 'semester_id': sem, 'q': _q, 'timetable': timetable or None,
                         'branch_id': hod_working_department_id(user), 'category': category or None})

def _prepare_teacher_charts(profile, category):
    _attach_phase_scores([profile])
    for subject in profile['subjects']:
        subject.setdefault('role_label', {'main': 'Theory'}.get(category, category.title()) if category else 'Unspecified')
    # Theory faculty first, then Lab, then Second; then by subject and class.
    profile['subjects'].sort(key=lambda x: (
        COMPARISON_ROLE_ORDER.get((x.get('role_label') or '').lower(), 3),
        x.get('subject_name') or '', x.get('subject_code') or '', x.get('section') or ''))


@bp.route('/comparison/teacher/<int:teacher_id>')
@role_required('hod')
def comparison_teacher(teacher_id):
    from . import analytics
    user = current_user()
    branch_ids = [b['id'] for b in _hod_branches(user)]
    if not branch_ids:
        abort(403)
    ay, sem, _q = _comparison_args()
    category = _comparison_category()
    _, timetable = _comparison_timetable(branch_ids, sem)
    profile = analytics.profile_for_teacher(
        branch_ids, teacher_id, academic_year_id=ay, semester_id=sem,
        phase_releases=hod_release.released_phase_map(), exclude_archived=True,
        timetable_code=timetable, comparison_category=category, separate_classes=True)
    if not profile:
        abort(404)
    _prepare_teacher_charts(profile, category)
    return render_template('hod_comparison_teacher.html', user=user, profile=profile,
                           comparison_args={'academic_year_id': ay, 'semester_id': sem, 'q': _q, 'timetable': timetable or None,
                                            'branch_id': hod_working_department_id(user), 'category': category or None})


def _filter_comparison_profiles(profiles, band='', trend=''):
    """Keep only the subjects the Comparison page shows for a picked score band / trend tile.

    The page narrows its table in the browser; the PDF asks the same question here.
    Teachers left with no subject are dropped."""
    if not band and not trend:
        return profiles
    kept = []
    for profile in profiles:
        subjects = [
            s for s in profile['subjects']
            if (not band or (s.get('band') or {}).get('key') == band)
            and (not trend or (s['net_trend'] if s.get('net_change') is not None
                               else 'Single phase') == trend)]
        if subjects:
            kept.append(dict(profile, subjects=subjects))
    return kept


@bp.route('/comparison/pdf/<kind>')
@role_required('hod')
def comparison_pdf(kind):
    """PDF of one teacher (?teacher_id=) or of everyone in scope (kind='all')."""
    from datetime import datetime
    from flask import Response
    from . import analytics, reports
    user = current_user()
    branch_ids = [b['id'] for b in _hod_branches(user)]
    if not branch_ids:
        abort(403)
    ay, sem, q = _comparison_args()
    category = _comparison_category()
    _, timetable = _comparison_timetable(branch_ids, sem)
    if kind == 'teacher':
        teacher_id = request.args.get('teacher_id', type=int)
        if not teacher_id:
            abort(400)
        profile = analytics.profile_for_teacher(
            branch_ids, teacher_id, academic_year_id=ay, semester_id=sem,
            phase_releases=hod_release.released_phase_map(), exclude_archived=True,
            timetable_code=timetable, comparison_category=category)
        if not profile:
            abort(404)
        profiles = [profile]
        title = 'Subject-wise Feedback Comparison'
        fname = f'comparison_teacher_{teacher_id}.pdf'
    elif kind == 'all':
        # Built the way the Comparison page builds its table, so the file holds the same
        # rows: one block per subject and class, with the phase-to-phase change.
        profiles = analytics.build_teacher_profiles(
            branch_ids, academic_year_id=ay, semester_id=sem, q=q,
            phase_releases=hod_release.released_phase_map(), exclude_archived=True,
            timetable_code=timetable, comparison_category=category, separate_classes=True)
        _attach_phase_scores(profiles)
        for profile in profiles:
            for subject in profile['subjects']:
                subject.setdefault('role_label', {'main': 'Theory'}.get(category, category.title()) if category else 'Unspecified')
        profiles = _filter_comparison_profiles(
            profiles, (request.args.get('band') or '').strip(),
            (request.args.get('trend') or '').strip())
        title = 'Subject-wise Feedback Comparison'
        fname = 'comparison_all_teachers.pdf'
    else:
        abort(404)
    pdf = reports.build_comparison_pdf(
        profiles, title,
        generated_at=datetime.now().strftime('%d %b %Y %H:%M'))
    return Response(pdf, mimetype='application/pdf', headers={
        'Content-Disposition': f'inline; filename={fname}'})


# --------------------------------------------------------------------------- #
# Semester data import (own departments only)
# --------------------------------------------------------------------------- #
_OTHER_HOD = ('Timetable {} belongs to another HOD, so you cannot import into it. '
              'Remove it from the file or ask the Administrator.')


def _import_scope_problems(user, branches, sheets, raw, semester, year):
    """Why this HOD may not import these rows (empty list = allowed). Writes nothing."""
    codes = {b['code'] for b in branches}
    # Every sheet with a header row counts, even an empty one: the importer creates a
    # department for each of them.
    other = sorted(set(sheets) - codes)
    if other:
        return [f'Sheet(s) not in your department: {", ".join(other)}. Each sheet name '
                f'must be one of your department codes: {", ".join(sorted(codes))}.']
    # Only the sibling scope of the same public department can share a roll.
    # A different department is still a transfer, even if its semester is archived.
    siblings = {}
    for r in db.query('''SELECT DISTINCT b.code, other.code AS sibling FROM department_years y
            JOIN department_years z ON z.root_id=y.root_id
            JOIN branches b ON b.id=y.branch_id JOIN branches other ON other.id=z.branch_id'''):
        siblings.setdefault(r['code'], set()).add(r['sibling'])
    target = {r[6]: r[0] for r in raw}
    rolls = sorted(target)
    outside = set()
    for i in range(0, len(rolls), 500):
        chunk = rolls[i:i + 500]
        outside.update(row['roll'] for row in db.query(
            f"""SELECT u.roll AS roll, b.code AS existing_code FROM enrollments e
                JOIN users u ON u.id = e.student_user_id
                JOIN timetables t ON t.id = e.timetable_id
                JOIN branches b ON b.id = t.branch_id
                WHERE e.is_deleted=0 AND t.is_deleted=0
                  AND u.roll IN ({','.join('?' * len(chunk))})
                  AND b.code NOT IN ({','.join('?' * len(codes))})""",
            (*chunk, *sorted(codes)))
            if row['existing_code'] not in siblings.get(target[row['roll']], ()))
    if outside:
        return [f'{len(outside)} student(s) belong to another department '
                f'(e.g. {", ".join(sorted(outside)[:5])}). Ask the Administrator to '
                'import department transfers.']
    pairs = {(r[0], r[1]) for r in raw}
    taken = db.query(
        """SELECT b.code AS branch_code, t.code AS timetable_code
           FROM hod_allocations ha
           JOIN timetables t ON t.id = ha.timetable_id
           JOIN branches b ON b.id = t.branch_id
           JOIN semesters s ON s.id = t.semester_id
           JOIN academic_years ay ON ay.id = t.academic_year_id
           WHERE s.number=? AND ay.name=? AND ha.hod_user_id<>?""",
        (semester, year, user['id']))
    return [_OTHER_HOD.format(f'{r["branch_code"]} / {r["timetable_code"]}')
            for r in taken if (r['branch_code'], r['timetable_code']) in pairs]


def _claim_imported_timetables(user, claimed):
    """Hook run inside the import transaction.

    Re-checks ownership, then gives the imported timetables to an HOD who works from
    claimed allocations (otherwise they would be invisible to that HOD). An HOD with no
    allocations already sees the whole department, so none are created for them.
    """
    from .import_data import ImportErrorReport

    def hook(conn, timetable_ids, ay_id, sem_id, branch_ids):
        uses_allocations = conn.execute(
            'SELECT 1 FROM hod_allocations WHERE hod_user_id=? LIMIT 1',
            (user['id'],)).fetchone() is not None
        for (dept, code), tid in sorted(timetable_ids.items()):
            owner = conn.execute(
                'SELECT hod_user_id FROM hod_allocations WHERE timetable_id=?',
                (tid,)).fetchone()
            if owner:
                if owner[0] != user['id']:
                    raise ImportErrorReport([_OTHER_HOD.format(f'{dept} / {code}')])
                continue
            if not uses_allocations:
                continue
            br = branch_ids[dept]
            conn.execute(
                """INSERT INTO hod_allocations(
                       hod_user_id, academic_year_id, branch_id, semester_id,
                       timetable_id, created_by)
                   VALUES(?,?,?,?,?,?)""",
                (user['id'], ay_id, br, sem_id, tid, user['id']))
            conn.execute(
                """INSERT INTO allocation_history(
                       allocation_key, academic_year_id, branch_id, semester_id,
                       timetable_id, new_hod_user_id, action, actor_user_id, reason)
                   VALUES(?,?,?,?,?,?,'claim',?,'semester_import')""",
                (f'{ay_id}:{br}:{sem_id}:{tid}', ay_id, br, sem_id, tid,
                 user['id'], user['id']))
            claimed.append(f'{dept} / {code}')
    return hook


def _imported_terms(user, branches):
    """Data this HOD has already imported, grouped by academic year + semester.

    Read-only and scoped exactly like the rest of the HOD portal: only the HOD's own
    departments and, for an HOD who works from claimed allocations, only the claimed
    timetables.  Returns newest term first.
    """
    ids = [b['id'] for b in branches]
    if not ids:
        return []
    scope_sql, scope_args = timetable_scope_sql(user, 't.id')
    # Count distinct people and subjects at both levels. Keep enrollments separate
    # from sessions so students are never multiplied by the number of classes.
    counts = """COUNT(DISTINCT subject_code) AS subjects,
                COUNT(DISTINCT teacher_user_id) AS teachers,
                COUNT(DISTINCT second_teacher_user_id) AS second_faculty,
                COUNT(DISTINCT student_user_id) AS students"""
    rows = db.query(
        f"""WITH visible AS (
            SELECT t.id, t.code AS timetable, b.code AS branch, s.number AS semester,
                   ay.name AS academic_year,
                   CASE WHEN {lifecycle.archived_term_clause('t')}
                        THEN 1 ELSE 0 END AS archived
            FROM timetables t
            JOIN department_labels b ON b.id=t.branch_id
            JOIN semesters s ON s.id=t.semester_id
            LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
            WHERE t.is_deleted=0 AND t.branch_id IN ({','.join('?' * len(ids))}){scope_sql}
        ), records AS (
            SELECT v.id, v.academic_year, v.semester, cs.subject_code, cs.teacher_user_id,
                   sf.second_teacher_user_id, NULL AS student_user_id
            FROM visible v
            LEFT JOIN class_sessions cs ON cs.timetable_id=v.id AND cs.is_deleted=0
            LEFT JOIN second_faculty_assignments sf ON sf.session_id=cs.id
                 AND sf.timetable_id=v.id AND sf.status='confirmed' AND sf.second_emp_code<>''
            UNION ALL
            SELECT v.id, v.academic_year, v.semester, NULL, NULL, NULL, e.student_user_id
            FROM visible v JOIN enrollments e ON e.timetable_id=v.id AND e.is_deleted=0
        ), per_table AS (
            SELECT id, {counts} FROM records GROUP BY id
        ), per_term AS (
            SELECT academic_year, semester, {counts} FROM records GROUP BY academic_year, semester
        )
        SELECT v.*, p.subjects, p.teachers, p.second_faculty, p.students,
               a.subjects AS term_subjects, a.teachers AS term_teachers,
               a.second_faculty AS term_second_faculty, a.students AS term_students
        FROM visible v JOIN per_table p ON p.id=v.id
        JOIN per_term a ON a.semester=v.semester AND
            (a.academic_year=v.academic_year OR (a.academic_year IS NULL AND v.academic_year IS NULL))
        ORDER BY v.academic_year DESC, v.semester DESC, v.branch, v.timetable""",
        (*ids, *scope_args))
    terms, index = [], {}
    for r in rows:
        key = (r['academic_year'], r['semester'])
        term = index.get(key)
        if term is None:
            term = index[key] = {'academic_year': r['academic_year'],
                                 'semester': r['semester'], 'archived': True,
                                 'timetables': [], 'subjects': r['term_subjects'],
                                 'teachers': r['term_teachers'],
                                 'second_faculty': r['term_second_faculty'],
                                 'students': r['term_students']}
            terms.append(term)
        term['timetables'].append(r)
        term['archived'] = term['archived'] and bool(r['archived'])
    # One archive control per department of each semester (archiving is per department).
    by_term = {}
    for lt in lifecycle.list_terms(db.get_db(), branch_ids=ids):
        by_term.setdefault((lt['academic_year'], lt['semester']), []).append(lt)
    # The HOD cannot unarchive; the page shows the state of their request to the Administrator.
    unarchive = unarchive_requests.latest_by_term(db.get_db(), ids)
    for term in terms:
        term['branches'] = []
        for lt in by_term.get((term['academic_year'], term['semester']), []):
            state = _term_archive_state(user, lt)
            state['delete'] = _term_delete_state(user, lt['key'])
            latest = unarchive.get(tuple(lt['key']))
            state['unarchive_request'] = dict(latest) if latest else None
            term['branches'].append(state)
    return terms


def _term_delete_state(user, key, lock=False):
    """Recheck the exact selection under lock before deleting."""
    import hashlib
    from . import hod_import_delete as hid
    conn = db.get_db()
    forms = hid.form_ids(conn, key, lock)
    reasons = []
    if lifecycle.is_term_archived(conn, *key):
        reasons.append('This semester is archived and cannot be changed.')
    tt_ids = hid.timetable_ids(conn, key)
    if not tt_ids:
        reasons.append('No imported timetable data exists for this department and semester.')
    if conn.execute(
            'SELECT 1 FROM hod_allocations WHERE academic_year_id=? AND semester_id=? '
            'AND branch_id=? AND hod_user_id<>?', (*key, user['id'])).fetchone():
        reasons.append('This semester includes another HOD’s allocation.')
    for label, n in hid.blockers(conn, key):
        reasons.append(f'{n} {label} depend on this data.')
    allowed = scoped_timetable_ids(user)
    if allowed is not None and any(t not in set(allowed) for t in tt_ids):
        reasons.append('Some timetables of this semester belong to another HOD, so only the '
                       'Administrator can delete them.')
    snapshot = hashlib.sha256(str((tuple(key), sorted(tt_ids), forms)).encode()).hexdigest()
    return {'can_delete': not reasons, 'forms': len(forms), 'reasons': reasons,
            'snapshot': snapshot, 'timetables': len(tt_ids), 'form_ids': forms}


def _term_archive_state(user, term):
    """Can this HOD archive ``term`` (one department's semester) right now, and if not why?

    Archiving unlocks only when Phase 1 AND Phase 2 are completed (each has a closed form)
    and nothing is still open or in draft. The archive button is disabled until then.
    The same check runs again on the server when the button is pressed.
    """
    closed = term.get('phases_closed') or {}
    p1, p2 = bool(closed.get('phase1')), bool(closed.get('phase2'))
    state = {'token': term['token'], 'branch_code': term['branch_code'],
             'label': term['label'], 'phase1': p1, 'phase2': p2,
             'archived': term['status'] == lifecycle.ARCHIVED, 'can': False, 'reasons': []}
    if state['archived']:
        state['graduated'] = term.get('graduated')
        state['next_term'] = _next_term(term['semester'], term['academic_year'],
                                        department_years.last_semester(term['branch_id']))
        return state
    reasons = state['reasons']
    if not p1:
        reasons.append('Phase 1 is not completed yet (no closed Phase 1 form).')
    if not p2:
        reasons.append('Phase 2 is not completed yet (no closed Phase 2 form).')
    phase_reasons = len(reasons)
    reasons.extend(term['blockers'])
    allowed = scoped_timetable_ids(user)
    if allowed is not None:
        mine = set(allowed)
        others = [r['id'] for r in db.query(
            'SELECT id FROM timetables WHERE academic_year_id=? AND semester_id=? '
            'AND branch_id=? AND is_deleted=0', term['key']) if r['id'] not in mine]
        if others:
            reasons.append('Some timetables of this semester belong to another HOD, so '
                           'only the Administrator can archive it.')
    state['other_blockers'] = reasons[phase_reasons:]
    state['can'] = not reasons
    return state


@bp.route('/import/archive', methods=['POST'])
@role_required('hod')
def archive_semester():
    """Archive one of the HOD's own semesters once Phase 1 and Phase 2 are completed."""
    user = current_user()
    ids = [b['id'] for b in _hod_branches(user)]
    token = request.form.get('term', '')
    try:
        key = lifecycle.parse_term(token)
        conn = db.get_db()
        term = next((t for t in lifecycle.list_terms(
            conn, branch_ids=ids, academic_year_id=key[0], semester_id=key[1])
            if t['key'] == key), None)
        if term is None:
            raise lifecycle.LifecycleError(
                'You can only archive semesters of your own department.')
        state = _term_archive_state(user, term)
        if not state['can']:
            raise lifecycle.LifecycleError(
                f"{term['label']} cannot be archived yet.", state['reasons'])
        graduate = request.form.get('graduate') == '1'
        done = lifecycle.archive_terms(
            conn, [term['token']], user, graduate=graduate,
            note='B.Tech graduation confirmed by HOD' if graduate else 'Archived by the HOD from the Import page')
    except lifecycle.LifecycleError as exc:
        flash(str(exc), 'error')
        for problem in exc.problems:
            flash(problem, 'error')
        return redirect(url_for('hod.import_semester'))
    flash('Archived: ' + '; '.join(d['label'] for d in done) + '. All feedback, reports and '
          'history were kept; new feedback can no longer be opened for it.', 'success')
    unreached = unarchive_requests.notify_status(
        conn, [lifecycle.parse_term(d['token']) for d in done], 'archived', user,
        link=url_for('hod.import_semester', _external=True))
    if unreached:
        flash('The archive notice e-mail could not be sent to: ' + ', '.join(unreached) + '.',
              'warning')
    return redirect(url_for('hod.import_semester'))


@bp.route('/import/unarchive-request', methods=['POST'])
@role_required('hod')
def request_unarchive():
    """Ask the Administrator to unarchive the selected semesters of the HOD's department.

    A HOD can archive but never unarchive: this only records the requests (one reason,
    optional, for all of them). The HOD gets a "sent" e-mail, the Administrator a
    "received" e-mail, and the Administrator decides each request.
    """
    user = current_user()
    ids = [b['id'] for b in _hod_branches(user)]
    tokens = request.form.getlist('term')
    reason = request.form.get('reason')
    conn = db.get_db()
    try:
        if not tokens:
            raise lifecycle.LifecycleError('Select at least one archived semester.')
        if any(lifecycle.parse_term(t)[2] not in ids for t in tokens):
            raise lifecycle.LifecycleError(
                'You can only request this for semesters of your own department.')
        created, skipped = unarchive_requests.create_requests(conn, tokens, user, reason)
    except lifecycle.LifecycleError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('hod.import_semester'))
    for message in skipped:
        flash(message, 'warning' if created else 'error')
    if not created:
        return redirect(url_for('hod.import_semester'))
    labels = [c['label'] for c in created]
    flash(f'Your request to unarchive {"; ".join(labels)} was sent to the Administrator. '
          'You will be told by e-mail when it is approved or rejected.', 'success')
    unreached = unarchive_requests.notify_request(
        conn, labels, user, reason,
        hod_link=url_for('hod.import_semester', _external=True),
        admin_link=url_for('admin.semester_requests', _external=True))
    if unreached:
        flash('The request was saved, but the e-mail could not be sent to: '
              + ', '.join(unreached) + '.', 'warning')
    return redirect(url_for('hod.import_semester'))


@bp.route('/import/delete', methods=['POST'])
@role_required('hod')
def delete_import_term():
    """Delete this HOD's imported timetable data for one department and semester.

    Allowed only before Phase 1 is created and while nothing depends on the data.
    """
    from . import hod_import_delete as hid
    from . import import_data
    user = current_user()
    ids = [b['id'] for b in _hod_branches(user)]
    token = request.form.get('term', '')
    conn = db.get_db()
    try:
        key = lifecycle.parse_term(token)
        if key[2] not in ids:
            raise lifecycle.LifecycleError(
                'You can only delete imported data of your own department.')
        lifecycle.lock_lifecycle(conn)
        state = _term_delete_state(user, key, lock=True)
        if request.form.getlist('term') != [token] or request.form.get('confirm') != state['snapshot']:
            raise lifecycle.LifecycleError('Review the current semester and confirm your selection.')
        label = lifecycle.term_label(conn, *key)
        if not state['can_delete']:
            raise lifecycle.LifecycleError(f'{label} cannot be deleted.', state['reasons'])
        from .security import insert_audit
        removed = hid.delete_term_import(conn, key, state['form_ids'])
        insert_audit(conn, 'hod.import_term_deleted', 'timetables', None,
                     f'Deleted {label} ({token}): {removed}', user)
        conn.commit()
    except lifecycle.LifecycleError as exc:
        conn.rollback()
        flash(str(exc), 'error')
        for problem in exc.problems:
            flash(problem, 'error')
        return redirect(url_for('hod.import_semester'))
    except Exception:
        current_app.logger.exception('HOD deletion of imported timetable data failed')
        conn.rollback()
        flash('Deletion failed and was rolled back.', 'error')
        return redirect(url_for('hod.import_semester'))
    flash(f'Imported data for {label} was deleted ({removed["timetables"]} timetables, '
          f'{removed["forms"]} forms). Student and faculty accounts were kept.', 'success')
    return redirect(url_for('hod.import_semester'))


@bp.get('/import/student-rolls/<int:semester>')
@role_required('hod')
def imported_student_rolls(semester):
    """Match the distinct enrollment counts in _imported_terms, including archived terms."""
    user = current_user()
    ids = [b['id'] for b in _hod_branches(user)]
    if not ids:
        abort(403)
    scope, args = timetable_scope_sql(user, 't.id')
    year = request.args.get('year')
    filters = ['s.number=?', 'ay.name=?' if year is not None else 'ay.name IS NULL']
    params = [semester]
    if year is not None:
        params.append(year)
    if 'timetable' in request.args:
        tid = request.args.get('timetable', type=int)
        if not tid or not 0 < tid < 2**63:
            abort(400)
        filters.append('t.id=?')
        params.append(tid)
    rows = db.query(
        f"""SELECT DISTINCT u.id, COALESCE(NULLIF(TRIM(u.roll), ''), u.username) AS roll
            FROM timetables t
            JOIN department_labels b ON b.id=t.branch_id
            JOIN semesters s ON s.id=t.semester_id
            LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
            JOIN enrollments e ON e.timetable_id=t.id AND e.is_deleted=0
            JOIN users u ON u.id=e.student_user_id
            WHERE t.is_deleted=0 AND t.branch_id IN ({','.join('?' * len(ids))}){scope}
              AND {' AND '.join(filters)}
            ORDER BY roll, u.id""", (*ids, *args, *params))
    response = jsonify(rolls=[r['roll'] for r in rows])
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@bp.get('/import/teacher-assignments.pdf')
@role_required('hod')
def active_teacher_assignments():
    """Export the current assignments across the HOD's visible active terms."""
    from flask import Response
    from . import reports

    user = current_user()
    ids = [b['id'] for b in _hod_branches(user)]
    if not ids:
        abort(403)
    scope, args = timetable_scope_sql(user, 't.id')
    rows = db.query(
        f"""SELECT cs.id, ay.name AS academic_year, b.code AS department, sem.number AS semester,
                   t.code AS timetable, cs.period_no, cs.subject_code, cs.subject_name,
                   u.emp_code, u.name AS teacher, ts.lab_status, cs.course_type, ts.room,
                   su.emp_code AS second_code, su.name AS second_name,
                   (SELECT COUNT(DISTINCT ss.student_user_id) FROM session_students ss
                    JOIN users student ON student.id=ss.student_user_id AND student.is_active=1
                    WHERE ss.session_id=cs.id) AS eligible
            FROM timetables t
            JOIN department_labels b ON b.id=t.branch_id
            JOIN semesters sem ON sem.id=t.semester_id
            LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
            JOIN class_sessions cs ON cs.timetable_id=t.id AND cs.is_deleted=0
            JOIN users u ON u.id=cs.teacher_user_id AND u.is_active=1
            LEFT JOIN teacher_subject_settings ts ON ts.session_id=cs.id AND ts.teacher_user_id=u.id
            LEFT JOIN second_faculty_assignments sf ON sf.session_id=cs.id AND sf.timetable_id=t.id
                 AND sf.status='confirmed' AND sf.removed_at IS NULL AND ts.lab_status='available'
            LEFT JOIN users su ON su.id=sf.second_teacher_user_id AND su.is_active=1
            WHERE t.is_deleted=0 AND t.branch_id IN ({','.join('?' * len(ids))}){scope}
              AND NOT {lifecycle.archived_term_clause('t')}
            ORDER BY ay.name DESC, sem.number DESC, b.code, t.code, cs.subject_code, cs.id, sf.id""",
        (*ids, *args))
    if not rows:
        flash('No active teacher assignments are available to download.', 'warning')
        return redirect(url_for('hod.import_semester'))
    data = reports.active_assignments_pdf(rows)
    audit('hod.assignments.download', 'class_sessions', None,
          f'Active teaching sessions: {len({r["id"] for r in rows})}')
    return Response(data, mimetype='application/pdf', headers={
        'Content-Disposition': 'attachment; filename="active-teacher-assignments.pdf"',
        'Cache-Control': 'private, no-store'})


def _semester_sheets(book, code, name, title=None):
    """Add one department's two sheets in the import template layout.

    Shared by the blank template and the semester download so the two cannot drift apart.
    """
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    def header(ws, row, labels, widths):
        for i, (label, width) in enumerate(zip(labels, widths), 1):
            column = ws.column_dimensions[ws.cell(row, i).column_letter]
            column.width = width
            column.number_format = '@'
            cell = ws.cell(row, i, label)
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor='00539B')
        ws.row_dimensions[row].height = 24
        ws.freeze_panes = f'A{row + 1}'

    def choices(ws, cells, values):
        rule = DataValidation(type='list', formula1=f'"{values}"', allow_blank=True)
        ws.add_data_validation(rule)
        rule.add(cells)

    # Student sheet: three title rows, then one row per student and subject.
    sheet = book.create_sheet(title or code)
    for row, text in ((2, 'Time Table Selection List'), (3, f'{code}, {name}')):
        sheet.cell(row, 1, text).font = Font(bold=True)
        sheet.cell(row, 1).alignment = Alignment(horizontal='center')
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
    header(sheet, 4, ['S.No', 'Time Table', 'Course Code', 'Course Name', 'Emp.Code',
                      'Emp.Name', 'Roll.No', 'Room No'],
           (8, 19, 18, 36, 14, 32, 18, 14))

    # Lab sections only: one row per timetable, subject and theory teacher.
    second = book.create_sheet(f'{code[:16]} Second Faculty')
    header(second, 1, ['S.No', 'Time Table', 'Course Code', 'Course Name', 'Theory Emp.Code',
                       'Lab', 'Course Type', 'Second Emp.Code', 'Second Emp.Name', 'Room No'],
           (8, 19, 18, 36, 18, 10, 14, 23, 40, 14))
    choices(second, 'F2:F1048576', 'YES,NO')
    choices(second, 'G2:G1048576', 'I,L')
    return sheet, second


@bp.get('/import/export/<int:semester>.xlsx')
@role_required('hod')
def export_imported_semester(semester):
    """Download an imported semester as it stands now, in the import template layout.

    Per department: a student sheet and a Second Faculty sheet, so the file can be edited and
    imported again. Scoped exactly like the roll lists: only the HOD's own departments and,
    for an HOD working from claimed allocations, only the claimed timetables.
    """
    from io import BytesIO
    from flask import send_file
    from openpyxl import Workbook

    user = current_user()
    ids = [b['id'] for b in _hod_branches(user)]
    if not ids:
        abort(403)
    scope, args = timetable_scope_sql(user, 't.id')
    year = request.args.get('year')
    filters = ['sem.number=?', 'ay.name=?' if year is not None else 'ay.name IS NULL']
    params = [semester] + ([year] if year is not None else [])
    rows = db.query(
        f"""SELECT b.code AS department, b.name AS department_name, t.code AS timetable,
                   cs.subject_code, cs.subject_name, u.emp_code, u.name AS teacher,
                   cs.id AS session_id, cs.course_type, ts.lab_status, ts.room,
                   sf.room AS second_room,
                   su.emp_code AS second_code, su.name AS second_name,
                   COALESCE(NULLIF(TRIM(st.roll), ''), st.username) AS roll
            FROM timetables t
            JOIN department_labels b ON b.id=t.branch_id
            JOIN semesters sem ON sem.id=t.semester_id
            LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
            JOIN class_sessions cs ON cs.timetable_id=t.id AND cs.is_deleted=0
            JOIN users u ON u.id=cs.teacher_user_id
            JOIN session_students ss ON ss.session_id=cs.id
            JOIN users st ON st.id=ss.student_user_id
            LEFT JOIN teacher_subject_settings ts ON ts.session_id=cs.id AND ts.teacher_user_id=u.id
            LEFT JOIN second_faculty_assignments sf ON sf.session_id=cs.id AND sf.timetable_id=t.id
                 AND sf.status='confirmed' AND sf.removed_at IS NULL
            LEFT JOIN users su ON su.id=sf.second_teacher_user_id
            WHERE t.is_deleted=0 AND t.branch_id IN ({','.join('?' * len(ids))}){scope}
              AND {' AND '.join(filters)}
            ORDER BY b.code, t.code, cs.subject_code, cs.id, roll, su.emp_code""", (*ids, *args, *params))
    if not rows:
        flash('There is no imported data to download for that semester.', 'warning')
        return redirect(url_for('hod.import_semester'))
    # A session with several Second Faculty returns one query row per person.
    sessions = {}
    for r in rows:
        s = sessions.setdefault(r['session_id'], {'row': r, 'rolls': {}, 'seconds': {}})
        s['rolls'][r['roll']] = True
        if r['second_code']:
            s['seconds'].setdefault(r['second_code'], (r['second_name'], r['second_room']))
    book = Workbook()
    book.remove(book.active)
    sheets = {}
    for s in sessions.values():
        r = s['row']
        code = r['department']
        if code not in sheets:
            sheets[code] = _semester_sheets(book, code, r['department_name'] or code, code[:31])
        sheet, second = sheets[code]
        for roll in s['rolls']:
            sheet.append([sheet.max_row - 3, r['timetable'], r['subject_code'], r['subject_name'],
                          r['emp_code'], r['teacher'], roll, r['room'] or ''])
        lab = r['lab_status'] == 'available'
        if lab or s['seconds'] or r['course_type']:
            people = s['seconds'].items()
            second.append([second.max_row, r['timetable'], r['subject_code'], r['subject_name'],
                           r['emp_code'], 'YES' if lab else 'NO', r['course_type'] or '',
                           ';'.join(c for c, _v in people),
                           ';'.join(v[0] or c for c, v in people),
                           next((v[1] for _c, v in people if v[1]), None) or r['room'] or ''])
    out = BytesIO()
    book.save(out)
    out.seek(0)
    label = f"semester-{semester}-{(year or 'term').replace('/', '-')}"
    audit('hod.import.export', 'timetables', None,
          f'Downloaded imported data for semester {semester} {year or ""}: {sum(len(s['rolls']) for s in sessions.values())} rows')
    return send_file(out, as_attachment=True, download_name=f'imported-{label}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     max_age=0)


@bp.get('/import/template/<int:branch_id>.xlsx')
@role_required('hod')
def import_template(branch_id):
    """Download a blank timetable sheet for an assigned department."""
    from io import BytesIO
    from flask import send_file
    from openpyxl import Workbook
    branch = next((b for b in _hod_branches(current_user()) if b['id'] == branch_id), None)
    if branch is None:
        abort(403)
    from .department_years import describe
    public = describe([branch])[0]
    code, name = public['code'], public['name']
    # "<code> Second Faculty" must also fit Excel's 31-character sheet name limit.
    book = Workbook()
    book.remove(book.active)
    try:
        if len(code) > 16:
            raise ValueError
        _semester_sheets(book, code, name)
    except ValueError:
        flash('Contact Admin to set a department code valid as an Excel sheet name.', 'warning')
        return redirect(url_for('hod.import_semester'))
    output = BytesIO()
    book.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name=f'{code}-semester-template.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


def _next_term(number, year, last=8):
    if not year or not year[:4].isdigit() or not 1 <= number < last:
        return None
    start = int(year[:4]) + (number % 2 == 0)
    return number + 1, f'{start:04d}-{(start + 1) % 100:02d}'


def _check_promotion(user, branches, token, raw, semester, year):
    """Validate the archived roster both at preview and inside the import transaction."""
    from .import_data import ImportErrorReport

    try:
        key = lifecycle.parse_term(token)
    except lifecycle.LifecycleError:
        raise ImportErrorReport(['Select a valid archived semester.'])
    dept = next((b['code'] for b in branches if b['id'] == key[2]), None)
    if not dept or {r[0] for r in raw} != {dept} or not lifecycle.is_term_archived(
            db.get_db(), *key):
        raise ImportErrorReport(['Choose an archived semester from the same department.'])
    scope, args = timetable_scope_sql(user, 't.id')
    rows = db.query(
        f"""SELECT DISTINCT u.roll, u.is_active, s.number, ay.name FROM timetables t
            JOIN enrollments e ON e.timetable_id=t.id
            JOIN users u ON u.id=e.student_user_id
            JOIN semesters s ON s.id=t.semester_id
            JOIN academic_years ay ON ay.id=t.academic_year_id
            WHERE t.academic_year_id=? AND t.semester_id=? AND t.branch_id=?
              AND e.is_deleted=0 AND t.is_deleted=0{scope}""", (*key, *args))
    if not rows or _next_term(rows[0]['number'], rows[0]['name'],
                                      department_years.last_semester(key[2])) != (semester, year):
        raise ImportErrorReport(['Select the next semester and academic year for this class.'])
    if any(not r['is_active'] for r in rows):
        raise ImportErrorReport(['The archived class includes inactive students. Contact Admin.'])
    expected = {r['roll'] for r in rows}
    uploaded = {r[6] for r in raw}
    if expected != uploaded:
        raise ImportErrorReport([
            f'Roll numbers must match the archived class. {len(expected - uploaded)} missing, '
            f'{len(uploaded - expected)} unexpected. Check the workbook.'])


@bp.post('/import/clear-stuck/<int:import_id>')
@role_required('hod')
def clear_stuck_import(import_id):
    """Remove an unfinished import entry so the file can be imported again."""
    from .import_data import clear_stuck_timetable_import
    name = clear_stuck_timetable_import(db.get_db(), import_id)
    if name:
        audit('import_clear_stuck', 'timetable', import_id, name)
        flash('Unfinished import removed. Choose the file and import it again.', 'success')
    else:
        flash('Only an import unfinished for more than an hour can be removed.', 'error')
    return redirect(url_for('hod.import_semester'))


@bp.route('/import', methods=['GET', 'POST'])
@role_required('hod')
def import_semester():
    """Check or import a semester timetable workbook for the HOD's own department(s)."""
    from .admin import _current_academic_year
    from .import_data import (ImportErrorReport, read_upload, run_upload_import,
                              summarize, validate_semester_year)

    user = current_user()
    branches = _hod_branches(user)
    if not branches:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    from .department_years import describe, remap
    public = describe(branches)
    branches = [dict(b, code=b['storage']) for b in public]
    source = request.form.get('promote_from', '')
    form = {'semester': request.form.get('semester', ''),
            'academic_year': request.form.get('academic_year') or _current_academic_year()}
    form['promote_from'] = source
    form['btech'] = bool(source)  # BTECH_ departments are recognised by their code
    ctx = {'branches': public, 'allowed_semesters': sorted({s for b in public for s in b['semesters']}),
           'form': form, 'preview': None, 'result': None,
           'problems': []}

    def page(status=200):
        # Re-read on every render so a just-finished import shows up immediately.
        ctx['imported'] = _imported_terms(user, branches)
        from .import_data import stuck_timetable_imports
        ctx['stuck'] = [i for i in stuck_timetable_imports(db.get_db())
                        if i['semester'] in ctx['allowed_semesters']]
        existing = {(b['branch_code'], t['semester'], t['academic_year'])
                    for t in ctx['imported'] for b in t['branches']}
        ctx['promotions'] = [b for t in ctx['imported'] for b in t['branches']
                             if b.get('next_term') and (b['branch_code'], *b['next_term']) not in existing
                             and any(x['storage'] == b['branch_code'] and b['next_term'][0] in x['semesters']
                                     for x in public)]
        labels = {b['storage']: b['code'] for b in public}
        for t in ctx['imported']:
            for b in t['branches']:
                key = b['branch_code']
                b['branch_code'] = labels.get(key, key)
                b['label'] = b['label'].replace(key, b['branch_code'])
        return render_template('hod_import.html', **ctx), status

    if request.method == 'GET':
        return page()
    upload = request.files.get('workbook')
    try:
        semester, year = validate_semester_year(form['semester'], form['academic_year'])
        raw, branch_names, report = read_upload(upload)
    except ImportErrorReport as exc:
        ctx['problems'] = exc.problems
        return page(400)

    mapping = {b['code']: b['storage'] for b in public if semester in b['semesters']}
    problems = []
    for code in branch_names:
        if code not in mapping:
            if any(b['code'] == code for b in public):
                problems.append(f'{code}: Semester {semester} is outside your assigned years.')
            else:
                problems.append(f'Sheet(s) not in your department: {code}.')
    if not problems:
        raw, branch_names, report['extras'] = remap(raw, branch_names, report.get('extras') or {}, mapping)
        problems = _import_scope_problems(user, branches, branch_names, raw, semester, year)
    if problems:
        audit('hod.import_refused', 'timetable', None,
              f'{upload.filename} -> semester {semester}, {year}')
        ctx['problems'] = problems + ['Nothing was imported.']
        return page(403)
    if source:
        try:
            _check_promotion(user, branches, source, raw, semester, year)
            if db.query(
                    """SELECT 1 FROM timetables t JOIN semesters s ON t.semester_id=s.id
                       JOIN academic_years ay ON t.academic_year_id=ay.id
                       JOIN branches b ON t.branch_id=b.id
                       WHERE t.is_deleted=0 AND s.number=? AND ay.name=? AND b.code=?""",
                    (semester, year, raw[0][0]), one=True):
                raise ImportErrorReport(['This department already has data for the next semester.'])
        except ImportErrorReport as exc:
            ctx['problems'] = exc.problems
            return page(422)
    counts = summarize(raw, report)
    if request.form.get('action') != 'import':
        ctx['preview'] = counts
        return page()

    claimed = []
    claim = _claim_imported_timetables(user, claimed)

    added = set()

    def before_commit(conn, timetable_ids, ay_id, sem_id, branch_ids, new_pairs):
        if source:
            _check_promotion(user, branches, source, raw, semester, year)
        claim(conn, timetable_ids, ay_id, sem_id, branch_ids)
        from .feedback_categories import extend_open_forms
        added.update(extend_open_forms(conn, new_pairs))
        if form['btech']:
            conn.executemany('UPDATE timetables SET is_btech=1 WHERE id=?',
                             [(tid,) for tid in timetable_ids.values()])

    status, problems, _stats = run_upload_import(
        current_app._get_current_object(), raw, branch_names, report, semester, year,
        upload.filename, before_commit=before_commit)
    if problems:
        # The Admin sees the raw error; an HOD gets no database details (it is logged).
        ctx['problems'] = (['Import failed and nothing was saved. Contact the Administrator.']
                           if status == 500 else problems)
        return page(status)
    mail = form_open_mail.notify_opened({fid for fid, _ in added}, only_pairs=added) if added else {}
    audit('hod.import_timetable', 'timetable', None,
          f"{upload.filename} -> semester {semester}, {year}, "
          f"{', '.join(sorted(branch_names))}: {counts['rows']} rows, "
          f"{counts['students']} students")
    # summarize() holds this file's own counts, not the system-wide totals.
    ctx['result'] = dict(counts, semester=semester, academic_year=year,
                         filename=upload.filename, warnings=report['warnings'],
                         claimed=claimed, open_mail=mail, open_assignments=len(added),
                         new_student_accounts=_stats['new_student_accounts'],
                         new_enrollments=_stats['new_enrollments'],
                         new_session_eligibility=_stats['new_session_eligibility'])
    return page()
