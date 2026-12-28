"""HOD Feedback modules (Main + Lab) and shared helpers.

Main (Module A): category=main, keyed by class_sessions.id.
Lab (Module C): category=lab, keyed by class_sessions.id, only sessions with
teacher_subject_settings.lab_status = available (Phase 5B).
"""
from __future__ import annotations

import json

from flask import (current_app, Blueprint, abort, flash, g, jsonify, redirect, render_template,
                   request, url_for)

from . import category_forms, db, dean_requests, form_open_mail, services
from . import semester_lifecycle as lifecycle
from .feedback_categories import (LAB, MAIN, SECOND, ScopeError, eligible_count,
                                   eligible_students, resolve_scope)
from .security import (audit, current_user, hod_working_department_id, pick_department, role_required,
                       scoped_branch_ids_or_none, scoped_branches,
                       scoped_timetable_ids, timetable_scope_sql)

bp = Blueprint('hod_feedback', __name__, url_prefix='/hod/feedback')


def _creation_route(path, **options):
    """Share the wizard handlers while keeping the two portals separately authorized."""
    from . import admin

    def register(view):
        @admin.bp.route('/forms/department/<int:dean_id>/<int:hod_id>/<int:department_id>' + path,
                        endpoint='feedback_' + view.__name__, **options)
        @admin.admin_only
        def admin_view(dean_id, hod_id, department_id):
            g.form_hod, g.form_department = admin.feedback_scope(dean_id, hod_id, department_id)
            g.form_selection = request.view_args
            return view()

        return bp.route(path, **options)(role_required('hod')(view))
    return register


def _wizard_url(endpoint, **kwargs):
    if 'form_selection' in g:
        if endpoint == 'hod.dashboard':
            return url_for('admin.forms') if '_anchor' in kwargs else url_for('admin.form_new', **g.form_selection)
        if endpoint == 'hod.api_question_set_create':
            return ''
        return url_for('admin.feedback_' + endpoint.split('.')[1], **g.form_selection, **kwargs)
    return url_for(endpoint, **kwargs)


def _back_link(kind):
    """(label, url) of the "Back" button on a create screen: Theory goes back to the
    overview, Lab to the Theory screen, Second Faculty to the Lab screen (a guided run
    keeps its ?batch=1)."""
    extra = {'batch': 1} if request.args.get('batch') == '1' else {}
    semester_id = request.args.get('semester_id', type=int)     # chosen on the Overview
    if semester_id:
        extra['semester_id'] = semester_id
    if kind == 'lab':
        return 'Back to Theory Faculty', _wizard_url('hod_feedback.main_create', **extra)
    if kind == 'second':
        return 'Back to Lab Faculty', _wizard_url('hod_feedback.lab_create', **extra)
    return 'Back to overview', _wizard_url('hod.dashboard', **extra if semester_id else {})


def _hod_or_abort():
    if 'form_hod' in g:
        return g.form_hod, [g.form_department], [g.form_department['id']]
    user = current_user()
    if not user or user['role'] != 'hod':
        abort(403)
    branches = scoped_branches(user)
    if not branches:
        return user, [], []
    return user, branches, [b['id'] for b in branches]


def _dept_scope(raw=None):
    """``(user, branches, selected, scope_ids)`` for one request.

    ``selected`` is the Department picked with ``?branch_id=`` (the same shared value the
    HOD overview selector uses, see ``security.pick_department``), or None for "All
    departments".  A value that is not one of this HOD's own departments is ignored, and
    the check runs again on every request.  ``scope_ids`` is what every list/query must
    use: just the picked department, else all of the HOD's departments.
    """
    user, branches, branch_ids = _hod_or_abort()
    if 'form_hod' in g:
        if raw is not None and str(raw) != str(branch_ids[0]):
            abort(403)
        return user, branches, branch_ids[0], branch_ids
    if raw is None:
        raw = request.args.get('branch_id')
    # Hiding archived terms in the picker must never expand the data query.
    working = hod_working_department_id(user)
    if working and raw and str(working) != str(raw):
        abort(403)
    selected = pick_department(branches, working or raw)
    return user, branches, selected, ([selected] if selected else branch_ids)


def _pickable_branches(branches):
    """The HOD's departments minus those whose every semester is archived."""
    if not branches:
        return branches
    keep = lifecycle.branches_with_active_terms(db.get_db(), [b['id'] for b in branches])
    return [b for b in branches if b['id'] in keep]


def _dept_ctx(branches, selected):
    """Template context for the shared DEPARTMENT block."""
    options = _pickable_branches(branches)
    if selected and not any(b['id'] == selected for b in options):
        options = [b for b in branches if b['id'] == selected]
    return dict(dept_branches=options, dept_selected=selected)


def _check_one_department(branch_ids, selected, pairs, what='sections'):
    """Server-side "a form belongs to ONE department" rule (never trust the browser).

    ``pairs`` is ``[(item_id, branch_id_or_None)]`` for everything the request names.
    Returns None when fine, else ``(message, http_status)``:
      * 403 when any item is unknown / outside the HOD's scoped branches (branch None),
      * 400 when the items belong to more than one branch,
      * 400 when a department was chosen and the items are not in it.
    """
    found = set()
    for _item, branch in pairs:
        if branch is None or branch not in branch_ids:
            return f'One or more {what} are outside your department scope.', 403
        found.add(branch)
    if len(found) > 1:
        return (f'A form can only contain {what} from one department. '
                f'Select {what} from a single department.'), 400
    if selected is not None and found and found != {selected}:
        return f'The selected {what} do not belong to the chosen department.', 400
    return None


def _session_in_scope(user, session_id):
    if not session_id:
        return None
    try:
        sid = int(session_id)
    except (TypeError, ValueError):
        return None
    row = services.session(sid)
    if not row:
        return None
    row = dict(row)
    allowed = scoped_branch_ids_or_none(user) or []
    if row.get('branch_id') not in allowed:
        return None
    tts = scoped_timetable_ids(user)
    if tts is not None and row.get('timetable_id') not in tts:
        return None
    return row


def _list_main_sessions(branch_ids, subject_q=None, section_q=None, faculty_q=None):
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    args = list(branch_ids)
    # Sessions of an archived semester are history: never offered for new forms.
    where = [f't.branch_id IN ({ph})', 'cs.is_deleted=0', 't.is_deleted=0', 'u.is_active=1',
             "COALESCE(cs.course_type, '') <> 'L'",
             'NOT ' + lifecycle.archived_term_clause('t')]
    _tt_sql, _tt_args = timetable_scope_sql(g.get('form_hod') or current_user(), 't.id')
    if _tt_sql:
        where.append(_tt_sql[5:])
        args.extend(_tt_args)
    if subject_q:
        where.append('(cs.subject_code LIKE ? OR cs.subject_name LIKE ?)')
        like = f'%{subject_q}%'
        args.extend([like, like])
    if section_q:
        where.append('(t.code LIKE ? OR t.name LIKE ?)')
        like = f'%{section_q}%'
        args.extend([like, like])
    if faculty_q:
        where.append('(u.name LIKE ? OR u.emp_code LIKE ?)')
        like = f'%{faculty_q}%'
        args.extend([like, like])
    sql = f"""
        SELECT cs.id AS session_id, cs.subject_code, cs.subject_name, cs.period_no,
               u.id AS teacher_user_id, u.name AS teacher_name, u.emp_code AS teacher_emp_code,
               t.id AS timetable_id, t.code AS section_code, t.name AS section_name,
               t.academic_year_id, t.semester_id, t.branch_id, b.code AS branch_code, (SELECT label FROM semesters WHERE id = t.semester_id) AS semester_label, b.name AS branch_name,
               s.room, s.lab_status,
               (SELECT COUNT(*) FROM session_students ss
                  JOIN users stu ON stu.id = ss.student_user_id AND stu.is_active = 1
                 WHERE ss.session_id = cs.id) AS eligible_count,
               (SELECT COUNT(*) FROM feedback_forms ff
                 WHERE ff.session_id = cs.id AND ff.category = 'main'
                   AND ff.is_deleted = 0 AND ff.status IN ('draft', 'open')) AS live_main_forms
        FROM class_sessions cs
        JOIN users u ON u.id = cs.teacher_user_id
        JOIN timetables t ON t.id = cs.timetable_id
        JOIN branches b ON b.id = t.branch_id
        LEFT JOIN teacher_subject_settings s ON s.session_id = cs.id
        WHERE {' AND '.join(where)}
        ORDER BY LOWER(cs.subject_code), LOWER(u.name), t.code, cs.id
    """
    return [dict(r) for r in db.query(sql, tuple(args))]


def _group_by_subject(rows):
    subjects = {}
    for r in rows:
        code = r['subject_code'] or ''
        sub = subjects.setdefault(code, {
            'subject_code': code,
            'subject_name': r['subject_name'] or code,
            'teachers': {},
            'session_count': 0,
            'eligible_total': 0,
        })
        tid = r['teacher_user_id']
        teach = sub['teachers'].setdefault(tid, {
            'teacher_user_id': tid,
            'teacher_name': r['teacher_name'],
            'teacher_emp_code': r['teacher_emp_code'],
            'sections': [],
        })
        teach['sections'].append({
            'session_id': r['session_id'],
            'section_code': r['section_code'],
            'section_name': r['section_name'],
            'branch_code': r['branch_code'],
            'academic_year_id': r.get('academic_year_id'),
            'semester_id': r.get('semester_id'),
            'semester_label': r.get('semester_label') or '',
            'branch_id': r['branch_id'],
            'period_no': r['period_no'],
            'room': r['room'],
            'lab_status': r['lab_status'],
            'eligible_count': r['eligible_count'] or 0,
            'live_main_forms': r['live_main_forms'] or 0,
        })
        sub['session_count'] += 1
        sub['eligible_total'] += r['eligible_count'] or 0
    out = []
    for sub in subjects.values():
        sub['teachers'] = list(sub['teachers'].values())
        out.append(sub)
    return out


_TEACHING_SETS = ('shared-phase1', 'shared-phase2')
_CATEGORY_SETS = {
    MAIN: _TEACHING_SETS + ('shared-crt',),
    SECOND: _TEACHING_SETS,
    LAB: ('shared-lab',),
}


def _question_sets_payload(user_id, category=None):
    # Private, independent sets are category-neutral. Edited shared sets keep
    # their original base_key even when their id becomes numeric.
    if 'form_hod' in g:
        own, shared = [], services.shared_question_sets()
    else:
        own = [x for x in services.question_sets_for(user_id) if not x.get('base_key')]
        shared = services.effective_shared_sets(user_id)
    if category is not None:
        allowed = _CATEGORY_SETS[category]
        shared = [s for s in shared if (s.get('base_key') or s['id']) in allowed
                  or s.get('category') in ('all', category)]
    return shared + own


def _questions_from_set(user_id, set_id, category=None):
    # Shared phase sets use string keys ('shared-phase1'); own sets use integer ids.
    if set_id is None or str(set_id).strip() == '':
        return None
    sid = str(set_id).strip()
    for s in _question_sets_payload(user_id, category):
        if str(s['id']) == sid:
            return s.get('questions') or []
    return None


def _apply_form_question_changes(questions, exclude, extra):
    """Per-form tweaks on top of a question set: leave some questions out (by
    position) and append extra questions that exist only in this form.  The set
    itself is never modified."""
    skip = set()
    for x in (exclude if isinstance(exclude, list) else []):
        try:
            skip.add(int(x))
        except (TypeError, ValueError):
            continue
    out = [q for i, q in enumerate(questions or []) if i not in skip]
    rating_opts = [dict(o) for o in services.SCALE_PRESETS['five_point']['options']]
    for q in (extra if isinstance(extra, list) else [])[:20]:
        if not isinstance(q, dict):
            continue
        text = ' '.join(str(q.get('text') or '').split())[:1000]
        if not text:
            continue
        if q.get('qtype') == 'text':
            out.append({'text': text, 'qtype': 'text', 'is_required': False, 'options': []})
        else:
            out.append({'text': text, 'qtype': 'rating', 'is_required': True,
                        'options': [dict(o) for o in rating_opts]})
    return out


def _wizard_options(data, questions):
    """Options the shared create wizard sends for every category (Main, Second, Lab).

    Returns ``(questions, phase, title, auth_required, error)``.  Mirrors what the Main
    create API does so the three wizards behave identically: per-form question
    tweaks, Phase 1 / Phase 2 / custom name, and the authenticator-code switch."""
    questions = _apply_form_question_changes(
        questions, data.get('exclude_questions'), data.get('extra_questions'))
    if not questions:
        return None, None, None, None, 'Keep at least one question in the form.'
    title_in = (data.get('title') or '').strip()
    phase = None
    phase_choice = (data.get('phase') or '').strip().lower()
    if phase_choice in services.PHASE_LABELS:
        phase = phase_choice
        title_in = services.PHASE_LABELS[phase]
    else:
        phase = services.phase_from_title(title_in)
        if phase:
            title_in = services.PHASE_LABELS[phase]
    auth_required = data.get('auth_required')
    auth_required = None if auth_required is None else bool(auth_required)
    return questions, phase, title_in, auth_required, None


def _allow_extras():
    return 'form_hod' in g or services.hod_extras_allowed()


def _extras_forbidden(*steps):
    # Check the full batch before publishing even the first form.
    return any(step.get('extra_questions') or step.get('lab_extra_questions')
               for step in steps) and not _allow_extras()


def _extras_error():
    return jsonify(ok=False, error='Admin has disabled extra questions. Reload and review the form.'), 403


def _wizard_context(user, category, **extra):
    """Template context shared by the Second and Lab create wizards."""
    ctx = dict(
        allow_extras=_allow_extras(),
        question_sets_json=json.dumps(_question_sets_payload(user['id'], category)),
        presets_json=json.dumps(services.SCALE_PRESETS),
        default_instructions=services.DEFAULT_INSTRUCTIONS,
        api_qsets=_wizard_url('hod.api_question_set_create'),
        api_qsets_list=_wizard_url('hod_feedback.api_question_sets', category=category),
        overview_url=_wizard_url('hod.dashboard'),
        forms_url=_wizard_url('hod.dashboard', _anchor='sec-recent'),
        back_label=_back_link(category)[0], back_url=_back_link(category)[1],
    )
    ctx.update(extra)
    return ctx


def _students_with_names(sc):
    """Eligible students as ``[{'roll', 'name'}]`` for the authorised preview.

    ``eligible_students()`` does not return names, so look them up (same approach as
    the Main preview).  Imported students whose name equals the roll are shown once."""
    elig = eligible_students(sc)
    uids = [x['id'] for x in elig if x.get('id') is not None]
    names = {}
    for i in range(0, len(uids), 400):
        chunk = uids[i:i + 400]
        for r in db.query(
                f"SELECT id, name FROM users WHERE id IN ({','.join('?' * len(chunk))})",
                tuple(chunk)):
            names[r['id']] = r['name'] or ''
    return [{'roll': x.get('roll') or '', 'name': names.get(x.get('id'), '')} for x in elig]


def _wizard_deadline(user, phase, raw, session_ids):
    """Resolve from real timetable terms, ignoring posted dates for Dean requests."""
    if phase and session_ids:
        limits = dean_requests.deadlines(user['id'])
        if limits:
            marks = ','.join('?' for _ in session_ids)
            terms = db.query(f"""SELECT DISTINCT t.academic_year_id, t.semester_id
                                  FROM class_sessions cs JOIN timetables t ON t.id=cs.timetable_id
                                  WHERE cs.id IN ({marks})""", tuple(session_ids))
            dates = {limits.get((r['academic_year_id'], r['semester_id'], phase)) for r in terms}
            if len(dates) > 1:
                return None, 'Select one semester at a time when Dean deadlines differ.'
            if dates and None not in dates:
                cutoff = dates.pop()
                if services.deadline_error(cutoff):
                    return None, 'The Dean’s deadline has passed. Ask the Dean for a new deadline.'
                return cutoff, None
    return _parse_deadline(raw)


def _parse_deadline(raw):
    if raw is None or str(raw).strip() == '':
        return None, None
    iso = services.parse_deadline_input(raw)
    if not iso:
        return None, 'Deadline must be a valid future date and time.'
    err = services.deadline_error(iso)
    return (None, err) if err else (iso, None)


@_creation_route('/main')
def main_list():
    user, branches, selected, branch_ids = _dept_scope()
    if not branch_ids:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    subject_q = (request.args.get('subject') or '').strip()
    section_q = (request.args.get('section') or '').strip()
    faculty_q = (request.args.get('faculty') or '').strip()
    rows = _list_main_sessions(branch_ids, subject_q, section_q, faculty_q)
    groups = _group_by_subject(rows)
    return render_template(
        'hod_feedback/main_list.html',
        branches=branches,
        **_dept_ctx(branches, selected),
        groups=groups,
        total_sessions=len(rows),
        filters={'subject': subject_q, 'section': section_q, 'faculty': faculty_q},
    )


@_creation_route('/main/create')
def main_create():
    user, branches, selected, branch_ids = _dept_scope()
    if not branch_ids:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    sets = _question_sets_payload(user['id'], MAIN)
    preselect = None
    pre_raw = request.args.get('session_id', type=int)
    pre_row = _session_in_scope(user, pre_raw) if pre_raw else None
    # A section picked on the list screen locks the form to that section's department;
    # a section from another department than the chosen one is ignored.
    if pre_row and (selected is None or pre_row.get('branch_id') == selected):
        preselect = pre_raw
        if len(branches) > 1:
            selected = pre_row.get('branch_id')
    return render_template(
        'hod_feedback/main_create.html',
        allow_extras=_allow_extras(),
        branches=branches,
        **_dept_ctx(branches, selected),
        question_sets_json=json.dumps(sets),
        presets_json=json.dumps(services.SCALE_PRESETS),
        preselect_session_id=preselect,
        default_instructions=services.DEFAULT_INSTRUCTIONS,
        api_sessions=_wizard_url('hod_feedback.api_sessions'),
        api_preview=_wizard_url('hod_feedback.api_preview'),
        api_create=_wizard_url('hod_feedback.api_create'),
        api_qsets=_wizard_url('hod.api_question_set_create'),
        api_qsets_list=_wizard_url('hod_feedback.api_question_sets'),
        overview_url=_wizard_url('hod.dashboard'),
        forms_url=_wizard_url('hod.dashboard', _anchor='sec-recent'),
        back_label=_back_link(MAIN)[0], back_url=_back_link(MAIN)[1],
    )


@_creation_route('/main/api/question-sets')
def api_question_sets():
    """Fresh list of the HOD's selectable question sets (used by the create page)."""
    user, _b, _ids = _hod_or_abort()
    category = request.args.get('category', MAIN)
    if category not in _CATEGORY_SETS:
        abort(400)
    return jsonify(ok=True, sets=_question_sets_payload(user['id'], category))


@_creation_route('/main/api/sessions')
def api_sessions():
    user, _branches, _selected, branch_ids = _dept_scope()
    if not branch_ids:
        return jsonify(ok=True, subjects=[])
    rows = _list_main_sessions(
        branch_ids,
        (request.args.get('subject') or '').strip() or None,
        (request.args.get('section') or '').strip() or None,
        (request.args.get('faculty') or '').strip() or None,
    )
    return jsonify(ok=True, deadlines=dean_requests.local_deadlines(user['id']),
                   subjects=_group_by_subject(rows), total=len(rows))


@_creation_route('/main/api/preview')
def api_preview():
    user, branches, selected, _scope = _dept_scope()
    raw = request.args.getlist('session_id') or request.args.get('session_ids', '').split(',')
    ids = []
    for x in raw:
        x = (x or '').strip()
        if not x:
            continue
        try:
            ids.append(int(x))
        except ValueError:
            return jsonify(ok=False, error='Invalid session id.'), 400
    if not ids:
        return jsonify(ok=False, error='Select at least one section.'), 400
    # One department per form, checked on the server before anything is read or shown.
    found = {sid: _session_in_scope(user, sid) for sid in ids}
    bad = _check_one_department(
        [b['id'] for b in branches], selected,
        [(sid, (found[sid] or {}).get('branch_id')) for sid in ids])
    if bad:
        return jsonify(ok=False, error=bad[0]), bad[1]
    out = []
    for sid in ids:
        sess = found[sid]
        try:
            sc = resolve_scope(MAIN, sid)
        except ScopeError as exc:
            if exc.code == 'no_main_faculty':
                return jsonify(ok=False, error=(
                    f"{sess['subject_code']} / {sess['timetable']} has no active Theory Faculty. "
                    "Deselect this section or refresh the list.")), exc.status
            return jsonify(ok=False, error=exc.message), exc.status
        students = _students_with_names(sc)
        out.append({
            'session_id': sid,
            'subject_code': sc.get('subject_code'),
            'subject_name': sc.get('subject_name'),
            'section_code': sess.get('timetable') or sess.get('code'),
            'teacher_name': sc.get('faculty_name'),
            'faculty_emp_code': sc.get('faculty_emp_code'),
            'eligible_count': eligible_count(sc),
            'students': students,
        })
    return jsonify(ok=True, previews=out)


@_creation_route('/main/api/create', methods=['POST'])
def api_create():
    data = g.get('batch_data') or request.get_json(silent=True) or {}
    if 'batch_data' not in g and _extras_forbidden(data):
        return _extras_error()
    user, branches, selected, _scope = _dept_scope(data.get('branch_id'))
    raw_ids = data.get('session_ids') or data.get('session_id') or []
    if not isinstance(raw_ids, list):
        raw_ids = [raw_ids]
    session_ids = []
    for x in raw_ids:
        try:
            session_ids.append(int(x))
        except (TypeError, ValueError):
            return jsonify(ok=False, error='Invalid session id.'), 400
    if not session_ids:
        return jsonify(ok=False, error='Select at least one section.'), 400
    # One department per form, enforced here and not only in the browser.
    bad = _check_one_department(
        [b['id'] for b in branches], selected,
        [(sid, (_session_in_scope(user, sid) or {}).get('branch_id')) for sid in session_ids])
    if bad:
        return jsonify(ok=False, error=bad[0]), bad[1]

    questions = _questions_from_set(user['id'], data.get('question_set_id'), MAIN)
    if questions is None:
        return jsonify(ok=False, error='Choose a question set.'), 400
    if not questions:
        return jsonify(ok=False, error='That question set has no questions.'), 400

    questions = _apply_form_question_changes(
        questions, data.get('exclude_questions'), data.get('extra_questions'))
    if not questions:
        return jsonify(ok=False, error='Keep at least one question in the form.'), 400

    title_in = (data.get('title') or '').strip()
    phase = None
    phase_choice = (data.get('phase') or '').strip().lower()
    if phase_choice in services.PHASE_LABELS:
        phase = phase_choice
        title_in = services.PHASE_LABELS[phase]
    else:
        phase = services.phase_from_title(title_in)
        if phase:
            title_in = services.PHASE_LABELS[phase]
    auth_required = data.get('auth_required')
    auth_required = None if auth_required is None else bool(auth_required)
    instructions = (data.get('instructions') if data.get('instructions') is not None
                    else services.DEFAULT_INSTRUCTIONS)
    deadline_at, derr = _wizard_deadline(user, phase, data.get('deadline_at'), session_ids)
    if derr:
        return jsonify(ok=False, error=derr), 400
    do_publish = bool(data.get('publish'))
    if do_publish and not deadline_at:
        return jsonify(ok=False, error='A future deadline is required to publish.'), 400

    created, errors = [], []
    for sid in session_ids:
        sess = _session_in_scope(user, sid)
        if not sess:
            errors.append({'session_id': sid, 'error': 'Outside your department scope.'})
            continue
        try:
            sc = resolve_scope(MAIN, sid)
            title = title_in or category_forms.default_title(sc)
            form_id = category_forms.create_form(
                current_user(), MAIN, sid, title, questions,
                instructions=instructions or '',
                deadline_at=deadline_at,
                auth_required=auth_required,
                phase=phase,
            )
            published = False
            eligible = 0
            if do_publish:
                eligible = category_forms.publish(current_user(), form_id, mail_batch=g.get('mail_batch'))
                published = True
            created.append({
                'session_id': sid,
                'form_id': form_id,
                'published': published,
                'eligible_count': eligible if published else eligible_count(sc),
                'title': title,
            })
            audit(request.blueprint + '.main.create', 'feedback_forms', form_id,
                  f'Main form session={sid} published={published} hod={user["id"]}', actor=current_user())
        except ScopeError as exc:
            errors.append({'session_id': sid, 'error': exc.message, 'code': exc.code})
        except Exception:
            errors.append({'session_id': sid, 'error': 'Could not create the form.'})

    status = 200 if created and not errors else (207 if created else 409)
    # Forms are committed; tell their students once (counts only, never raises).
    # In a combined publish the caller sends one e-mail for all the forms.
    mail = None if g.get('batch_data') else form_open_mail.notify_opened(
        [c['form_id'] for c in created if c['published']])
    return jsonify(ok=bool(created), created=created, errors=errors, mail=mail), status



# --------------------------------------------------------------------------- #
# Module C — Lab Faculty Feedback (lab_status = available only)
# --------------------------------------------------------------------------- #
def _list_lab_sessions(branch_ids, subject_q=None, section_q=None, faculty_q=None):
    """Sessions with lab_status='available' in HOD branch scope.

    Aligns with assignment_setup.lab_eligible_sessions (same lab_status filter)
    but across all teachers in the HOD's departments. Includes optional
    confirmed lab_faculty_assignments for display only; form identity stays
    on session_id (Phase 5B).
    """
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    args = list(branch_ids)
    where = [
        f't.branch_id IN ({ph})',
        'cs.is_deleted=0',
        'cs.teacher_user_id IS NOT NULL',
        "s.lab_status = 'available'",
        'NOT ' + lifecycle.archived_term_clause('t'),
    ]
    _tt_sql, _tt_args = timetable_scope_sql(g.get('form_hod') or current_user(), 't.id')
    if _tt_sql:
        where.append(_tt_sql[5:])
        args.extend(_tt_args)
    if subject_q:
        where.append('(cs.subject_code LIKE ? OR cs.subject_name LIKE ?)')
        like = f'%{subject_q}%'
        args.extend([like, like])
    if section_q:
        where.append('(t.code LIKE ? OR t.name LIKE ?)')
        like = f'%{section_q}%'
        args.extend([like, like])
    if faculty_q:
        where.append(
            '(u.name LIKE ? OR u.emp_code LIKE ? OR '
            'lu.name LIKE ? OR lfa.lab_emp_code LIKE ?)')
        like = f'%{faculty_q}%'
        args.extend([like, like, like, like])
    sql = f"""
        SELECT cs.id AS session_id, cs.subject_code, cs.subject_name, cs.period_no,
               u.id AS teacher_user_id, u.name AS teacher_name, u.emp_code AS teacher_emp_code,
               t.id AS timetable_id, t.code AS section_code, t.name AS section_name,
               t.academic_year_id, t.semester_id, t.branch_id, b.code AS branch_code, (SELECT label FROM semesters WHERE id = t.semester_id) AS semester_label,
               s.room AS teacher_room, s.lab_status, cs.course_type,
               lfa.id AS lab_assignment_id, lfa.lab_emp_code, lfa.room AS lab_room,
               lu.id AS lab_teacher_user_id, lu.name AS lab_teacher_name,
               (SELECT COUNT(*) FROM session_students ss
                  JOIN users stu ON stu.id = ss.student_user_id AND stu.is_active = 1
                 WHERE ss.session_id = cs.id) AS eligible_count,
               (SELECT COUNT(*) FROM feedback_forms ff
                 WHERE ff.session_id = cs.id AND ff.category = 'lab'
                   AND ff.is_deleted = 0 AND ff.status IN ('draft', 'open')) AS live_lab_forms
        FROM class_sessions cs
        JOIN users u ON u.id = cs.teacher_user_id
        JOIN timetables t ON t.id = cs.timetable_id
        JOIN branches b ON b.id = t.branch_id
        JOIN teacher_subject_settings s ON s.session_id = cs.id AND s.lab_status = 'available'
        LEFT JOIN lab_faculty_assignments lfa
               ON lfa.session_id = cs.id AND lfa.status = 'confirmed'
              AND COALESCE(cs.course_type, '') <> 'L'
        LEFT JOIN users lu ON lu.id = lfa.lab_teacher_user_id
        WHERE {' AND '.join(where)}
        ORDER BY LOWER(cs.subject_code), t.code, cs.id
    """
    rows = [dict(r) for r in db.query(sql, tuple(args))]
    for r in rows:
        r['room'] = r.get('lab_room') or r.get('teacher_room')
        # Display faculty: lab assignment if present, else main teacher (Phase 5B lab evaluates main)
        r['display_faculty_name'] = r.get('lab_teacher_name') or r.get('teacher_name')
        r['display_emp_code'] = r.get('lab_emp_code') or r.get('teacher_emp_code')
    return rows


def _group_lab_rows(rows):
    """Group lab sessions by subject (separate Lab section UI)."""
    subjects = {}
    for r in rows:
        code = r['subject_code'] or ''
        sub = subjects.setdefault(code, {
            'subject_code': code,
            'subject_name': r['subject_name'] or code,
            'sessions': [],
            'session_count': 0,
            'eligible_total': 0,
        })
        sub['sessions'].append({
            'course_type': r.get('course_type'),
            'session_id': r['session_id'],
            'section_code': r['section_code'],
            'branch_code': r['branch_code'],
            'branch_id': r['branch_id'],
            'period_no': r['period_no'],
            'room': r['room'],
            'lab_status': r['lab_status'],
            'teacher_name': r['teacher_name'],
            'teacher_emp_code': r['teacher_emp_code'],
            'lab_teacher_name': r.get('lab_teacher_name'),
            'lab_emp_code': r.get('lab_emp_code'),
            'lab_assignment_id': r.get('lab_assignment_id'),
            'display_faculty_name': r['display_faculty_name'],
            'display_emp_code': r['display_emp_code'],
            'academic_year_id': r.get('academic_year_id'),
            'semester_id': r.get('semester_id'),
            'semester_label': r.get('semester_label') or '',
            'eligible_count': r['eligible_count'] or 0,
            'live_lab_forms': r['live_lab_forms'] or 0,
        })
        sub['session_count'] += 1
        sub['eligible_total'] += r['eligible_count'] or 0
    return list(subjects.values())


@_creation_route('/lab')
def lab_list():
    """Lab Faculty Feedback — only Lab Available sessions."""
    user, branches, selected, branch_ids = _dept_scope()
    if not branch_ids:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    subject_q = (request.args.get('subject') or '').strip()
    section_q = (request.args.get('section') or '').strip()
    faculty_q = (request.args.get('faculty') or '').strip()
    rows = _list_lab_sessions(branch_ids, subject_q, section_q, faculty_q)
    return render_template(
        'hod_feedback/lab_list.html',
        branches=branches,
        **_dept_ctx(branches, selected),
        groups=_group_lab_rows(rows),
        total_sessions=len(rows),
        filters={'subject': subject_q, 'section': section_q, 'faculty': faculty_q},
    )


@_creation_route('/lab/create')
def lab_create():
    user, branches, selected, branch_ids = _dept_scope()
    if not branch_ids:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    preselect = None
    pre_raw = request.args.get('session_id', type=int)
    pre_row = _session_in_scope(user, pre_raw) if pre_raw else None
    if pre_row and (selected is None or pre_row.get('branch_id') == selected):
        preselect = pre_raw
        if len(branches) > 1:
            selected = pre_row.get('branch_id')
    return render_template(
        'hod_feedback/lab_create.html',
        branches=branches,
        **_dept_ctx(branches, selected),
        preselect_id=preselect,
        api_sessions=_wizard_url('hod_feedback.api_lab_sessions'),
        api_preview=_wizard_url('hod_feedback.api_lab_preview'),
        api_create=_wizard_url('hod_feedback.api_lab_create'),
        **_wizard_context(user, LAB),
    )


@_creation_route('/lab/api/sessions')
def api_lab_sessions():
    user, _b, _selected, branch_ids = _dept_scope()
    if not branch_ids:
        return jsonify(ok=True, subjects=[])
    rows = _list_lab_sessions(
        branch_ids,
        (request.args.get('subject') or '').strip() or None,
        (request.args.get('section') or '').strip() or None,
        (request.args.get('faculty') or '').strip() or None,
    )
    return jsonify(ok=True, deadlines=dean_requests.local_deadlines(user['id']),
                   subjects=_group_lab_rows(rows), total=len(rows))


@_creation_route('/lab/api/preview')
def api_lab_preview():
    user, branches, selected, _scope = _dept_scope()
    raw = request.args.getlist('session_id') or request.args.get('session_ids', '').split(',')
    ids = []
    for x in raw:
        x = (x or '').strip()
        if not x:
            continue
        try:
            ids.append(int(x))
        except ValueError:
            return jsonify(ok=False, error='Invalid session id.'), 400
    if not ids:
        return jsonify(ok=False, error='Select at least one lab section.'), 400
    found = {sid: _session_in_scope(user, sid) for sid in ids}
    bad = _check_one_department(
        [b['id'] for b in branches], selected,
        [(sid, (found[sid] or {}).get('branch_id')) for sid in ids])
    if bad:
        return jsonify(ok=False, error=bad[0]), bad[1]
    out = []
    for sid in ids:
        sess = found[sid]
        try:
            sc = resolve_scope(LAB, sid)
        except ScopeError as exc:
            return jsonify(ok=False, error=exc.message), exc.status
        students = _students_with_names(sc)
        out.append({
            'course_type': sc.get('course_type'),
            'session_id': sid,
            'subject_code': sc.get('subject_code'),
            'subject_name': sc.get('subject_name'),
            'section_code': sess.get('timetable') or sess.get('code'),
            'teacher_name': sc.get('faculty_name'),
            'faculty_emp_code': sc.get('faculty_emp_code'),
            'eligible_count': eligible_count(sc),
            'students': students,
        })
    return jsonify(ok=True, previews=out)


@_creation_route('/lab/api/create', methods=['POST'])
def api_lab_create():
    """Create/publish Lab forms (category=lab, assignment_id=session_id)."""
    data = g.get('batch_data') or request.get_json(silent=True) or {}
    if 'batch_data' not in g and _extras_forbidden(data):
        return _extras_error()
    user, branches, selected, _scope = _dept_scope(data.get('branch_id'))
    raw_ids = data.get('session_ids') or data.get('session_id') or []
    if not isinstance(raw_ids, list):
        raw_ids = [raw_ids]
    session_ids = []
    for x in raw_ids:
        try:
            session_ids.append(int(x))
        except (TypeError, ValueError):
            return jsonify(ok=False, error='Invalid session id.'), 400
    if not session_ids:
        return jsonify(ok=False, error='Select at least one lab section.'), 400
    bad = _check_one_department(
        [b['id'] for b in branches], selected,
        [(sid, (_session_in_scope(user, sid) or {}).get('branch_id')) for sid in session_ids])
    if bad:
        return jsonify(ok=False, error=bad[0]), bad[1]

    questions = _questions_from_set(user['id'], data.get('question_set_id'), LAB)
    if questions is None:
        return jsonify(ok=False, error='Choose a question set.'), 400
    if not questions:
        return jsonify(ok=False, error='That question set has no questions.'), 400

    questions, phase, title_in, auth_required, qerr = _wizard_options(data, questions)
    if qerr:
        return jsonify(ok=False, error=qerr), 400
    instructions = (data.get('instructions') if data.get('instructions') is not None
                    else services.DEFAULT_INSTRUCTIONS)
    deadline_at, derr = _wizard_deadline(user, phase, data.get('deadline_at'), session_ids)
    if derr:
        return jsonify(ok=False, error=derr), 400
    do_publish = bool(data.get('publish'))
    if do_publish and not deadline_at:
        return jsonify(ok=False, error='A future deadline is required to publish.'), 400

    created, errors = [], []
    for sid in session_ids:
        sess = _session_in_scope(user, sid)
        if not sess:
            errors.append({'session_id': sid, 'error': 'Outside your department scope.'})
            continue
        try:
            sc = resolve_scope(LAB, sid)  # enforces lab_status=available
            title = title_in or category_forms.default_title(sc)
            form_id = category_forms.create_form(
                current_user(), LAB, sid, title, questions,
                instructions=instructions or '',
                deadline_at=deadline_at,
                auth_required=auth_required,
                phase=phase,
            )
            published = False
            eligible = 0
            if do_publish:
                eligible = category_forms.publish(current_user(), form_id, mail_batch=g.get('mail_batch'))
                published = True
            created.append({
                'session_id': sid,
                'form_id': form_id,
                'published': published,
                'eligible_count': eligible if published else eligible_count(sc),
                'title': title,
            })
            audit(request.blueprint + '.lab.create', 'feedback_forms', form_id,
                  f'Lab form session={sid} published={published} hod={user["id"]}', actor=current_user())
        except ScopeError as exc:
            errors.append({'session_id': sid, 'error': exc.message, 'code': exc.code})
        except Exception:
            errors.append({'session_id': sid, 'error': 'Could not create the form.'})

    status = 200 if created and not errors else (207 if created else 409)
    # Forms are committed; tell their students once (counts only, never raises).
    # In a combined publish the caller sends one e-mail for all the forms.
    mail = None if g.get('batch_data') else form_open_mail.notify_opened(
        [c['form_id'] for c in created if c['published']])
    return jsonify(ok=bool(created), created=created, errors=errors, mail=mail), status



# --------------------------------------------------------------------------- #
# Module B — Second Faculty Feedback
# --------------------------------------------------------------------------- #
def _second_in_timetable_scope(user, assignment_id):
    """True when the HOD's claimed timetables include this assignment's timetable."""
    tts = scoped_timetable_ids(user)
    if tts is None:
        return True
    row = db.query(
        """SELECT cs.timetable_id FROM second_faculty_assignments sfa
           JOIN class_sessions cs ON cs.id = sfa.session_id
           WHERE sfa.id=?""", (assignment_id,), one=True)
    return bool(row) and row['timetable_id'] in tts


def _list_second_assignments(branch_ids, subject_q=None, section_q=None,
                             faculty_q=None, main_q=None):
    """Confirmed, non-removed second-faculty assignments in HOD branch scope.

    Each row is identified by assignment id (never by employee alone).
    """
    if not branch_ids:
        return []
    ph = ','.join('?' * len(branch_ids))
    args = list(branch_ids)
    where = [
        f't.branch_id IN ({ph})',
        "sfa.status = 'confirmed'",
        'sfa.second_teacher_user_id IS NOT NULL',
        'sfa.removed_at IS NULL',
        'NOT ' + lifecycle.archived_term_clause('t'),
        'cs.is_deleted = 0',
    ]
    _tt_sql, _tt_args = timetable_scope_sql(g.get('form_hod') or current_user(), 't.id')
    if _tt_sql:
        where.append(_tt_sql[5:])
        args.extend(_tt_args)
    if subject_q:
        where.append('(cs.subject_code LIKE ? OR cs.subject_name LIKE ?)')
        like = f'%{subject_q}%'
        args.extend([like, like])
    if section_q:
        where.append('(t.code LIKE ? OR t.name LIKE ?)')
        like = f'%{section_q}%'
        args.extend([like, like])
    if faculty_q:
        where.append('(su.name LIKE ? OR sfa.second_emp_code LIKE ?)')
        like = f'%{faculty_q}%'
        args.extend([like, like])
    if main_q:
        where.append('(mu.name LIKE ? OR mu.emp_code LIKE ?)')
        like = f'%{main_q}%'
        args.extend([like, like])
    sql = f"""
        SELECT sfa.id AS assignment_id, sfa.session_id, sfa.second_emp_code, cs.course_type,
               sfa.second_teacher_user_id,
               su.name AS second_name,
               mu.id AS main_user_id, mu.name AS main_name, mu.emp_code AS main_emp_code,
               cs.subject_code, cs.subject_name, cs.period_no,
               t.code AS section_code, t.academic_year_id, t.semester_id, t.branch_id, b.code AS branch_code, (SELECT label FROM semesters WHERE id = t.semester_id) AS semester_label,
               ts.room,
               (SELECT COUNT(*) FROM session_students ss
                  JOIN users stu ON stu.id = ss.student_user_id AND stu.is_active = 1
                 WHERE ss.session_id = cs.id) AS eligible_count,
               (SELECT COUNT(*) FROM feedback_forms ff
                 WHERE ff.second_faculty_assignment_id = sfa.id AND ff.category = 'second'
                   AND ff.is_deleted = 0 AND ff.status IN ('draft', 'open')) AS live_forms
        FROM second_faculty_assignments sfa
        JOIN class_sessions cs ON cs.id = sfa.session_id
        JOIN timetables t ON t.id = cs.timetable_id
        JOIN branches b ON b.id = t.branch_id
        JOIN users mu ON mu.id = cs.teacher_user_id
        LEFT JOIN users su ON su.id = sfa.second_teacher_user_id
        JOIN teacher_subject_settings ts ON ts.session_id = cs.id AND ts.lab_status = 'available'
        WHERE {' AND '.join(where)}
        ORDER BY LOWER(cs.subject_code), t.code, sfa.id
    """
    return [dict(r) for r in db.query(sql, tuple(args))]


def _group_second_by_subject(rows):
    subjects = {}
    for r in rows:
        code = r['subject_code'] or ''
        sub = subjects.setdefault(code, {
            'subject_code': code,
            'subject_name': r['subject_name'] or code,
            'assignments': [],
            'assignment_count': 0,
        })
        sub['assignments'].append(r)
        sub['assignment_count'] += 1
    return list(subjects.values())


@_creation_route('/second')
def second_list():
    """Second Faculty Feedback — confirmed assignments only, by assignment id."""
    user, branches, selected, branch_ids = _dept_scope()
    if not branch_ids:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    filters = {
        'subject': (request.args.get('subject') or '').strip(),
        'section': (request.args.get('section') or '').strip(),
        'faculty': (request.args.get('faculty') or '').strip(),
        'main': (request.args.get('main') or '').strip(),
    }
    rows = _list_second_assignments(
        branch_ids, filters['subject'] or None, filters['section'] or None,
        filters['faculty'] or None, filters['main'] or None)
    return render_template(
        'hod_feedback/second_list.html',
        branches=branches,
        **_dept_ctx(branches, selected),
        groups=_group_second_by_subject(rows),
        total=len(rows),
        filters=filters,
    )


@_creation_route('/second/create')
def second_create():
    user, branches, selected, branch_ids = _dept_scope()
    if not branch_ids:
        flash('No department scope assigned. Contact Admin.', 'warning')
        return redirect(url_for('hod.dashboard'))
    preselect = None
    pre_raw = request.args.get('assignment_id', type=int)
    if pre_raw:
        try:
            sc = resolve_scope(SECOND, pre_raw)
            if sc['branch_id'] in (branch_ids or []) and _second_in_timetable_scope(user, pre_raw):
                preselect = pre_raw
                if len(branches) > 1:
                    selected = sc['branch_id']
        except ScopeError:
            preselect = None
    return render_template(
        'hod_feedback/second_create.html',
        branches=branches,
        **_dept_ctx(branches, selected),
        preselect_id=preselect,
        api_sessions=_wizard_url('hod_feedback.api_second_list'),
        api_preview=_wizard_url('hod_feedback.api_second_preview'),
        api_create=_wizard_url('hod_feedback.api_second_create'),
        lab_sets_json=json.dumps(_question_sets_payload(user['id'], LAB)),
        **_wizard_context(user, SECOND),
    )


@_creation_route('/second/api/list')
def api_second_list():
    user, _b, _selected, branch_ids = _dept_scope()
    if not branch_ids:
        return jsonify(ok=True, subjects=[], total=0)
    rows = _list_second_assignments(
        branch_ids,
        (request.args.get('subject') or '').strip() or None,
        (request.args.get('section') or '').strip() or None,
        (request.args.get('faculty') or '').strip() or None,
        (request.args.get('main') or '').strip() or None,
    )
    return jsonify(ok=True, deadlines=dean_requests.local_deadlines(user['id']),
                   subjects=_group_second_by_subject(rows), total=len(rows))


@_creation_route('/second/api/preview')
def api_second_preview():
    user, branches, selected, _scope = _dept_scope()
    own_ids = [b['id'] for b in branches]
    raw = request.args.getlist('assignment_id') or request.args.get('assignment_ids', '').split(',')
    ids = []
    for x in raw:
        x = (x or '').strip()
        if not x:
            continue
        try:
            ids.append(int(x))
        except ValueError:
            return jsonify(ok=False, error='Invalid assignment id.'), 400
    if not ids:
        return jsonify(ok=False, error='Select at least one assignment.'), 400
    scopes, pairs = {}, []
    for aid in ids:
        try:
            scopes[aid] = resolve_scope(SECOND, aid)
        except ScopeError as exc:
            return jsonify(ok=False, error=exc.message), exc.status
        in_tt = _second_in_timetable_scope(user, aid)
        pairs.append((aid, scopes[aid]['branch_id'] if in_tt else None))
    bad = _check_one_department(own_ids, selected, pairs, 'assignments')
    if bad:
        return jsonify(ok=False, error=bad[0]), bad[1]
    out = []
    for aid in ids:
        sc = scopes[aid]
        students = _students_with_names(sc)
        out.append({
            'assignment_id': aid,
            'course_type': sc.get('course_type'),
            'session_id': sc.get('session_id'),
            'subject_code': sc.get('subject_code'),
            'subject_name': sc.get('subject_name'),
            'faculty_name': sc.get('faculty_name'),
            'faculty_emp_code': sc.get('faculty_emp_code'),
            'teacher_name': sc.get('faculty_name'),
            'section_code': sc.get('section_code') or sc.get('timetable'),
            'eligible_count': eligible_count(sc),
            'students': students,
        })
    return jsonify(ok=True, previews=out)


@_creation_route('/second/api/create', methods=['POST'])
def api_second_create():
    """Create/publish Second Faculty forms (category=second, assignment_id=SFA id)."""
    data = g.get('batch_data') or request.get_json(silent=True) or {}
    if 'batch_data' not in g and _extras_forbidden(data):
        return _extras_error()
    user, branches, selected, _scope = _dept_scope(data.get('branch_id'))
    branch_ids = [b['id'] for b in branches]
    raw_ids = data.get('assignment_ids') or data.get('assignment_id') or []
    if not isinstance(raw_ids, list):
        raw_ids = [raw_ids]
    assignment_ids = []
    for x in raw_ids:
        try:
            assignment_ids.append(int(x))
        except (TypeError, ValueError):
            return jsonify(ok=False, error='Invalid assignment id.'), 400
    if not assignment_ids:
        return jsonify(ok=False, error='Select at least one assignment.'), 400
    # One department per form, enforced here and not only in the browser.  An id that
    # does not resolve is left for the per-item loop below, which reports it as before.
    pairs = []
    session_ids = []
    scopes = {}
    for aid in assignment_ids:
        try:
            sc = resolve_scope(SECOND, aid)
        except ScopeError:
            continue
        scopes[aid] = sc
        session_ids.append(sc['session_id'])
        pairs.append((aid, sc['branch_id'] if _second_in_timetable_scope(user, aid) else None))
    bad = _check_one_department(branch_ids, selected, pairs, 'assignments')
    if bad:
        return jsonify(ok=False, error=bad[0]), bad[1]

    # Resolve the role from the assignment, independently of the questionnaire.
    lab_questions = None
    if any(sc.get('course_type') == 'L' for sc in scopes.values()):
        lab_sets = _question_sets_payload(user['id'], LAB)
        chosen = data.get('lab_question_set_id')
        lab_set = next((s for s in lab_sets if (
            str(s['id']) == str(chosen) if chosen else
            (s.get('base_key') or s['id']) == 'shared-lab')), None)
        if not lab_set:
            return jsonify(ok=False, error='Choose a valid Lab question set for lab-only courses.'), 400
        lab_questions = _apply_form_question_changes(
            lab_set['questions'], data.get('lab_exclude_questions'), data.get('lab_extra_questions'))
        if not lab_questions:
            return jsonify(ok=False, error='Keep at least one Lab question for lab-only courses.'), 400

    if lab_questions and all(sc.get('course_type') == 'L' for sc in scopes.values()):
        # The Lab edits have already been applied. Ignore Second Faculty edits.
        questions = lab_questions
        options = dict(data, exclude_questions=[], extra_questions=[])
    else:
        questions = _questions_from_set(user['id'], data.get('question_set_id'), SECOND)
        if not questions:
            return jsonify(ok=False, error='Choose a non-empty Second Faculty question set.'), 400
        options = data
    questions, phase, title_in, auth_required, qerr = _wizard_options(options, questions)
    if qerr:
        return jsonify(ok=False, error=qerr), 400
    instructions = (data.get('instructions') if data.get('instructions') is not None
                    else services.DEFAULT_INSTRUCTIONS)
    deadline_at, derr = _wizard_deadline(user, phase, data.get('deadline_at'), session_ids)
    if derr:
        return jsonify(ok=False, error=derr), 400
    do_publish = bool(data.get('publish'))
    if do_publish and not deadline_at:
        return jsonify(ok=False, error='A future deadline is required to publish.'), 400

    created, errors = [], []
    for aid in assignment_ids:
        try:
            sc = resolve_scope(SECOND, aid)
            if sc['branch_id'] not in (branch_ids or []) or not _second_in_timetable_scope(user, aid):
                errors.append({'assignment_id': aid, 'error': 'Outside your department scope.'})
                continue
            form_questions = lab_questions if sc.get('course_type') == 'L' else questions
            title = title_in or category_forms.default_title(sc)
            form_id = category_forms.create_form(
                current_user(), SECOND, aid, title, form_questions,
                instructions=instructions or '',
                deadline_at=deadline_at,
                auth_required=auth_required,
                phase=phase,
            )
            published = False
            eligible = 0
            if do_publish:
                eligible = category_forms.publish(current_user(), form_id, mail_batch=g.get('mail_batch'))
                published = True
            created.append({
                'assignment_id': aid,
                'form_id': form_id,
                'published': published,
                'eligible_count': eligible if published else eligible_count(sc),
                'title': title,
            })
            audit(request.blueprint + '.second.create', 'feedback_forms', form_id,
                  f'Second form assignment={aid} published={published} hod={user["id"]}', actor=current_user())
        except ScopeError as exc:
            errors.append({'assignment_id': aid, 'error': exc.message, 'code': exc.code})
        except Exception:
            errors.append({'assignment_id': aid, 'error': 'Could not create the form.'})

    status = 200 if created and not errors else (207 if created else 409)
    # Forms are committed; tell their students once (counts only, never raises).
    # In a combined publish the caller sends one e-mail for all the forms.
    mail = None if g.get('batch_data') else form_open_mail.notify_opened(
        [c['form_id'] for c in created if c['published']])
    return jsonify(ok=bool(created), created=created, errors=errors, mail=mail), status


# ---------------------------------------------------------------------------
# Publish the drafts of one guided run (Theory, Lab, Second) together,
# with one shared deadline and one in-app notice per student.
# ---------------------------------------------------------------------------

@_creation_route('/batch/api/publish', methods=['POST'])
def api_batch_publish():
    data = request.get_json(silent=True) or {}
    user, branches, selected, branch_ids = _dept_scope(data.get('branch_id'))
    if not branch_ids:
        return jsonify(ok=False, error='No department scope assigned.'), 403
    raw = data.get('form_ids') or []
    if not isinstance(raw, list):
        raw = [raw]
    ids = []
    for x in raw:
        try:
            fid = int(x)
        except (TypeError, ValueError):
            return jsonify(ok=False, error='Invalid form id.'), 400
        if fid > 0 and fid not in ids:
            ids.append(fid)
    if not ids:
        return jsonify(ok=False, error='Select at least one draft form.'), 400

    iso = services.parse_deadline_input(data.get('deadline_at'))
    if not iso:
        return jsonify(ok=False, error='Set one deadline for all forms.'), 400
    derr = services.deadline_error(iso)
    if derr:
        return jsonify(ok=False, error=derr), 400

    # Only drafts that belong to this department can be published here.
    ph = ','.join('?' * len(ids))
    bph = ','.join('?' * len(branch_ids))
    ok_ids = [r['id'] for r in db.query(
        f"SELECT id FROM feedback_forms WHERE id IN ({ph}) AND is_deleted=0 "
        f"AND status='draft' AND branch_id IN ({bph})", tuple(ids) + tuple(branch_ids))]
    if not ok_ids:
        return jsonify(ok=False, error='None of the selected forms is a draft in your department.'), 422

    ph2 = ','.join('?' * len(ok_ids))
    db.execute(f"UPDATE feedback_forms SET deadline_at=? WHERE id IN ({ph2}) AND status='draft'",
               (iso, *ok_ids))
    try:
        result = category_forms.publish_many(user, ok_ids, notify_inapp=False)
    except ScopeError as exc:
        return jsonify(ok=False, error=exc.message, code=exc.code), exc.status

    published = [p['form_id'] for p in result['published']]
    if published:
        conn = db.get_db()
        services.notify_batch_published(conn, published)
        conn.commit()
    # One e-mail per student across the whole batch (counts only; never raises).
    mail = form_open_mail.notify_opened(published)
    failed = list(result.get('failed') or [])
    skipped = list(result.get('skipped') or [])
    audit('hod.feedback.batch_publish', 'feedback_forms', None,
          f'Batch publish published={len(published)} failed={len(failed)} skipped={len(skipped)} '
          f'hod={user["id"]}', actor=user)
    status = 200 if published and not failed else (207 if published else 422)
    return jsonify(ok=bool(published), published=published, failed=failed,
                   skipped=skipped, mail=mail), status


# ---------------------------------------------------------------------------
# Guided run: nothing is saved until the HOD presses Publish on the preview,
# then Theory, Lab and Second Faculty are all created and published here.
# ---------------------------------------------------------------------------
@_creation_route('/batch/api/create-publish', methods=['POST'])
def api_batch_create_publish():
    steps = (request.get_json(silent=True) or {}).get('steps')
    creators = {'main': api_create, 'lab': api_lab_create, 'second': api_second_create}
    if not isinstance(steps, dict) or not steps or not all(
            k in creators and isinstance(v, dict) and v for k, v in steps.items()):
        return jsonify(ok=False, error='Nothing to publish.'), 400
    if _extras_forbidden(*steps.values()):
        return _extras_error()
    if 'second' in steps and 'lab' in steps:
        second = dict(steps['second'])
        lab = steps['lab']
        second.update(
            lab_question_set_id=lab.get('question_set_id'),
            lab_exclude_questions=lab.get('exclude_questions') or [],
            lab_extra_questions=lab.get('extra_questions') or [],
        )
        steps = dict(steps, second=second)
    from uuid import uuid4
    g.mail_batch = uuid4().hex
    results, form_ids = {}, []
    for kind in ('main', 'lab', 'second'):
        if kind not in steps:
            continue
        g.batch_data = dict(steps[kind], publish=True)
        # __wrapped__: the route's own role check has already passed (HOD or Admin).
        response = current_app.make_response(creators[kind].__wrapped__())
        body = response.get_json()
        results[kind] = {'created': body.get('created') or [], 'errors': body.get('errors') or [],
                         'error': body.get('error')}
        form_ids += [c['form_id'] for c in results[kind]['created'] if c['published']]
    g.pop('batch_data', None)
    queued = form_open_mail.release_batch(g.pop('mail_batch'))
    return jsonify(ok=bool(form_ids), results=results, mail={'status': 'queued'} if queued else {})


@bp.post('/batch/api/deliver-opening-mail')
@role_required('hod', 'admin')
def deliver_opening_mail():
    # Never accept recipient addresses, form IDs or publisher IDs from the browser.
    return jsonify(form_open_mail.process_queue(current_user()['id']))


@_creation_route('/batch/api/preview-pdf', methods=['POST'])
def api_batch_preview_pdf():
    """PDF of the unpublished preview, for checking. Creates and saves nothing."""
    from io import BytesIO
    from flask import send_file
    from .reports import batch_preview_pdf

    groups = (request.get_json(silent=True) or {}).get('groups')
    if (not isinstance(groups, list) or not 0 < len(groups) <= 3
            or not all(isinstance(g_, dict) and isinstance(g_.get('rows'), list) for g_ in groups)
            or sum(len(g_['rows']) for g_ in groups) > 2000):
        return jsonify(ok=False, error='Nothing to preview.'), 400
    # Look up room and photo identity from the authorized assignment lists only.
    _, _, _, branches = _dept_scope()
    sources = {
        'Theory Faculty': (_list_main_sessions, 'session_id', 'teacher_emp_code'),
        'Lab Faculty': (_list_lab_sessions, 'session_id', 'teacher_emp_code'),
        'Second Faculty': (_list_second_assignments, 'assignment_id', 'second_emp_code'),
    }
    for group in groups:
        if not group['rows']:
            continue
        if not isinstance(group.get('title'), str) or group['title'] not in sources:
            return jsonify(ok=False, error='Unknown faculty group.'), 400
        load_rows, key, code = sources[group['title']]
        assignments = {str(r[key]): r for r in load_rows(branches)}
        for row in group['rows']:
            if not isinstance(row, dict):
                return jsonify(ok=False, error='Invalid preview row.'), 400
            assignment = assignments.get(str(row.get('id')))
            if 'id' in row and (not assignment or str(assignment[code]) != str(row.get('emp'))):
                return jsonify(ok=False, error='Assignment changed. Refresh your selection.'), 409
            if assignment:
                name = 'second_name' if key == 'assignment_id' else 'teacher_name'
                row['faculty'] = assignment[name] or assignment[code]
            row['lab_only'] = bool(assignment and assignment.get('course_type') == 'L')
            row['photo_code'] = assignment[code] if assignment else None
            row['room'] = assignment['room'] if assignment else None
    response = send_file(BytesIO(batch_preview_pdf(groups)), mimetype='application/pdf',
                         as_attachment=True, download_name='feedback-forms-preview.pdf')
    response.headers['Cache-Control'] = 'private, no-store'
    return response
